"""app\\kept.zip (D125): kept's packages (kept, and plugpoints beside it: D218), compiled and zipped. build_app.py
runs it on the app's own Python, so the compiled files are that Python's.

    python pack_kept.py TARGET_ZIP EPOCH PACKAGE_DIR...

Every .py goes in with its .pyc beside it, where Python's zipimport looks (it never writes one to a zip):
- the compiled code, so nothing is compiled again at each start;
- the source, so a traceback shows the line that failed and anyone can read what runs (Q144).
The .pyc is "unchecked-hash" (PEP 552): it carries no timestamp, and zipimport loads it without comparing it to the
source. The other files (the viewer's web files, build.json) go in as they are. Entries are sorted and each is stamped
with EPOCH (the commit's time), so the same package makes the same bytes (D124). Standard library only.
"""

import importlib.util
import marshal
import sys
import zipfile
from datetime import UTC, datetime
from pathlib import Path

UNCHECKED_HASH = (0b01).to_bytes(4, "little")  # PEP 552 flags: hash-based, the source not checked
ZIP_EPOCH = 315532800  # 1980-01-01: a zip's dates start there


def compiled(source: bytes, name: str) -> bytes:
    """A .pyc of `source` for this Python: the magic number, the flags, the source's hash, the marshalled code. Its
    file name is the one inside the zip (kept/core/config.py), the same wherever the app is installed."""
    code = compile(source, name, "exec", dont_inherit=True)
    return importlib.util.MAGIC_NUMBER + UNCHECKED_HASH + importlib.util.source_hash(source) + marshal.dumps(code)


def entries(package: Path) -> list[tuple[str, bytes]]:
    """(name inside the zip, contents), sorted by name: each file of `package`, and each .py's .pyc."""
    found = []
    for path in package.rglob("*"):
        if not path.is_file() or "__pycache__" in path.parts or path.suffix == ".pyc":
            continue
        name = f"{package.name}/{path.relative_to(package).as_posix()}"
        data = path.read_bytes()
        found.append((name, data))
        if path.suffix == ".py":
            found.append((name + "c", compiled(data, name)))
    return sorted(found)


def pack(packages: list[Path], target: Path, epoch: int) -> int:
    """The `packages` (folders named kept, plugpoints) into `target`, each at the zip's top; returns how many of their
    own files went in."""
    stamp = datetime.fromtimestamp(max(epoch, ZIP_EPOCH), UTC).timetuple()[:6]
    files = sorted(entry for package in packages for entry in entries(package))
    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(target, "w") as z:
        for name, data in files:
            info = zipfile.ZipInfo(name, date_time=stamp)
            info.create_system, info.external_attr = 0, 0  # made on Windows, no attributes
            z.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=6)
    return sum(not name.endswith(".pyc") for name, _ in files)


def main(argv: list[str]) -> int:
    if len(argv) < 3:
        print(__doc__)
        return 2
    target, epoch, packages = Path(argv[0]), int(argv[1]), [Path(a) for a in argv[2:]]
    count = pack(packages, target, epoch)
    print(f"{target.name}: {count} files and their compiled code, for Python {sys.version.split()[0]}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
