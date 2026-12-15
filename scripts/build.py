"""Builds everything Kept needs, from nothing, with no manual step; parts already built are skipped (BUILD.md).

    python scripts/build.py              fetch what is missing, build what is not built, then the app (tested)
    python scripts/build.py --install    ... and install the app (stop Kept from its tray icon first)
    python scripts/build.py --force tdlib llama    build those parts again even if built
    python scripts/build.py --list       what each part is, and whether it is built

**Fetching:** every source is approved and pinned in .claude/ALLOWLIST.md; what is fetched is checked before use (git
sources by commit, files by SHA-256, vcpkg.exe also by its Microsoft signature) and anything else stops the build.
A source already there is checked the same way and never fetched again; a checkout at another commit stops the
build (nothing of the user's is moved or overwritten).

**Skipping:** a part is skipped when its outputs exist and its stamp (build/stamps/<part>.json) says they were built
from the same inputs: the pinned source's commit or files, the build script, the patches, our own native sources.
Outputs that exist without a stamp (built before this script) are taken as built and stamped.
"""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
THIRD = ROOT / "third_party"
STAMPS = ROOT / "build" / "stamps"


def say(text: str) -> None:
    print(text, flush=True)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def git(*args: str, cwd: Path | None = None) -> str:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()


class Stop(Exception):
    """The build cannot go on safely: what is wrong, and what to do. Nothing of the user's was changed."""


# ---------------------------------------------------------------- sources (ALLOWLIST.md: approved, pinned)

@dataclass(frozen=True)
class GitSource:
    folder: str
    url: str
    tag: str
    commit: str

    @property
    def path(self) -> Path:
        return THIRD / self.folder

    def key(self) -> str:
        return self.commit

    def ensure(self) -> None:
        if (self.path / ".git").exists():
            found = git("rev-parse", "HEAD", cwd=self.path)
            if found != self.commit:
                raise Stop(f"{self.path} is at {found[:8]}, not the pinned {self.tag} ({self.commit[:8]}): move it "
                           f"away (or check out the pin) and run again")
            return
        if self.path.exists() and any(self.path.iterdir()):
            raise Stop(f"{self.path} exists but is not a git checkout: move it away and run again")
        say(f"Fetching {self.folder} {self.tag}")
        if self.tag:
            git("clone", "--quiet", "--depth", "1", "--branch", self.tag, self.url, str(self.path))
        else:  # a bare commit (vcpkg's registry): fetch exactly it
            git("init", "--quiet", str(self.path))
            git("fetch", "--quiet", "--depth", "1", self.url, self.commit, cwd=self.path)
            git("checkout", "--quiet", "FETCH_HEAD", cwd=self.path)
        found = git("rev-parse", "HEAD", cwd=self.path)
        if found != self.commit:
            shutil.rmtree(self.path)
            raise Stop(f"{self.folder}: {self.tag} resolved to {found[:8]}, not the pinned {self.commit[:8]}: "
                       f"removed, not used")


@dataclass(frozen=True)
class FileSource:
    """Files fetched by URL (or out of a fetched zip), each checked by SHA-256."""
    folder: str
    files: dict[str, tuple[str, str, str]]  # name -> (url, member of a zip or "", SHA-256)
    signer: str = ""  # an Authenticode signer every file must carry (Windows' own check)

    @property
    def path(self) -> Path:
        return THIRD / self.folder

    def key(self) -> str:
        return ",".join(f"{name}={digest}" for name, (_, _, digest) in sorted(self.files.items()))

    def ensure(self) -> None:
        self.path.mkdir(parents=True, exist_ok=True)
        downloads: dict[str, bytes] = {}
        for name, (url, member, digest) in self.files.items():
            target = self.path / name
            if target.exists():
                if sha256(target) != digest:
                    raise Stop(f"{target} is not the pinned file (SHA-256 {digest[:12]}...): move it away and run "
                               f"again")
                continue
            say(f"Fetching {self.folder}/{name}")
            if url not in downloads:
                with urllib.request.urlopen(url, timeout=300) as response:
                    downloads[url] = response.read()
            data = downloads[url]
            if member:
                import io
                with zipfile.ZipFile(io.BytesIO(data)) as z:
                    data = z.read(member)
            if hashlib.sha256(data).hexdigest() != digest:
                raise Stop(f"{name} from {url}: SHA-256 is not the pinned {digest[:12]}...: not used")
            partial = target.with_suffix(target.suffix + ".part")
            partial.write_bytes(data)
            if self.signer:
                check_signature(partial, self.signer)
            partial.replace(target)


