// win_ocr.dll: Windows' own OCR (Windows.Media.Ocr) for tg-sync, callable from Python through ctypes.
//
// Reads the text in a picture given as bytes in memory (no temporary file of the user's photos). Windows reads the
// languages whose "Optical character recognition" feature is installed (Settings -> Time & language -> Language).
// Each export runs the WinRT calls on a worker thread in the multi-threaded apartment, as hello_key.dll does.
//
// Return codes: 0 OK, else one of the WO_* values below (negative = failure).

#include <windows.h>
#include <winrt/Windows.Foundation.h>
#include <winrt/Windows.Foundation.Collections.h>
#include <winrt/Windows.Globalization.h>
#include <winrt/Windows.Graphics.Imaging.h>
#include <winrt/Windows.Media.Ocr.h>
#include <winrt/Windows.Storage.Streams.h>

#include <combaseapi.h>

#include <cstdint>
#include <cstring>
#include <mutex>
#include <string>
#include <thread>

using namespace winrt;
using winrt::Windows::Globalization::Language;
using winrt::Windows::Graphics::Imaging::BitmapAlphaMode;
using winrt::Windows::Graphics::Imaging::BitmapDecoder;
using winrt::Windows::Graphics::Imaging::BitmapInterpolationMode;
using winrt::Windows::Graphics::Imaging::BitmapPixelFormat;
using winrt::Windows::Graphics::Imaging::BitmapTransform;
using winrt::Windows::Graphics::Imaging::ColorManagementMode;
using winrt::Windows::Graphics::Imaging::ExifOrientationMode;
using winrt::Windows::Graphics::Imaging::SoftwareBitmap;
using winrt::Windows::Media::Ocr::OcrEngine;
using winrt::Windows::Storage::Streams::DataWriter;
using winrt::Windows::Storage::Streams::InMemoryRandomAccessStream;

enum : int32_t {
    WO_OK = 0,
    WO_NO_LANGUAGE = -1,      // no OCR language installed (or not the one asked for)
    WO_BUFFER_TOO_SMALL = -4, // *out_len holds the size needed, in UTF-16 units
    WO_FAILED = -5,           // bad arguments
    WO_EXCEPTION = -6,        // a WinRT error (not a picture, say); wo_last_hresult() tells which
};

static thread_local int32_t g_last_hresult = 0;

// Keeps the process's multi-threaded apartment alive between calls (see hello_key.cpp for why).
static void keep_mta_alive() {
    static std::once_flag once;
    std::call_once(once, [] {
        CO_MTA_USAGE_COOKIE cookie{};
        CoIncrementMTAUsage(&cookie); // never decremented: lives as long as the process
    });
}

template <typename F>
static int32_t run_mta(F&& f) {
    keep_mta_alive();
    int32_t result = WO_EXCEPTION;
    int32_t hresult = 0;
    std::thread worker([&] {
        try {
            init_apartment(apartment_type::multi_threaded);
            result = f();
        } catch (hresult_error const& e) {
            hresult = e.code();
            result = WO_EXCEPTION;
        } catch (...) {
            hresult = E_UNEXPECTED;
            result = WO_EXCEPTION;
        }
        uninit_apartment();
    });
    worker.join();
    g_last_hresult = hresult;
    return result;
}

static int32_t copy_out(std::wstring const& text, wchar_t* out, int32_t* out_len) {
    int32_t needed = static_cast<int32_t>(text.size()) + 1;
    if (!out || *out_len < needed) {
        *out_len = needed;
        return WO_BUFFER_TOO_SMALL;
    }
    std::memcpy(out, text.c_str(), needed * sizeof(wchar_t));
    *out_len = needed;
    return WO_OK;
}

