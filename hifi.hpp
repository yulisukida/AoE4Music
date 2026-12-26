#pragma once
// Optional endpoint for a stereo Wwise No_Output sink. The control thread owns
// start/stop. Only the worker touches COM, the audio client and the render clock.
#include <windows.h>
#include <mmdeviceapi.h>
#include <propsys.h>
#include <audioclient.h>
#include <avrt.h>
#include <ks.h>
#include <ksmedia.h>
#include <wrl/client.h>
#include <AK/SoundEngine/Common/AkSoundEngine.h>
#include "third_party/json.hpp"
#include <algorithm>
#include <array>
#include <atomic>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <memory>
#include <thread>

namespace hifi {
namespace detail {
using Microsoft::WRL::ComPtr;
constexpr unsigned rate = 48000;

struct Format {
    const char* name;
    WORD bits, valid;
    bool floating, extended;

    WAVEFORMATEXTENSIBLE wave() const noexcept {
        WAVEFORMATEXTENSIBLE w{};
        auto& f = w.Format;
        f.wFormatTag = extended ? WAVE_FORMAT_EXTENSIBLE :
                       (floating ? WAVE_FORMAT_IEEE_FLOAT : WAVE_FORMAT_PCM);
        f.nChannels = 2;
        f.nSamplesPerSec = rate;
        f.wBitsPerSample = bits;
        f.nBlockAlign = WORD(2 * bits / 8);
        f.nAvgBytesPerSec = rate * f.nBlockAlign;
        if (extended) {
            f.cbSize = sizeof(w) - sizeof(f);
            w.Samples.wValidBitsPerSample = valid;
            w.dwChannelMask = SPEAKER_FRONT_LEFT | SPEAKER_FRONT_RIGHT;
            w.SubFormat = floating ? KSDATAFORMAT_SUBTYPE_IEEE_FLOAT : KSDATAFORMAT_SUBTYPE_PCM;
        }
        return w;
    }
};
// Some stereo drivers accept only the short WAVEFORMATEX representation.
inline constexpr Format formats[] = {
    {"Float32",32,32,true,true}, {"Float32",32,32,true,false},
    {"PCM32",32,32,false,true}, {"PCM32",32,32,false,false},
    {"PCM24-in-32",32,24,false,true},
    {"PCM24",24,24,false,true}, {"PCM24",24,24,false,false}
};

struct Meter {
    float peak = 0;
    uint64_t clipped = 0, nonfinite = 0;

    void write(BYTE*& dest, float x, const Format& f) noexcept {
        if (!std::isfinite(x)) { ++nonfinite; x = 0; }
        peak = std::max(peak, std::abs(x));
        if (std::abs(x) > 1.f) { ++clipped; x = std::copysign(1.f, x); }
        if (f.floating) {
            std::memcpy(dest, &x, sizeof(x));
        } else {
            const int64_t scale = int64_t(1) << (f.valid - 1);
            const auto quantized = std::min<int64_t>(scale - 1, std::llround(double(x) * scale));
            // The valid bits in a padded WAVEFORMATEXTENSIBLE sample are left aligned.
            uint32_t pcm = uint32_t(quantized) << (f.bits - f.valid);
            std::memcpy(dest, &pcm, f.bits / 8);
        }
        dest += f.bits / 8;
    }
};

struct Frame { float l, r; };
static_assert(sizeof(Frame) == 2 * sizeof(float));
static_assert(std::atomic<uint64_t>::is_always_lock_free);

// Single producer (Wwise) and single consumer (WASAPI). A small history is
// reserved behind read so the clock correction filter can look back safely.
struct Queue {
    static constexpr unsigned capacity = 32768, mask = capacity - 1, history = 32;
    std::unique_ptr<Frame[]> data;
    std::atomic<uint64_t> read{0}, write{0}, flushTo{0}, dropped{0};
    std::atomic<bool> invalid{false};

