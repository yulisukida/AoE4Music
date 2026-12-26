#pragma once
#include "third_party/httplib.h"
#include <winsock2.h>
#include <ws2tcpip.h>
#include <algorithm>
#include <array>
#include <atomic>
#include <chrono>
#include <condition_variable>
#include <cstdint>
#include <cstdlib>
#include <deque>
#include <memory>
#include <mutex>
#include <string>
#include <thread>
#include <vector>

namespace lan {

constexpr uint32_t kSampleRate = 48000;
constexpr uint32_t kChannels = 2;
constexpr uint32_t kBlockSize = 1024;
constexpr uint32_t kBitsPerSample = 24;

inline uint8_t crc8(const uint8_t* data, size_t len) {
    uint8_t crc = 0;
    for (size_t i = 0; i < len; ++i) {
        crc ^= data[i];
        for (int b = 0; b < 8; ++b)
            crc = (crc & 0x80) ? uint8_t((crc << 1) ^ 0x07) : uint8_t(crc << 1);
    }
    return crc;
}

inline uint16_t crc16(const uint8_t* data, size_t len) {
    uint16_t crc = 0;
    for (size_t i = 0; i < len; ++i) {
        crc ^= uint16_t(data[i]) << 8;
        for (int b = 0; b < 8; ++b)
            crc = (crc & 0x8000) ? uint16_t((crc << 1) ^ 0x8005) : uint16_t(crc << 1);
    }
    return crc;
}

inline void appendUtf8(uint64_t v, std::vector<uint8_t>& out) {
    if (v < 0x80ULL) { out.push_back(uint8_t(v)); return; }
    int n = 2;
    while (n < 7 && v >= (1ULL << (5 * n + 1))) ++n;
    uint8_t first = uint8_t((0xFFu << (8 - n)) & 0xFFu);
    out.push_back(uint8_t(first | (v >> (6 * (n - 1)))));
    for (int i = n - 2; i >= 0; --i)
        out.push_back(uint8_t(0x80u | ((v >> (6 * i)) & 0x3Fu)));
}

inline std::vector<uint8_t> makeStreamHeader() {
    std::vector<uint8_t> h = {'f', 'L', 'a', 'C', 0x80, 0x00, 0x00, 0x22};
    // min_blocksize=1024, max_blocksize=1024
    h.push_back(0x04); h.push_back(0x00);
    h.push_back(0x04); h.push_back(0x00);
    // min_framesize=0, max_framesize=0 (6 bytes)
    for (int i = 0; i < 6; ++i) h.push_back(0);
    // 20-bit sample_rate (48000=0x0BB80), 3-bit (ch-1)=1, 5-bit (bps-1)=23, 36-bit total_samples=0
    // 48000 << 12 | 1 << 9 | 23 << 4 = 0x0BB80370
    h.push_back(0x0B); h.push_back(0xB8); h.push_back(0x03); h.push_back(0x70);
    for (int i = 0; i < 4; ++i) h.push_back(0); // rest of total_samples
    for (int i = 0; i < 16; ++i) h.push_back(0); // MD5
    return h;
}

inline void append24(int32_t s, std::vector<uint8_t>& out) {
    uint32_t u = uint32_t(s) & 0xFFFFFFu;
    out.push_back(uint8_t((u >> 16) & 0xFFu));
    out.push_back(uint8_t((u >> 8) & 0xFFu));
    out.push_back(uint8_t(u & 0xFFu));
}

inline void encodeSubframe(const int32_t* samples, std::vector<uint8_t>& out) {
    int32_t first = samples[0];
    bool constant = true;
    for (uint32_t i = 1; i < kBlockSize; ++i) {
        if (samples[i] != first) { constant = false; break; }
    }
    if (constant) {
        out.push_back(0x00); // SUBFRAME_CONSTANT
        append24(first, out);
        return;
    }
    out.push_back(0x02); // SUBFRAME_VERBATIM
    for (uint32_t i = 0; i < kBlockSize; ++i)
        append24(samples[i], out);
}

inline void encodeFrame(const int32_t* left, const int32_t* right, uint64_t frameIndex, std::vector<uint8_t>& out) {
    out.clear();
    out.reserve(6200);
    out.push_back(0xFF);
    out.push_back(0xF8); // sync + fixed blocksize
    out.push_back(0xAA); // blocksize 1024 (1010) + sample rate 48kHz (1010)
    out.push_back(0x1C); // 2ch L/R (0001) + 24-bit (110) + 0
    appendUtf8(frameIndex, out);
    out.push_back(crc8(out.data(), out.size()));
    encodeSubframe(left, out);
    encodeSubframe(right, out);
    uint16_t c16 = crc16(out.data(), out.size());
    out.push_back(uint8_t((c16 >> 8) & 0xFFu));
    out.push_back(uint8_t(c16 & 0xFFu));
}

inline std::string detectLanIp() {
    SOCKET s = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
    if (s == INVALID_SOCKET) return "127.0.0.1";
    sockaddr_in dst{};
    dst.sin_family = AF_INET;
    dst.sin_port = htons(80);
    inet_pton(AF_INET, "8.8.8.8", &dst.sin_addr);
    std::string ip = "127.0.0.1";
    if (connect(s, reinterpret_cast<const sockaddr*>(&dst), sizeof(dst)) == 0) {
        sockaddr_in local{};
        int len = sizeof(local);
        if (getsockname(s, reinterpret_cast<sockaddr*>(&local), &len) == 0) {
            char buf[64]{};
            if (inet_ntop(AF_INET, &local.sin_addr, buf, sizeof(buf)))
                ip = buf;
        }
    }
    closesocket(s);
    return ip;
}

struct Block {
    std::array<int32_t, kBlockSize> left;
    std::array<int32_t, kBlockSize> right;
};

struct ClientQueue {
    std::mutex mtx;
    std::condition_variable cv;
    std::deque<Block> blocks;
    bool closed = false;
};

struct LanStatus {
    bool active = false;
    std::string ip;
    int port = 0;
    std::string url;
    uint64_t frames = 0;
    uint64_t droppedBlocks = 0;
};

class LanFlacServer {
    std::mutex stateMtx_;
    std::unique_ptr<httplib::Server> server_;
    std::thread thread_;
    std::atomic_bool active_{false};
    std::string ip_;
    int port_ = 0;
    std::string url_;

