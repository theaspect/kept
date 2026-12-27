"""What MSVC names an anonymous namespace, on this machine (D223): the compiler's files (version, SHA-256) and the
?A0x name it gives a 3-line file at fixed paths. Run here and in CI (msvc-probe.yml) and compare the two outputs.
Maps K: to a scratch folder with subst for the run; stops when K: is taken."""

import hashlib
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(os.path.abspath(__file__)).parents[1]
SOURCE = (
    "#include <typeinfo>\nnamespace { struct Hidden { virtual ~Hidden() {} }; }\n"
    "const char *name() { Hidden h; return typeid(h).raw_name(); }\n"
)
PATHS = [
    r"K:\build\llama\src\CMakeFiles\llama.dir\Unity\unity_10_cxx.cxx",  # llama.dll's: ef92aa1c here, a37a3ac7 in CI
    r"K:\probe.cpp",
    r"K:\a\b\probe.cpp",
]


def vs_env() -> dict[str, str]:
    out = subprocess.run(
        f'cmd /c "call {ROOT / "scripts" / "vsdev.cmd"} >nul && set"', capture_output=True, text=True, check=True
    ).stdout
    return dict(line.split("=", 1) for line in out.splitlines() if "=" in line)


def version(path: Path) -> str:
    command = f"(Get-Item -LiteralPath '{path}').VersionInfo.FileVersion"
    return subprocess.run(
        ["powershell", "-NoProfile", "-Command", command], capture_output=True, text=True
    ).stdout.strip()


def identity() -> str:
    """What the compiler's imports could read about the machine: its name, code pages, locales, UI language."""
    import ctypes

    kernel32 = ctypes.windll.kernel32
    computer = ctypes.create_unicode_buffer(64)
    kernel32.GetComputerNameW(computer, ctypes.byref(ctypes.c_ulong(64)))
    names = []
    for read in (kernel32.GetUserDefaultLocaleName, kernel32.GetSystemDefaultLocaleName):
        buffer = ctypes.create_unicode_buffer(85)
        read(buffer, 85)
        names.append(buffer.value)
    return (
        f"computer {computer.value}, ANSI code page {kernel32.GetACP()}, OEM {kernel32.GetOEMCP()}, "
        f"locale {names[0]} (system {names[1]}), UI language {kernel32.GetUserDefaultUILanguage():#06x}"
    )


def main() -> int:
    env = vs_env()
    env["CL"] = "/Brepro"
    cl = shutil.which("cl", path=env.get("Path") or env.get("PATH"))
    if not cl:
        print("no cl.exe after vsdev.cmd")
        return 1
    page = re.findall(r"\d+", subprocess.getoutput("chcp"))
    print(f"Windows {platform.version()}, {os.cpu_count()} processors, code page {page[-1] if page else '?'}")
    print(identity())
    print(f"compiler {cl}")
    for name in ("cl.exe", "c1.dll", "c1xx.dll", "c2.dll", "mspdbcore.dll"):
        file = Path(cl).parent / name
        if file.exists():
            print(f"  {name:14} {version(file):24} {hashlib.sha256(file.read_bytes()).hexdigest()[:16]}")
    if (
        subprocess.run(["subst"], capture_output=True, text=True).stdout.upper().startswith("K:")
        or Path("K:\\").exists()
    ):
        print("K: is taken: free it first")
        return 1
    scratch = Path(tempfile.mkdtemp(prefix="msvc-probe-"))
    subprocess.run(["subst", "K:", str(scratch)], check=True)
    try:
        for path in PATHS:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            Path(path).write_text(SOURCE, encoding="ascii")
            obj = scratch / "probe.obj"
            done = subprocess.run(
                [cl, "/nologo", "/c", "/GR", "/TP", f"/Fo{obj}", path], env=env, capture_output=True, text=True
            )
            if done.returncode:
                print(f"  {path}: cl failed: {done.stdout.strip()[:300]}")
                continue
            names = sorted(set(re.findall(rb"\?A0x[0-9a-f]{8}", obj.read_bytes())))
            print(f"  {path:66} {b' '.join(names).decode()}")
    finally:
        subprocess.run(["subst", "K:", "/D"])
        shutil.rmtree(scratch, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