    void reset() {
        if (!data) data = std::make_unique<Frame[]>(capacity);
        read = write = flushTo = dropped = 0;
        invalid = false;
    }
    void push(const float* src, unsigned count, unsigned channels) noexcept {
        if (!count) return;
        if (!src || channels != 2) { invalid = true; return; }
        const uint64_t w = write.load(std::memory_order_relaxed);
        if (w - read.load(std::memory_order_acquire) + count > capacity - history) {
            dropped.fetch_add(count, std::memory_order_relaxed);
            return;
        }
        const unsigned at = unsigned(w & mask);
        const unsigned first = std::min(count, capacity - at);
        std::memcpy(data.get() + at, src, first * sizeof(Frame));
        if (first < count)
            std::memcpy(data.get(), src + 2 * first, (count - first) * sizeof(Frame));
        write.store(w + count, std::memory_order_release);
    }
    uint64_t buffered() const noexcept {
        auto r = std::max(read.load(), flushTo.load());
        auto w = write.load();
        return w > r ? w - r : 0;
    }
    Frame at(uint64_t i) const noexcept { return data[i & mask]; }
};

// Wwise's silent sink and the DAC have independent clocks. Leave samples
// untouched inside a generous dead band. Outside it, smoothly gain/lose one
// frame at a time using a normalized windowed-sinc fractional delay.
class Reader {
    static constexpr int taps = 32, phases = 256, unit = 2048;
    std::array<std::array<float, taps>, phases + 1> kernel_{};
    unsigned target_;
    double average_;
    int fraction_ = 0, step_ = 0;
    bool primed_ = false;
    uint64_t first_ = 0;

    Frame interpolate(const Queue& q, uint64_t cursor) const noexcept {
        if (!fraction_) return q.at(cursor);
        int offset = 0, phase = fraction_;
        if (phase < 0) { --offset; phase += unit; }
        const auto& coefs = kernel_[(phase * phases + unit / 2) / unit];
        double l = 0, r = 0;
        for (int j = 0; j < taps; ++j) {
            const int k = offset + j - (taps / 2 - 1);
            if (k < 0 && cursor - first_ < uint64_t(-k)) continue;
            auto s = q.at(cursor + k);
            l += double(s.l) * coefs[j];
            r += double(s.r) * coefs[j];
        }
        return {float(l), float(r)};
    }

public:
    int64_t drift = 0;
    uint64_t underruns = 0;
    Meter meter;
    explicit Reader(unsigned period) :
        target_(std::max(6144u, 4 * period)), average_(target_) {
        constexpr double pi = 3.14159265358979323846;
        for (int p = 0; p <= phases; ++p) {
            double sum = 0;
            for (int j = 0; j < taps; ++j) {
                double x = j - (taps / 2 - 1) - double(p) / phases;
                double angle = pi * x / (taps / 2);
                double window = 0.42 + 0.5 * std::cos(angle) + 0.08 * std::cos(2 * angle);
                double v = x == 0 ? 1 : window * std::sin(pi * x) / (pi * x);
                kernel_[p][j] = float(v);
                sum += v;
            }
            for (float& v : kernel_[p]) v = float(v / sum);
        }
    }

