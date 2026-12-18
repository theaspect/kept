"""The notification-area icon of `kept serve` on Windows (D073): left click opens the viewer; right click gives
the viewer, the app's and the backup folder, the background work's level (Off, Low or Full power: D106, D132),
locking the secret store and
stopping serve. Windows' own Shell_NotifyIcon through ctypes, on a thread of
its own with a hidden window; no dependency. The icon is drawn here (no image file) and comes back when Explorer
restarts. Elsewhere (Linux, Docker) there is no tray: `start` returns None.
"""

import ctypes
import logging
import sys
import threading
from ctypes import wintypes
from typing import Callable

log = logging.getLogger("kept.tray")

OPEN, LOCK, STOP, APP_FOLDER, BACKUP_FOLDER = 1, 2, 3, 5, 6
LEVEL_ITEMS = {7: "off", 8: "low", 9: "full"}  # the background work's levels, one menu item each (D132)
LEVEL_LABELS = {"off": "Off: pause everything", "low": "Low power", "full": "Full power"}
HEADING = 10  # "Background work:", greyed
CALLBACK = 0x8000 + 1  # WM_APP + 1: what the icon sends its window
WM_DESTROY, WM_CLOSE, WM_NULL, WM_COMMAND = 0x0002, 0x0010, 0x0000, 0x0111
WM_LBUTTONUP, WM_RBUTTONUP, WM_CONTEXTMENU = 0x0202, 0x0205, 0x007B
NIM_ADD, NIM_DELETE = 0, 2
NIF_MESSAGE, NIF_ICON, NIF_TIP = 1, 2, 4
MF_STRING, MF_SEPARATOR, MF_GRAYED, MF_CHECKED = 0x0, 0x800, 0x1, 0x8
TPM_RIGHTBUTTON, TPM_RETURNCMD, TPM_NONOTIFY = 0x2, 0x100, 0x80
SIZE = 32


def menu_items(store_open: bool, background: str | None = None) -> list[tuple[int, str, bool, bool]]:
    """(command, label, enabled, checked) of the right-click menu, 0 for a separator; the background work's three
    levels, the one in force ticked, only when serve runs its scheduler (`background` is the level, not None)."""
    items = [(OPEN, "Open the viewer", True, False),
             (APP_FOLDER, "Open the app folder", True, False),
             (BACKUP_FOLDER, "Open the backup folder", True, False),
             (0, "", False, False)]
    if background is not None:
        items.append((HEADING, "Background work:", False, False))
        items += [(command, "    " + LEVEL_LABELS[level], True, background == level)
                  for command, level in LEVEL_ITEMS.items()]
        items.append((0, "", False, False))
    return items + [(LOCK, "Lock the secret store" if store_open else "Secret store: locked", store_open, False),
                    (0, "", False, False),
                    (STOP, "Stop serve", True, False)]


def pixels(size: int = SIZE) -> bytes:
    """The icon, BGRA top to bottom: a teal disc with a white page on it (an archive), the corners clear."""
    out = bytearray()
    middle, radius = (size - 1) / 2, size / 2 - 0.5
    for y in range(size):
        for x in range(size):
            inside = (x - middle) ** 2 + (y - middle) ** 2 <= radius ** 2
            page = size * 0.30 <= x <= size * 0.70 and size * 0.22 <= y <= size * 0.78
            line = page and size * 0.36 <= x <= size * 0.64 and int(y - size * 0.32) % 5 == 0 and y < size * 0.72
            if not inside:
                out += bytes((0, 0, 0, 0))
            elif line:
                out += bytes((0x8a, 0x7a, 0x1f, 0xff))  # teal ink lines on the page
            elif page:
                out += bytes((0xff, 0xff, 0xff, 0xff))
            else:
                out += bytes((0x8a, 0x7a, 0x1f, 0xff))  # teal (B, G, R)
    return bytes(out)


