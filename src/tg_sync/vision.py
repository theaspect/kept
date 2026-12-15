"""Reading pictures with a vision model (Q72): the prompt, the sampling, and the clean-up of what it answers.

Small models at temperature 0 can fall into a loop: the same line again and again ("0101010"), or a counting list
they invent ("1. 1945 / 2. 1946 / ..."). Three guards: sampling that penalises repeats (a repeat penalty and
llama.cpp's DRY sampler) with a short answer limit; an answer **forced into a JSON shape** by a schema (llama.cpp turns
it into a grammar: the model cannot answer in any other form, so small models stop echoing the template or dropping
the description); and `clean_reading`, which cuts a loop and says so, so a cut reading is never kept as the picture's
text without that mark.
"""

import json
import re

PROMPT = ("Read this image. Put every piece of text visible in it into \"text\", exactly as written, in its own language "
          "and script, one line per line, without translating (an empty string if there is no text). Put one sentence "
          "in English saying what the image shows into \"description\".")
SCHEMA = {"type": "object", "properties": {"text": {"type": "string"}, "description": {"type": "string"}},
          "required": ["text", "description"], "additionalProperties": False}
SAMPLING = {"temperature": 0, "max_tokens": 600, "repeat_penalty": 1.1, "repeat_last_n": 128,
            "dry_multiplier": 0.8, "dry_base": 1.75, "dry_allowed_length": 2,
            "response_format": {"type": "json_schema", "json_schema": {"name": "reading", "schema": SCHEMA}}}
REPEATS = 3           # the same line, or the same short cycle of lines, this many times in a row: a loop
CYCLE = 4             # cycles up to this many lines long ("D / A / N / D / A / N ...")
SHORT_RUN = 8         # this many lines in a row of one or two characters: spelt out letter by letter
COUNTING = 6          # this many lines whose numbers go up by one: an invented list
_NUMBER = re.compile(r"^\s*(?:\d+[.)]\s*)?(-?\d+)\s*$")
_LEAD_IN = re.compile(r"^\s*(the )?(text|visible text)[^:\n]{0,40}:\s*$", re.IGNORECASE)


def _cycle_at_end(kept: list[str]) -> int:
    """The length of a cycle repeated REPEATS times at the end of `kept`, or 0."""
    tail = [k.strip() for k in kept]
    for period in range(1, CYCLE + 1):
        span = period * REPEATS
        if len(tail) >= span and all(tail[-span + i] == tail[-span + i % period] for i in range(span)):
            return period
    return 0


def _cut_loops(lines: list[str]) -> tuple[list[str], bool]:
    kept: list[str] = []
    for line in lines:
        kept.append(line)
        period = _cycle_at_end(kept)
        if period:  # a line or a short cycle a third time: keep one round of it and stop
            return kept[:len(kept) - period * (REPEATS - 1)], True
        if len(kept) >= SHORT_RUN and all(0 < len(k.strip()) <= 2 for k in kept[-SHORT_RUN:]):
            return kept[:-SHORT_RUN], True  # letters one per line: none of the run is kept
        numbers = [_NUMBER.match(k) for k in kept[-COUNTING:]]
        if len(numbers) == COUNTING and all(numbers):
            values = [int(m.group(1)) for m in numbers]
            if all(b - a == 1 for a, b in zip(values, values[1:])):
                return kept[:-COUNTING], True  # an invented counting list: none of it is kept
    return kept, False


def _whole(text: str) -> str:
    """Characters a model split into UTF-16 halves inside its JSON (an emoji as two escapes) joined again; a half left
    alone becomes U+FFFD, so nothing written later fails on it."""
    return text.encode("utf-16", "surrogatepass").decode("utf-16", "replace")


def _json_string_at(answer: str, key: str) -> str | None:
    """The value of `"key": "..."` in an answer, even one cut off inside that string; None when the key is absent."""
    found = re.search(r'"' + key + r'"\s*:\s*"', answer)
    if not found:
        return None
    rest = answer[found.end():]
    for trim in range(7):  # a cut can fall inside an escape (\, \u12): drop up to that much
        try:
            return json.decoder.scanstring('"' + rest[:len(rest) - trim] + '"', 1)[0]
        except ValueError:
            continue
    return None


