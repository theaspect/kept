"""Reading message cards in tests (D100): a card is `<kept-message ... data-card="{json}">`, drawn in the browser.
`unfold` puts each card's data in place as text: its tag (class, id, data-day...) and every string in its view model,
so the HTML still made on the server (in its *_html fields) reads as before; `cards` gives the view models. The
message list's pages carry parts (slice 7): `flat` writes them as text, a message as its tag, a block, a placeholder
(`moved`) or a gap note as `<block kind="dup" members="1,2" ...>` with its messages inside."""

import html
import json
import re
from typing import Any

CARD = re.compile(r'<kept-message ([^>]*?) data-card="([^"]*)"></kept-message>')


def _strings(value) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for v in value.values() for s in _strings(v)]
    if isinstance(value, list):
        return [s for v in value for s in _strings(v)]
    return []


def unfold(page: str) -> str:
    """The page with each card's view model in place as text."""

    def one(m: re.Match) -> str:
        card = json.loads(html.unescape(m.group(2)))
        return f"<kept-message {m.group(1)}>{''.join(_strings(card))}</kept-message>"

    return CARD.sub(one, page)


def cards(page: str) -> dict[int, dict]:
    """Each card's view model by message id."""
    found = [json.loads(html.unescape(m.group(2))) for m in CARD.finditer(page)]
    return {c["id"]: c for c in found}


def flat(items: list[dict[str, Any]]) -> str:
    """A list page's items (each with its `parts`) as one text: cards and unfold read it."""
    return "".join(_part(part) for item in items for part in item.get("parts") or [])


def _part(part: dict[str, Any]) -> str:
    if part["t"] == "message":
        attrs = "".join(f' {k}="{html.escape(str(v))}"' for k, v in part["attrs"].items())
        return f'<kept-message{attrs} data-card="{html.escape(json.dumps(part["card"], ensure_ascii=False))}"></kept-message>'
    fields = "".join(f' {k}="{_value(v)}"' for k, v in part.items() if k not in ("t", "parts"))
    return f"<{part['t']}{fields}>{''.join(_part(p) for p in part.get('parts') or [])}</{part['t']}>"


def _value(value: Any) -> str:
    if isinstance(value, list):
        return ",".join(_value(v) for v in value)
    if isinstance(value, dict):
        return " ".join(f"{k}:{_value(v)}" for k, v in value.items())
    return html.escape(str(value), quote=False)


def parts(items: list[dict[str, Any]], kind: str) -> list[dict[str, Any]]:
    """Every part of one kind ("block", "moved", "gap"...) in a page's items, in order, however deep."""
    found: list[dict[str, Any]] = []

    def walk(seq):
        for part in seq:
            if part["t"] == kind:
                found.append(part)
            walk(part.get("parts") or [])

    for item in items:
        walk(item.get("parts") or [])
    return found
