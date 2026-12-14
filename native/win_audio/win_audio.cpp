// win_audio.dll: a video's or audio file's sound as a 16 kHz mono 16-bit WAV file, through Windows' own Media
// Foundation (no third-party decoder), for whisper-cli; and frames of a video as BMP pictures, for OCR (D057).
// Callable from Python through ctypes.
//
// Return codes: 0 OK, else one of the WA_* values below (negative = failure).

#include <windows.h>
#include <mfapi.h>
#include <mfidl.h>
#include <mfreadwrite.h>
#include <mferror.h>

#include <climits>
#include <cstdint>
#include <cstdio>
#include <vector>

enum : int32_t {
    WA_OK = 0,
    WA_NO_AUDIO = -1,   // the file has no audio stream Windows can decode
    WA_NO_VIDEO = -2,   // the file has no video stream Windows can decode
    WA_FAILED = -5,     // bad arguments, or the output file could not be written
    WA_EXCEPTION = -6,  // a Media Foundation error; wa_last_hresult() tells which
};

static thread_local int32_t g_last_hresult = 0;

template <typename T>
static void release(T*& p) {
    if (p) {
        p->Release();
        p = nullptr;
    }
}

static void put32(std::vector<uint8_t>& out, uint32_t value) {
    for (int i = 0; i < 4; ++i) out.push_back(static_cast<uint8_t>(value >> (8 * i)));
}

static void put16(std::vector<uint8_t>& out, uint16_t value) {
    out.push_back(static_cast<uint8_t>(value));
    out.push_back(static_cast<uint8_t>(value >> 8));
}

// Interleaved 16-bit PCM at `rate` with `channels`, mixed down to mono and resampled (linearly) to 16 kHz.
static std::vector<uint8_t> to_16k_mono(const std::vector<uint8_t>& in, uint32_t rate, uint32_t channels) {
    std::vector<uint8_t> out;
    if (!rate || !channels) return out;
    const size_t frames = in.size() / (2 * channels);
    std::vector<float> mono(frames);
    const int16_t* samples = reinterpret_cast<const int16_t*>(in.data());
    for (size_t i = 0; i < frames; ++i) {
        int32_t sum = 0;
        for (uint32_t c = 0; c < channels; ++c) sum += samples[i * channels + c];
        mono[i] = static_cast<float>(sum) / static_cast<float>(channels);
    }
    const double step = static_cast<double>(rate) / 16000.0;
    const size_t wanted = frames ? static_cast<size_t>(static_cast<double>(frames - 1) / step) + 1 : 0;
    out.reserve(wanted * 2);
    for (size_t j = 0; j < wanted; ++j) {
        const double at = static_cast<double>(j) * step;
        const size_t i = static_cast<size_t>(at);
        const double frac = at - static_cast<double>(i);
        const float next = i + 1 < frames ? mono[i + 1] : mono[i];
        double value = mono[i] + (next - mono[i]) * frac;
        if (value > 32767.0) value = 32767.0;
        if (value < -32768.0) value = -32768.0;
        put16(out, static_cast<uint16_t>(static_cast<int16_t>(value)));
    }
    return out;
}

static bool write_wav(const wchar_t* path, const std::vector<uint8_t>& pcm) {
    const uint32_t rate = 16000, channels = 1, bits = 16;
    std::vector<uint8_t> header;
    header.insert(header.end(), {'R', 'I', 'F', 'F'});
    put32(header, 36 + static_cast<uint32_t>(pcm.size()));
    header.insert(header.end(), {'W', 'A', 'V', 'E', 'f', 'm', 't', ' '});
    put32(header, 16);
    put16(header, 1); // PCM
    put16(header, static_cast<uint16_t>(channels));
    put32(header, rate);
    put32(header, rate * channels * bits / 8);
    put16(header, static_cast<uint16_t>(channels * bits / 8));
    put16(header, static_cast<uint16_t>(bits));
    header.insert(header.end(), {'d', 'a', 't', 'a'});
    put32(header, static_cast<uint32_t>(pcm.size()));
    FILE* f = nullptr;
    if (_wfopen_s(&f, path, L"wb") != 0 || !f) return false;
    bool ok = fwrite(header.data(), 1, header.size(), f) == header.size() &&
              (pcm.empty() || fwrite(pcm.data(), 1, pcm.size(), f) == pcm.size());
    fclose(f);
    return ok;
}

