#pragma once
#include "third_party/json.hpp"
#include <windows.h>
#include <algorithm>
#include <atomic>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <filesystem>
#include <memory>
#include <mutex>
#include <string>
#include <thread>

// Records the interleaved Wwise mix, never an input device. The capture thread
// only publishes fixed-size memory blocks. All file I/O runs outside push().
class MixRecorder {
    static constexpr unsigned capacity = 256, samplesPerBlock = 4096;
    struct Block {
        unsigned frames, channels;
        float samples[samplesPerBlock];
    };
    static_assert(std::atomic<uint64_t>::is_always_lock_free && sizeof(float) == 4);
    std::unique_ptr<Block[]> queue;
    std::atomic_uint head{0}, tail{0};
    std::atomic<uint64_t> session{0}, written{0}, dropped{0};
    std::atomic_bool publishing{false}, draining{false};
    std::thread writer;
    std::mutex control;
    mutable std::mutex metadata;
    std::string file, error;
    unsigned parts = 0, channels = 0;
    const unsigned sampleRate;

    // Owned by start() until it hands off to the writer thread.
    uint64_t generation = 0;
    std::filesystem::path directory;
    HANDLE folder = INVALID_HANDLE_VALUE, output = INVALID_HANDLE_VALUE;
    std::string prefix;
    unsigned sequence = 0, currentChannels = 2;
    uint32_t bytes = 0, checkpoint = 0;

    // WAVE_FORMAT_EXTENSIBLE, IEEE float subtype, followed by a fact chunk.
    // The output is little-endian Windows PCM data in the captured channel order.
    struct WaveHeader {
        char riff[4] = {'R','I','F','F'};
        uint32_t riffSize = 0;
        char format[8] = {'W','A','V','E','f','m','t',' '};
        uint32_t fmtSize = 40;
        uint16_t tag = 0xfffe, count = 2;
        uint32_t rate = 0, byteRate = 0;
        uint16_t align = 0, bits = 32, extra = 22, valid = 32;
        uint32_t mask = 0;
        uint8_t subtype[16] = {3,0,0,0,0,0,16,0,128,0,0,170,0,56,155,113};
        char fact[4] = {'f','a','c','t'};
        uint32_t factSize = 4, frames = 0;
        char data[4] = {'d','a','t','a'};
        uint32_t size = 0;
    };
    static_assert(sizeof(WaveHeader) == 80);
    static constexpr uint32_t maxData = UINT32_MAX - sizeof(WaveHeader);