    std::mutex clientsMtx_;
    std::vector<std::shared_ptr<ClientQueue>> clients_;
    // One producer (Wwise capture), one consumer (client fan-out). Storage
    // is allocated before playback. The producer never waits on a client.
    static constexpr unsigned queueSize = 16;
    std::unique_ptr<Block[]> pending_{new Block[queueSize]};
    std::atomic_uint read_{0}, write_{0};
    std::atomic<uint64_t> dropped_{0};
    std::condition_variable available_;
    std::thread dispatch_;
    uint32_t stagingPos_ = 0;
    std::atomic<uint64_t> capturedFrames_{0};

    static int32_t floatTo24(float x) {
        if (x > 1.0f) x = 1.0f;
        else if (x < -1.0f) x = -1.0f;
        return static_cast<int32_t>(x * 8388607.0f);
    }

    void broadcastBlock(const Block& b) {
        std::lock_guard<std::mutex> lk(clientsMtx_);
        clients_.erase(
            std::remove_if(clients_.begin(), clients_.end(),
                [&](const std::shared_ptr<ClientQueue>& q) {
                    std::lock_guard<std::mutex> qlk(q->mtx);
                    if (q->closed) return true;
                    if (q->blocks.size() >= 200) q->blocks.pop_front();
                    q->blocks.push_back(b);
                    q->cv.notify_one();
                    return false;
                }),
            clients_.end());
    }

    void distribute() {
        std::mutex waitMutex;
        std::unique_lock<std::mutex> waitLock(waitMutex);
        while (active_.load()) {
            unsigned idx = read_.load(std::memory_order_relaxed);
            if (idx == write_.load(std::memory_order_acquire)) {
                // The producer does not take waitMutex, so allow for a missed notification.
                available_.wait_for(waitLock, std::chrono::milliseconds(20), [&] {
                    return !active_.load() || idx != write_.load(std::memory_order_acquire);
                });
                continue;
            }
            broadcastBlock(pending_[idx]);
            read_.store((idx + 1) % queueSize, std::memory_order_release);
        }
    }

public:
    ~LanFlacServer() { stop(); }

    void pushInterleavedFloat(const float* data, unsigned frames, unsigned channels) {
        if (!active_ || !data || frames == 0 || channels == 0) return;
        capturedFrames_.fetch_add(frames, std::memory_order_relaxed);
        unsigned idx = write_.load(std::memory_order_relaxed);
        for (unsigned i = 0; i < frames; ++i) {
            float l = data[i * channels];
            float r = channels >= 2 ? data[i * channels + 1] : l;
            pending_[idx].left[stagingPos_] = floatTo24(l);
            pending_[idx].right[stagingPos_] = floatTo24(r);
            if (++stagingPos_ == kBlockSize) {
                unsigned next = (idx + 1) % queueSize;
                if (next != read_.load(std::memory_order_acquire)) {
                    write_.store(next, std::memory_order_release);
                    idx = next;
                    available_.notify_one();
                } else {
                    dropped_.fetch_add(1, std::memory_order_relaxed);
                }
                stagingPos_ = 0;
            }
        }
    }