    unsigned pull(Queue& q, BYTE* dest, unsigned n, const Format& f) noexcept {
        uint64_t cursor = q.read.load(std::memory_order_relaxed);
        const auto cut = q.flushTo.load();
        if (cut > cursor) {
            first_ = cursor = cut;
            q.read.store(cursor);
            primed_ = false;
        }
        const auto available = unsigned(q.write.load(std::memory_order_acquire) - cursor);
        if (!primed_) {
            if (available < target_) return 0; // The endpoint gets a SILENT packet.
            average_ = target_;
            fraction_ = step_ = 0;
            primed_ = true;
        }
        // Ignore block-to-block jitter from Wwise. Limit the correction to
        // 1/128 even under sustained drift. Large stalls trigger re-buffering.
        average_ += (available - average_) * n / (rate * 0.75 + n);
        const double delta = average_ - target_;
        const int magnitude = std::abs(delta) > 3584 ? 16 :
                              std::abs(delta) > 2560 ? 4 :
                              std::abs(delta) > 1536 ? 1 : 0;
        const int correction = delta < 0 ? -magnitude : magnitude;
        const bool shortBlock = available < n + n / 128 + taps;
        const unsigned count = shortBlock ? std::min(n, available) : n;
        if (shortBlock) {
            ++underruns;
            primed_ = false;
            fraction_ = step_ = 0;
        }
        for (unsigned i = 0; i < count; ++i) {
            if (!fraction_ && !shortBlock) step_ = correction;
            Frame s = interpolate(q, cursor++);
            if (shortBlock && count - i <= 64) {
                float gain = (count - i - 1) / 64.f;
                s.l *= gain;
                s.r *= gain;
            }
            meter.write(dest, s.l, f);
            meter.write(dest, s.r, f);
            fraction_ += step_;
            if (fraction_ == unit) { ++cursor; ++drift; fraction_ = 0; }
            if (fraction_ == -unit) { --cursor; --drift; fraction_ = 0; }
        }
        if (count < n) std::memset(dest, 0, (n - count) * (f.bits / 4));
        q.read.store(cursor, std::memory_order_release);
        return count;
    }
};

inline HRESULT endpoint(uint32_t id, ComPtr<IMMDevice>& out) noexcept {
    ComPtr<IMMDeviceEnumerator> devices;
    HRESULT hr = CoCreateInstance(__uuidof(MMDeviceEnumerator), nullptr, CLSCTX_ALL,
                                  IID_PPV_ARGS(&devices));
    if (FAILED(hr)) return hr;
    if (!id) return devices->GetDefaultAudioEndpoint(eRender, eMultimedia, &out);
    ComPtr<IMMDeviceCollection> list;
    hr = devices->EnumAudioEndpoints(eRender, DEVICE_STATE_ACTIVE, &list);
    if (FAILED(hr)) return hr;
    UINT count = 0;
    hr = list->GetCount(&count);
    if (FAILED(hr)) return hr;
    for (UINT i = 0; i < count; ++i) {
        ComPtr<IMMDevice> d;
        if (SUCCEEDED(list->Item(i, &d)) && AK::GetDeviceID(d.Get()) == id) {
            out = d;
            return S_OK;
        }
    }
    return HRESULT_FROM_WIN32(ERROR_NOT_FOUND);
}

inline HRESULT open(IMMDevice* device, ComPtr<IAudioClient>& client, const Format*& chosen) noexcept {
    HRESULT last = AUDCLNT_E_UNSUPPORTED_FORMAT;
    for (const auto& f : formats) {
        auto wave = f.wave();
        REFERENCE_TIME period = 0, fallback = 0;
        bool aligned = false;
        for (int pass = 0; pass < 4; ++pass) {
            client.Reset();
            HRESULT hr = device->Activate(__uuidof(IAudioClient), CLSCTX_ALL, nullptr,
                                          reinterpret_cast<void**>(client.GetAddressOf()));
            if (FAILED(hr)) return hr;
            if (!pass) {
                hr = client->IsFormatSupported(AUDCLNT_SHAREMODE_EXCLUSIVE, &wave.Format, nullptr);
                if (hr == AUDCLNT_E_UNSUPPORTED_FORMAT || hr == S_FALSE || hr == E_INVALIDARG) break;
                if (hr != S_OK) return hr;
                REFERENCE_TIME normal = 0, minimum = 0;
                hr = client->GetDevicePeriod(&normal, &minimum);
                if (FAILED(hr)) return hr;
                period = std::max<REFERENCE_TIME>(200000, std::max(normal, minimum));
                if (normal > 0 && normal < period && normal >= minimum) fallback = normal;
            }
            hr = client->Initialize(AUDCLNT_SHAREMODE_EXCLUSIVE, AUDCLNT_STREAMFLAGS_EVENTCALLBACK,
                                    period, period, &wave.Format, nullptr);
            if (hr == S_OK) { chosen = &f; return S_OK; }
            last = hr;
            if (!aligned && hr == AUDCLNT_E_BUFFER_SIZE_NOT_ALIGNED) {
                UINT32 frames = 0;
                hr = client->GetBufferSize(&frames);
                if (FAILED(hr)) return hr;
                period = (10000000LL * frames + rate / 2) / rate;
                aligned = true;
                continue; // Initialize must be retried with a fresh client.
            }
            if (fallback && (hr == AUDCLNT_E_INVALID_DEVICE_PERIOD ||
                hr == AUDCLNT_E_BUFFER_SIZE_ERROR || hr == AUDCLNT_E_BUFFER_SIZE_NOT_ALIGNED ||
                hr == E_INVALIDARG)) {
                period = fallback;
                fallback = 0;
                aligned = false;
                continue;
            }
            if (hr == AUDCLNT_E_UNSUPPORTED_FORMAT || hr == E_INVALIDARG ||
                hr == AUDCLNT_E_BUFFER_SIZE_NOT_ALIGNED) break;
            return hr;
        }
    }
    return last;
}

struct Event {
    HANDLE h = nullptr;
    Event() = default;
    Event(const Event&) = delete;
    Event& operator=(const Event&) = delete;
    ~Event() { close(); }
    void close() noexcept { if (h) { CloseHandle(h); h = nullptr; } }
    bool create() noexcept { h = CreateEventW(nullptr, FALSE, FALSE, nullptr); return h != nullptr; }
};
struct Priority {
    DWORD index = 0;
    HANDLE handle = AvSetMmThreadCharacteristicsW(L"Pro Audio", &index);
    ~Priority() { if (handle) AvRevertMmThreadCharacteristics(handle); }
};
} // namespace detail

class Exclusive {
    detail::Queue queue_;
    detail::Event stop_, started_;
    std::thread worker_;
    std::atomic<bool> accepting_{false}, writing_{false}, running_{false}, mmcss_{false};
    std::atomic<uint32_t> device_{0}, period_{0};
    std::atomic<const detail::Format*> format_{nullptr};
    std::atomic<uint64_t> rendered_{0}, underruns_{0}, clipped_{0}, nonfinite_{0};
    std::atomic<int64_t> drift_{0};
    std::atomic<float> peak_{0};
    std::atomic<HRESULT> error_{S_OK};
    std::atomic<const char*> stage_{""};

