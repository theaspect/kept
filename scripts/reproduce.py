"""Builds a published version again from its tag, from nothing, and compares the zip with the release's (D124).

    python scripts/reproduce.py v1.0.0                      the release's SHA-256 (from its description on GitHub)
    python scripts/reproduce.py v1.0.0 --expect SHA256      a hash given by hand
    python scripts/reproduce.py HEAD --against dist\\kept-1.0.0-abc1234-win64.zip   a zip built here, file by file
    --sources PATH      take the pinned third-party sources from a checkout that has them (no download): the
                        submodules by their commits, the files build.py checks by SHA-256, vcpkg's source archives
    --keep              keep the folder it built in

The tag is checked out into a new folder beside this checkout (kept-reproduce-<ref>), and built there as any build
is: scripts/build.py, every part from its pinned sources, on drive K:, vcpkg's binary cache off, every test run. The
same bytes need the same toolchain: Visual Studio 2022 (MSVC, the Windows SDK, CMake and Ninja of its install).
Exit code 0: the same SHA-256; 1: a different one (the files that differ are listed when a zip is given); 2: it did
not build.
"""

import hashlib
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(os.path.abspath(__file__)).parents[1]
SUBMODULES = ("third_party/td", "third_party/vcpkg", "third_party/whisper.cpp", "third_party/llama.cpp")
PINNED_FILES = ("third_party/vec1", "third_party/python", "third_party/vcpkg/vcpkg.exe", "third_party/vcpkg/downloads")


def say(text: str) -> None:
    print(text, flush=True)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def git(*args: str, cwd: Path) -> str:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()


def option(argv: list[str], name: str) -> str | None:
    return argv[argv.index(name) + 1] if name in argv and argv.index(name) + 1 < len(argv) else None


def checkout(ref: str, folder: Path, sources: Path | None) -> None:
    """A new clone of this repository at `ref`, its submodules at their recorded commits."""
    say(f"Checking out {ref} into {folder}...")
    git("clone", "--quiet", "--no-checkout", str(ROOT), str(folder), cwd=ROOT.parent)
    git("checkout", "--quiet", "--detach", ref, cwd=folder)
    if sources is None:
        return  # build.py fetches the submodules itself, each checked against its recorded commit
    git("submodule", "init", *SUBMODULES, cwd=folder)
    for name in SUBMODULES:  # the same commits, read from the checkout that has them
        git("config", f"submodule.{name}.url", str(sources / name), cwd=folder)
    git("-c", "protocol.file.allow=always", "submodule", "update", "--quiet", *SUBMODULES, cwd=folder)
    for relative in PINNED_FILES:  # checked again by the build (SHA-256, vcpkg's SHA-512): a copy saves the download
        found, target = sources / relative, folder / relative
        if found.is_dir():
            shutil.copytree(found, target, dirs_exist_ok=True)
        elif found.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(found, target)


def published_hash(ref: str) -> str | None:
    """The SHA-256 a release's description carries (publish.py writes it), asked of GitHub."""
    sys.path.insert(0, str(ROOT / "scripts"))
    sys.path.insert(0, str(ROOT / "src"))
    import publish

    done = subprocess.run(
        ["gh", "release", "view", ref, "--repo", publish.updates.REPOSITORY, "--json", "body", "--jq", ".body"],
        capture_output=True,
        text=True,
    )
    if done.returncode or "SHA-256: `" not in done.stdout:
        return None
    return publish.digest_of(done.stdout)


def differences(made: Path, other: Path) -> list[str]:
    """The entries of two zips that differ: their names, and whether one side lacks them."""

    def entries(path: Path) -> dict[str, tuple[int, str]]:
        with zipfile.ZipFile(path) as z:
            return {i.filename: (i.CRC, f"{i.date_time}") for i in z.infolist()}

    a, b = entries(made), entries(other)
    out = [f"only in the new build: {n}" for n in sorted(a.keys() - b.keys())]
    out += [f"only in {other.name}: {n}" for n in sorted(b.keys() - a.keys())]
    out += [f"differs: {n}" for n in sorted(a.keys() & b.keys()) if a[n] != b[n]]
    return out


def main(argv: list[str]) -> int:
    words = [w for w in argv if not w.startswith("--")]
    if not words:
        print(__doc__)
        return 2
    ref = words[0]
    against = Path(option(argv, "--against")) if option(argv, "--against") else None
    sources = Path(option(argv, "--sources")).resolve() if option(argv, "--sources") else None
    expected = option(argv, "--expect") or (sha256(against) if against else published_hash(ref))
    if expected is None:
        say(f"Nothing to compare with: {ref} has no published SHA-256; give --expect or --against")
        return 2
    folder = ROOT.parent / f"kept-reproduce-{ref.replace('/', '-')}"
    if folder.exists():
        say(f"{folder} exists: remove it first (a build from nothing needs a new folder)")
        return 2
    try:
        try:
            checkout(ref, folder, sources)
        except subprocess.CalledProcessError as e:
            say(f"The checkout failed: {' '.join(e.cmd[:4])}: {(e.stderr or '').strip()[-400:]}")
            return 2
        env = {**os.environ, "VCPKG_BINARY_SOURCES": "clear"}  # every vcpkg package built, none taken from a cache
        env.pop("SOURCE_DATE_EPOCH", None)  # the commit's own time, as the release had
        say("Building from nothing (hours: every part, then every test)...")
        if subprocess.run([sys.executable, str(folder / "scripts" / "build.py")], cwd=folder, env=env).returncode:
            say("It did not build (above).")
            return 2
        zips = sorted((folder / "dist").glob("kept-*-win64.zip"))
        if len(zips) != 1:
            say(f"Expected one zip in {folder / 'dist'}, found {len(zips)}")
            return 2
        made = sha256(zips[0])
        if made == expected:
            say(f"Reproduced: {zips[0].name} has the expected SHA-256 {made}.")
            return 0
        say(f"Different: {zips[0].name} has SHA-256 {made}, expected {expected}.")
        for line in differences(zips[0], against) if against else []:
            say("  " + line)
        return 1
    finally:
        if "--keep" not in argv and folder.exists():
            shutil.rmtree(folder, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
