"""Reading pictures with a vision model (Q72): the prompt, the sampling, and the clean-up of what it answers.

Small models at temperature 0 can fall into a loop: the same line again and again ("0101010"), a counting list they
invent ("1. 1945 / 2. 1946 / ..."), or a phrase repeated inside a sentence. The guards: sampling that penalises repeats
(a repeat penalty and llama.cpp's DRY sampler) with short answer limits; answers **forced into a JSON shape** by a
schema (llama.cpp turns it into a grammar: small models stop echoing the template or dropping a field); the text and
the description **asked for separately**, so a loop in one never costs the other (one answer holding both lost the
description to a loop in the text, and would lose the text to a loop in the description); each answer streamed and
dropped the moment it loops; and the clean-up, which cuts a loop and says so, so a cut reading is never kept without
that mark.
"""

import json
import re
from itertools import pairwise
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from kept.steps.ocr.ocr import OcrSettings

# What a vision model is asked by default (the [ocr] settings can change them)
VISION_TEXT_PROMPT = (
    'Put every piece of text visible in this image into "text", exactly as written, in its own language and script, '
    "without translating (an empty string if there is no text). Put each paragraph, message or caption on one line: "
    "join lines that only wrap to fit, and start a new line only where the text itself does."
)
VISION_DESCRIPTION_PROMPT = (
    'Say in one short sentence in English (at most 25 words) what this image shows. Put it into "description".'
)

# Two questions about each picture, each with its own forced shape and answer limit. The picture comes first in both,
# so llama-server reuses the first question's work on it for the second.
# The questions' wording is a setting (ocr.vision_text_prompt, ocr.vision_description_prompt): these are the
# built-in ones; the answer limits stay here. The text's was 600 tokens (about 1,800 characters): long screenshots were
# cut there, the rest never read (Q192: 1,000; a loop is still stopped as it shows, so it costs no more).
ASKS = {"text": (VISION_TEXT_PROMPT, 1000), "description": (VISION_DESCRIPTION_PROMPT, 80)}
CONTEXT = 4608  # tokens: a picture's (IMAGE_TOKENS at most), the question's, then the longest answer (4,096 was short)
IMAGE_TOKENS = 3072
SAMPLING = {
    "temperature": 0,
    "repeat_penalty": 1.1,
    "repeat_last_n": 128,
    "dry_multiplier": 0.8,
    "dry_base": 1.75,
    "dry_allowed_length": 2,
}
LOOP, LIMIT = "loop", "limit"  # why a reading is not whole: a loop was cut, or the answer limit stopped it
PHRASE = (4, 100)  # a phrase this many characters long (from, to) said REPEATS times in a row: a description loop
REPEATS = 3  # the same line, or the same short cycle of lines, this many times in a row: a loop
CYCLE = 4  # cycles up to this many lines long ("D / A / N / D / A / N ...")
SHORT_RUN = 8  # this many lines in a row of one or two characters: spelt out letter by letter
COUNTING = 6  # this many lines whose numbers go up by one: an invented list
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
            return kept[: len(kept) - period * (REPEATS - 1)], True
        if len(kept) >= SHORT_RUN and all(0 < len(k.strip()) <= 2 for k in kept[-SHORT_RUN:]):
            return kept[:-SHORT_RUN], True  # letters one per line: none of the run is kept
        numbers = [m for m in (_NUMBER.match(k) for k in kept[-COUNTING:]) if m is not None]
        if len(numbers) == COUNTING:
            values = [int(m.group(1)) for m in numbers]
            if all(b - a == 1 for a, b in pairwise(values)):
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
    rest = answer[found.end() :]
    for trim in range(7):  # a cut can fall inside an escape (\, \u12): drop up to that much
        try:
            # json's own string reader: there at run time, missing from the type stubs
            return json.decoder.scanstring('"' + rest[: len(rest) - trim] + '"', 1)[0]  # ty: ignore[missing-attribute]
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


