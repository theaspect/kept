"""vcpkg's ports as kept builds them, beside the overlay ports kept keeps whole (scripts/ports): each made at build
time from the pinned registry's own port with one edit, so it follows the registry when vcpkg is moved on and stops
the build when the edited line is gone."""

import shutil
from pathlib import Path

EDITS = {
    # OpenSSL writes its compiler's command line into libcrypto ("compiler: ...", OpenSSL_version): vcpkg passes the
    # full path of cl.exe, which names the Visual Studio edition and folder (Community here, Enterprise in CI). cl.exe
    # alone is the same everywhere: vcpkg builds within the toolset's environment, cl on its PATH (D223).
    "openssl": [
        (
            "windows/portfile.cmake",
            "cmake_path(NATIVE_PATH VCPKG_DETECTED_CMAKE_C_COMPILER NORMALIZE cc)\n",
            "cmake_path(NATIVE_PATH VCPKG_DETECTED_CMAKE_C_COMPILER NORMALIZE cc)\n"
            'set(cc "cl.exe")  # kept (D223): no path to the compiler in libcrypto\n',
        )
    ],
}


class Stale(Exception):
    """The registry's port no longer has the line an edit replaces."""


def make(registry_ports: Path, into: Path) -> list[str]:
    """Writes each edited port into INTO (emptied first) from REGISTRY_PORTS; returns their names."""
    shutil.rmtree(into, ignore_errors=True)
    for port, edits in EDITS.items():
        shutil.copytree(registry_ports / port, into / port)
        for name, old, new in edits:
            file = into / port / name
            text = file.read_text(encoding="utf-8")
            if text.count(old) != 1:
                raise Stale(
                    f"vcpkg's {port} port changed: {name} no longer has {old.strip()!r} (scripts/vcpkg_ports.py)"
                )
            file.write_text(text.replace(old, new), encoding="utf-8", newline="")
    return list(EDITS)
