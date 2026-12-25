"""Installing kept on this PC from the setup guide (D128, Q146, Q147): the unzipped program copied to a program folder
of the user's choice (default %LOCALAPPDATA%\\Programs\\kept), a Start-menu and a desktop shortcut to its kept.exe, and
kept started again from there. A third shortcut, in Windows' Startup folder, starts kept when the user signs in (D209). The same restart lets a fresh install move its data folder before anything is in it.

The restart: the running serve starts the new kept.exe with KEPT_AFTER (its own process id) and ends; the new one
waits for it and its key agent to be gone before it opens the data (a data move needs nothing holding it open), and
does not open another browser tab: the guide's page reloads itself once kept answers again.
"""

import functools
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from kept.core import config

AFTER_ENV = "KEPT_AFTER"
STARTUP_ARGUMENTS = "serve --no-browser"  # at sign-in: the tray icon and the background run, no browser tab (D209)
SHORTCUTS = ("start_menu", "desktop", "startup")
PROGRAM_PARTS = ("python", "app", "bin", "LICENSES")  # the folders a program folder holds, replaced whole
WAIT_SECONDS = 60.0


class InstallError(Exception):
    """Why kept cannot be installed there, in words."""


def default_folder() -> Path:
    return config._local() / "Programs" / config.APP_NAME


def shown(path: Path | str) -> str:
    """A path as the guide shows it: the profile's local folder as %LOCALAPPDATA% (shorter, and the same words for
    every user); `expand` reads it back."""
    text = str(path)
    local = os.environ.get("LOCALAPPDATA", "")
    if (
        sys.platform == "win32"
        and local
        and (text.lower() == local.lower() or text.lower().startswith(local.lower().rstrip("\\") + "\\"))
    ):
        return "%LOCALAPPDATA%" + text[len(local.rstrip("\\")) :]
    return text


def expand(text: str) -> Path:
    """A folder typed or shown in the guide: quotes dropped, %LOCALAPPDATA% and the like expanded."""
    return Path(os.path.expandvars(text.strip().strip('"')))


def possible() -> str:
    """Why installing is not offered here ("" when it is): the app on Windows only."""
    if sys.platform != "win32":
        return "only on Windows"
    if not config.INSTALLED:
        return "kept runs from its source tree here: build the app to install it"
    return ""


def _is_program(folder: Path) -> bool:
    return (folder / "kept.exe").exists() and (folder / "app").is_dir()


def check_folder(target: Path) -> str:
    """Why the program cannot go there ("" when it can)."""
    if not target.is_absolute():
        return "a full path, with its drive (C:\\Programs\\kept)"
    here, there = config.ROOT.resolve(), target.resolve()
    if there == here:
        return ""
    if there.is_relative_to(here) or here.is_relative_to(there):
        return "not inside the program's own folder, nor one holding it"
    data = config.DATA_DIR.resolve()
    if there.is_relative_to(data) or data.is_relative_to(there):
        return "not inside the data folder, nor one holding it: they stay apart (an upgrade replaces the program)"
    if there.exists() and not there.is_dir():
        return f"{there} is a file"
    if there.exists() and any(there.iterdir()) and not _is_program(there):
        return f"{there} holds other files: choose an empty or new folder, or one with kept in it"
    return ""


def copy_program(target: Path) -> None:
    """This program into `target`: an older kept there is replaced (its own settings.toml kept, as an upgrade does)."""
    problem = check_folder(target)
    if problem:
        raise InstallError(problem)
    here = config.ROOT.resolve()
    target = target.resolve()
    if target == here:
        return
    target.mkdir(parents=True, exist_ok=True)
    for name in PROGRAM_PARTS:
        if (target / name).exists():
            shutil.rmtree(target / name)
    for item in here.iterdir():
        if item.name == "settings.toml" and (target / item.name).exists():
            continue  # the user's settings beside an older kept stay
        if item.is_dir():
            shutil.copytree(item, target / item.name)
        else:
            (target / item.name).unlink(missing_ok=True)  # removed first: Windows keeps an old name's case
            shutil.copy2(item, target / item.name)


