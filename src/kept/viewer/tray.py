"""The notification-area icon of `kept serve` on Windows (D073): left click opens the viewer; right click gives
the viewer, the app's and the backup folder, the background work's level (Off, Low or Full power: D106, D132),
locking or unlocking the secret store and stopping serve; above Stop serve, the items the modules provide
(`registry.TrayItem`, D210: Start with Windows), which the tray draws without knowing them. The icon says the level, whether a job runs and whether
the store is locked (icon.py, D172; the tab's icon is the same), its tooltip the same in words. Windows' own
Shell_NotifyIcon through ctypes, on a thread of its own with a hidden window; no dependency. The icon comes back
when Explorer restarts. Elsewhere (Linux, Docker) there is no tray: `start` returns None.
"""

import ctypes
import logging
import sys
import threading
from collections.abc import Callable
from ctypes import wintypes
from typing import TYPE_CHECKING

from kept.core import registry
from kept.viewer import icon

if TYPE_CHECKING:  # the registry is loaded when the menu first opens
    from kept.core import registry

log = logging.getLogger("kept.tray")
# its point (D210, D218): the modules' items in the menu, above Stop serve, in the build's order
TRAY = registry.declare(registry.Point("kept.tray", registry.TrayItem))

OPEN, LOCK, STOP, UNLOCK, APP_FOLDER, BACKUP_FOLDER, LOG = 1, 2, 3, 4, 5, 6, 11  # 7-10: the levels, a heading
LEVEL_ITEMS = {7: "off", 8: "low", 9: "full"}  # the background work's levels, one menu item each (D132)
LEVEL_LABELS = {"off": "Off: pause everything", "low": "Low power", "full": "Full power"}
HEADING = 10  # "Background work:", greyed
PROVIDED = 100  # the modules' items: 100, 101... in the order given
CALLBACK = 0x8000 + 1  # WM_APP + 1: what the icon sends its window
WM_DESTROY, WM_CLOSE, WM_NULL, WM_COMMAND, WM_TIMER = 0x0002, 0x0010, 0x0000, 0x0111, 0x0113
WM_LBUTTONUP, WM_RBUTTONUP, WM_CONTEXTMENU = 0x0202, 0x0205, 0x007B
NIM_ADD, NIM_MODIFY, NIM_DELETE = 0, 1, 2
NIF_MESSAGE, NIF_ICON, NIF_TIP = 1, 2, 4
MF_STRING, MF_SEPARATOR, MF_GRAYED, MF_CHECKED = 0x0, 0x800, 0x1, 0x8
TPM_RIGHTBUTTON, TPM_RETURNCMD, TPM_NONOTIFY = 0x2, 0x100, 0x80
SIZE = 32
LOOK_MS = 3000  # how often the icon looks at what it shows (the level, a job running, the padlock)
LOCKED_HINT = ": Telegram waits. Right-click to unlock"


def menu_items(
    store_open: bool, background: str | None = None, provided: list[tuple[str, bool]] | None = None
) -> list[tuple[int, str, bool, bool]]:
    """(command, label, enabled, checked) of the right-click menu, 0 for a separator; the background work's three
    levels, the one in force ticked, only when serve runs its scheduler (`background` is the level, not None); the
    modules' items shown now, (label, ticked) each, above Stop serve (`shown`)."""
    items = [
        (OPEN, "Open the viewer", True, False),
        (APP_FOLDER, "Open the app folder", True, False),
        (BACKUP_FOLDER, "Open the backup folder", True, False),
        (LOG, "Open the log", True, False),
        (0, "", False, False),
    ]
    if background is not None:
        items.append((HEADING, "Background work:", False, False))
        items += [
            (command, "    " + LEVEL_LABELS[level], True, background == level) for command, level in LEVEL_ITEMS.items()
        ]
        items.append((0, "", False, False))
    return items + [
        (LOCK, "Lock the secret store", True, False)
        if store_open
        else (UNLOCK, "🔒 Unlock the secret store…", True, False),
        (0, "", False, False),
        *((PROVIDED + i, label, True, ticked) for i, (label, ticked) in enumerate(provided or [])),
        (STOP, "Stop serve", True, False),
    ]


