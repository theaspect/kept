"""Builds everything kept needs, from nothing, with no manual step; parts already built are skipped (BUILD.md).

    python scripts/build.py              fetch what is missing, build what is not built, then the app (tested)
    python scripts/build.py --install    ... and install the app (stop kept from its tray icon first)
    python scripts/build.py --force tdlib llama    build those parts again even if built
    python scripts/build.py --list       what each part is, and whether it is built

**Fetching:** every source is approved and pinned in depbook (.depbook/). TDLib, vcpkg, whisper.cpp and llama.cpp are
git submodules (Q86): the repository records their commits, and a missing one is fetched with
`git submodule update --init --depth 1`; a checkout at another commit stops the build. The rest are files, each
checked by SHA-256 (vcpkg.exe also by its Microsoft signature); anything else stops the build. A source already there
is checked the same way and never fetched again; nothing of the user's is moved or overwritten.

**Skipping:** a part is skipped when its outputs exist and its stamp (build/stamps/<part>.json) says they were built
from the same inputs: the pinned source's commit or files, the build script, the patches, our own native sources,
and RECIPE. Outputs that exist without a stamp (built before this script) are taken as built and stamped. A part
stamped under another RECIPE is built from an empty CMake folder (Part.objects): Ninja tracks no environment.
"""

import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import vcpkg_ports

ROOT = Path(os.path.abspath(__file__)).parents[1]  # not resolve(): it turns the build drive K: back into C:\...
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


# ---------------------------------------------------------------- sources (depbook: approved, pinned)


@dataclass(frozen=True)
class GitSource:
    """A git submodule under third_party/: the repository records its commit (the pin)."""

    folder: str

    @property
    def path(self) -> Path:
        return THIRD / self.folder

    @property
    def relative(self) -> str:
        return f"third_party/{self.folder}"

    def pinned(self) -> str:
        """The commit the repository records for this submodule (its gitlink in the index)."""
        line = git("ls-files", "--stage", "--", self.relative, cwd=ROOT)
        if not line.startswith("160000 "):
            raise Stop(f"{self.relative} is not a submodule of this repository (see .gitmodules)")
        return line.split()[1]

    def key(self) -> str:
        return self.pinned()

    def ensure(self) -> None:
        pinned = self.pinned()
        if not (self.path / ".git").exists():
            if self.path.exists() and any(self.path.iterdir()):
                raise Stop(f"{self.path} exists but is not its submodule's checkout: move it away and run again")
            say(f"Fetching {self.relative} at {pinned[:8]}")
            git("submodule", "update", "--init", "--depth", "1", "--", self.relative, cwd=ROOT)
        found = git("rev-parse", "HEAD", cwd=self.path)
        if found != pinned:
            raise Stop(
                f"{self.relative} is at {found[:8]}, the repository pins {pinned[:8]}: run `git submodule update "
                f"{self.relative}` (or commit the new pin) and run again"
            )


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
                    raise Stop(
                        f"{target} is not the pinned file (SHA-256 {digest[:12]}...): move it away and run again"
                    )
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
    script = (
        "$ErrorActionPreference='Stop'; $s = Get-AuthenticodeSignature -LiteralPath $env:KEPT_FILE; "
        "Write-Output ($s.Status.ToString() + '|' + $s.SignerCertificate.Subject)"
    )
    done = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
        env={
            **{k: v for k, v in os.environ.items() if k.upper() != "PSMODULEPATH"},
            "KEPT_FILE": str(path),
        },  # PowerShell 7's module path broke Windows PowerShell's own (CI)
        capture_output=True,
        text=True,
    )
    if done.returncode:
        raise Stop(f"{path.name}: Windows could not check its signature: {' '.join(done.stderr.split())[:400]}")
    line = done.stdout.strip()
    status, _, subject = line.partition("|")
    if status != "Valid" or signer not in subject:
        path.unlink(missing_ok=True)
        raise Stop(f"{path.name}: signature {status!r} by {subject!r}, not a valid {signer} one: removed, not used")