def _shell_folder(name: str) -> Path:
    """A folder of the user's profile by Windows' own name for it ("Desktop", "Programs"), wherever it was moved
    (a desktop in OneDrive, say)."""
    found = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", f"[Environment]::GetFolderPath('{name}')"],
        capture_output=True,
        text=True,
        timeout=30,
    ).stdout.strip()
    if not found:
        raise InstallError(f"Windows did not say where the {name} folder is")
    return Path(found)


@functools.lru_cache(maxsize=1)  # asked of Windows once: the guide reads the state every few seconds
def shortcut_paths() -> dict[str, Path]:
    return {
        "start_menu": _shell_folder("Programs") / "kept.lnk",
        "desktop": _shell_folder("Desktop") / "kept.lnk",
        "startup": _shell_folder("Startup") / "kept.lnk",  # Windows starts what is here when the user signs in
    }


def make_shortcut(link: Path, program: Path, arguments: str = "") -> None:
    """A shortcut at `link` to the program's kept.exe, with its icon, and the arguments given."""
    exe = program / "kept.exe"
    script = (
        "$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:KEPT_LINK); $s.TargetPath = $env:KEPT_EXE; "
        "$s.Arguments = $env:KEPT_ARGS; "
        "$s.WorkingDirectory = $env:KEPT_DIR; $s.IconLocation = $env:KEPT_EXE + ',0'; "
        "$s.Description = 'kept: your Telegram, kept on this PC'; $s.Save()"
    )
    link.parent.mkdir(parents=True, exist_ok=True)
    result = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True,
        text=True,
        timeout=60,
        env={
            **os.environ,
            "KEPT_LINK": str(link),
            "KEPT_EXE": str(exe),
            "KEPT_DIR": str(program),
            "KEPT_ARGS": arguments,
        },
    )
    if result.returncode:
        raise InstallError(f"the shortcut {link} was not made: {result.stderr.strip()[:300]}")


def shortcuts_state() -> dict[str, bool]:
    """Which shortcuts exist (to kept anywhere; Windows keeps where each points)."""
    none = dict.fromkeys(SHORTCUTS, False)
    if sys.platform != "win32":
        return none
    try:
        return {key: path.exists() for key, path in shortcut_paths().items()}
    except (InstallError, OSError, subprocess.SubprocessError):
        return none


def install(target: Path, start_menu: bool, desktop: bool, startup: bool = False) -> bool:
    """Copy the program to `target` and make the shortcuts chosen; True when kept must restart from there."""
    problem = possible()
    if problem:
        raise InstallError(problem)
    copy_program(target)
    program = target.resolve()
    links = shortcut_paths()
    for key, wanted in (("start_menu", start_menu), ("desktop", desktop), ("startup", startup)):
        if not wanted:
            links[key].unlink(missing_ok=True)  # unticked: no shortcut left from before
            continue
        make_shortcut(links[key], program, STARTUP_ARGUMENTS if key == "startup" else "")
    return program != config.ROOT.resolve()


def startup_state() -> dict[str, Any]:
    """Whether kept starts when the user signs in to Windows, and why it cannot be switched here ("" when it can)."""
    why = possible() or ("" if _is_program(config.ROOT) else "this folder does not look like kept's program folder")
    return {"possible": why, "on": shortcuts_state()["startup"]}


def set_startup(on: bool) -> bool:
    """kept started when the user signs in to Windows, or no longer (the Startup folder's shortcut, to the program
    running now, without a browser tab); whether it is on after."""
    why = startup_state()["possible"]
    if why:
        raise InstallError(why)
    link = shortcut_paths()["startup"]
    if not on:
        link.unlink(missing_ok=True)
        return link.exists()
    make_shortcut(link, config.ROOT.resolve(), STARTUP_ARGUMENTS)
    return link.exists()


def pick_folder(start: str, title: str) -> str:
    """Windows' own folder picker, in front of the browser; the folder chosen, or "" when cancelled."""
    if sys.platform != "win32":
        raise InstallError("only on Windows: type the folder instead")
    script = (
        "Add-Type -AssemblyName System.Windows.Forms; $f = New-Object System.Windows.Forms.FolderBrowserDialog; "
        "$f.Description = $env:KEPT_TITLE; $f.ShowNewFolderButton = $true; "
        "if (Test-Path -LiteralPath $env:KEPT_START) { $f.SelectedPath = $env:KEPT_START }; "
        "$o = New-Object System.Windows.Forms.Form -Property @{TopMost = $true}; "
        "if ($f.ShowDialog($o) -eq 'OK') { $f.SelectedPath }"
    )
    result = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-STA", "-Command", script],
        capture_output=True,
        text=True,
        timeout=900,
        env={**os.environ, "KEPT_START": start, "KEPT_TITLE": title},
    )
    return result.stdout.strip()