def shown(items: "list[registry.TrayItem]") -> "list[tuple[registry.TrayItem, bool]]":
    """The modules' items to show now, each with whether it is ticked: an item whose `ticked` says None, or fails,
    is left out this time."""
    found = []
    for item in items:
        try:
            ticked = item.ticked() if item.ticked is not None else False
        except Exception as e:  # what it reads is busy or gone: left out, the menu still opens
            log.warning("tray: %s could not be read: %s", item.label, e)
            continue
        if ticked is not None:
            found.append((item, bool(ticked)))
    return found


class Tray:
    """The icon and its window, run by `start` on a thread; `stop` removes it."""

    def __init__(
        self,
        url: str,
        on_open: Callable[[], object],
        on_lock: Callable[[], object],
        on_stop: Callable[[], object],
        is_open: Callable[[], bool],
        background: Callable[[], str] | None = None,
        on_background: Callable[[str], object] | None = None,
        on_app_folder: Callable[[], object] | None = None,
        on_backup_folder: Callable[[], object] | None = None,
        on_log: Callable[[], object] | None = None,
        on_unlock: Callable[[], object] | None = None,
        state: Callable[[], icon.State] | None = None,
    ) -> None:
        self.url, self.on_open, self.on_lock, self.on_stop, self.is_open = url, on_open, on_lock, on_stop, is_open
        self.on_unlock = on_unlock
        self.on_app_folder, self.on_backup_folder, self.on_log = on_app_folder, on_backup_folder, on_log
        self.background, self.on_background = background, on_background  # its level; set it (D106, D132)
        self.hwnd = None
        self.ready = threading.Event()
        self._icon = None
        self.state = state  # what the icon shows (D172); None: only the padlock, from is_open
        self._icons: dict[icon.State, int] = {}  # each state shown so far -> its icon (made when first needed)
        self.shown = icon.State()

    # ---- the Win32 side
    def _api(self) -> tuple[ctypes.WinDLL, ctypes.WinDLL, ctypes.WinDLL]:
        user32, shell32, kernel32 = ctypes.WinDLL("user32"), ctypes.WinDLL("shell32"), ctypes.WinDLL("kernel32")
        lresult, wparam, lparam = ctypes.c_ssize_t, ctypes.c_size_t, ctypes.c_ssize_t
        self.WNDPROC = ctypes.WINFUNCTYPE(lresult, wintypes.HWND, wintypes.UINT, wparam, lparam)
        user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wparam, lparam]
        user32.DefWindowProcW.restype = lresult
        user32.CreateWindowExW.argtypes = [
            wintypes.DWORD,
            wintypes.LPCWSTR,
            wintypes.LPCWSTR,
            wintypes.DWORD,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.HWND,
            wintypes.HMENU,
            wintypes.HINSTANCE,
            wintypes.LPVOID,
        ]
        user32.CreateWindowExW.restype = wintypes.HWND
        user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wparam, lparam]
        user32.TrackPopupMenu.argtypes = [
            wintypes.HMENU,
            wintypes.UINT,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.HWND,
            wintypes.LPVOID,
        ]
        user32.CreateIcon.argtypes = [
            wintypes.HINSTANCE,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_ubyte,
            ctypes.c_ubyte,
            ctypes.c_char_p,
            ctypes.c_char_p,
        ]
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
            _fields_ = [
                ("cbSize", wintypes.DWORD),
                ("hWnd", wintypes.HWND),
                ("uID", wintypes.UINT),
                ("uFlags", wintypes.UINT),
                ("uCallbackMessage", wintypes.UINT),
                ("hIcon", wintypes.HICON),
                ("szTip", wintypes.WCHAR * 128),
                ("dwState", wintypes.DWORD),
                ("dwStateMask", wintypes.DWORD),
                ("szInfo", wintypes.WCHAR * 256),
                ("uVersion", wintypes.UINT),
                ("szInfoTitle", wintypes.WCHAR * 64),
                ("dwInfoFlags", wintypes.DWORD),
                ("guidItem", GUID),
                ("hBalloonIcon", wintypes.HICON),
            ]

        data = NOTIFYICONDATAW()
        data.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        data.hWnd, data.uID = self.hwnd, 1
        data.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        data.uCallbackMessage, data.hIcon = CALLBACK, self._icon
        data.szTip = (self.shown.words() + (LOCKED_HINT if self.shown.locked else ""))[:127]
        done = bool(self.shell32.Shell_NotifyIconW(action, ctypes.byref(data)))
        if not done and action == NIM_ADD:
            log.warning("tray: Windows did not add the icon")
        return done

    def _store_open(self) -> bool:
        try:
            return bool(self.is_open())
        except Exception:  # the agent gone: shown as locked
            return False

    def _now(self) -> icon.State:
        """What the icon shows now; the store as is_open says when there is no `state` (or it failed)."""
        if self.state is not None:
            try:
                return self.state()
            except Exception as e:  # the archive busy: the padlock at least
                log.debug("tray: the state could not be read: %s", e)
        return icon.State(locked=not self._store_open())

    def _picture(self, state: icon.State) -> int:
        if state not in self._icons:
            mask = bytes(SIZE * SIZE // 8)  # the alpha of the colour bits decides what shows
            self._icons[state] = self.user32.CreateIcon(
                self.instance, SIZE, SIZE, 1, 32, mask, icon.pixels(SIZE, state)
            )
        return self._icons[state]

    def _look(self) -> None:
        """The icon follows what it shows: the level, a job starting or ending, the store locked or unlocked (from
        here, the viewer or its idle hours)."""
        state = self._now()
        if state == self.shown:
            return
        self.shown, self._icon = state, self._picture(state)
        self._notify(NIM_MODIFY)

    def _menu(self) -> None:
        store_open = self._store_open()
        background = self._background_on()
        provided = shown(self._provided())
        menu = self.user32.CreatePopupMenu()
        for command, label, enabled, checked in menu_items(store_open, background, [(i.label, t) for i, t in provided]):
            if command == 0:
                self.user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
                continue
            flags = MF_STRING | (0 if enabled else MF_GRAYED) | (MF_CHECKED if checked else 0)
            self.user32.AppendMenuW(menu, flags, command, label)
        point = wintypes.POINT()
        self.user32.GetCursorPos(ctypes.byref(point))
        self.user32.SetForegroundWindow(self.hwnd)  # else the menu stays open when clicked away from
        chosen = self.user32.TrackPopupMenu(
            menu, TPM_RIGHTBUTTON | TPM_RETURNCMD | TPM_NONOTIFY, point.x, point.y, 0, self.hwnd, None
        )
        self.user32.PostMessageW(self.hwnd, WM_NULL, 0, 0)
        self.user32.DestroyMenu(menu)
        self._do(chosen, background, [item for item, _ in provided])

    def _provided(self) -> "list[registry.TrayItem]":
        """The modules' tray items (D210); none when the registry cannot be read."""
        try:
            return registry.contributions(TRAY)
        except Exception as e:  # a module failing to load never keeps the menu from opening
            log.warning("tray: the modules' items could not be read: %s", e)
            return []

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

    def _do(
        self, command: int, background: str | None = None, provided: "list[registry.TrayItem] | None" = None
    ) -> None:
        actions = {
            OPEN: self.on_open,
            LOCK: self.on_lock,
            STOP: self.on_stop,
            UNLOCK: self.on_unlock,
            APP_FOLDER: self.on_app_folder,
            BACKUP_FOLDER: self.on_backup_folder,
            LOG: self.on_log,
        }
        names = {}
        for i, item in enumerate(provided or []):  # the modules' items, as shown
            actions[PROVIDED + i], names[PROVIDED + i] = item.choose, item.label
        on_background = self.on_background
        if background is not None and on_background is not None:
            for item, level in LEVEL_ITEMS.items():  # each level's item sets it
                actions[item] = lambda level=level: on_background(level)
        action = actions.get(command)
        if action is None:
            return
        try:
            action()
        except Exception as e:  # a tray click never takes serve down
            log.warning(
                "tray: %s failed: %s",
                {
                    OPEN: "open",
                    LOCK: "lock",
                    STOP: "stop",
                    UNLOCK: "unlock",
                    **{c: "the background level" for c in LEVEL_ITEMS},
                    APP_FOLDER: "the app folder",
                    BACKUP_FOLDER: "the backup folder",
                    LOG: "the log",
                    **names,
                }[command],
                e,
            )

    def _proc(self, hwnd: int | None, message: int, wparam: int, lparam: int) -> int:
        if message == CALLBACK:
            event = lparam & 0xFFFF
            if event == WM_LBUTTONUP:
                self._do(OPEN)
            elif event in (WM_RBUTTONUP, WM_CONTEXTMENU):
                self._menu()
            return 0
        if message == WM_TIMER:
            self._look()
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
        self.instance = instance = kernel32.GetModuleHandleW(None)

        class WNDCLASSW(ctypes.Structure):
            _fields_ = [
                ("style", wintypes.UINT),
                ("lpfnWndProc", self.WNDPROC),
                ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int),
                ("hInstance", wintypes.HINSTANCE),
                ("hIcon", wintypes.HICON),
                ("hCursor", wintypes.HANDLE),
                ("hbrBackground", wintypes.HBRUSH),
                ("lpszMenuName", wintypes.LPCWSTR),
                ("lpszClassName", wintypes.LPCWSTR),
            ]

        self._callback = self.WNDPROC(self._proc)  # kept: Windows calls it as long as the window lives
        window_class = WNDCLASSW(lpfnWndProc=self._callback, hInstance=instance, lpszClassName="kept-tray")
        self.user32.RegisterClassW(ctypes.byref(window_class))
        self.taskbar_created = self.user32.RegisterWindowMessageW("TaskbarCreated")
        self.hwnd = self.user32.CreateWindowExW(0, "kept-tray", "kept", 0, 0, 0, 0, 0, None, None, instance, None)
        self.shown = self._now()
        self._icon = self._picture(self.shown)
        self._notify(NIM_ADD)
        self.user32.SetTimer(self.hwnd, 1, LOOK_MS, None)
        self.ready.set()
        message = wintypes.MSG()
        while self.user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
            self.user32.TranslateMessage(ctypes.byref(message))
            self.user32.DispatchMessageW(ctypes.byref(message))
        for handle in self._icons.values():
            self.user32.DestroyIcon(handle)

    def stop(self) -> None:
        if self.hwnd:
            self.user32.PostMessageW(self.hwnd, WM_CLOSE, 0, 0)


def start(
    url: str,
    on_open: Callable[[], object],
    on_lock: Callable[[], object],
    on_stop: Callable[[], object],
    is_open: Callable[[], bool],
    background: Callable[[], str] | None = None,
    on_background: Callable[[str], object] | None = None,
    on_app_folder: Callable[[], object] | None = None,
    on_backup_folder: Callable[[], object] | None = None,
    on_unlock: Callable[[], object] | None = None,
    state: Callable[[], icon.State] | None = None,
    on_log: Callable[[], object] | None = None,
) -> Tray | None:
    """The icon on its own thread, or None where there is no tray (not Windows) or it could not be made."""
    if sys.platform != "win32":
        return None
    tray = Tray(
        url,
        on_open,
        on_lock,
        on_stop,
        is_open,
        background=background,
        on_background=on_background,
        on_app_folder=on_app_folder,
        on_backup_folder=on_backup_folder,
        on_log=on_log,
        on_unlock=on_unlock,
        state=state,
    )
    thread = threading.Thread(target=tray.run, name="tray", daemon=True)
    thread.start()
    if not tray.ready.wait(5):
        log.warning("tray: the icon did not appear")
        return None
    return tray