TD = GitSource("td")  # tag v1.8.71
VCPKG = GitSource("vcpkg")  # the registry at d7174ea7
EDITED_PORTS = ROOT / "build" / "ports"  # vcpkg's ports with kept's edits, made by each build
VCPKG_TOOL = FileSource(
    "vcpkg",
    {
        "vcpkg.exe": (
            "https://github.com/microsoft/vcpkg-tool/releases/download/2026-11-30/vcpkg.exe",
            "",
            "7c4019759e715731e068fe689b91e3c95c0dd2d3e64da80300c0e90cc3ca565b",
        )
    },
    signer="Microsoft Corporation",
)
WHISPER = GitSource("whisper.cpp")  # tag v1.9.6
LLAMA = GitSource("llama.cpp")  # tag b12870
AMALGAMATION = "https://sqlite.org/2026/sqlite-amalgamation-3540100.zip"
VEC1 = FileSource(
    "vec1",
    {
        "vec1.c": (
            "https://raw.githubusercontent.com/sqlite/sqlite/version-3.54.1/ext/vec1/vec1.c",
            "",
            "a38c62274093bec34631831371ad433703d6dde7fa9ecd6088da4ed33d4a61f9",
        ),
        "sqlite3.h": (
            AMALGAMATION,
            "sqlite-amalgamation-3540100/sqlite3.h",
            "d6c84557261893439b341d2e6c35187ae3ea24fbfd843ad94616f72d89242b8c",
        ),
        "sqlite3ext.h": (
            AMALGAMATION,
            "sqlite-amalgamation-3540100/sqlite3ext.h",
            "48963abfefb41ac329ef9d706acb5eadba952a99a748285c9ded6b5e0942721b",
        ),
    },
)


def ensure_vcpkg() -> None:
    VCPKG.ensure()
    VCPKG_TOOL.ensure()
    (VCPKG.path / "vcpkg.disable-metrics").touch()
    try:  # the registry's ports kept edits (scripts/vcpkg_ports.py), beside the ones it keeps whole
        vcpkg_ports.make(VCPKG.path / "ports", EDITED_PORTS)
    except vcpkg_ports.Stale as e:
        raise Stop(str(e)) from e
    os.environ["VCPKG_OVERLAY_PORTS"] = os.pathsep.join([str(ROOT / "scripts" / "ports"), str(EDITED_PORTS)])


# ---------------------------------------------------------------- parts


def _files_key(*paths: Path) -> str:
    """A fingerprint of files (our own sources, a build script, patches): their names and contents."""
    digest = hashlib.sha256()
    for path in paths:
        for file in sorted([path] if path.is_file() else (p for p in path.rglob("*") if p.is_file())):
            digest.update(str(file.relative_to(ROOT)).encode() + b"\0" + file.read_bytes())
    return digest.hexdigest()[:16]


EVERY_PART_READS = ["scripts/vsdev.cmd"]  # the compiler it chooses (D175): a change rebuilds every part