    void fail(HRESULT hr, const char* stage) noexcept {
        if (hr == AUDCLNT_E_DEVICE_IN_USE) stage = "Audio device is busy";
        else if (hr == AUDCLNT_E_EXCLUSIVE_MODE_NOT_ALLOWED) stage = "Exclusive mode disabled";
        else if (hr == AUDCLNT_E_UNSUPPORTED_FORMAT) stage = "No supported 48 kHz stereo format";
        else if (hr == AUDCLNT_E_DEVICE_INVALIDATED) stage = "Audio device disconnected";
        stage_ = stage;
        error_ = FAILED(hr) ? hr : E_FAIL;
        accepting_ = running_ = false;
    }

    void stream(uint32_t id) {
        using namespace detail;
        ComPtr<IMMDevice> device;
        HRESULT hr = endpoint(id, device);
        if (FAILED(hr)) return fail(hr, "Audio endpoint unavailable");
        device_ = AK::GetDeviceID(device.Get());
        Event event;
        if (!event.create()) return fail(HRESULT_FROM_WIN32(GetLastError()), "Audio event");
        ComPtr<IAudioClient> client;
        const Format* fmt = nullptr;
        for (int attempt = 0; ; ++attempt) {
            hr = detail::open(device.Get(), client, fmt);
            if (hr != AUDCLNT_E_DEVICE_IN_USE || attempt >= 3) break;
            // A just-replaced System sink may still be closing asynchronously.
            client.Reset();
            if (WaitForSingleObject(stop_.h, 100) == WAIT_OBJECT_0) return;
        }
        if (hr != S_OK || !fmt) return fail(hr, "WASAPI exclusive initialization");
        UINT32 n = 0;
        hr = client->GetBufferSize(&n);
        if (FAILED(hr) || !n || n > Queue::capacity / 8)
            return fail(FAILED(hr) ? hr : AUDCLNT_E_BUFFER_SIZE_ERROR, "Invalid device period");
        hr = client->SetEventHandle(event.h);
        if (FAILED(hr)) return fail(hr, "Audio event registration");
        ComPtr<IAudioRenderClient> render;
        hr = client->GetService(IID_PPV_ARGS(&render));
        if (FAILED(hr)) return fail(hr, "Audio render service");
        Reader reader(n);
        BYTE* data = nullptr;
        hr = render->GetBuffer(n, &data);
        if (FAILED(hr)) return fail(hr, "Audio prefill");
        hr = render->ReleaseBuffer(n, AUDCLNT_BUFFERFLAGS_SILENT);
        if (FAILED(hr)) return fail(hr, "Audio prefill release");
        Priority priority;
        hr = client->Start();
        if (FAILED(hr)) return fail(hr, "WASAPI start");
        period_ = n;
        format_ = fmt;
        mmcss_ = priority.handle != nullptr;
        accepting_ = running_ = true;
        SetEvent(started_.h);

        HANDLE events[] = {stop_.h, event.h};
        for (;;) {
            const DWORD signal = WaitForMultipleObjects(2, events, FALSE, 2000);
            if (signal == WAIT_OBJECT_0) break;
            if (signal != WAIT_OBJECT_0 + 1) {
                fail(HRESULT_FROM_WIN32(signal == WAIT_TIMEOUT ? ERROR_TIMEOUT : GetLastError()),
                     "Audio device clock stalled");
                break;
            }
            if (queue_.invalid.load()) {
                fail(E_INVALIDARG, "Expected interleaved stereo capture");
                break;
            }
            hr = render->GetBuffer(n, &data);
            if (FAILED(hr)) { fail(hr, "Audio render buffer"); break; }
            const unsigned count = reader.pull(queue_, data, n, *fmt);
            hr = render->ReleaseBuffer(n, count ? 0 : AUDCLNT_BUFFERFLAGS_SILENT);
            if (FAILED(hr)) { fail(hr, "Audio submission"); break; }
            rendered_ += count;
            underruns_ = reader.underruns;
            drift_ = reader.drift;
            peak_ = reader.meter.peak;
            clipped_ = reader.meter.clipped;
            nonfinite_ = reader.meter.nonfinite;
        }
        client->Stop();
        client->Reset();
    }