// A top-down 32-bit BMP of `width` x `height` pixels (BGRA rows of `stride` bytes; negative: bottom-up rows).
static bool write_bmp(const wchar_t* path, const BYTE* pixels, uint32_t width, uint32_t height, LONG stride) {
    const uint32_t row = width * 4, size = row * height;
    std::vector<uint8_t> out;
    out.reserve(54 + size);
    out.insert(out.end(), {'B', 'M'});
    put32(out, 54 + size);
    put32(out, 0);
    put32(out, 54);
    put32(out, 40);                                           // BITMAPINFOHEADER
    put32(out, width);
    put32(out, static_cast<uint32_t>(-static_cast<int32_t>(height)));  // negative height: rows top to bottom
    put16(out, 1);
    put16(out, 32);
    put32(out, 0);                                            // BI_RGB
    put32(out, size);
    put32(out, 2835);
    put32(out, 2835);
    put32(out, 0);
    put32(out, 0);
    for (uint32_t y = 0; y < height; ++y) {
        const BYTE* line = stride >= 0 ? pixels + static_cast<size_t>(y) * stride
                                       : pixels + static_cast<size_t>(height - 1 - y) * static_cast<size_t>(-stride);
        out.insert(out.end(), line, line + row);
    }
    FILE* f = nullptr;
    if (_wfopen_s(&f, path, L"wb") != 0 || !f) return false;
    bool ok = fwrite(out.data(), 1, out.size(), f) == out.size();
    fclose(f);
    return ok;
}