def _cut_short_json(answer: str) -> dict[str, str] | None:
    """The forced JSON cut off by the token limit (a long list read to the end): what it holds so far."""
    if not answer.startswith("{"):
        return None
    text = _json_string_at(answer, "text")
    if text is None:
        return None
    return {"text": text, "description": _json_string_at(answer, "description") or ""}


def looping(answer: str) -> bool:
    """Whether the text of an answer still being written has fallen into a loop (then the rest is not worth waiting
    for: a model counting to the token limit took 29 s on one picture)."""
    found = _cut_short_json(answer) if answer.startswith("{") else {"text": answer}
    return bool(found) and _cut_loops(found["text"].splitlines())[1]


def ask(opener, base: str, key: str, picture_bmp: bytes, timeout: float = 600) -> str:
    """The model's raw answer about one picture, streamed; the request is dropped (llama-server then stops) as soon as
    the text loops. The answer may then be cut short: `clean_reading` takes it as it is."""
    picture = base64.b64encode(picture_bmp).decode()
    body = {"messages": [{"role": "user", "content": [
        {"type": "image_url", "image_url": {"url": f"data:image/bmp;base64,{picture}"}},
        {"type": "text", "text": PROMPT}]}], **SAMPLING, "stream": True}
    request = urllib.request.Request(base + "/v1/chat/completions", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"})
    answer = ""
    with opener.open(request, timeout=timeout) as response:
        for line in response:
            if not line.startswith(b"data: "):
                continue
            data = line[6:].strip()
            if data == b"[DONE]":
                break
            delta = (json.loads(data)["choices"][0].get("delta") or {}).get("content") or ""
            answer += delta
            if "\\n" in delta and looping(answer):  # checked at line ends only
                log.info("vision: the answer fell into a loop; stopped it")
                break
    return answer


def clean_reading(answer: str) -> tuple[str, str, bool]:
    """(text, description, cut) from a model's answer: the text without lead-ins and loops ("" when there is none),
    the description, and whether a loop was cut (the text is then not to be trusted whole). The answer is the forced
    JSON (`SCHEMA`); a plain `TEXT:` / `DESCRIPTION:` answer is still understood (a server without the schema)."""
    answer = _whole(answer.strip())
    short = False
    try:
        found = json.loads(answer)
    except ValueError:
        found = _cut_short_json(answer)
        short = found is not None
    if isinstance(found, dict) and "text" in found:
        text = _whole(str(found.get("text") or ""))
        lines = [line for line in text.splitlines() if not _LEAD_IN.match(line)]
        if len(lines) == 1 and lines[0].strip().upper() in ("NONE", "NONE.", "(NONE)", "NO TEXT"):
            lines = []
        kept, cut = _cut_loops(lines)
        return "\n".join(kept).strip(), " ".join(_whole(str(found.get("description") or "")).split()), cut or short
    description = ""
    found = re.search(r"^\s*DESCRIPTION:\s*(.*)$", answer, re.IGNORECASE | re.MULTILINE)
    if found:
        description = found.group(1).strip()
        answer = answer[:found.start()]
    answer = re.sub(r"^\s*TEXT:\s*", "", answer, flags=re.IGNORECASE)
    lines = [line for line in answer.splitlines() if not _LEAD_IN.match(line)]
    while lines and not lines[0].strip():
        lines.pop(0)
    if len(lines) == 1 and lines[0].strip().upper() in ("NONE", "NONE.", "(NONE)", "NO TEXT"):
        return "", description, False
    kept, cut = _cut_loops(lines)
    return "\n".join(kept).strip(), description, cut


# ---------------------------------------------------------------- the engine (an OCR engine of the settings' list)

import base64  # noqa: E402
import ctypes  # noqa: E402
import logging  # noqa: E402
import secrets  # noqa: E402
import socket  # noqa: E402
import subprocess  # noqa: E402
import tempfile  # noqa: E402
import time  # noqa: E402
import urllib.request  # noqa: E402
from pathlib import Path  # noqa: E402

from . import config  # noqa: E402

log = logging.getLogger(__name__)

# key -> (title, model file, projector file), in third_party/models (ALLOWLIST.md, Q72)
MODELS = {
    "vision-4b": ("Qwen3.5-4B", "Qwen3.5-4B-Q4_K_M.gguf", "Qwen3.5-4B-mmproj-F16.gguf"),
    "vision-0.8b": ("Qwen3.5-0.8B", "Qwen3.5-0.8B-Q8_0.gguf", "Qwen3.5-0.8B-mmproj-F16.gguf"),
}
MAX_SIDE = 1792          # pixels of the longer side: about the 3,072 picture tokens allowed (never shrunk further)
SERVER = config.ROOT / "build" / "llama" / "bin" / "llama-server.exe"
CYRILLIC = re.compile(r"[\u0400-\u04ff]")


class Unavailable(Exception):
    pass


def to_bmp(data: bytes, max_side: int = MAX_SIDE) -> bytes:
    """The picture decoded by Windows (WIC), turned upright, scaled to `max_side`, as a plain BMP: what the model
    reads, so llama.cpp's own image decoder never parses a file from a chat."""
    dll_path = config.BIN_DIR / "win_ocr.dll"
    dll = ctypes.CDLL(str(dll_path))
    if not hasattr(dll, "wo_to_bmp"):
        raise Unavailable("win_ocr.dll is older than the picture converter: scripts\\build-win-ocr.cmd")
    dll.wo_to_bmp.argtypes = [ctypes.c_char_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_wchar_p]
    dll.wo_to_bmp.restype = ctypes.c_int32
    with tempfile.TemporaryDirectory(dir=config.OUTPUT_DIR, prefix=".vision-") as work:
        out = Path(work) / "picture.bmp"
        code = dll.wo_to_bmp(data, len(data), max_side, str(out))
        if code != 0 or not out.exists():
            raise RuntimeError(f"Windows could not decode the picture (code {code})")
        return out.read_bytes()


class VisionEngine:
    """Text and a description of each picture from a vision model in llama-server (one process for the whole run,
    127.0.0.1, a random port and key, thinking off, the answer forced into `SCHEMA`). Started on first use."""
    version = "1"
    languages = ()
    uses_gpu = True

    def __init__(self, key: str):
        if key not in MODELS:
            raise Unavailable(f"unknown vision model {key!r}")
        self.name = key
        self.title, weights, projector = MODELS[key]
        models = config.ROOT / "third_party" / "models"
        self.weights, self.projector = models / weights, models / projector
        for needed in (SERVER, self.weights, self.projector):
            if not needed.exists():
                raise Unavailable(f"{needed.name} is missing (scripts\\build-llama.cmd, ALLOWLIST.md)")
        self._server: subprocess.Popen | None = None
        self._base = self._key = ""
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # localhost: never a proxy
        self.runs_on = "the GPU (llama.cpp places what fits)"

    def _start(self) -> None:
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        self._key = secrets.token_urlsafe(16)
        command = [str(SERVER), "-m", str(self.weights), "--mmproj", str(self.projector), "--host", "127.0.0.1",
                   "--port", str(port), "--api-key", self._key, "--no-webui", "--offline", "--jinja", "-c", "4096",
                   "--image-max-tokens", "3072", "--chat-template-kwargs", json.dumps({"enable_thinking": False})]
        self._server = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self._base = f"http://127.0.0.1:{port}"
        started = time.monotonic()
        while time.monotonic() - started < 300:
            if self._server.poll() is not None:
                raise RuntimeError(f"{self.title}: llama-server stopped while loading the model")
            try:
                self._opener.open(urllib.request.Request(self._base + "/health",
                                                         headers={"Authorization": f"Bearer {self._key}"}), timeout=2)
                log.info("vision: %s loaded in %.0f s", self.title, time.monotonic() - started)
                return
            except OSError:
                time.sleep(1)
        raise RuntimeError(f"{self.title}: llama-server did not get ready in 5 minutes")

    def read_full(self, data: bytes) -> tuple[str, str, str, bool]:
        """(text, language, description, loop cut) of one picture."""
        if self._server is None or self._server.poll() is not None:
            self._start()
        text, description, cut = clean_reading(ask(self._opener, self._base, self._key, to_bmp(data)))
        language = "ru" if CYRILLIC.search(text) else ("en" if text else "")
        return text, language, description, cut

    def read(self, data: bytes) -> tuple[str, str]:
        text, language, _, _ = self.read_full(data)
        return text, language

    def close(self) -> None:
        if self._server is not None and self._server.poll() is None:
            self._server.terminate()
            try:
                self._server.wait(30)
            except subprocess.TimeoutExpired:
                self._server.kill()
        self._server = None