# ---------------------------------------------------------------- removing kept (D137)

REMOVE_SCRIPT = """@echo off
chcp 65001 >nul
rem kept removes itself (D137): waits for kept to end, deletes the program folder and the shortcuts (Start menu,
rem desktop, Startup), then this file.
rem Windows' find.exe by its path: another find on the PATH (Git's) would never match, and nothing would wait.
:wait
tasklist /FI "PID eq {pid}" /NH | "%SystemRoot%\\System32\\find.exe" "{pid}" >nul
if not errorlevel 1 (
  ping -n 2 127.0.0.1 >nul
  goto wait
)
set n=0
:again
rmdir /s /q "{program}" 2>nul
if not exist "{program}" goto links
set /a n+=1
if %n% geq 90 goto links
ping -n 2 127.0.0.1 >nul
goto again
:links
{links}
(goto) 2>nul & del "%~f0"
"""


def removal_state() -> dict:
    """What Remove kept would delete and what stays: the program folder and the shortcuts; the data folder stays."""
    why = possible() or ("" if _is_program(config.ROOT) else "this folder does not look like kept's program folder")
    return {
        "possible": why,
        "program": shown(config.ROOT),
        "data": shown(config.DATA_DIR),
        "shortcuts": shortcuts_state(),
    }


def removal_script(program: Path, pid: int, links: list[Path]) -> str:
    """The script that removes kept once process `pid` (serve) has ended; the program folder retried for 3 minutes
    (its jobs and key agent end with serve within seconds)."""
    for path in (program, *links):
        if any(c in str(path) for c in '%"^&|<>'):
            raise InstallError(f"{path} has a character the removal cannot handle: delete it by hand")
    lines = "\n".join(f'del /q "{link}" 2>nul' for link in links)
    return REMOVE_SCRIPT.format(pid=pid, program=program, links=lines)


def remove() -> Path:
    """Remove kept from this PC (the user's choice in Settings): checked first, then a script left in the temp folder
    deletes the program folder and the shortcuts once this process has ended. The data folder is never touched.
    The caller ends serve next. Returns the program folder."""
    why = removal_state()["possible"]
    if why:
        raise InstallError(why)
    program = config.ROOT.resolve()
    if program == config.DATA_DIR.resolve() or program.is_relative_to(config.DATA_DIR.resolve()):
        raise InstallError("the program and the data share a folder: delete the program by hand")
    links = [path for path in shortcut_paths().values() if path.exists()]
    script = Path(os.environ.get("TEMP") or config._local() / "Temp") / f"kept-remove-{os.getpid()}.cmd"
    script.write_text(removal_script(program, os.getpid(), links), encoding="utf-8")
    flags = (
        getattr(subprocess, "DETACHED_PROCESS", 0)
        | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        | getattr(subprocess, "CREATE_NO_WINDOW", 0)
    )
    subprocess.Popen(
        ["cmd", "/c", str(script)],
        creationflags=flags,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
        cwd=str(script.parent),
    )
    return program


def restart(program: Path) -> None:
    """Start the kept.exe in `program`, told to wait for this process to end (the caller ends it next)."""
    environment = {**os.environ, AFTER_ENV: str(os.getpid())}
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen(
        [str(program / "kept.exe")],
        cwd=str(program),
        env=environment,
        creationflags=flags,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
    )


def wait_for_previous() -> bool:
    """In a kept started by `restart`: wait for the previous one and its key agent to end. True when it was such a
    start (then no second browser tab: the guide's page reloads itself)."""
    previous = os.environ.pop(AFTER_ENV, "")
    if not previous.isdigit():
        return False
    deadline = time.monotonic() + WAIT_SECONDS
    from kept.core import processes

    while time.monotonic() < deadline and processes.running(int(previous)):
        time.sleep(0.25)
    while time.monotonic() < deadline and processes.agent_running():
        time.sleep(0.25)
    return True