def check_signature(path: Path, signer: str) -> None:
    script = ("$ErrorActionPreference='Stop'; $s = Get-AuthenticodeSignature -LiteralPath $env:KEPT_FILE; "
              "Write-Output ($s.Status.ToString() + '|' + $s.SignerCertificate.Subject)")
    line = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                          env={**os.environ, "KEPT_FILE": str(path)}, capture_output=True, text=True,
                          check=True).stdout.strip()
    status, _, subject = line.partition("|")
    if status != "Valid" or signer not in subject:
        path.unlink(missing_ok=True)
        raise Stop(f"{path.name}: signature {status!r} by {subject!r}, not a valid {signer} one: removed, not used")


TD = GitSource("td", "https://github.com/tdlib/td.git", "v1.8.71", "b04fce43724cbbe58646f8a1966bb8fc9c3c2a6d")
VCPKG = GitSource("vcpkg", "https://github.com/microsoft/vcpkg.git", "", "d7174ea7ca8398c3aa270ce7d8e48470913fd71b")
VCPKG_TOOL = FileSource("vcpkg", {"vcpkg.exe": (
    "https://github.com/microsoft/vcpkg-tool/releases/download/2026-11-30/vcpkg.exe", "",
    "7c4019759e715731e068fe689b91e3c95c0dd2d3e64da80300c0e90cc3ca565b")}, signer="Microsoft Corporation")
WHISPER = GitSource("whisper.cpp", "https://github.com/ggml-org/whisper.cpp.git", "v1.9.6",
                    "96ec4d9823e9d0211944172da35f9f29134af990")
LLAMA = GitSource("llama.cpp", "https://github.com/ggml-org/llama.cpp.git", "b12870",
                  "c2d2fc6a1066f773b57ff63d4aaec32132240186")
AMALGAMATION = "https://sqlite.org/2026/sqlite-amalgamation-3540100.zip"
VEC1 = FileSource("vec1", {
    "vec1.c": ("https://raw.githubusercontent.com/sqlite/sqlite/version-3.54.1/ext/vec1/vec1.c", "",
               "a38c62274093bec34631831371ad433703d6dde7fa9ecd6088da4ed33d4a61f9"),
    "sqlite3.h": (AMALGAMATION, "sqlite-amalgamation-3540100/sqlite3.h",
                  "d6c84557261893439b341d2e6c35187ae3ea24fbfd843ad94616f72d89242b8c"),
    "sqlite3ext.h": (AMALGAMATION, "sqlite-amalgamation-3540100/sqlite3ext.h",
                     "48963abfefb41ac329ef9d706acb5eadba952a99a748285c9ded6b5e0942721b"),
})


def ensure_vcpkg() -> None:
    VCPKG.ensure()
    VCPKG_TOOL.ensure()
    (VCPKG.path / "vcpkg.disable-metrics").touch()


# ---------------------------------------------------------------- parts

def _files_key(*paths: Path) -> str:
    """A fingerprint of files (our own sources, a build script, patches): their names and contents."""
    digest = hashlib.sha256()
    for path in paths:
        for file in sorted([path] if path.is_file() else (p for p in path.rglob("*") if p.is_file())):
            digest.update(str(file.relative_to(ROOT)).encode() + b"\0" + file.read_bytes())
    return digest.hexdigest()[:16]


@dataclass
class Part:
    name: str
    what: str
    command: list[str]
    outputs: list[str]
    sources: list = field(default_factory=list)       # GitSource / FileSource it needs (fetched first)
    inputs: list[str] = field(default_factory=list)   # files and folders whose contents decide a rebuild
    setup: object = None                              # a function run before the sources' checks (vcpkg)

    def key(self) -> str:
        own = _files_key(*(ROOT / i for i in self.inputs)) if self.inputs else ""
        return "|".join([*(s.key() for s in self.sources), own])

    def stamp(self) -> Path:
        return STAMPS / f"{self.name}.json"

    def built(self) -> bool:
        return all((ROOT / o).exists() for o in self.outputs)

    def recorded(self) -> str | None:
        try:
            return json.loads(self.stamp().read_text(encoding="utf-8"))["key"]
        except (OSError, ValueError, KeyError):
            return None

    def write_stamp(self) -> None:
        STAMPS.mkdir(parents=True, exist_ok=True)
        self.stamp().write_text(json.dumps({"key": self.key(), "outputs": self.outputs}, indent=1), encoding="utf-8")


