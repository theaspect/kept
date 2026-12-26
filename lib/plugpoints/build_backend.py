"""plugpoints' build, with the standard library alone: the PEP 517 backend pip and `python -m build` call (named
in-tree by pyproject.toml, so building downloads nothing), and a script.

    python build_backend.py [--out DIST]     # the sdist and the wheel into DIST (default: dist)

The wheel holds src/plugpoints and its core metadata (2.4, from pyproject.toml's [project]); the sdist holds what it
takes to build the wheel again. Entries are sorted and stamped with SOURCE_DATE_EPOCH (else 1980-01-01), so the same
tree makes the same bytes.
"""

import base64
import gzip
import hashlib
import io
import os
import re
import sys
import tarfile
import time
import tomllib
import zipfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
SDIST_FILES = ("pyproject.toml", "build_backend.py", "README.md", "LICENSE")
SDIST_FOLDERS = ("src", "tests")
ZIP_EPOCH = 315532800  # 1980-01-01: a zip's dates start there
README_TYPES = {".md": "text/markdown", ".rst": "text/x-rst"}


def project() -> dict[str, Any]:
    """pyproject.toml's [project] table."""
    return tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]


def normalized(name: str) -> str:
    """The name as wheel and sdist file names spell it (PEP 625, the binary distribution format): `my-pkg` -> `my_pkg`."""
    return re.sub(r"[-_.]+", "_", name).lower()


def epoch() -> int:
    return max(int(os.environ.get("SOURCE_DATE_EPOCH", "0") or 0), ZIP_EPOCH)


def metadata(p: dict[str, Any]) -> str:
    """The core metadata (version 2.4) of [project]: the fields this project uses."""
    lines = ["Metadata-Version: 2.4", f"Name: {p['name']}", f"Version: {p['version']}"]
    if "description" in p:
        lines.append(f"Summary: {p['description']}")
    if p.get("keywords"):
        lines.append(f"Keywords: {','.join(p['keywords'])}")
    for author in p.get("authors", []):
        if "email" in author:
            lines.append(f"Author-email: {author.get('name', '')} <{author['email']}>".replace(": <", ": ", 1))
        else:
            lines.append(f"Author: {author['name']}")
    if isinstance(p.get("license"), str):
        lines.append(f"License-Expression: {p['license']}")
    lines += [f"License-File: {name}" for name in p.get("license-files", [])]
    lines += [f"Classifier: {c}" for c in p.get("classifiers", [])]
    if "requires-python" in p:
        lines.append(f"Requires-Python: {p['requires-python']}")
    lines += [f"Requires-Dist: {d}" for d in p.get("dependencies", [])]
    lines += [f"Project-URL: {label}, {url}" for label, url in p.get("urls", {}).items()]
    readme = p.get("readme")
    if not isinstance(readme, str):
        return "\n".join(lines) + "\n"
    lines.append(f"Description-Content-Type: {README_TYPES.get(Path(readme).suffix, 'text/plain')}")
    return "\n".join(lines) + "\n\n" + (ROOT / readme).read_text(encoding="utf-8")


def tree(folder: Path) -> list[Path]:
    """The files under a folder, sorted, without compiled leftovers."""
    return sorted(
        path
        for path in folder.rglob("*")
        if path.is_file() and "__pycache__" not in path.parts and path.suffix not in (".pyc", ".pyo")
    )


def record_line(name: str, data: bytes) -> str:
    digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
    return f"{name},sha256={digest},{len(data)}\n"


def write_wheel(directory: str, files: list[tuple[str, bytes]]) -> str:
    """A wheel of `files` (name inside it, contents) with its .dist-info; returns its file name."""
    p = project()
    name, version = normalized(p["name"]), p["version"]
    info = f"{name}-{version}.dist-info"
    wheel = "Wheel-Version: 1.0\nGenerator: plugpoints build_backend\nRoot-Is-Purelib: true\nTag: py3-none-any\n"
    entries = sorted(files) + [
        (f"{info}/METADATA", metadata(p).encode()),
        (f"{info}/WHEEL", wheel.encode()),
        *((f"{info}/licenses/{lic}", (ROOT / lic).read_bytes()) for lic in p.get("license-files", [])),
    ]
    record = "".join(record_line(n, d) for n, d in entries) + f"{info}/RECORD,,\n"
    entries.append((f"{info}/RECORD", record.encode()))
    target = Path(directory) / f"{name}-{version}-py3-none-any.whl"
    target.parent.mkdir(parents=True, exist_ok=True)
    stamp = time.gmtime(epoch())[:6]
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        for entry, data in entries:
            item = zipfile.ZipInfo(entry, date_time=stamp)
            item.external_attr = 0o644 << 16
            z.writestr(item, data, compress_type=zipfile.ZIP_DEFLATED)
    return target.name


# ---------------------------------------------------------------- PEP 517 and PEP 660
def get_requires_for_build_wheel(config_settings: dict | None = None) -> list[str]:
    return []


def get_requires_for_build_sdist(config_settings: dict | None = None) -> list[str]:
    return []


def get_requires_for_build_editable(config_settings: dict | None = None) -> list[str]:
    return []


def build_wheel(
    wheel_directory: str, config_settings: dict | None = None, metadata_directory: str | None = None
) -> str:
    """The wheel: the package's files, as src/ holds them."""
    src = ROOT / "src"
    package = src / normalized(project()["name"])
    return write_wheel(
        wheel_directory, [(path.relative_to(src).as_posix(), path.read_bytes()) for path in tree(package)]
    )


def build_editable(
    wheel_directory: str, config_settings: dict | None = None, metadata_directory: str | None = None
) -> str:
    """An editable wheel (`pip install -e .`): a .pth file putting this tree's src/ on the path."""
    name = normalized(project()["name"])
    return write_wheel(wheel_directory, [(f"_{name}_editable.pth", f"{ROOT / 'src'}\n".encode())])


def build_sdist(sdist_directory: str, config_settings: dict | None = None) -> str:
    """The sdist: PKG-INFO, the build's own files, src/ and tests/."""
    p = project()
    base = f"{normalized(p['name'])}-{p['version']}"
    files = [(n, (ROOT / n).read_bytes()) for n in SDIST_FILES]
    files += [(path.relative_to(ROOT).as_posix(), path.read_bytes()) for f in SDIST_FOLDERS for path in tree(ROOT / f)]
    files.append(("PKG-INFO", metadata(p).encode()))
    target = Path(sdist_directory) / f"{base}.tar.gz"
    target.parent.mkdir(parents=True, exist_ok=True)
    with (
        open(target, "wb") as raw,
        gzip.GzipFile(fileobj=raw, mode="wb", mtime=epoch(), filename="") as zipped,
        tarfile.open(fileobj=zipped, mode="w", format=tarfile.PAX_FORMAT) as tar,
    ):
        for name, data in sorted(files):
            item = tarfile.TarInfo(f"{base}/{name}")
            item.size, item.mtime, item.mode = len(data), epoch(), 0o644
            tar.addfile(item, io.BytesIO(data))
    return target.name


def main(argv: list[str]) -> int:
    out = argv[argv.index("--out") + 1] if "--out" in argv else str(ROOT / "dist")
    for made in (build_sdist(out), build_wheel(out)):
        print(Path(out) / made)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