extern "C" {

__declspec(dllexport) int32_t wa_last_hresult() { return g_last_hresult; }

// Writes the first audio stream of `in_path` to `out_path` as 16 kHz mono 16-bit PCM WAV, at most `max_seconds`
// of it (0: all).
__declspec(dllexport) int32_t wa_to_wav(const wchar_t* in_path, const wchar_t* out_path, uint32_t max_seconds) {
    if (!in_path || !out_path) return WA_FAILED;
    g_last_hresult = 0;
    HRESULT hr = CoInitializeEx(nullptr, COINIT_MULTITHREADED);
    bool com = SUCCEEDED(hr);
    hr = MFStartup(MF_VERSION, MFSTARTUP_LITE);
    if (FAILED(hr)) {
        g_last_hresult = hr;
        if (com) CoUninitialize();
        return WA_EXCEPTION;
    }

    int32_t result = WA_EXCEPTION;
    IMFAttributes* attributes = nullptr;
    IMFSourceReader* reader = nullptr;
    IMFMediaType* wanted = nullptr;
    IMFMediaType* actual = nullptr;
    std::vector<uint8_t> pcm;  // as decoded: 16-bit, the file's own rate and channels
    uint32_t rate = 0, channels = 0;
    uint64_t limit = 0;

    do {
        if (FAILED(hr = MFCreateAttributes(&attributes, 1))) break;
        if (FAILED(hr = MFCreateSourceReaderFromURL(in_path, attributes, &reader))) break;
        reader->SetStreamSelection(static_cast<DWORD>(MF_SOURCE_READER_ALL_STREAMS), FALSE);
        if (FAILED(reader->SetStreamSelection(static_cast<DWORD>(MF_SOURCE_READER_FIRST_AUDIO_STREAM), TRUE))) {
            result = WA_NO_AUDIO;
            hr = S_OK;
            break;
        }
        if (FAILED(hr = MFCreateMediaType(&wanted))) break;
        wanted->SetGUID(MF_MT_MAJOR_TYPE, MFMediaType_Audio);
        wanted->SetGUID(MF_MT_SUBTYPE, MFAudioFormat_PCM);  // the decoder's own rate and channels
        wanted->SetUINT32(MF_MT_AUDIO_BITS_PER_SAMPLE, 16);
        hr = reader->SetCurrentMediaType(static_cast<DWORD>(MF_SOURCE_READER_FIRST_AUDIO_STREAM), nullptr, wanted);
        if (hr == MF_E_INVALIDMEDIATYPE || hr == MF_E_TOPO_CODEC_NOT_FOUND) {
            result = WA_NO_AUDIO; // a codec Windows does not have (Opus voice notes on some systems)
            hr = S_OK;
            break;
        }
        if (FAILED(hr)) break;
        if (FAILED(hr = reader->GetCurrentMediaType(static_cast<DWORD>(MF_SOURCE_READER_FIRST_AUDIO_STREAM),
                                                    &actual))) break;
        actual->GetUINT32(MF_MT_AUDIO_SAMPLES_PER_SECOND, &rate);
        actual->GetUINT32(MF_MT_AUDIO_NUM_CHANNELS, &channels);
        if (!rate || !channels) {
            result = WA_NO_AUDIO;
            break;
        }
        limit = max_seconds ? static_cast<uint64_t>(max_seconds) * rate * channels * 2 : 0;

        bool done = false;
        while (!done) {
            DWORD flags = 0;
            IMFSample* sample = nullptr;
            hr = reader->ReadSample(static_cast<DWORD>(MF_SOURCE_READER_FIRST_AUDIO_STREAM), 0, nullptr, &flags,
                                    nullptr, &sample);
            if (FAILED(hr)) break;
            if (flags & MF_SOURCE_READERF_ENDOFSTREAM) done = true;
            if (sample) {
                IMFMediaBuffer* buffer = nullptr;
                if (SUCCEEDED(hr = sample->ConvertToContiguousBuffer(&buffer))) {
                    BYTE* data = nullptr;
                    DWORD length = 0;
                    if (SUCCEEDED(hr = buffer->Lock(&data, nullptr, &length))) {
                        pcm.insert(pcm.end(), data, data + length);
                        buffer->Unlock();
                    }
                    release(buffer);
                }
                release(sample);
                if (FAILED(hr)) break;
                if (limit && pcm.size() >= limit) {
                    pcm.resize(static_cast<size_t>(limit));
                    done = true;
                }
            }
        }
        if (FAILED(hr)) break;
        result = write_wav(out_path, to_16k_mono(pcm, rate, channels)) ? WA_OK : WA_FAILED;
    } while (false);

    if (FAILED(hr)) {
        g_last_hresult = hr;
        // a file with no audio stream fails at selection or type setting in some builds
        if (hr == MF_E_INVALIDSTREAMNUMBER || hr == MF_E_NO_MORE_TYPES) result = WA_NO_AUDIO;
    }
    release(actual);
    release(wanted);
    release(reader);
    release(attributes);
    MFShutdown();
    if (com) CoUninitialize();
    return result;
}

// Writes frames of `in_path`'s first video stream as 32-bit BMPs `out_dir\frame_000.bmp`, `frame_001.bmp`...: the
// first frame, then one every `every_ms` milliseconds of the video, at most `max_frames` (every_ms 0: the first
// only). Returns how many were written (0 or more), or a negative WA_* code.
__declspec(dllexport) int32_t wa_frames(const wchar_t* in_path, const wchar_t* out_dir, uint32_t every_ms,
                                        uint32_t max_frames) {
    if (!in_path || !out_dir || !max_frames) return WA_FAILED;
    g_last_hresult = 0;
    HRESULT hr = CoInitializeEx(nullptr, COINIT_MULTITHREADED);
    bool com = SUCCEEDED(hr);
    hr = MFStartup(MF_VERSION, MFSTARTUP_LITE);
    if (FAILED(hr)) {
        g_last_hresult = hr;
        if (com) CoUninitialize();
        return WA_EXCEPTION;
    }

    int32_t result = WA_EXCEPTION;
    IMFAttributes* attributes = nullptr;
    IMFSourceReader* reader = nullptr;
    IMFMediaType* wanted = nullptr;
    const DWORD video = static_cast<DWORD>(MF_SOURCE_READER_FIRST_VIDEO_STREAM);
    UINT32 width = 0, height = 0;
    LONG stride = 0;
    // the frame size and row stride of the current output type (it may change mid-stream)
    auto read_type = [&]() -> HRESULT {
        IMFMediaType* actual = nullptr;
        HRESULT got = reader->GetCurrentMediaType(video, &actual);
        if (SUCCEEDED(got)) got = MFGetAttributeSize(actual, MF_MT_FRAME_SIZE, &width, &height);
        if (SUCCEEDED(got)) stride = static_cast<LONG>(MFGetAttributeUINT32(actual, MF_MT_DEFAULT_STRIDE, width * 4));
        release(actual);
        return got;
    };

    do {
        if (FAILED(hr = MFCreateAttributes(&attributes, 1))) break;
        // lets the reader convert any decoded format (NV12, YUY2...) to RGB32
        attributes->SetUINT32(MF_SOURCE_READER_ENABLE_VIDEO_PROCESSING, TRUE);
        if (FAILED(hr = MFCreateSourceReaderFromURL(in_path, attributes, &reader))) break;
        reader->SetStreamSelection(static_cast<DWORD>(MF_SOURCE_READER_ALL_STREAMS), FALSE);
        if (FAILED(reader->SetStreamSelection(video, TRUE))) {
            result = WA_NO_VIDEO;
            hr = S_OK;
            break;
        }
        if (FAILED(hr = MFCreateMediaType(&wanted))) break;
        wanted->SetGUID(MF_MT_MAJOR_TYPE, MFMediaType_Video);
        wanted->SetGUID(MF_MT_SUBTYPE, MFVideoFormat_RGB32);
        hr = reader->SetCurrentMediaType(video, nullptr, wanted);
        if (hr == MF_E_INVALIDMEDIATYPE || hr == MF_E_TOPO_CODEC_NOT_FOUND) {
            result = WA_NO_VIDEO;  // a codec Windows does not have (VP9 or AV1 without the store extensions)
            hr = S_OK;
            break;
        }
        if (FAILED(hr) || FAILED(hr = read_type())) break;

        uint32_t written = 0;
        LONGLONG next = 0;  // the next wanted moment, in 100-ns units
        const LONGLONG step = static_cast<LONGLONG>(every_ms) * 10000;
        bool write_failed = false;
        while (written < max_frames) {
            DWORD flags = 0;
            LONGLONG at = 0;
            IMFSample* sample = nullptr;
            if (FAILED(hr = reader->ReadSample(video, 0, nullptr, &flags, &at, &sample))) break;
            if (flags & MF_SOURCE_READERF_CURRENTMEDIATYPECHANGED) {
                if (FAILED(hr = read_type())) {
                    release(sample);
                    break;
                }
            }
            const bool end = (flags & MF_SOURCE_READERF_ENDOFSTREAM) != 0;
            if (sample && at >= next && width && height) {
                IMFMediaBuffer* buffer = nullptr;
                if (SUCCEEDED(hr = sample->ConvertToContiguousBuffer(&buffer))) {
                    BYTE* data = nullptr;
                    DWORD length = 0;
                    if (SUCCEEDED(hr = buffer->Lock(&data, nullptr, &length))) {
                        wchar_t name[MAX_PATH];
                        swprintf_s(name, L"%s\\frame_%03u.bmp", out_dir, written);
                        const size_t needed = static_cast<size_t>(stride >= 0 ? stride : -stride) * height;
                        if (length >= needed && write_bmp(name, data, width, height, stride)) ++written;
                        else write_failed = true;
                        buffer->Unlock();
                    }
                    release(buffer);
                }
                next = step ? at + step : LLONG_MAX;  // every_ms 0: nothing after the first
            }
            release(sample);
            if (FAILED(hr) || write_failed || end || next == LLONG_MAX) break;
        }
        if (FAILED(hr)) break;
        result = write_failed && !written ? WA_FAILED : static_cast<int32_t>(written);
        if (!written && !write_failed) result = WA_NO_VIDEO;
    } while (false);

    if (FAILED(hr)) {
        g_last_hresult = hr;
        if (hr == MF_E_INVALIDSTREAMNUMBER || hr == MF_E_NO_MORE_TYPES) result = WA_NO_VIDEO;
    }
    release(wanted);
    release(reader);
    release(attributes);
    MFShutdown();
    if (com) CoUninitialize();
    return result;
}

} // extern "C"
