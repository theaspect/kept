"""Builds the kept Windows app (D074): dist/kept/ and dist/kept-<version>-<commit>-win64.zip.

    python scripts/build_app.py              build (Python fetched once, checked; launchers built with MSVC)
    python scripts/build_app.py --check      also run the test suite on the bundled Python
    python scripts/build_app.py --install    also install it to %LOCALAPPDATA%\\Programs\\kept, with a Start-menu
                                             shortcut (the program only: the data folder is never touched)

The app: python/ (python.org's embeddable Python, depbook: checked by SHA-256 and its Authenticode signature),
app/kept.zip (the program: its code compiled, with its source, and its web files; D125), bin/ (tdjson.dll and the
other native pieces, llama.cpp's tools in bin/llama/), kept.exe (double-click: serve and its tray icon) and kept.com
(`kept <command>` in a terminal). No models (D074: the app downloads them).
"""

import hashlib
import io
import json
import os
import shutil
import struct
import subprocess
import sys
import tarfile
import urllib.request
import zipfile
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(os.path.abspath(__file__)).parents[1]  # not resolve(): the build drive K: stays K: (D124)
sys.path.insert(0, str(ROOT / "src"))

from kept.core import build, config
from kept.viewer import icon

PYTHON_VERSION = "3.14.11"
PYTHON_URL = f"https://www.python.org/ftp/python/{PYTHON_VERSION}/python-{PYTHON_VERSION}-embed-amd64.zip"
PYTHON_SHA256 = "52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964"  # depbook, Q82
PYTHON_PTH = "python314._pth"
SIGNER = "Python Software Foundation"

DIST = ROOT / "dist"
ZIPS_KEPT = 2  # dist/ keeps the last two builds' zips; a release is on GitHub
APP = DIST / "kept"
# the packages app\\kept.zip carries, from where the tree has them: kept, and its platform beside it (D218: its own
# repo's, a git subtree at lib/plugpoints)
PACKAGES = {"kept": "src/kept", "plugpoints": "lib/plugpoints/src/plugpoints"}
TESTS = ("tests", "lib/plugpoints/tests")  # kept's, and its platform's
CACHE = ROOT / "third_party" / "python"
LAUNCHER = ROOT / "build" / "launcher"
SKIP_BIN = {".lib", ".exp", ".pdb", ".ilk"}
LICENSES = {
    "Python.txt": None,  # from the embeddable zip itself
    "TDLib.txt": ROOT / "third_party" / "td" / "LICENSE_1_0.txt",
    "llama.cpp.txt": ROOT / "third_party" / "llama.cpp" / "LICENSE",
    "whisper.cpp.txt": ROOT / "third_party" / "whisper.cpp" / "LICENSE",
    "OpenSSL.txt": ROOT / "third_party" / "vcpkg" / "installed" / "x64-windows" / "share" / "openssl" / "copyright",
    "zlib.txt": ROOT / "third_party" / "vcpkg" / "installed" / "x64-windows" / "share" / "zlib" / "copyright",
}
README = """{label}

kept.exe     double-click: starts kept (the viewer opens in your browser; the icon in the notification area opens it
             again, locks the secrets, stops kept)
kept.com     in a terminal: `kept telegram sync --chat ...`, `kept serve`, `kept help`
python\\      Python {PYTHON_VERSION} from python.org (embeddable package), used by kept only
app\\         kept itself: kept.zip, its code (compiled, with the source) and the viewer's files
bin\\         kept's native parts (TDLib, Windows Hello, OCR, audio, search, llama.cpp, whisper.cpp)
LICENSES\\    the licenses of what kept carries

Your data is not here: it is in %LOCALAPPDATA%\\kept unless you chose another folder (Settings, Data folder).
Upgrading kept replaces this folder only; the data is brought to the new version's formats when it starts (after a
backup), and `kept upgrade --check` says beforehand what that would do.
"""


