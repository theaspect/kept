// hello_key.dll: a Windows Hello key credential for telegram-sync, callable from Python through ctypes.
//
// Windows Hello keys live in the TPM, cannot be exported, and can only sign. Python derives TDLib's database key
// from the signature of a fixed challenge (.claude/specs/20-technical/20-KEY-STORAGE.md). Each export runs the WinRT
// calls on a worker thread in the multi-threaded apartment, so the caller's COM state does not matter.
//
// Return codes: 0 OK, else one of the HK_* values below (negative = failure).

#include <windows.h>
#include <winrt/Windows.Foundation.h>
#include <winrt/Windows.Security.Credentials.h>
#include <winrt/Windows.Security.Cryptography.h>
#include <winrt/Windows.Storage.Streams.h>

#include <combaseapi.h>

#include <cstdint>
#include <cstdio>
#include <cstring>
#include <mutex>
#include <thread>

using namespace winrt;
using namespace winrt::Windows::Security::Credentials;
using winrt::Windows::Security::Cryptography::CryptographicBuffer;
using winrt::Windows::Storage::Streams::IBuffer;

enum : int32_t {
    HK_OK = 0,
    HK_NOT_SUPPORTED = -1,    // Windows Hello is not set up for this user
    HK_NOT_FOUND = -2,        // no key with that name, and create was not requested
    HK_CANCELED = -3,         // the user dismissed the prompt
    HK_BUFFER_TOO_SMALL = -4, // *out_len holds the size needed
    HK_FAILED = -5,           // any other status from Windows Hello
    HK_EXCEPTION = -6,        // a WinRT error; hk_last_hresult() tells which
};

static thread_local int32_t g_last_hresult = 0;

// Set HK_TRACE=1 to print each step to stderr.
static void trace(const char* step, int value = 0) {
    static const bool enabled = GetEnvironmentVariableA("HK_TRACE", nullptr, 0) > 0;
    if (!enabled) return;
    std::fprintf(stderr, "[hello_key] %s (%d)\n", step, value);
    std::fflush(stderr);
}

static int32_t status_code(KeyCredentialStatus status) {
    switch (status) {
    case KeyCredentialStatus::Success: return HK_OK;
    case KeyCredentialStatus::NotFound: return HK_NOT_FOUND;
    case KeyCredentialStatus::UserCanceled: return HK_CANCELED;
    default: return HK_FAILED;
    }
}

// Keeps the process's multi-threaded apartment alive between calls. C++/WinRT caches activation factories
// process-wide; when the last MTA thread uninitialized, COM tore the MTA down and unloaded what those cached
// factories point into, so the next call crashed with an access violation (seen 2026-12-14 on the second hk_sign).
static void keep_mta_alive() {
    static std::once_flag once;
    std::call_once(once, [] {
        CO_MTA_USAGE_COOKIE cookie{};
        HRESULT hr = CoIncrementMTAUsage(&cookie); // never decremented: lives as long as the process
        trace("CoIncrementMTAUsage", static_cast<int>(hr));
    });
}

// Runs f on a fresh MTA thread and returns its result; WinRT exceptions become HK_EXCEPTION.
template <typename F>
static int32_t run_mta(F&& f) {
    keep_mta_alive();
    int32_t result = HK_EXCEPTION;
    int32_t hresult = 0;
    std::thread worker([&] {
        try {
            init_apartment(apartment_type::multi_threaded);
            result = f();
        } catch (hresult_error const& e) {
            hresult = e.code();
            trace("exception, HRESULT", hresult);
            result = HK_EXCEPTION;
        } catch (...) {
            trace("unknown exception");
            hresult = E_UNEXPECTED;
            result = HK_EXCEPTION;
        }
        uninit_apartment();
    });
    worker.join();
    g_last_hresult = hresult;
    return result;
}

extern "C" {

__declspec(dllexport) int32_t hk_last_hresult() { return g_last_hresult; }

// 1 if Windows Hello can be used, 0 if not, negative on error.
__declspec(dllexport) int32_t hk_is_supported() {
    return run_mta([]() -> int32_t { return KeyCredentialManager::IsSupportedAsync().get() ? 1 : 0; });
}

// Signs `challenge` with the key `name`, creating it first when `create` is non-zero and it does not exist.
// Shows the Windows Hello prompt. On success writes the signature to `out` and its length to `*out_len`.
__declspec(dllexport) int32_t hk_sign(const wchar_t* name, const uint8_t* challenge, uint32_t challenge_len,
                                      int32_t create, uint8_t* out, uint32_t* out_len) {
    if (!name || !challenge || !out_len) return HK_FAILED;
    return run_mta([&]() -> int32_t {
        trace("sign: start");
        if (!KeyCredentialManager::IsSupportedAsync().get()) return HK_NOT_SUPPORTED;

        KeyCredential credential{nullptr};
        auto opened = KeyCredentialManager::OpenAsync(name).get();
        trace("sign: open status", static_cast<int>(opened.Status()));
        if (opened.Status() == KeyCredentialStatus::Success) {
            credential = opened.Credential();
        } else if (opened.Status() == KeyCredentialStatus::NotFound && create) {
            trace("sign: creating key (prompt)");
            auto created = KeyCredentialManager::RequestCreateAsync(name, KeyCredentialCreationOption::FailIfExists).get();
            trace("sign: create status", static_cast<int>(created.Status()));
            if (created.Status() != KeyCredentialStatus::Success) return status_code(created.Status());
            credential = created.Credential();
        } else {
            return status_code(opened.Status());
        }

        array_view<uint8_t const> data{challenge, challenge + challenge_len};
        IBuffer buffer = CryptographicBuffer::CreateFromByteArray(data);
        trace("sign: signing (prompt)");
        auto signed_result = credential.RequestSignAsync(buffer).get();
        trace("sign: sign status", static_cast<int>(signed_result.Status()));
        if (signed_result.Status() != KeyCredentialStatus::Success) return status_code(signed_result.Status());

        com_array<uint8_t> signature;
        CryptographicBuffer::CopyToByteArray(signed_result.Result(), signature);
        uint32_t needed = signature.size();
        trace("sign: signature bytes", static_cast<int>(needed));
        if (!out || *out_len < needed) {
            *out_len = needed;
            return HK_BUFFER_TOO_SMALL;
        }
        std::memcpy(out, signature.data(), needed);
        *out_len = needed;
        return HK_OK;
    });
}

// 1 if the key `name` exists, 0 if not, negative on error. No prompt.
__declspec(dllexport) int32_t hk_exists(const wchar_t* name) {
    if (!name) return HK_FAILED;
    return run_mta([&]() -> int32_t {
        auto opened = KeyCredentialManager::OpenAsync(name).get();
        trace("exists: open status", static_cast<int>(opened.Status()));
        if (opened.Status() == KeyCredentialStatus::Success) return 1;
        if (opened.Status() == KeyCredentialStatus::NotFound) return 0;
        return status_code(opened.Status());
    });
}

// Deletes the key `name` from the user's Windows Hello container.
__declspec(dllexport) int32_t hk_delete(const wchar_t* name) {
    if (!name) return HK_FAILED;
    return run_mta([&]() -> int32_t {
        KeyCredentialManager::DeleteAsync(name).get();
        return HK_OK;
    });
}

} // extern "C"
