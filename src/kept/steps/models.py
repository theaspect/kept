"""The models kept can use (D074: never packed with the app; downloaded on demand into the data folder's
downloadable/models/, depbook: each approved and pinned by SHA-256).

Each module declares its own models (its manifest's `models`, lean core item 15: D154): the files, pinned, and
which of its settings need them; this file gathers them (`MODELS`) and keeps the machinery alone.

A model is one or more files (a vision model: its weights and its projector). A file may come inside a zip (ONNX
Runtime's DLL, Q163): the zip is checked by its own SHA-256, the one file taken out and checked by its own, the zip
deleted. A download resumes a partial file,
goes through the web proxy settings, is checked by SHA-256 and only then moved into place; a file that does not match
is deleted, never used. `kept models` lists them with what needs each; the settings page has a Download button per
model (the `models` job, so it runs like any job, with its progress and its log).

    kept models                    each model: present or missing, its size, what needs it
    kept models download <name>    fetch it (resumes; checked)
    kept models check              hash every present file against its pin (slow: gigabytes)
"""

import hashlib
import http.client
import logging
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from kept.core import config, registry, settings, space, units

if TYPE_CHECKING:
    from _collections_abc import dict_items, dict_keys, dict_values

    from kept.core.progress import Progress
    from kept.core.settings import Settings

log = logging.getLogger("kept.models")
HF = "https://huggingface.co"  # where most models come from, for the modules' entries
CHUNK = 1 << 20


# its point (D218): each module's downloads, each saying which settings need it (lean core item 15)
MODELS_POINT = registry.declare(registry.Point("kept.models", object))


@dataclass(frozen=True)
class File:
    name: str  # in the models folder (a subfolder allowed: "onnxruntime-1.32.0/onnxruntime.dll")
    url: str
    size: int
    sha256: str
    member: str = ""  # the file's path inside the zip at `url`, when it comes in one
    zip_size: int = 0
    zip_sha256: str = ""

    def path(self) -> Path:
        return config.models_dir() / self.name


@dataclass(frozen=True)
class Model:
    key: str
    title: str
    what: str  # what it does, for the page
    files: tuple[File, ...]
    needed: Callable[[Any], str] | None = field(default=None, compare=False, repr=False)  # (settings) -> why, or ""

    def size(self) -> int:
        return sum(f.size for f in self.files)


class _Catalog(dict[str, Model]):
    """Every installed module's models (its manifest's `models`), gathered the first time any is asked for: the
    registry loads the modules, which import this file for File and Model."""

    def _filled(self) -> "_Catalog":
        if not getattr(self, "_done", False):
            self._done = True
            from kept.core import registry

            for model in registry.contributions(MODELS_POINT):
                self.setdefault(model.key, model)
        return self

    # ty rejects any override of dict.get's overloads, even this one that accepts all they do
    def get(self, key: str, default: Any = None) -> Any:  # ty: ignore[incompatible-method-override]
        return dict.get(self._filled(), key, default)

    def __getitem__(self, key: str) -> Model:
        return dict.__getitem__(self._filled(), key)

    def __contains__(self, key: object) -> bool:
        return dict.__contains__(self._filled(), key)

    def __iter__(self) -> Iterator[str]:
        return dict.__iter__(self._filled())

    def __len__(self) -> int:
        return dict.__len__(self._filled())

    def values(self) -> "dict_values[str, Model]":
        return dict.values(self._filled())

    def items(self) -> "dict_items[str, Model]":
        return dict.items(self._filled())

    def keys(self) -> "dict_keys[str, Model]":
        return dict.keys(self._filled())

    def copy(self) -> dict[str, Model]:
        return dict(dict.items(self._filled()))


MODELS: dict[str, Model] = _Catalog()


class ModelError(Exception):
    pass


def state(model: Model) -> dict[str, Any]:
    """{"present", "missing", "partial"} with bytes so far; by size alone (the hash is checked at download)."""
    have, partial = 0, 0
    for f in model.files:
        if f.path().exists() and f.path().stat().st_size == f.size:
            have += f.size
        elif _part(f).exists():
            partial += _part(f).stat().st_size
    if have == model.size():
        return {"state": "present", "bytes": have}
    return {"state": "partial" if have or partial else "missing", "bytes": have + partial}


def needed(settings: "Settings") -> dict[str, str]:
    """Model key -> why the current settings need it: each module's own answer (its Model's `needed`)."""
    found: dict[str, str] = {}
    for key, model in MODELS.items():
        why = model.needed(settings) if model.needed is not None else ""
        if why:
            found[key] = why
    return found