def _cut_phrase_loop(sentence: str) -> tuple[str, bool]:
    """A sentence whose end repeats one phrase REPEATS times ("a cat and a cat and a cat and"): one round kept."""
    low, high = PHRASE
    for period in range(low, min(high, len(sentence) // REPEATS) + 1):
        tail = sentence[-period:]
        if all(sentence[len(sentence) - period * (i + 1) : len(sentence) - period * i] == tail for i in range(REPEATS)):
            return sentence[: len(sentence) - period * (REPEATS - 1)], True
    return sentence, False


def looping(answer: str, part: str = "text") -> bool:
    """Whether an answer still being written has fallen into a loop (then the rest is not worth waiting for: a model
    counting to the token limit took 29 s on one picture)."""
    if not answer.startswith("{"):
        return _cut_loops(answer.splitlines())[1] if part == "text" else _cut_phrase_loop(answer)[1]
    found = _json_string_at(answer, part)
    if found is None:
        return False
    return _cut_loops(found.splitlines())[1] if part == "text" else _cut_phrase_loop(found)[1]


def ask(
    opener: "urllib.request.OpenerDirector",
    base: str,
    key: str,
    picture_bmp: bytes,
    part: str = "text",
    timeout: float = 600,
    prompt: str | None = None,
) -> str:
    """The model's raw answer to one question (`ASKS`: "text" or "description"; `prompt`: its wording, else the
    built-in one) about one picture, streamed; the request is dropped (llama-server then stops) as soon as it loops,
    so the answer may be cut short."""
    built_in, limit = ASKS[part]
    prompt = prompt or built_in
    schema = {
        "type": "object",
        "properties": {part: {"type": "string"}},
        "required": [part],
        "additionalProperties": False,
    }
    picture = base64.b64encode(picture_bmp).decode()
    body = {
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "image_url", "image_url": {"url": f"data:image/bmp;base64,{picture}"}},
                    {"type": "text", "text": prompt},
                ],
            }
        ],
        **SAMPLING,
        "max_tokens": limit,
        "stream": True,
        "response_format": {"type": "json_schema", "json_schema": {"name": part, "schema": schema}},
    }
    request = urllib.request.Request(
        base + "/v1/chat/completions",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"},
    )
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
            at_line_end = "\\n" in delta or part != "text"  # the text is checked at line ends only
            if at_line_end and looping(answer, part):
                log.info("vision: the %s fell into a loop; stopped it", part)
                break
    return answer


def clean_description(answer: str) -> tuple[str, bool]:
    """(the description, whether a loop was cut from it) from the answer to the "description" question: one line, the
    first sentence, a repeated phrase cut to one round; a sentence stopped by the answer limit ends with "…" (cut
    short, not a loop)."""
    answer = _whole(answer.strip())
    try:
        found = json.loads(answer)
        sentence, short = str(found.get("description") or "") if isinstance(found, dict) else answer, False
    except ValueError:
        partial = _json_string_at(answer, "description")
        sentence, short = (answer, False) if partial is None else (partial, True)
    sentence, cut = _cut_phrase_loop(" ".join(_whole(sentence).split()))
    first = re.match(r"(.+?[.!?])\s+[A-Z]", sentence)  # asked alone, models went on for a paragraph: the first one
    if first:
        return first.group(1), cut
    if short and not cut and sentence:
        return sentence.rstrip(" ,;:") + "…", False
    return sentence, cut


def prompts_of(ocr_settings: "OcrSettings") -> dict[str, str]:
    """The two questions as the settings word them."""
    return {"text": ocr_settings.vision_text_prompt, "description": ocr_settings.vision_description_prompt}


def read_picture(
    opener: "urllib.request.OpenerDirector",
    base: str,
    key: str,
    picture_bmp: bytes,
    prompts: dict[str, str] | None = None,
) -> tuple[str, str, str]:
    """(text, description, cut) of one picture: the two questions (`prompts`, else the built-in ones), each cleaned;
    `cut` as clean_reading's, or LOOP when the description's loop was cut."""
    prompts = prompts or {}
    description, description_cut = clean_description(
        ask(opener, base, key, picture_bmp, "description", prompt=prompts.get("description"))
    )
    text, _, text_cut = clean_reading(ask(opener, base, key, picture_bmp, "text", prompt=prompts.get("text")))
    return text, description, text_cut or (LOOP if description_cut else "")


def clean_reading(answer: str) -> tuple[str, str, str]:
    """(text, description, cut) from a model's answer: the text without lead-ins and loops ("" when there is none),
    the description, and why the text is not whole: LOOP (a loop was cut), LIMIT (the answer limit stopped a long
    text), or "". Twelve of fourteen "loops" in one chat's log were long screenshots at the limit (2026-12-22). The
    answer is the forced JSON (`SCHEMA`); a plain `TEXT:` / `DESCRIPTION:` answer is still understood (a server without
    the schema)."""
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
        why = LOOP if cut else (LIMIT if short else "")
        return "\n".join(kept).strip(), " ".join(_whole(str(found.get("description") or "")).split()), why
    description = ""
    found = re.search(r"^\s*DESCRIPTION:\s*(.*)$", answer, re.IGNORECASE | re.MULTILINE)
    if found:
        description = found.group(1).strip()
        answer = answer[: found.start()]
    answer = re.sub(r"^\s*TEXT:\s*", "", answer, flags=re.IGNORECASE)
    lines = [line for line in answer.splitlines() if not _LEAD_IN.match(line)]
    while lines and not lines[0].strip():
        lines.pop(0)
    if len(lines) == 1 and lines[0].strip().upper() in ("NONE", "NONE.", "(NONE)", "NO TEXT"):
        return "", description, ""
    kept, cut = _cut_loops(lines)
    return "\n".join(kept).strip(), description, LOOP if cut else ""