extern "C" {

__declspec(dllexport) int32_t wo_last_hresult() { return g_last_hresult; }

// The installed OCR languages as comma-separated tags ("ru,en-US"), empty when none.
__declspec(dllexport) int32_t wo_languages(wchar_t* out, int32_t* out_len) {
    if (!out_len) return WO_FAILED;
    return run_mta([&]() -> int32_t {
        std::wstring tags;
        for (auto const& language : OcrEngine::AvailableRecognizerLanguages()) {
            if (!tags.empty()) tags += L",";
            tags += language.LanguageTag();
        }
        return copy_out(tags, out, out_len);
    });
}

// Reads the text in the picture `data` (JPEG, PNG, GIF, BMP, TIFF, WebP with the codec): lines joined by "\n".
// `language` is a tag ("ru", "en-US"), or empty for the user's profile languages.
__declspec(dllexport) int32_t wo_read(const uint8_t* data, uint32_t size, const wchar_t* language, wchar_t* out,
                                      int32_t* out_len) {
    if (!data || !size || !out_len) return WO_FAILED;
    return run_mta([&]() -> int32_t {
        OcrEngine engine{nullptr};
        if (language && *language) {
            Language wanted{language};
            if (OcrEngine::IsLanguageSupported(wanted)) engine = OcrEngine::TryCreateFromLanguage(wanted);
        } else {
            engine = OcrEngine::TryCreateFromUserProfileLanguages();
        }
        if (!engine) return WO_NO_LANGUAGE;

        InMemoryRandomAccessStream stream;
        DataWriter writer{stream};
        writer.WriteBytes(array_view<uint8_t const>{data, data + size});
        writer.StoreAsync().get();
        writer.DetachStream();
        stream.Seek(0);

        BitmapDecoder decoder = BitmapDecoder::CreateAsync(stream).get();
        BitmapTransform transform;
        uint32_t limit = OcrEngine::MaxImageDimension();
        uint32_t width = decoder.OrientedPixelWidth(), height = decoder.OrientedPixelHeight();
        if (width > limit || height > limit) { // larger than Windows reads: scaled down, shape kept
            double scale = static_cast<double>(limit) / (width > height ? width : height);
            transform.ScaledWidth(static_cast<uint32_t>(width * scale));
            transform.ScaledHeight(static_cast<uint32_t>(height * scale));
            transform.InterpolationMode(BitmapInterpolationMode::Fant);
        }
        SoftwareBitmap bitmap = decoder.GetSoftwareBitmapAsync(BitmapPixelFormat::Bgra8, BitmapAlphaMode::Premultiplied,
                                                               transform, ExifOrientationMode::RespectExifOrientation,
                                                               ColorManagementMode::DoNotColorManage).get();
        auto result = engine.RecognizeAsync(bitmap).get();
        std::wstring text;
        for (auto const& line : result.Lines()) {
            if (!text.empty()) text += L"\n";
            text += line.Text();
        }
        return copy_out(text, out, out_len);
    });
}

// Decodes the picture `data` with Windows' own decoders (WIC), turned by its EXIF orientation and scaled so its longer
// side is at most `max_side` (0: as it is), and writes it to `out_path` as a plain top-down 32-bit BMP: what a vision
// model reads, so its own image decoder never parses a file from a chat (Q72).
__declspec(dllexport) int32_t wo_to_bmp(const uint8_t* data, uint32_t size, uint32_t max_side, const wchar_t* out_path) {
    if (!data || !size || !out_path) return WO_FAILED;
    return run_mta([&]() -> int32_t {
        InMemoryRandomAccessStream stream;
        DataWriter writer{stream};
        writer.WriteBytes(array_view<uint8_t const>{data, data + size});
        writer.StoreAsync().get();
        writer.DetachStream();
        stream.Seek(0);
        BitmapDecoder decoder = BitmapDecoder::CreateAsync(stream).get();
        BitmapTransform transform;
        uint32_t width = decoder.OrientedPixelWidth(), height = decoder.OrientedPixelHeight();
        if (max_side && (width > max_side || height > max_side)) {
            double scale = static_cast<double>(max_side) / (width > height ? width : height);
            transform.ScaledWidth(static_cast<uint32_t>(width * scale));
            transform.ScaledHeight(static_cast<uint32_t>(height * scale));
            transform.InterpolationMode(BitmapInterpolationMode::Fant);
        }
        auto pixels = decoder.GetPixelDataAsync(BitmapPixelFormat::Bgra8, BitmapAlphaMode::Ignore, transform,
                                                ExifOrientationMode::RespectExifOrientation,
                                                ColorManagementMode::DoNotColorManage).get();
        auto bytes = pixels.DetachPixelData();
        uint32_t w = transform.ScaledWidth() ? transform.ScaledWidth() : width;
        uint32_t h = transform.ScaledHeight() ? transform.ScaledHeight() : height;
        if (static_cast<uint64_t>(w) * h * 4 != bytes.size()) return WO_FAILED;
        auto put = [](std::string& out, uint32_t value, int count) {
            for (int i = 0; i < count; ++i) out.push_back(static_cast<char>((value >> (8 * i)) & 0xFF));
        };
        std::string header;
        header += "BM";
        put(header, 54 + static_cast<uint32_t>(bytes.size()), 4);
        put(header, 0, 4);
        put(header, 54, 4);
        put(header, 40, 4);
        put(header, w, 4);
        put(header, static_cast<uint32_t>(-static_cast<int32_t>(h)), 4); // negative height: rows top to bottom
        put(header, 1, 2);
        put(header, 32, 2);
        put(header, 0, 4);
        put(header, static_cast<uint32_t>(bytes.size()), 4);
        put(header, 2835, 4);
        put(header, 2835, 4);
        put(header, 0, 4);
        put(header, 0, 4);
        FILE* file = nullptr;
        if (_wfopen_s(&file, out_path, L"wb") != 0 || !file) return WO_FAILED;
        bool ok = fwrite(header.data(), 1, header.size(), file) == header.size() &&
                  fwrite(bytes.data(), 1, bytes.size(), file) == bytes.size();
        fclose(file);
        return ok ? WO_OK : WO_FAILED;
    });
}

} // extern "C"