def say(text: str) -> None:
    print(text, flush=True)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def fetch_python() -> Path:
    """The embeddable zip, downloaded once into third_party/python/ and checked by its SHA-256 every time."""
    CACHE.mkdir(parents=True, exist_ok=True)
    target = CACHE / PYTHON_URL.rsplit("/", 1)[1]
    if not target.exists():
        say(f"Downloading {PYTHON_URL}")
        partial = target.with_suffix(".part")
        with urllib.request.urlopen(PYTHON_URL, timeout=120) as response, open(partial, "wb") as out:
            shutil.copyfileobj(response, out)
        partial.replace(target)
    found = sha256(target)
    if found != PYTHON_SHA256:
        target.unlink()
        raise SystemExit(f"{target.name}: SHA-256 {found} is not the approved {PYTHON_SHA256}: removed, not used")
    say(f"Python {PYTHON_VERSION}: SHA-256 checked")
    return target


def check_signatures(folder: Path) -> None:
    """Windows' own Authenticode check of python.exe and the Python DLL: valid, and signed by the PSF."""
    files = [folder / "python.exe", folder / "pythonw.exe", folder / PYTHON_PTH.replace("._pth", ".dll")]
    script = (
        "$ErrorActionPreference='Stop'; $s = Get-AuthenticodeSignature -LiteralPath $env:KEPT_FILE; "
        "Write-Output ($s.Status.ToString() + '|' + $s.SignerCertificate.Subject)"
    )
    for file in files:
        done = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            env={
                **{k: v for k, v in os.environ.items() if k.upper() != "PSMODULEPATH"},
                "KEPT_FILE": str(file),
            },  # PowerShell 7's module path broke Windows PowerShell's own (CI)
            capture_output=True,
            text=True,
        )
        if done.returncode:
            raise SystemExit(
                f"{file.name}: Windows could not check its signature: {' '.join(done.stderr.split())[:400]}"
            )
        line = done.stdout.strip()
        status, _, subject = line.partition("|")
        if status != "Valid" or SIGNER not in subject:
            raise SystemExit(f"{file.name}: signature {status!r} by {subject!r}, not a valid {SIGNER} one: stopped")
    say(f"Python's binaries: signed by the {SIGNER} (Authenticode, valid)")


def write_icon() -> None:
    """build/launcher/kept.ico: kept's icon (viewer/icon.py, as the tray draws it) at 16, 32 and 48 pixels."""
    images = []
    for size in (16, 32, 48):
        rows = icon.pixels(size)  # its plain state: Full power, idle, unlocked (D172)
        bottom_up = b"".join(rows[(size - 1 - y) * size * 4 : (size - y) * size * 4] for y in range(size))
        mask_row = ((size + 31) // 32) * 4
        header = struct.pack("<IiiHHIIiiII", 40, size, size * 2, 1, 32, 0, 0, 0, 0, 0, 0)
        images.append((size, header + bottom_up + bytes(mask_row * size)))
    offset = 6 + 16 * len(images)
    entries, blobs = b"", b""
    for size, blob in images:
        entries += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(blob), offset + len(blobs))
        blobs += blob
    LAUNCHER.mkdir(parents=True, exist_ok=True)
    (LAUNCHER / "kept.ico").write_bytes(struct.pack("<HHH", 0, 1, len(images)) + entries + blobs)


def build_launchers() -> None:
    write_icon()
    result = subprocess.run(["cmd", "/c", str(ROOT / "scripts" / "build-launcher.cmd")], capture_output=True, text=True)
    if result.returncode:
        raise SystemExit("the launchers did not build:\n" + result.stdout[-3000:] + result.stderr[-2000:])
    say("Launchers: kept.com and kept.exe built")


def copy_tree(source: Path, target: Path, skip_suffixes=frozenset()) -> int:
    count = 0
    for item in source.rglob("*"):
        if item.is_dir() or "__pycache__" in item.parts or item.suffix in skip_suffixes or item.suffix == ".pyc":
            continue
        out = target / item.relative_to(source)
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(item, out)
        count += 1
    return count


