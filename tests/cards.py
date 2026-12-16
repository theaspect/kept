"""Reading message cards in tests (D100): a card is `<kept-message ... data-card="{json}">`, drawn in the browser.
`unfold` puts each card's data in place as text: its tag (class, id, data-day...) and every string in its view model,
so the HTML still made on the server (in its *_html fields) reads as before; `cards` gives the view models."""

import html
import json
import re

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
        return f'<kept-message {m.group(1)}>{"".join(_strings(card))}</kept-message>'
    return CARD.sub(one, page)


def cards(page: str) -> dict[int, dict]:
    """Each card's view model by message id."""
    found = [json.loads(html.unescape(m.group(2))) for m in CARD.finditer(page)]
    return {c["id"]: c for c in found}
