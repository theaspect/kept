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
#include <cmath>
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
        // The plainest BMP: 24-bit, rows bottom to top, each padded to 4 bytes. llama.cpp's decoder misreads a
        // 32-bit top-down one (the model then sees an empty picture and gives one same answer for every picture).
        uint32_t stride = (w * 3 + 3) & ~3u;
        std::string rows(static_cast<size_t>(stride) * h, '\0');
        for (uint32_t y = 0; y < h; ++y) {
            const uint8_t* from = bytes.data() + static_cast<size_t>(h - 1 - y) * w * 4;
            char* to = rows.data() + static_cast<size_t>(y) * stride;
            for (uint32_t x = 0; x < w; ++x) {
                to[x * 3] = static_cast<char>(from[x * 4]);
                to[x * 3 + 1] = static_cast<char>(from[x * 4 + 1]);
                to[x * 3 + 2] = static_cast<char>(from[x * 4 + 2]);
            }
        }
        auto put = [](std::string& out, uint32_t value, int count) {
            for (int i = 0; i < count; ++i) out.push_back(static_cast<char>((value >> (8 * i)) & 0xFF));
        };
        std::string header;
        header += "BM";
        put(header, 54 + static_cast<uint32_t>(rows.size()), 4);
        put(header, 0, 4);
        put(header, 54, 4);
        put(header, 40, 4);
        put(header, w, 4);
        put(header, h, 4); // positive height: rows bottom to top
        put(header, 1, 2);
        put(header, 24, 2);
        put(header, 0, 4);
        put(header, static_cast<uint32_t>(rows.size()), 4);
        put(header, 2835, 4);
        put(header, 2835, 4);
        put(header, 0, 4);
        put(header, 0, 4);
        FILE* file = nullptr;
        if (_wfopen_s(&file, out_path, L"wb") != 0 || !file) return WO_FAILED;
        bool ok = fwrite(header.data(), 1, header.size(), file) == header.size() &&
                  fwrite(rows.data(), 1, rows.size(), file) == rows.size();
        fclose(file);
        return ok ? WO_OK : WO_FAILED;
    });
}

// Decodes the picture `data` as wo_to_bmp does (EXIF orientation, longer side at most `max_side`, 0: as it is) into
// `out`: its pixels top-down, 3 bytes each in B, G, R order, rows tightly packed (no padding). `*width` and `*height`
// get its size; WO_BUFFER_TOO_SMALL when `out_size` is under width * height * 3. For the faces step: a model's input is
// made from these, so no image decoder of its own ever parses a file from a chat.
__declspec(dllexport) int32_t wo_pixels(const uint8_t* data, uint32_t size, uint32_t max_side, uint8_t* out,
                                        uint32_t out_size, uint32_t* width, uint32_t* height) {
    if (!data || !size || !width || !height) return WO_FAILED;
    return run_mta([&]() -> int32_t {
        InMemoryRandomAccessStream stream;
        DataWriter writer{stream};
        writer.WriteBytes(array_view<uint8_t const>{data, data + size});
        writer.StoreAsync().get();
        writer.DetachStream();
        stream.Seek(0);
        BitmapDecoder decoder = BitmapDecoder::CreateAsync(stream).get();
        BitmapTransform transform;
        uint32_t w = decoder.OrientedPixelWidth(), h = decoder.OrientedPixelHeight();
        if (max_side && (w > max_side || h > max_side)) {
            double scale = static_cast<double>(max_side) / (w > h ? w : h);
            w = static_cast<uint32_t>(w * scale);
            h = static_cast<uint32_t>(h * scale);
            if (!w) w = 1;
            if (!h) h = 1;
            transform.ScaledWidth(w);
            transform.ScaledHeight(h);
            transform.InterpolationMode(BitmapInterpolationMode::Fant);
        }
        *width = w;
        *height = h;
        if (!out || static_cast<uint64_t>(out_size) < static_cast<uint64_t>(w) * h * 3) return WO_BUFFER_TOO_SMALL;
        auto pixels = decoder.GetPixelDataAsync(BitmapPixelFormat::Bgra8, BitmapAlphaMode::Ignore, transform,
                                                ExifOrientationMode::RespectExifOrientation,
                                                ColorManagementMode::DoNotColorManage).get();
        auto bytes = pixels.DetachPixelData();
        if (static_cast<uint64_t>(w) * h * 4 != bytes.size()) return WO_FAILED;
        const uint8_t* from = bytes.data();
        size_t count = static_cast<size_t>(w) * h;
        for (size_t i = 0; i < count; ++i) {
            out[i * 3] = from[i * 4];
            out[i * 3 + 1] = from[i * 4 + 1];
            out[i * 3 + 2] = from[i * 4 + 2];
        }
        return WO_OK;
    });
}