    void run(uint32_t id) noexcept {
        HRESULT hr = CoInitializeEx(nullptr, COINIT_MULTITHREADED);
        if (SUCCEEDED(hr)) {
            try { stream(id); }
            catch (...) { fail(E_FAIL, "Audio thread exception"); }
            CoUninitialize();
        } else fail(hr, "COM initialization");
        accepting_ = running_ = mmcss_ = false;
        SetEvent(started_.h);
    }

public:
    ~Exclusive() { stop(); }
    // Caller serializes start and stop. Keep this object alive until the
    // capture callback is unregistered, including during a failed start.
    bool start(uint32_t deviceId = 0) {
        stop();
        error_ = S_OK;
        stage_ = "";
        device_ = deviceId;
        format_ = nullptr;
        period_ = 0;
        rendered_ = underruns_ = clipped_ = nonfinite_ = 0;
        drift_ = 0;
        peak_ = 0;
        if (!stop_.create() || !started_.create()) {
            fail(HRESULT_FROM_WIN32(GetLastError()), "Worker event");
            stop();
            return false;
        }
        try {
            queue_.reset();
            worker_ = std::thread(&Exclusive::run, this, deviceId);
        } catch (...) {
            fail(E_OUTOFMEMORY, "Worker allocation");
            stop();
            return false;
        }
        if (WaitForSingleObject(started_.h, INFINITE) != WAIT_OBJECT_0 || !active()) {
            stop();
            if (!failed()) fail(E_FAIL, "Worker startup");
            return false;
        }
        return true;
    }
    void stop() noexcept {
        accepting_ = false;
        if (worker_.joinable()) { SetEvent(stop_.h); worker_.join(); }
        while (writing_.load()) std::this_thread::yield();
        flush();
        stop_.close();
        started_.close();
    }
    void flush() noexcept { queue_.flushTo.store(queue_.write.load()); }
    // AkCallback.h specifies interleaved float data. No allocation, locks,
    // device calls, logging, sample conversion or waiting on the audio thread.
    void push(const float* data, unsigned frames, unsigned channels) noexcept {
        if (!accepting_.load() || writing_.exchange(true)) return;
        if (accepting_.load()) queue_.push(data, frames, channels);
        writing_.store(false);
    }
    bool active() const noexcept { return running_.load(); }
    bool failed() const noexcept { return FAILED(error_.load()); }
    nlohmann::json status() const {
        auto fmt = format_.load();
        const auto dropped = queue_.dropped.load();
        return {
            {"active",active()}, {"device_id",device_.load()}, {"mmcss",mmcss_.load()},
            {"format",fmt ? fmt->name : ""}, {"sample_rate",fmt ? detail::rate : 0},
            {"channels",fmt ? 2 : 0}, {"bits",fmt ? fmt->bits : 0},
            {"valid_bits",fmt ? fmt->valid : 0}, {"period_frames",period_.load()},
            {"buffered_frames",queue_.buffered()}, {"captured_frames",queue_.write.load()+dropped},
            {"rendered_frames",rendered_.load()}, {"underruns",underruns_.load()},
            {"dropped_frames",dropped}, {"drift_frames",drift_.load()},
            {"peak",peak_.load()}, {"clipped_samples",clipped_.load()},
            {"nonfinite_samples",nonfinite_.load()}, {"errors",failed() ? 1 : 0},
            {"error",stage_.load()}, {"hresult",uint32_t(error_.load())}
        };
    }
};
// Read the endpoint's user-selected shared format once per output change.
// IAudioClient::GetMixFormat describes the intermediate float mix instead.
inline nlohmann::json sharedFormat(uint32_t deviceId){
    nlohmann::json result=nlohmann::json::object();
    const HRESULT init=CoInitializeEx(nullptr,COINIT_MULTITHREADED);
    if(FAILED(init) && init!=RPC_E_CHANGED_MODE)return result;
    {
        detail::ComPtr<IMMDevice> device;
        detail::ComPtr<IPropertyStore> props;
        constexpr PROPERTYKEY formatKey={{0xf19f064d,0x082c,0x4e27,{0xbc,0x73,0x68,0x82,0xa1,0xbb,0x8e,0x4c}},0};
        PROPVARIANT v{};
        if(SUCCEEDED(detail::endpoint(deviceId,device)) &&
           SUCCEEDED(device->OpenPropertyStore(STGM_READ,&props)) &&
           SUCCEEDED(props->GetValue(formatKey,&v)) && v.vt==VT_BLOB &&
           v.blob.pBlobData && v.blob.cbSize>=sizeof(WAVEFORMATEX)){
            WAVEFORMATEXTENSIBLE fmt{};
            std::memcpy(&fmt,v.blob.pBlobData,std::min<size_t>(v.blob.cbSize,sizeof(fmt)));
            const auto& f=fmt.Format;
            const auto bits=(f.wFormatTag==WAVE_FORMAT_EXTENSIBLE && fmt.Samples.wValidBitsPerSample)
                             ?fmt.Samples.wValidBitsPerSample:f.wBitsPerSample;
            result={{"bits",bits},{"sample_rate",f.nSamplesPerSec},{"channels",f.nChannels}};
        }
        PropVariantClear(&v);
    }
    if(SUCCEEDED(init))CoUninitialize();
    return result;
}
} // namespace hifi