@dataclass
class Part:
    name: str
    what: str
    command: list[str]
    outputs: list[str]
    sources: list = field(default_factory=list)  # GitSource / FileSource it needs (fetched first)
    inputs: list[str] = field(default_factory=list)  # files and folders whose contents decide a rebuild
    setup: Callable[[], object] | None = None  # a function run before the sources' checks (vcpkg)
    objects: str = ""  # its CMake folder: Ninja keeps the objects whatever the recipe (CL, the computer name) says

    def key(self) -> str:
        own = _files_key(*(ROOT / i for i in [*self.inputs, *EVERY_PART_READS])) if self.inputs else ""
        return "|".join([RECIPE, *(s.key() for s in self.sources), own])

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
    Part(
        "tdlib",
        "TDLib: talking to Telegram (OpenSSL, zlib, gperf through vcpkg)",
        cmd("build-tdlib.cmd"),
        ["build/bin/tdjson.dll"],
        [TD, VCPKG, VCPKG_TOOL],
        ["scripts/build-tdlib.cmd", "patches", "scripts/triplets", "scripts/vcpkg_ports.py"],
        ensure_vcpkg,
        "build/td",
    ),
    Part(
        "hello-key",
        "Windows Hello unlock (our code)",
        cmd("build-hello-key.cmd"),
        ["build/bin/hello_key.dll"],
        inputs=["scripts/build-hello-key.cmd", "native/hello_key"],
    ),
    Part(
        "win-ocr",
        "Windows OCR and picture conversion (our code)",
        cmd("build-win-ocr.cmd"),
        ["build/bin/win_ocr.dll"],
        inputs=["scripts/build-win-ocr.cmd", "native/win_ocr"],
    ),
    Part(
        "win-audio",
        "video sound and frames, Media Foundation (our code)",
        cmd("build-win-audio.cmd"),
        ["build/bin/win_audio.dll"],
        inputs=["scripts/build-win-audio.cmd", "native/win_audio"],
    ),
    Part(
        "vec1",
        "SQLite's vector search",
        cmd("build-vec1.cmd"),
        ["build/bin/vec1.dll"],
        [VEC1],
        ["scripts/build-vec1.cmd"],
    ),
    Part(
        "whisper",
        "speech to text, CPU",
        cmd("build-whisper.cmd"),
        ["build/bin/whisper-cli.exe"],
        [WHISPER],
        ["scripts/build-whisper.cmd"],
        objects="build/whisper",
    ),
    Part(
        "whisper-vulkan",
        "speech to text, GPU (Vulkan pieces through vcpkg)",
        cmd("build-whisper.cmd", "vulkan"),
        ["build/bin/whisper-cli-vulkan.exe"],
        [WHISPER, VCPKG, VCPKG_TOOL],
        ["scripts/build-whisper.cmd", "scripts/ports", "scripts/triplets"],
        ensure_vcpkg,
        "build/whisper-vulkan",
    ),
    Part(
        "llama",
        "embeddings and vision models (llama.cpp)",
        cmd("build-llama.cmd"),
        ["build/llama/bin/llama-server.exe", "build/llama/bin/llama-embedding.exe"],
        [LLAMA, VCPKG, VCPKG_TOOL],
        ["scripts/build-llama.cmd", "scripts/ports", "scripts/triplets"],
        ensure_vcpkg,
        "build/llama",
    ),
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
    if part.objects and not (part.recorded() or "").startswith(RECIPE + "|"):
        say(f"== {part.name}: built another way before, so from scratch ({part.objects} removed)")
        shutil.rmtree(ROOT / part.objects, ignore_errors=True)
    say(f"== {part.name}: {part.what}")
    result = subprocess.run(part.command, cwd=ROOT)
    if result.returncode or not part.built():
        raise Stop(f"{part.name} did not build (see its output above)")
    part.write_stamp()
    return "built"


# ---------------------------------------------------------------- the same bytes from the same commit (D124)

RECIPE = "reproducible-3"  # in every part's stamp: a change of how parts are built rebuilds them all
DRIVE = "K:"  # every part is built from here: the paths compiled into the binaries read K:\...


def parts_epoch() -> str:
    """The native parts' clock (SOURCE_DATE_EPOCH for the tools that write a date: OpenSSL's "built on"): the pinned
    vcpkg's commit time. Not this repository's commit: a part is reused while its inputs stay the same, and a date
    that moved with every commit made a cached OpenSSL differ from one built from the tag (D124). vcpkg counts the
    value in its packages' ABI (VCPKG_ENV_PASSTHROUGH), so its cache never serves one built with another date."""
    return git("log", "-1", "--format=%ct", "HEAD", cwd=ROOT / "third_party" / "vcpkg")