    bool fail(const char* message) {
        std::lock_guard<std::mutex> lock(metadata);
        if (error.empty()) error = message;
        return false;
    }
    bool header() {
        WaveHeader h;
        h.riffSize = bytes + sizeof h - 8;
        h.count = uint16_t(currentChannels);
        h.rate = sampleRate;
        h.align = h.count * sizeof(float);
        h.byteRate = h.rate * h.align;
        h.mask = h.count == 1 ? 4 : h.count == 2 ? 3 : 0;
        h.frames = bytes / h.align;
        h.size = bytes;
        DWORD n = 0;
        LARGE_INTEGER pos{};
        if (!SetFilePointerEx(output, pos, nullptr, FILE_BEGIN) ||
            !WriteFile(output, &h, sizeof h, &n, nullptr) || n != sizeof h)
            return fail("Cannot write WAV header");
        pos.QuadPart = sizeof h + uint64_t(bytes);
        checkpoint = bytes;
        return SetFilePointerEx(output, pos, nullptr, FILE_BEGIN) || fail("Cannot seek in WAV");
    }
    bool closePart() {
        if (output == INVALID_HANDLE_VALUE) return true;
        bool ok = header() && SetEndOfFile(output) && FlushFileBuffers(output);
        if (!CloseHandle(output)) ok = false;
        output = INVALID_HANDLE_VALUE;
        return ok || fail("Cannot finalize WAV");
    }
    void closeFiles() {
        closePart();
        if (folder != INVALID_HANDLE_VALUE) CloseHandle(folder);
        folder = INVALID_HANDLE_VALUE;
    }
    bool openPart(unsigned count) {
        for (unsigned attempt = 0; attempt < 1000; ++attempt) {
            char suffix[32];
            std::snprintf(suffix, sizeof suffix, "-%03u.wav", ++sequence);
            auto name = prefix + suffix;
            output = CreateFileW((directory / name).c_str(), GENERIC_WRITE, FILE_SHARE_READ,
                                 nullptr, CREATE_NEW, FILE_ATTRIBUTE_NORMAL, nullptr);
            if (output == INVALID_HANDLE_VALUE) {
                if (GetLastError() == ERROR_FILE_EXISTS) continue;
                return fail("Cannot create WAV in Recordings");
            }
            currentChannels = count;
            bytes = 0;
            if (!header()) return false;
            std::lock_guard<std::mutex> lock(metadata);
            file = name;
            channels = count;
            ++parts;
            return true;
        }
        return fail("No free recording filename");
    }
    bool prepare() {
        if (!queue) queue = std::make_unique<Block[]>(capacity);
        directory = std::filesystem::current_path() / L"Recordings";
        if (!CreateDirectoryW(directory.c_str(), nullptr) && GetLastError() != ERROR_ALREADY_EXISTS)
            return fail("Cannot create Recordings folder");
        // Do not follow a junction or allow the folder to be moved mid-session.
        folder = CreateFileW(directory.c_str(), FILE_READ_ATTRIBUTES, FILE_SHARE_READ | FILE_SHARE_WRITE,
                             nullptr, OPEN_EXISTING, FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT, nullptr);
        BY_HANDLE_FILE_INFORMATION info{};
        if (folder == INVALID_HANDLE_VALUE || !GetFileInformationByHandle(folder, &info) ||
            !(info.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) ||
            (info.dwFileAttributes & FILE_ATTRIBUTE_REPARSE_POINT))
            return fail("Invalid Recordings folder");
        SYSTEMTIME now;
        GetLocalTime(&now);
        char stamp[64];
        std::snprintf(stamp, sizeof stamp, "ImperialOpus-%04d%02d%02d-%02d%02d%02d-%03d",
                      now.wYear, now.wMonth, now.wDay, now.wHour, now.wMinute,
                      now.wSecond, now.wMilliseconds);
        prefix = stamp;
        sequence = 0;
        return openPart(2);
    }
    bool append(const Block& block) {
        auto size = DWORD(block.frames * block.channels * sizeof(float));
        if (!bytes && currentChannels != block.channels) {
            currentChannels = block.channels;
            if (!header()) return false;
            std::lock_guard<std::mutex> lock(metadata);
            channels = currentChannels;
        }
        if (currentChannels != block.channels || bytes > maxData - size) {
            if (!closePart() || !openPart(block.channels)) return false;
        }
        DWORD n = 0;
        if (!WriteFile(output, block.samples, size, &n, nullptr) || n != size)
            return fail("Cannot write WAV data. Check free disk space");
        bytes += n;
        written += block.frames;
        return bytes - checkpoint < uint64_t(sampleRate) * currentChannels * sizeof(float) * 5 || header();
    }
    void disable() {
        session = 0;
        while (publishing.load()) Sleep(1);
    }
    void run() {
        try {
            for (;;) {
                unsigned r = tail.load();
                if (r == head.load()) {
                    if (draining.load() && r == head.load()) break;
                    Sleep(5);
                    continue;
                }
                uint64_t before = written.load();
                bool ok = append(queue[r % capacity]);
                if (written.load() != before) tail = r + 1;
                if (!ok) break;
            }
        } catch (...) {
            fail("Recording writer failed");
        }
        disable();
        for (unsigned i = tail.load(); i != head.load(); ++i) dropped += queue[i % capacity].frames;
        closeFiles();
        if (!written.load()) fail("No audio frames captured");
    }

public:
    explicit MixRecorder(unsigned sampleRateHz = 48000) : sampleRate(sampleRateHz) {}
    ~MixRecorder() { stop(); }
    bool active() const noexcept { return session.load() != 0; }
    bool start() {
        std::lock_guard<std::mutex> lock(control);
        if (active()) return true;
        if (writer.joinable()) writer.join();
        {
            std::lock_guard<std::mutex> meta(metadata);
            file.clear();
            error.clear();
            channels = parts = 0;
            written = dropped = 0;
        }
        head = tail = 0;
        draining = false;
        try {
            if (prepare()) {
                writer = std::thread([this]{ run(); });
                session = ++generation;
                return true;
            }
        } catch (...) {
            fail("Cannot start recording");
        }
        closeFiles();
        return false;
    }
    void stop() {
        std::lock_guard<std::mutex> lock(control);
        disable();
        draining = true;
        if (writer.joinable()) writer.join();
    }
    void push(const float* samples, unsigned frames, unsigned count) noexcept {
        auto token = session.load();
        if (!token || !frames) return;
        if (!samples || !count || count > 64 || publishing.exchange(true)) {
            dropped += frames;
            return;
        }
        if (session.load() == token) {
            while (frames) {
                unsigned w = head.load(std::memory_order_relaxed);
                if (w - tail.load(std::memory_order_acquire) >= capacity) {
                    dropped += frames;
                    break;
                }
                Block& b = queue[w % capacity];
                b.frames = (std::min)(frames, samplesPerBlock / count);
                b.channels = count;
                unsigned n = b.frames * count;
                std::memcpy(b.samples, samples, n * sizeof(float));
                samples += n;
                frames -= b.frames;
                head.store(w + 1, std::memory_order_release);
            }
        }
        publishing = false;
    }
    nlohmann::json status() const {
        std::lock_guard<std::mutex> lock(metadata);
        auto frames = written.load();
        return {{"active",active()}, {"file",file}, {"error",error},
                {"dropped_frames",dropped.load()}, {"frames",frames},
                {"seconds",double(frames)/sampleRate}, {"channels",channels},
                {"sample_rate",sampleRate}, {"parts",parts}};
    }
};
