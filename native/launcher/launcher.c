/* The Kept app's launchers (D074), one source built twice:
 *
 *   kept.com  (console):  `kept <command> ...` in a terminal runs python\python.exe -X utf8 -m tg_sync <command> ...
 *                         in this console and returns its exit code; Ctrl+C reaches Python, which stops cleanly.
 *   Kept.exe  (no console, KEPT_GUI): a double-click starts `serve` (the viewer, the scheduler, the tray icon) in a
 *                         console of its own that stays hidden: jobs started from the viewer share it, so Stop can
 *                         send them Ctrl+Break, and no window shows. It returns at once.
 *
 * Python and the program are found beside the launcher: <here>\python\python.exe, <here>\app\tg_sync. Nothing else
 * is read: no registry, no PATH, no environment (the embeddable Python's ._pth file isolates it).
 */
#define WIN32_LEAN_AND_MEAN
#define UNICODE
#define _UNICODE
#include <windows.h>
#include <stdio.h>
#include <wchar.h>

#define MAX_COMMAND 32768

/* The folder holding this launcher, without a trailing backslash. */
static BOOL here(wchar_t *folder, DWORD size) {
    DWORD length = GetModuleFileNameW(NULL, folder, size);
    if (length == 0 || length >= size) return FALSE;
    wchar_t *slash = wcsrchr(folder, L'\\');
    if (!slash) return FALSE;
    *slash = L'\0';
    return TRUE;
}

/* The arguments given to this launcher, as typed (everything after the program's own name). */
static const wchar_t *arguments(void) {
    const wchar_t *line = GetCommandLineW();
    if (*line == L'"') {
        line++;
        while (*line && *line != L'"') line++;
        if (*line == L'"') line++;
    } else {
        while (*line && *line != L' ' && *line != L'\t') line++;
    }
    while (*line == L' ' || *line == L'\t') line++;
    return line;
}

static void fail(const wchar_t *what) {
#ifdef KEPT_GUI
    MessageBoxW(NULL, what, L"Kept", MB_OK | MB_ICONERROR);
#else
    fwprintf(stderr, L"Kept: %ls\n", what);
#endif
}

static int run(const wchar_t *args) {
    wchar_t folder[MAX_PATH], python[MAX_PATH], command[MAX_COMMAND];
    if (!here(folder, MAX_PATH)) { fail(L"cannot find its own folder"); return 1; }
    if (swprintf(python, MAX_PATH, L"%ls\\python\\python.exe", folder) < 0) { fail(L"path too long"); return 1; }
    if (GetFileAttributesW(python) == INVALID_FILE_ATTRIBUTES) {
        fail(L"python\\python.exe is missing beside the launcher: reinstall Kept");
        return 1;
    }
    if (swprintf(command, MAX_COMMAND, L"\"%ls\" -X utf8 -m tg_sync %ls", python, args) < 0) {
        fail(L"command line too long");
        return 1;
    }
    STARTUPINFOW startup = {0};
    startup.cb = sizeof startup;
    PROCESS_INFORMATION process = {0};
    DWORD flags = 0;
#ifdef KEPT_GUI
    startup.dwFlags = STARTF_USESHOWWINDOW;
    startup.wShowWindow = SW_HIDE;            /* a console of its own, never shown */
    flags = CREATE_NEW_CONSOLE;
#endif
    if (!CreateProcessW(python, command, NULL, NULL, FALSE, flags, NULL, folder, &startup, &process)) {
        fail(L"could not start Python");
        return 1;
    }
    CloseHandle(process.hThread);
#ifdef KEPT_GUI
    CloseHandle(process.hProcess);           /* serve runs on; the tray icon is its face */
    return 0;
#else
    SetConsoleCtrlHandler(NULL, TRUE);        /* Ctrl+C is Python's to handle; this waits for it */
    WaitForSingleObject(process.hProcess, INFINITE);
    DWORD code = 1;
    GetExitCodeProcess(process.hProcess, &code);
    CloseHandle(process.hProcess);
    return (int)code;
#endif
}

#ifdef KEPT_GUI
int WINAPI wWinMain(HINSTANCE instance, HINSTANCE previous, PWSTR line, int show) {
    (void)instance; (void)previous; (void)line; (void)show;
    const wchar_t *args = arguments();
    return run(*args ? args : L"serve");
}
#else
int wmain(void) {
    return run(arguments());
}
#endif