def reproducible_env() -> None:
    """For every compiler and linker the parts run: no time stamps (/Brepro, read by cl and link from CL and LINK),
    a fixed date for tools that write one (parts_epoch), one computer name, and vcpkg's packages built the same way
    (an overlay triplet; glslang patched where it read uninitialized bytes: scripts/ports).

    The computer name: cl mixes it into the name of every anonymous namespace (?A0x...), which reorders the
    functions in the linked DLL; GetComputerNameW answers _CLUSTER_NETWORK_NAME_ when it is set (D223). vcpkg clears
    it for its ports: they are C, or tools run at build time."""
    os.environ.update(
        {
            "CL": "/Brepro",
            "LINK": "/Brepro",
            "_CLUSTER_NETWORK_NAME_": "KEPT",
            "SOURCE_DATE_EPOCH": parts_epoch(),
            "VCPKG_OVERLAY_TRIPLETS": str(ROOT / "scripts" / "triplets"),
            "VCPKG_OVERLAY_PORTS": str(ROOT / "scripts" / "ports"),
            "VCPKG_DISABLE_METRICS": "1",
        }
    )


def mapped_drive() -> str:
    """What DRIVE is mapped to by subst ("" when nothing)."""
    for line in subprocess.run(["subst"], capture_output=True, text=True).stdout.splitlines():
        if line.upper().startswith(DRIVE + "\\"):
            return line.split("=>", 1)[1].strip()
    return ""


def on_fixed_drive(argv: list[str]) -> int | None:
    """Runs this build again from DRIVE (subst onto this checkout) unless it already runs there: None when it does,
    else the build's exit code. The drive is removed afterwards when this run added it."""
    if sys.platform != "win32" or str(ROOT).upper().startswith(DRIVE):
        return None
    current = mapped_drive()
    if current and Path(current).resolve() != ROOT.resolve():
        say(
            f"Stopped: {DRIVE} is mapped to {current}: the build needs it for this checkout (subst {DRIVE} /D frees it)"
        )
        return 1
    if not current and Path(DRIVE + "\\").exists():
        say(f"Stopped: {DRIVE} is a drive of this PC: the build maps the checkout there (D124); free it first")
        return 1
    if not current:
        subprocess.run(["subst", DRIVE, str(ROOT)], check=True)
    try:
        return subprocess.run([sys.executable, DRIVE + "\\scripts\\build.py", *argv], cwd=DRIVE + "\\").returncode
    finally:
        if not current:
            subprocess.run(["subst", DRIVE, "/D"])


def main(argv: list[str]) -> int:
    for stream in (sys.stdout, sys.stderr):  # UTF-8 whatever the console: GitHub's is cp1252, and a test's "⚙" ended
        if isinstance(stream, io.TextIOWrapper):  # the build there before its result was said (2026-12-21)
            stream.reconfigure(encoding="utf-8", errors="replace")
    if "--list" not in argv and (elsewhere := on_fixed_drive(argv)) is not None:
        return elsewhere
    reproducible_env()
    if "--list" in argv:
        for part in PARTS:
            state = (
                "built, up to date"
                if part.built() and part.recorded() == part.key()
                else "built, not stamped"
                if part.built() and part.recorded() is None
                else "built from other inputs"
                if part.built()
                else "not built"
            )
            say(f"{part.name:<15} {state:<24} {part.what}")
        return 0
    forced = set(argv[argv.index("--force") + 1 :]) if "--force" in argv else set()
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
    args = [sys.executable, str(ROOT / "scripts" / "build_app.py"), "--check"] + (
        ["--install"] if "--install" in argv else []
    )
    app_env = {k: v for k, v in os.environ.items() if k != "SOURCE_DATE_EPOCH"}  # the app: this commit's time
    return subprocess.run(args, cwd=ROOT, env=app_env).returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
