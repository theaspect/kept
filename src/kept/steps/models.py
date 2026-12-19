"""The models kept can use (D074: never packed with the app; downloaded on demand into the data folder's
downloadable/models/, ALLOWLIST.md: each approved and pinned by SHA-256).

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
import logging
from dataclasses import dataclass
from pathlib import Path

from kept.core import config, units

log = logging.getLogger("kept.models")
HF = "https://huggingface.co"
OPENCV_ZOO = "https://media.githubusercontent.com/media/opencv/opencv_zoo/48b10fa505aeb51fbd127fc60a5c660040e823b7/models"
ORT_ZIP = "https://github.com/microsoft/onnxruntime/releases/download/v1.32.0/onnxruntime-win-x64-1.32.0.zip"
CHUNK = 1 << 20


@dataclass(frozen=True)
class File:
    name: str      # in the models folder (a subfolder allowed: "onnxruntime-1.32.0/onnxruntime.dll")
    url: str
    size: int
    sha256: str
    member: str = ""       # the file's path inside the zip at `url`, when it comes in one
    zip_size: int = 0
    zip_sha256: str = ""

    def path(self) -> Path:
        return config.models_dir() / self.name


@dataclass(frozen=True)
class Model:
    key: str
    title: str
    what: str              # what it does, for the page
    files: tuple[File, ...]

    def size(self) -> int:
        return sum(f.size for f in self.files)


MODELS: dict[str, Model] = {m.key: m for m in (
    Model("whisper", "Whisper large-v3-turbo (q5_0)", "speech to text: video and voice transcripts",
          (File("ggml-large-v3-turbo-q5_0.bin", f"{HF}/ggerganov/whisper.cpp/resolve/main/ggml-large-v3-turbo-q5_0.bin",
                574041195, "394221709cd5ad1f40c46e6031ca61bce88931e6e088c188294c6d5a55ffa7e2"),)),
    Model("embedding-4b", "Qwen3-Embedding 4B (Q4_K_M)", "search by meaning (the default, better)",
          (File("Qwen3-Embedding-4B-Q4_K_M.gguf",
                f"{HF}/Qwen/Qwen3-Embedding-4B-GGUF/resolve/main/Qwen3-Embedding-4B-Q4_K_M.gguf",
                2496703776, "2b0cf8f17b4c723c27303015383c27ec4bf2d8314bb677d05e920dd70bb0f16b"),)),
    Model("embedding-0.6b", "Qwen3-Embedding 0.6B (Q8_0)", "search by meaning (smaller, faster)",
          (File("Qwen3-Embedding-0.6B-Q8_0.gguf",
                f"{HF}/Qwen/Qwen3-Embedding-0.6B-GGUF/resolve/main/Qwen3-Embedding-0.6B-Q8_0.gguf",
                639150592, "06507c7b42688469c4e7298b0a1e16deff06caf291cf0a5b278c308249c3e439"),)),
    Model("vision-4b", "Qwen3.5 4B (Q4_K_M) and its projector", "text and descriptions of pictures (better)",
          (File("Qwen3.5-4B-Q4_K_M.gguf", f"{HF}/unsloth/Qwen3.5-4B-GGUF/resolve/main/Qwen3.5-4B-Q4_K_M.gguf",
                2740937888, "00fe7986ff5f6b463e62455821146049db6f9313603938a70800d1fb69ef11a4"),
           File("Qwen3.5-4B-mmproj-F16.gguf", f"{HF}/unsloth/Qwen3.5-4B-GGUF/resolve/main/mmproj-F16.gguf",
                672423616, "cd88edcf8d031894960bb0c9c5b9b7e1fea6ebee02b9f7ce925a00d12891f864"))),
    Model("vision-0.8b", "Qwen3.5 0.8B (Q8_0) and its projector", "text and descriptions of pictures (faster)",
          (File("Qwen3.5-0.8B-Q8_0.gguf", f"{HF}/unsloth/Qwen3.5-0.8B-GGUF/resolve/main/Qwen3.5-0.8B-Q8_0.gguf",
                811843840, "0ad885ffd4bb022fc4f0d33a3308fa108ef8613159d3b3a67e23abca056b7a6c"),
           File("Qwen3.5-0.8B-mmproj-F16.gguf", f"{HF}/unsloth/Qwen3.5-0.8B-GGUF/resolve/main/mmproj-F16.gguf",
                204987232, "56e4c6cfe73b0c82e3e82bc518d7591997e61d81f723fc41a586f4fa69ea2453"))),
    Model("faces", "Faces: YuNet, SFace and ONNX Runtime", "finding faces in pictures and grouping them into people",
          (File("face_detection_yunet_2026may.onnx", f"{OPENCV_ZOO}/face_detection_yunet/face_detection_yunet_2026may.onnx",
                229738, "ebafce4e3c118d6554634be5c27ab333b4c047a9a8c3faf1d7cf93101c22f0f0"),
           File("face_recognition_sface_2021dec.onnx",
                f"{OPENCV_ZOO}/face_recognition_sface/face_recognition_sface_2021dec.onnx",
                38696353, "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79"),
           File("onnxruntime-1.32.0/onnxruntime.dll", ORT_ZIP, 20602168,
                "348c3d29d6995eee37e3451825eaddb7ea7400be3afda6ca2286b12bc775f042",
                member="onnxruntime-win-x64-1.32.0/lib/onnxruntime.dll", zip_size=96945131,
                zip_sha256="aaa1d04fcf86bd31e84b90bc0cbde80e632bd0720dcc5d8ba05c4fe45c09d127"))),
)}


class ModelError(Exception):
    pass


def state(model: Model) -> dict:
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


def needed(settings) -> dict[str, str]:
    """Model key -> why the current settings need it."""
    found = {}
    t = settings.transcripts
    if "whisper" in t.sources or "whisper" in t.voice_sources:
        if Path(t.whisper_model).name == MODELS["whisper"].files[0].name:
            found["whisper"] = "Whisper is among the transcript sources"
    if settings.search.meaning:
        key = f"embedding-{settings.search.embedding_model}"
        if key in MODELS:
            found[key] = "search by meaning is on"
    for engine in settings.ocr.engines:
        if engine in MODELS:
            found[engine] = f"{engine} is among the OCR engines"
    faces = getattr(settings, "faces", None)
    if faces is not None and faces.enabled:
        found["faces"] = "finding people is on"
    return found


def listing() -> list[dict]:
    """Each model as the settings page and the setup guide show it: its state, its size, and why the settings need
    it ("" when they do not)."""
    from kept.core import settings
    need = needed(settings.load())
    return [{"key": key, "title": m.title, "what": m.what, "bytes_total": m.size(), **state(m),
             "needed": need.get(key, "")} for key, m in MODELS.items()]


def _part(f: File) -> Path:
    return f.path().with_name(f.path().name + (".zip.part" if f.member else ".part"))


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(CHUNK), b""):
            digest.update(block)
    return digest.hexdigest()


def _fetch(f: File, progress) -> None:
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
    if part.stat().st_size != size:
        raise ModelError(f"{f.name}: {units.size(part.stat().st_size)} arrived, {units.size(size)} expected; run "
                         f"the download again to resume")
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


def download(key: str, say=print) -> None:
    """Fetch every missing file of a model."""
    from kept.core.progress import Progress
    model = MODELS.get(key)
    if model is None:
        raise ModelError(f"no model {key!r} (known: {', '.join(MODELS)})")
    files = [f for f in model.files if not (f.path().exists() and f.path().stat().st_size == f.size)]
    if not files:
        say(f"{model.title}: already here")
        return
    progress = Progress(f"Downloading {model.title}", total=len(files), unit="files",
                        total_bytes=sum(f.zip_size or f.size for f in files))
    here = [f for f in model.files if f not in files]  # against the whole model: its files already here count too
    if here:
        progress.earlier = {"done": len(here), "bytes": sum(f.size for f in here), "of": "the model"}
    try:
        for f in files:
            say(f"Downloading {f.name} ({units.size(f.size)})")
            _fetch(f, progress)
            progress.update(1)
    finally:
        progress.unpublish()
    say(f"{model.title}: stored and checked")


def check(say=print) -> bool:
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