def cmd(script: str, *args: str) -> list[str]:
    return ["cmd", "/c", str(ROOT / "scripts" / script), *args]


PARTS = [
    Part("tdlib", "TDLib: talking to Telegram (OpenSSL, zlib, gperf through vcpkg)", cmd("build-tdlib.cmd"),
         ["build/bin/tdjson.dll"], [TD, VCPKG, VCPKG_TOOL], ["scripts/build-tdlib.cmd", "patches"], ensure_vcpkg),
    Part("hello-key", "Windows Hello unlock (our code)", cmd("build-hello-key.cmd"), ["build/bin/hello_key.dll"],
         inputs=["scripts/build-hello-key.cmd", "native/hello_key"]),
    Part("win-ocr", "Windows OCR and picture conversion (our code)", cmd("build-win-ocr.cmd"),
         ["build/bin/win_ocr.dll"], inputs=["scripts/build-win-ocr.cmd", "native/win_ocr"]),
    Part("win-audio", "video sound and frames, Media Foundation (our code)", cmd("build-win-audio.cmd"),
         ["build/bin/win_audio.dll"], inputs=["scripts/build-win-audio.cmd", "native/win_audio"]),
    Part("vec1", "SQLite's vector search", cmd("build-vec1.cmd"), ["build/bin/vec1.dll"], [VEC1],
         ["scripts/build-vec1.cmd"]),
    Part("whisper", "speech to text, CPU", cmd("build-whisper.cmd"), ["build/bin/whisper-cli.exe"], [WHISPER],
         ["scripts/build-whisper.cmd"]),
    Part("whisper-vulkan", "speech to text, GPU (Vulkan pieces through vcpkg)", cmd("build-whisper.cmd", "vulkan"),
         ["build/bin/whisper-cli-vulkan.exe"], [WHISPER, VCPKG, VCPKG_TOOL], ["scripts/build-whisper.cmd"],
         ensure_vcpkg),
    Part("llama", "embeddings and vision models (llama.cpp)", cmd("build-llama.cmd"),
         ["build/llama/bin/llama-server.exe", "build/llama/bin/llama-embedding.exe"], [LLAMA, VCPKG, VCPKG_TOOL],
         ["scripts/build-llama.cmd"], ensure_vcpkg),
]


def build_part(part: Part, force: bool) -> str:
    """Fetch the part's sources if missing (checked), then build it unless it is built from the same inputs."""
    if part.setup:
        part.setup()
    for source in part.sources:
        source.ensure()
    if not force and part.built():
        recorded = part.recorded()
        if recorded is None:
            part.write_stamp()  # built before this script existed: taken as built
            return "already built (stamped)"
        if recorded == part.key():
            return "up to date"
    say(f"== {part.name}: {part.what}")
    result = subprocess.run(part.command, cwd=ROOT)
    if result.returncode or not part.built():
        raise Stop(f"{part.name} did not build (see its output above)")
    part.write_stamp()
    return "built"


def main(argv: list[str]) -> int:
    if "--list" in argv:
        for part in PARTS:
            state = ("built, up to date" if part.built() and part.recorded() == part.key() else
                     "built, not stamped" if part.built() and part.recorded() is None else
                     "built from other inputs" if part.built() else "not built")
            say(f"{part.name:<15} {state:<24} {part.what}")
        return 0
    forced = set(argv[argv.index("--force") + 1:]) if "--force" in argv else set()
    unknown = forced - {p.name for p in PARTS} - {"--install", "--no-app"}
    if unknown:
        say(f"Unknown parts: {', '.join(sorted(unknown))} (known: {', '.join(p.name for p in PARTS)})")
        return 2
    try:
        for part in PARTS:
            say(f"{part.name:<15} {build_part(part, part.name in forced)}")
    except (Stop, subprocess.CalledProcessError, OSError) as e:
        say(f"Stopped: {e}")
        return 1
    if "--no-app" in argv:
        return 0
    say("== the app: launchers, Python, the program; the tests run on the app's own Python")
    args = [sys.executable, str(ROOT / "scripts" / "build_app.py"), "--check"] + (["--install"] if "--install" in argv
                                                                               else [])
    return subprocess.run(args, cwd=ROOT).returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