class Tray:
    """The icon and its window, run by `start` on a thread; `stop` removes it."""

    def __init__(self, url: str, on_open: Callable[[], None], on_lock: Callable[[], None],
                 on_stop: Callable[[], None], is_open: Callable[[], bool],
                 background: Callable[[], str] | None = None, on_background: Callable[[str], None] | None = None,
                 on_app_folder: Callable[[], None] | None = None, on_backup_folder: Callable[[], None] | None = None):
        self.url, self.on_open, self.on_lock, self.on_stop, self.is_open = url, on_open, on_lock, on_stop, is_open
        self.on_app_folder, self.on_backup_folder = on_app_folder, on_backup_folder
        self.background, self.on_background = background, on_background  # its level; set it (D106, D132)
        self.hwnd = None
        self.ready = threading.Event()
        self._icon = None

    # ---- the Win32 side
    def _api(self):
        user32, shell32, kernel32 = ctypes.WinDLL("user32"), ctypes.WinDLL("shell32"), ctypes.WinDLL("kernel32")
        lresult, wparam, lparam = ctypes.c_ssize_t, ctypes.c_size_t, ctypes.c_ssize_t
        self.WNDPROC = ctypes.WINFUNCTYPE(lresult, wintypes.HWND, wintypes.UINT, wparam, lparam)
        user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wparam, lparam]
        user32.DefWindowProcW.restype = lresult
        user32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                                           ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND,
                                           wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
        user32.CreateWindowExW.restype = wintypes.HWND
        user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wparam, lparam]
        user32.TrackPopupMenu.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                          wintypes.HWND, wintypes.LPVOID]
        user32.CreateIcon.argtypes = [wintypes.HINSTANCE, ctypes.c_int, ctypes.c_int, ctypes.c_ubyte, ctypes.c_ubyte,
                                      ctypes.c_char_p, ctypes.c_char_p]
        user32.CreateIcon.restype = wintypes.HICON
        user32.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR]
        user32.CreatePopupMenu.restype = wintypes.HMENU
        user32.DestroyMenu.argtypes = [wintypes.HMENU]
        user32.DestroyIcon.argtypes = [wintypes.HICON]
        user32.SetForegroundWindow.argtypes = [wintypes.HWND]
        kernel32.GetModuleHandleW.restype = wintypes.HMODULE
        shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.c_void_p]
        return user32, shell32, kernel32

    def _notify(self, action: int) -> bool:
        class GUID(ctypes.Structure):
            _fields_ = [("a", wintypes.DWORD), ("b", wintypes.WORD), ("c", wintypes.WORD), ("d", ctypes.c_ubyte * 8)]

        class NOTIFYICONDATAW(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD), ("hWnd", wintypes.HWND), ("uID", wintypes.UINT),
                        ("uFlags", wintypes.UINT), ("uCallbackMessage", wintypes.UINT), ("hIcon", wintypes.HICON),
                        ("szTip", wintypes.WCHAR * 128), ("dwState", wintypes.DWORD),
                        ("dwStateMask", wintypes.DWORD), ("szInfo", wintypes.WCHAR * 256),
                        ("uVersion", wintypes.UINT), ("szInfoTitle", wintypes.WCHAR * 64),
                        ("dwInfoFlags", wintypes.DWORD), ("guidItem", GUID), ("hBalloonIcon", wintypes.HICON)]
        data = NOTIFYICONDATAW()
        data.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        data.hWnd, data.uID = self.hwnd, 1
        data.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        data.uCallbackMessage, data.hIcon = CALLBACK, self._icon
        data.szTip = f"kept: {self.url}"[:127]
        done = bool(self.shell32.Shell_NotifyIconW(action, ctypes.byref(data)))
        if not done and action == NIM_ADD:
            log.warning("tray: Windows did not add the icon")
        return done

    def _menu(self) -> None:
        try:
            store_open = self.is_open()
        except Exception:  # the agent gone: shown as locked
            store_open = False
        background = self._background_on()
        menu = self.user32.CreatePopupMenu()
        for command, label, enabled, checked in menu_items(store_open, background):
            if command == 0:
                self.user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
                continue
            flags = MF_STRING | (0 if enabled else MF_GRAYED) | (MF_CHECKED if checked else 0)
            self.user32.AppendMenuW(menu, flags, command, label)
        point = wintypes.POINT()
        self.user32.GetCursorPos(ctypes.byref(point))
        self.user32.SetForegroundWindow(self.hwnd)  # else the menu stays open when clicked away from
        chosen = self.user32.TrackPopupMenu(menu, TPM_RIGHTBUTTON | TPM_RETURNCMD | TPM_NONOTIFY, point.x, point.y,
                                            0, self.hwnd, None)
        self.user32.PostMessageW(self.hwnd, WM_NULL, 0, 0)
        self.user32.DestroyMenu(menu)
        self._do(chosen, background)

    def _background_on(self) -> str | None:
        """The background work's level ("off", "low", "full"); None when there is none to set (no scheduler) or it
        cannot be read."""
        if self.background is None or self.on_background is None:
            return None
        try:
            return str(self.background())
        except Exception as e:  # the archive busy or gone: the item is left out this time
            log.warning("tray: the background setting could not be read: %s", e)
            return None

    def _do(self, command: int, background: str | None = None) -> None:
        actions = {OPEN: self.on_open, LOCK: self.on_lock, STOP: self.on_stop,
                   APP_FOLDER: self.on_app_folder, BACKUP_FOLDER: self.on_backup_folder}
        if background is not None:
            for item, level in LEVEL_ITEMS.items():  # each level's item sets it
                actions[item] = lambda level=level: self.on_background(level)
        action = actions.get(command)
        if action is None:
            return
        try:
            action()
        except Exception as e:  # a tray click never takes serve down
            log.warning("tray: %s failed: %s", {OPEN: "open", LOCK: "lock", STOP: "stop",
                                                **{c: "the background level" for c in LEVEL_ITEMS},
                                                APP_FOLDER: "the app folder",
                                                BACKUP_FOLDER: "the backup folder"}[command], e)

    def _proc(self, hwnd, message, wparam, lparam):
        if message == CALLBACK:
            event = lparam & 0xFFFF
            if event == WM_LBUTTONUP:
                self._do(OPEN)
            elif event in (WM_RBUTTONUP, WM_CONTEXTMENU):
                self._menu()
            return 0
        if message == self.taskbar_created:  # Explorer restarted: the icon is added again
            self._notify(NIM_ADD)
            return 0
        if message == WM_CLOSE:
            self.user32.DestroyWindow(hwnd)
            return 0
        if message == WM_DESTROY:
            self._notify(NIM_DELETE)
            self.user32.PostQuitMessage(0)
            return 0
        return self.user32.DefWindowProcW(hwnd, message, wparam, lparam)

    def run(self) -> None:
        """The thread's body: the window, the icon, the message loop until `stop`."""
        self.user32, self.shell32, kernel32 = self._api()
        instance = kernel32.GetModuleHandleW(None)

        class WNDCLASSW(ctypes.Structure):
            _fields_ = [("style", wintypes.UINT), ("lpfnWndProc", self.WNDPROC), ("cbClsExtra", ctypes.c_int),
                        ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HICON),
                        ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH),
                        ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR)]
        self._callback = self.WNDPROC(self._proc)  # kept: Windows calls it as long as the window lives
        window_class = WNDCLASSW(lpfnWndProc=self._callback, hInstance=instance, lpszClassName="kept-tray")
        self.user32.RegisterClassW(ctypes.byref(window_class))
        self.taskbar_created = self.user32.RegisterWindowMessageW("TaskbarCreated")
        self.hwnd = self.user32.CreateWindowExW(0, "kept-tray", "kept", 0, 0, 0, 0, 0, None, None, instance, None)
        mask = bytes(SIZE * SIZE // 8)  # the alpha of the colour bits decides what shows
        self._icon = self.user32.CreateIcon(instance, SIZE, SIZE, 1, 32, mask, pixels())
        self._notify(NIM_ADD)
        self.ready.set()
        message = wintypes.MSG()
        while self.user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
            self.user32.TranslateMessage(ctypes.byref(message))
            self.user32.DispatchMessageW(ctypes.byref(message))
        self.user32.DestroyIcon(self._icon)

    def stop(self) -> None:
        if self.hwnd:
            self.user32.PostMessageW(self.hwnd, WM_CLOSE, 0, 0)


def start(url: str, on_open, on_lock, on_stop, is_open, background=None, on_background=None,
          on_app_folder=None, on_backup_folder=None) -> Tray | None:
    """The icon on its own thread, or None where there is no tray (not Windows) or it could not be made."""
    if sys.platform != "win32":
        return None
    tray = Tray(url, on_open, on_lock, on_stop, is_open, background, on_background, on_app_folder,
                on_backup_folder)
    thread = threading.Thread(target=tray.run, name="tray", daemon=True)
    thread.start()
    if not tray.ready.wait(5):
        log.warning("tray: the icon did not appear")
        return None
    return tray
