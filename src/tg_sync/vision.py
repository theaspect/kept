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


def clean_reading(answer: str) -> tuple[str, str, bool]:
    """(text, description, cut) from a model's answer: the text without lead-ins and loops ("" when there is none),
    the description, and whether a loop was cut (the text is then not to be trusted whole). The answer is the forced
    JSON (`SCHEMA`); a plain `TEXT:` / `DESCRIPTION:` answer is still understood (a server without the schema)."""
    answer = answer.strip()
    try:
        found = json.loads(answer)
    except ValueError:
        found = None
    if isinstance(found, dict) and "text" in found:
        lines = [line for line in str(found.get("text") or "").splitlines() if not _LEAD_IN.match(line)]
        if len(lines) == 1 and lines[0].strip().upper() in ("NONE", "NONE.", "(NONE)", "NO TEXT"):
            lines = []
        kept, cut = _cut_loops(lines)
        return "\n".join(kept).strip(), " ".join(str(found.get("description") or "").split()), cut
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