def copy_committed(relative: str, target: Path) -> int:
    """Our own files as the commit has them (D124): from `git archive`, so line endings and contents are what any
    checkout of it gets, not what an editor left in this one. A build with uncommitted changes (marked "-dirty")
    takes the files as they are here. A folder or a single file; returns how many files."""
    dirty = subprocess.run(
        ["git", "status", "--porcelain", "--untracked-files=no"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.strip()
    source = ROOT / relative
    if dirty:
        if source.is_dir():
            return copy_tree(source, target)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        return 1
    archive = subprocess.run(
        ["git", "archive", "--format=tar", "HEAD", relative], cwd=ROOT, capture_output=True, check=True
    ).stdout
    count = 0
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        for member in tar.getmembers():
            if not member.isfile() or "__pycache__" in member.name:
                continue
            inside = Path(member.name).relative_to(relative) if source.is_dir() else Path()
            out = target / inside if source.is_dir() else target
            out.parent.mkdir(parents=True, exist_ok=True)
            stream = tar.extractfile(member)
            if stream is None:  # only links and folders have none, and only regular files come this far
                raise ValueError(f"{member.name}: no content in the archive")
            out.write_bytes(stream.read())
            count += 1
    return count


def assemble(python_zip: Path) -> None:
    if APP.exists():
        shutil.rmtree(APP)
    python = APP / "python"
    with zipfile.ZipFile(python_zip) as z:
        z.extractall(python)
    pth = python / PYTHON_PTH
    pth.write_text("python314.zip\n.\n..\\app\\kept.zip\n# no site: nothing but kept is imported\n", encoding="utf-8")
    check_signatures(python)
    made = pack_program()
    say(f"Program: app\\kept.zip, build {made['build']}")
    copied = copy_tree(config.ROOT / "build" / "bin", APP / "bin", SKIP_BIN)
    copied += copy_tree(ROOT / "build" / "llama" / "bin", APP / "bin" / "llama", SKIP_BIN)
    say(f"Native parts: {copied} files")
    for name in ("kept.com", "kept.exe"):
        shutil.copy2(LAUNCHER / name, APP / name)
    (APP / "README.txt").write_text(README.replace("{label}", f"kept {made['build']}"), encoding="utf-8")
    copy_committed("settings.example.toml", APP / "settings.example.toml")
    licenses = APP / "LICENSES"
    licenses.mkdir()
    shutil.copy2(python / "LICENSE.txt", licenses / "Python.txt")
    for name, source in LICENSES.items():
        if source is not None and source.exists():
            shutil.copy2(source, licenses / name)


def pack_program() -> dict:
    """app\\kept.zip (D125): the package as the commit has it, with build.json, compiled and zipped by the bundled
    Python itself (scripts/pack_kept.py), so the compiled code is the Python that runs it. Returns build.json."""
    staging = DIST / "kept-package"
    if staging.exists():
        shutil.rmtree(staging)
    for package, where in PACKAGES.items():
        copy_committed(where, staging / package)
    made = release_build()
    (staging / "kept" / "build.json").write_text(json.dumps(made, indent=1), encoding="utf-8")
    epoch = str(int(commit_time().timestamp()))
    result = subprocess.run(
        [
            str(APP / "python" / "python.exe"),
            "-I",
            "-X",
            "utf8",
            str(ROOT / "scripts" / "pack_kept.py"),
            str(APP / "app" / "kept.zip"),
            epoch,
            *(str(staging / package) for package in PACKAGES),
        ],
        capture_output=True,
        text=True,
    )
    shutil.rmtree(staging)
    if result.returncode:
        raise SystemExit("app\\kept.zip was not made:\n" + result.stdout[-2000:] + result.stderr[-3000:])
    say(result.stdout.strip())
    return made


def smoke(made: dict) -> None:
    """The app's Python starts kept from app\\kept.zip: the program's folder found, build.json and a web file read
    from inside the zip, a failure's traceback showing its source line. Nothing reads or writes the data folder."""
    check = (
        "import traceback, kept.core.config as c, kept.core.build as b\n"
        "assert c.ARCHIVE and c.INSTALLED and c.ARCHIVE.parent.parent == c.ROOT, (c.ARCHIVE, c.ROOT)\n"
        "assert c.package_file('viewer/web/viewer.css').read_bytes()\n"
        "try:\n"
        "    b.parse('not a version')\n"
        "except Exception:\n"
        "    assert 'raise ValueError(' in traceback.format_exc(), traceback.format_exc()  # the source line\n"
        "print(b.identity()['build'])\n"
    )
    result = subprocess.run(
        [str(APP / "python" / "python.exe"), "-X", "utf8", "-c", check], cwd=APP, capture_output=True, text=True
    )
    if result.returncode or result.stdout.strip() != made["build"]:
        raise SystemExit("the app does not start from app\\kept.zip:\n" + result.stdout[-2000:] + result.stderr[-3000:])
    say(f"Smoke check: the app's Python runs kept {made['build']} from app\\kept.zip")


def release_build() -> dict:
    """build.json for the app: pyproject.toml's version (Semantic Versioning), today, the commit, and ".dirty" when the
    tree has uncommitted changes (70-RELEASES)."""
    commit = subprocess.run(
        ["git", "rev-parse", "--short=7", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.strip()
    dirty = bool(
        subprocess.run(
            ["git", "status", "--porcelain", "--untracked-files=no"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
    )
    from kept import upgrade

    return build.for_release(build.identity()["version"], commit, dirty, commit_time().date(), upgrade.formats())


def commit_time() -> datetime:
    """When HEAD was committed (UTC): the build's only clock, so the same commit builds the same bytes (D124) whatever
    day it is built; SOURCE_DATE_EPOCH (the reproducible-builds convention) when it is set."""
    epoch = (
        os.environ.get("SOURCE_DATE_EPOCH")
        or subprocess.run(
            ["git", "log", "-1", "--format=%ct", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=True
        ).stdout
    )
    return datetime.fromtimestamp(int(epoch.strip()), UTC)


def make_zip() -> Path:
    """dist/kept-<version>-<commit>-win64.zip: the SemVer version, then the commit it was built from (its build
    metadata, which a file name on GitHub cannot spell with "+"; "-dirty" when the tree had uncommitted changes)."""
    made = release_build()
    dirty = "-dirty" if made["build"].endswith(".dirty") else ""
    target = DIST / f"kept-{made['version']}-{made['commit']}{dirty}-win64.zip"
    target.unlink(missing_ok=True)
    # The same bytes from the same commit (D124): entries in one order (their paths), each stamped with the commit's
    # time and plain attributes, not the files' own times; compiled Python left out
    stamp = max(commit_time(), datetime(1980, 1, 1, tzinfo=UTC)).timetuple()[:6]  # zip counts from 1980
    files = sorted(
        (p for p in APP.rglob("*") if p.is_file() and "__pycache__" not in p.parts),
        key=lambda p: p.relative_to(APP).as_posix(),
    )
    with zipfile.ZipFile(target, "w") as z:
        for item in files:
            info = zipfile.ZipInfo("kept/" + item.relative_to(APP).as_posix(), date_time=stamp)
            info.create_system, info.external_attr = 0, 0  # made on Windows, no attributes
            z.writestr(info, item.read_bytes(), compress_type=zipfile.ZIP_DEFLATED, compresslevel=6)
    say(f"Zip: {target} ({target.stat().st_size / 1e6:.0f} MB)")
    for old in sorted(DIST.glob("kept-*-win64.zip"), key=lambda p: p.stat().st_mtime)[:-ZIPS_KEPT]:
        old.unlink(missing_ok=True)  # the last two builds (Q273: "храним не более двух последних версий")
    return target


def run_lint() -> None:
    """CI's checks before the tests, with the same pinned tools (.venv, requirements-dev.txt): the PATH's ruff 0.16
    formatted differently from CI's 0.17.6, and 18 commits went up with CI red (2026-12-25)."""
    tools = ROOT / ".venv" / "Scripts"
    if not (tools / "ruff.exe").is_file():
        say("Lint skipped: no .venv with the pinned tools (BUILD.md); CI checks it")
        return
    for command in (
        ["ruff", "check"],
        ["ruff", "format", "--check"],
        ["ty", "check", "src", "scripts", "lib/plugpoints/src"],
    ):
        result = subprocess.run(
            [str(tools / f"{command[0]}.exe"), *command[1:]],
            cwd=ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if result.returncode:
            say("\n".join((result.stdout + result.stderr).strip().splitlines()[-30:]))
            raise SystemExit(f"{' '.join(command)} failed: CI would fail too")
    say("Lint: ruff and ty as CI runs them, clean")


def run_tests() -> None:
    for folder in TESTS:
        say(f"Testing {folder} on the bundled Python {PYTHON_VERSION}...")
        result = subprocess.run(
            [str(APP / "python" / "python.exe"), "-X", "utf8", "-m", "unittest", "discover", "-s", folder],
            cwd=ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        tail = (result.stdout + result.stderr).strip().splitlines()[-30:]
        say("\n".join(tail))
        if result.returncode:
            raise SystemExit(f"{folder} failed on the bundled Python")


def running_from(folder: Path) -> list[str]:
    """The programs running from `folder` ("llama-server.exe (process 123)"): Windows will not let their files be
    removed, and an install that stopped half way left kept without its Python (2026-12-21)."""
    if sys.platform != "win32":
        return []
    script = (
        "Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath -and $_.ExecutablePath.StartsWith("
        f"'{folder}\\', 'OrdinalIgnoreCase') }} | ForEach-Object {{ \"$($_.Name) (process $($_.ProcessId))\" }}"
    )
    found = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    return [line.strip() for line in found.stdout.splitlines() if line.strip()]


def install() -> Path:
    """The program into %LOCALAPPDATA%\\Programs\\kept (replaced whole); a Start-menu shortcut to kept.exe."""
    from kept.keys import agent

    if agent.client("install") is not None:
        raise SystemExit("kept (serve) is running: stop it from its tray icon first")
    target = Path(os.environ["LOCALAPPDATA"]) / "Programs" / "kept"
    if target.exists() and (running := running_from(target)):
        raise SystemExit(
            f"still running from {target}: {', '.join(running)}; nothing was changed. Stop kept (its tray "
            f"icon, or `kept stop`), or end these in Task Manager, then install again"
        )
    if target.exists():
        for name in ("python", "app", "bin", "LICENSES"):
            shutil.rmtree(target / name, ignore_errors=False) if (target / name).exists() else None
        for name in ("kept.exe", "kept.com"):  # removed, not overwritten: Windows keeps an old name's case (Kept.exe)
            (target / name).unlink(missing_ok=True)
    copy_tree(APP, target)
    menu = Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "kept.lnk"
    script = (
        "$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:KEPT_LINK); $s.TargetPath = $env:KEPT_EXE; "
        "$s.WorkingDirectory = $env:KEPT_DIR; $s.IconLocation = $env:KEPT_EXE + ',0'; $s.Description = 'kept'; "
        "$s.Save()"
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
        check=True,
        capture_output=True,
        env={**os.environ, "KEPT_LINK": str(menu), "KEPT_EXE": str(target / "kept.exe"), "KEPT_DIR": str(target)},
    )
    say(f"Installed: {target} (Start menu: kept)")
    return target


def main(argv: list[str]) -> int:
    for stream in (sys.stdout, sys.stderr):  # UTF-8 whatever the console: GitHub's is cp1252, and a test's "⚙" ended
        if isinstance(stream, io.TextIOWrapper):  # the build there before its result was said (2026-12-21)
            stream.reconfigure(encoding="utf-8", errors="replace")
    python_zip = fetch_python()
    build_launchers()
    assemble(python_zip)
    smoke(release_build())
    if "--check" in argv:
        run_lint()
        run_tests()
    make_zip()
    if "--install" in argv:
        install()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