    LanStatus start(int preferredPort = 8766) {
        std::lock_guard<std::mutex> lk(stateMtx_);
        if (active_) return {true, ip_, port_, url_, capturedFrames_.load(), dropped_.load()};

        // Test instances must not advertise or bind a LAN address. Let the OS
        // choose their loopback port so another player's stream is untouched.
        const char* only = std::getenv("IMPERIAL_OPUS_LAN_LOCAL_ONLY");
        const bool localOnly = only && only[0]=='1' && !only[1];
        ip_ = localOnly ? "127.0.0.1" : detectLanIp();
        auto makeServer=[] {
            auto s=std::make_unique<httplib::Server>();
            s->new_task_queue=[] {return new httplib::ThreadPool(8);};
            s->set_write_timeout(2,0);
            return s;
        };
        auto srv=makeServer();

        int boundPort = 0;
        if (localOnly) {
            boundPort = srv->bind_to_any_port("127.0.0.1");
        } else {
            for (int p = preferredPort; p < preferredPort + 20; ++p) {
                if (srv->bind_to_port("0.0.0.0", p)) { boundPort = p; break; }
                srv=makeServer(); // A failed bind retires this Server instance.
            }
        }
        if (boundPort <= 0) return {false, ip_, 0, "", 0};
        port_ = boundPort;
        url_ = "http://" + ip_ + ":" + std::to_string(port_) + "/audio.flac";

        srv->Get("/", [url = url_](const httplib::Request&, httplib::Response& res) {
            std::string html = "<!doctype html><html><body style='background:#0e1824;color:#eef2f3;font-family:sans-serif;padding:24px'>"
                               "<h2>Imperial Opus - LAN Audio Stream</h2>"
                               "<p>24-bit / 48 kHz Stereo FLAC: <code>" + url + "</code></p>"
                               "<audio controls autoplay src='/audio.flac'></audio></body></html>";
            res.set_content(html, "text/html; charset=utf-8");
        });

        srv->Get("/audio.flac", [this](const httplib::Request&, httplib::Response& res) {
            auto q = std::make_shared<ClientQueue>();
            {
                std::lock_guard<std::mutex> clk(clientsMtx_);
                if(!active_.load()){res.status=503;return;}
                clients_.push_back(q);
            }
            struct StreamState {
                std::shared_ptr<ClientQueue> q;
                std::vector<uint8_t> hdr = makeStreamHeader();
                bool sentHdr = false;
                uint64_t frameIdx = 0;
                std::vector<uint8_t> frameBuf;
            };
            auto st = std::make_shared<StreamState>();
            st->q = q;
            res.status = 200;
            res.set_header("Cache-Control", "no-store");
            res.set_content_provider(
                "audio/flac",
                [st](size_t, httplib::DataSink& sink) -> bool {
                    if (!st->sentHdr) {
                        st->sentHdr = true;
                        return sink.write(reinterpret_cast<const char*>(st->hdr.data()), st->hdr.size());
                    }
                    Block b;
                    {
                        std::unique_lock<std::mutex> qlk(st->q->mtx);
                        st->q->cv.wait_for(qlk, std::chrono::milliseconds(500), [&] {
                            return st->q->closed || !st->q->blocks.empty();
                        });
                        if (st->q->closed) return false;
                        if (st->q->blocks.empty()) return true;
                        b = st->q->blocks.front();
                        st->q->blocks.pop_front();
                    }
                    encodeFrame(b.left.data(), b.right.data(), st->frameIdx++, st->frameBuf);
                    return sink.write(reinterpret_cast<const char*>(st->frameBuf.data()), st->frameBuf.size());
                },
                [q](bool) {
                    std::lock_guard<std::mutex> qlk(q->mtx);
                    q->closed = true;
                    q->cv.notify_all();
                });
        });

        read_ = write_ = stagingPos_ = 0;
        capturedFrames_ = dropped_ = 0;
        active_ = true;
        server_ = std::move(srv);
        dispatch_ = std::thread([this] { distribute(); });
        thread_ = std::thread([s = server_.get()] { s->listen_after_bind(); });
        server_->wait_until_ready();
        return {true, ip_, port_, url_, capturedFrames_.load(), dropped_.load()};
    }

    void stop() {
        std::unique_ptr<httplib::Server> srv;
        std::thread th;
        {
            std::lock_guard<std::mutex> lk(stateMtx_);
            if (!active_) return;
            active_ = false;
            port_ = 0;
            url_.clear();
            srv = std::move(server_);
            th = std::move(thread_);
        }
        available_.notify_one();
        if (dispatch_.joinable()) dispatch_.join();
        {
            std::lock_guard<std::mutex> clk(clientsMtx_);
            for (auto& q : clients_) {
                std::lock_guard<std::mutex> qlk(q->mtx);
                q->closed = true;
                q->cv.notify_all();
            }
            clients_.clear();
        }
        if (srv) srv->stop();
        if (th.joinable()) th.join();
    }

    LanStatus status() {
        std::lock_guard<std::mutex> lk(stateMtx_);
        return {active_.load(), ip_, port_, url_, capturedFrames_.load(), dropped_.load()};
    }
};

} // namespace lan