def listing() -> list[dict[str, Any]]:
    """Each model as the settings page and the setup guide show it: its state, its size, and why the settings need
    it ("" when they do not)."""
    from kept.core import settings

    need = needed(settings.load())
    return [
        {"key": key, "title": m.title, "what": m.what, "bytes_total": m.size(), **state(m), "needed": need.get(key, "")}
        for key, m in MODELS.items()
    ]


def _part(f: File) -> Path:
    return f.path().with_name(f.path().name + (".zip.part" if f.member else ".part"))


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(CHUNK), b""):
            digest.update(block)
    return digest.hexdigest()


def _fetch(f: File, progress: "Progress") -> None:
    """One file: resumed from its .part, checked by SHA-256, then moved into place. A file inside a zip: the zip so,
    then the file taken out of it and checked by its own SHA-256."""
    from kept.core import web

    part = _part(f)
    part.parent.mkdir(parents=True, exist_ok=True)
    size, sha256 = (f.zip_size, f.zip_sha256) if f.member else (f.size, f.sha256)
    have = part.stat().st_size if part.exists() else 0
    if have > size:
        part.unlink()
        have = 0
    if have < size:
        headers = {"User-Agent": "kept models"} | ({"Range": f"bytes={have}-"} if have else {})
        try:
            with web.stream(f.url, headers, timeout=60) as response:
                if have and response.status != 206:  # the server ignored the range: start again
                    have = 0
                with open(part, "ab" if have else "wb") as out:
                    got = have
                    for block in iter(lambda: response.read(CHUNK), b""):
                        out.write(block)
                        got += len(block)
                        progress.current_file(f.name, got, size)
                        progress.publish()
        except (OSError, http.client.HTTPException) as e:  # a connection cut (URLError is an OSError): as a short file
            log.info("models: %s: the connection broke: %s", f.name, e)
    arrived = part.stat().st_size if part.exists() else 0  # nothing at all when the first connection broke
    if arrived != size:
        raise ModelError(
            f"{f.name}: {units.size(arrived)} arrived, {units.size(size)} expected; run the download again to resume"
        )
    progress.doing(f"checking {f.name}")
    found = _sha256(part)
    if found != sha256:
        part.unlink()
        raise ModelError(f"{f.name}: its SHA-256 is not the approved one: deleted, not used")
    if f.member:
        _take_out(f, part)
        return
    part.replace(f.path())
    log.info("models: %s stored (%s, SHA-256 checked)", f.name, units.size(f.size))


def _take_out(f: File, zipped: Path) -> None:
    """The one file of a checked zip, checked by its own SHA-256 and moved into place; the zip deleted."""
    import zipfile

    out = f.path().with_name(f.path().name + ".part")
    try:
        with zipfile.ZipFile(zipped) as z, z.open(f.member) as inside, open(out, "wb") as target:
            for block in iter(lambda: inside.read(CHUNK), b""):
                target.write(block)
        if out.stat().st_size != f.size or _sha256(out) != f.sha256:
            out.unlink()
            raise ModelError(f"{f.name}: the file inside the zip is not the approved one: deleted, not used")
        out.replace(f.path())
    except KeyError:
        raise ModelError(f"{f.name}: the zip has no {f.member}") from None
    finally:
        zipped.unlink(missing_ok=True)
    log.info("models: %s stored (%s, taken out of its zip, SHA-256 checked)", f.name, units.size(f.size))


def download(key: str, say: Callable[[str], object] = print) -> None:
    """Fetch every missing file of a model."""
    from kept.core.progress import Progress

    model = MODELS.get(key)
    if model is None:
        raise ModelError(f"no model {key!r} (known: {', '.join(MODELS)})")
    files = [f for f in model.files if not (f.path().exists() and f.path().stat().st_size == f.size)]
    if not files:
        say(f"{model.title}: already here")
        return
    progress = Progress(
        f"Downloading {model.title}",
        total=len(files),
        unit="files",
        total_bytes=sum(f.zip_size or f.size for f in files),
    )
    here = [f for f in model.files if f not in files]  # against the whole model: its files already here count too
    if here:
        progress.earlier = {"done": len(here), "bytes": sum(f.size for f in here), "of": "the model"}
    try:
        for f in files:
            if short := space.short_of(f.size, settings.load()):  # Q294: the disk's floor
                raise ModelError(f"{model.title} waits for space: {short}")
            say(f"Downloading {f.name} ({units.size(f.size)})")
            _fetch(f, progress)
            progress.update(1)
    finally:
        progress.unpublish()
    say(f"{model.title}: stored and checked")


def check(say: Callable[[str], object] = print) -> bool:
    """Hash every present file against its pin."""
    good = True
    for model in MODELS.values():
        for f in model.files:
            if not f.path().exists():
                continue
            ok = _sha256(f.path()) == f.sha256
            good &= ok
            say(f"{'ok      ' if ok else 'MISMATCH'} {f.name}")
    return good
