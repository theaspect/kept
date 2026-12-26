"""What depbook (.depbook/, Q228) records as approved, for the tests that check a pin against it: the text of each
approved package's decision and facts, where its versions, commits and SHA-256 digests are written."""

import re
import tomllib
from pathlib import Path

BOOK = Path(__file__).resolve().parents[1] / ".depbook"


def approved_text() -> str:
    """Every approved package's decision and facts, as one text."""
    found = []
    for decision in sorted((BOOK / "decisions").rglob("*.md")):
        text = decision.read_text(encoding="utf-8")
        header = re.match(r"\+\+\+\n(.*?)^\+\+\+$", text, re.DOTALL | re.MULTILINE)
        if not header or tomllib.loads(header[1]).get("status") != "approved":
            continue
        facts = BOOK / "book" / decision.relative_to(BOOK / "decisions")
        found += [text, facts.read_text(encoding="utf-8") if facts.exists() else ""]
    return "\n".join(found)