// A face detector's input from wo_pixels' B G R bytes: three float32 planes (B, G, R, values 0-255), each
// `pad_width` x `pad_height` with zeros right of and below the picture. `out` holds 3 * pad_width * pad_height floats.
__declspec(dllexport) int32_t wo_planes(const uint8_t* bgr, uint32_t width, uint32_t height, uint32_t pad_width,
                                        uint32_t pad_height, float* out) {
    if (!bgr || !out || pad_width < width || pad_height < height) return WO_FAILED;
    size_t plane = static_cast<size_t>(pad_width) * pad_height;
    std::memset(out, 0, plane * 3 * sizeof(float));
    for (uint32_t y = 0; y < height; ++y) {
        const uint8_t* row = bgr + static_cast<size_t>(y) * width * 3;
        size_t at = static_cast<size_t>(y) * pad_width;
        for (uint32_t x = 0; x < width; ++x) {
            out[at + x] = row[x * 3];
            out[plane + at + x] = row[x * 3 + 1];
            out[2 * plane + at + x] = row[x * 3 + 2];
        }
    }
    return WO_OK;
}

// A face recognizer's input: the `side` x `side` square whose pixel (u, v) is the picture's at
// x = a u + b v + c, y = d u + e v + f (`m` = a b c d e f: the alignment's inverse), sampled bilinearly, black outside
// the picture; three float32 planes in R, G, B order (OpenCV's FaceRecognizerSF swaps B and R), values 0-255.
__declspec(dllexport) int32_t wo_warp(const uint8_t* bgr, uint32_t width, uint32_t height, const double* m,
                                      uint32_t side, float* out) {
    if (!bgr || !m || !out || !side) return WO_FAILED;
    size_t plane = static_cast<size_t>(side) * side;
    for (uint32_t v = 0; v < side; ++v) {
        for (uint32_t u = 0; u < side; ++u) {
            double x = m[0] * u + m[1] * v + m[2], y = m[3] * u + m[4] * v + m[5];
            double fx0 = std::floor(x), fy0 = std::floor(y);
            double fx = x - fx0, fy = y - fy0;
            long long x0 = static_cast<long long>(fx0), y0 = static_cast<long long>(fy0);
            double sum[3] = {0, 0, 0};
            const double weights[4] = {(1 - fx) * (1 - fy), fx * (1 - fy), (1 - fx) * fy, fx * fy};
            const long long xs[4] = {x0, x0 + 1, x0, x0 + 1}, ys[4] = {y0, y0, y0 + 1, y0 + 1};
            for (int k = 0; k < 4; ++k) {
                if (weights[k] == 0 || xs[k] < 0 || ys[k] < 0 || xs[k] >= width || ys[k] >= height) continue;
                const uint8_t* px = bgr + (static_cast<size_t>(ys[k]) * width + static_cast<size_t>(xs[k])) * 3;
                sum[0] += weights[k] * px[2];
                sum[1] += weights[k] * px[1];
                sum[2] += weights[k] * px[0];
            }
            size_t at = static_cast<size_t>(v) * side + u;
            out[at] = static_cast<float>(sum[0]);
            out[plane + at] = static_cast<float>(sum[1]);
            out[2 * plane + at] = static_cast<float>(sum[2]);
        }
    }
    return WO_OK;
}

} // extern "C"
