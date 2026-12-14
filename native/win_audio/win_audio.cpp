// win_audio.dll: a video's or audio file's sound as a 16 kHz mono 16-bit WAV file, through Windows' own Media
// Foundation (no third-party decoder), for whisper-cli. Callable from Python through ctypes.
//
// Return codes: 0 OK, else one of the WA_* values below (negative = failure).

#include <windows.h>
#include <mfapi.h>
#include <mfidl.h>
#include <mfreadwrite.h>
#include <mferror.h>

#include <cstdint>
#include <cstdio>
#include <vector>

enum : int32_t {
    WA_OK = 0,
    WA_NO_AUDIO = -1,   // the file has no audio stream Windows can decode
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

} // extern "C"