# ---------------------------------------------------------------- the engine (an OCR engine of the settings' list)

import base64  # noqa: E402
import ctypes  # noqa: E402
import hashlib  # noqa: E402
import logging  # noqa: E402
import secrets  # noqa: E402
import socket  # noqa: E402
import subprocess  # noqa: E402
import tempfile  # noqa: E402
import time  # noqa: E402
import urllib.request  # noqa: E402
from pathlib import Path  # noqa: E402

from kept.core import config  # noqa: E402

log = logging.getLogger("kept.vision")

# key -> (title, model file, projector file), in third_party/models (ALLOWLIST.md, Q72)
MODELS = {
    "vision-4b": ("Qwen3.5-4B", "Qwen3.5-4B-Q4_K_M.gguf", "Qwen3.5-4B-mmproj-F16.gguf"),
    "vision-0.8b": ("Qwen3.5-0.8B", "Qwen3.5-0.8B-Q8_0.gguf", "Qwen3.5-0.8B-mmproj-F16.gguf"),
}
MAX_SIDE = 1792  # pixels of the longer side: about the 3,072 picture tokens allowed (never shrunk further)
SERVER = config.LLAMA_DIR / "llama-server.exe"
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
    with tempfile.TemporaryDirectory(dir=config.temp_dir(), prefix=".vision-") as work:
        out = Path(work) / "picture.bmp"
        code = dll.wo_to_bmp(data, len(data), max_side, str(out))
        if code != 0 or not out.exists():
            raise RuntimeError(f"Windows could not decode the picture (code {code})")
        return out.read_bytes()


class VisionEngine:
    """Text and a description of each picture from a vision model in llama-server (one process for the whole run,
    127.0.0.1, a random port and key, thinking off, each answer forced into its shape). Started on first use."""

    version = "2"  # 2: the text and the description asked for separately; the prompts' fingerprint is added
    languages: tuple[str, ...] = ()
    uses_gpu = True

    def __init__(self, key: str, prompts: dict[str, str] | None = None) -> None:
        if key not in MODELS:
            raise Unavailable(f"unknown vision model {key!r}")
        self.name = key
        self.title, weights, projector = MODELS[key]
        models = config.models_dir()
        self.weights, self.projector = models / weights, models / projector
        if not SERVER.exists():
            raise Unavailable(f"{SERVER.name} is missing (scripts\\build.cmd builds it)")
        for needed in (self.weights, self.projector):
            if not needed.exists():
                raise Unavailable(
                    f"{needed.name} is missing: download {key} in Settings, Data and models (or "
                    f"`kept models download {key}`)"
                )
        self._server: subprocess.Popen[bytes] | None = None
        self._base = self._key = ""
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # localhost: never a proxy
        self.runs_on = "the GPU (llama.cpp places what fits)"
        self.prompts = prompts or {part: wording for part, (wording, _) in ASKS.items()}
        wording = "\n".join(self.prompts[part] for part in sorted(self.prompts))
        self.version = f"2:{hashlib.sha256(wording.encode()).hexdigest()[:8]}"  # new wording: pictures read again

    def _start(self) -> None:
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        self._key = secrets.token_urlsafe(16)
        command = [
            str(SERVER),
            "-m",
            str(self.weights),
            "--mmproj",
            str(self.projector),
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--api-key",
            self._key,
            "--no-webui",
            "--offline",
            "--jinja",
            "-c",
            str(CONTEXT),
            "--image-max-tokens",
            str(IMAGE_TOKENS),
            "--chat-template-kwargs",
            json.dumps({"enable_thinking": False}),
        ]
        self._server = subprocess.Popen(
            command,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        self._base = f"http://127.0.0.1:{port}"
        started = time.monotonic()
        while time.monotonic() - started < 300:
            if self._server.poll() is not None:
                raise RuntimeError(f"{self.title}: llama-server stopped while loading the model")
            try:
                self._opener.open(
                    urllib.request.Request(self._base + "/health", headers={"Authorization": f"Bearer {self._key}"}),
                    timeout=2,
                )
                log.info("vision: %s loaded in %.0f s", self.title, time.monotonic() - started)
                return
            except OSError:
                time.sleep(1)
        raise RuntimeError(f"{self.title}: llama-server did not get ready in 5 minutes")

    def read_full(self, data: bytes) -> tuple[str, str, str, str]:
        """(text, language, description, why it is not whole: LOOP, LIMIT or "") of one picture."""
        if self._server is None or self._server.poll() is not None:
            self._start()
        text, description, cut = read_picture(self._opener, self._base, self._key, to_bmp(data), self.prompts)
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
