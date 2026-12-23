"""Numbers for people: sizes in human units, counts with thousands separators (the user, 2026-12-14: "not
1234134872 MB but 1.2 GB; for numbers 3,123 messages")."""


def size(n_bytes: float) -> str:
    """'15.1 GB', '9.2 GB', '574 MB', '3.4 KB', '12 B': decimal units, one decimal below 100."""
    value = float(n_bytes or 0)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(value) < 1000 or unit == "TB":
            if unit == "B":
                return f"{value:.0f} B"
            return f"{value:.1f} {unit}" if abs(value) < 100 else f"{value:.0f} {unit}"
        value /= 1000
    return f"{value:.0f} TB"


def count(n: int, word: str = "", plural: str = "") -> str:
    """'3,123 messages', '1 message', '1,743': thousands separators, the word in the singular for exactly one."""
    if not word:
        return f"{n:,}"
    return f"{n:,} {word if n == 1 else (plural or word + 's')}"


def short(n: int) -> str:
    """'950', '2.9k', '47k', '1.2M': a count at a glance, under a stage's circle (the user, 2026-12-22: "numbers are
    too big and hard to read"); the exact figure goes in its tip."""
    n = int(n or 0)
    for limit, unit in ((1_000_000, "M"), (1_000, "k")):
        if abs(n) >= limit:
            value = n / limit
            text = f"{value:.1f}" if abs(value) < 10 else f"{value:.0f}"
            return text.removesuffix(".0") + unit
    return str(n)


def brief(n: int, word: str, plural: str = "") -> str:
    """'38k files', '1 file', '711 failed': a count at a glance with its word (the user, 2026-12-23: "38,000 should
    be human readable 38k like everywhere"); the exact figure goes in its tip."""
    return f"{short(n)} {word if n == 1 else (plural or word + 's')}"


def ago(seconds: float) -> str:
    """How long ago, short (the user, 2026-12-20: "how long ago was read. like 2d ago"): 'now', '5m ago', '3h ago',
    '2d ago', '5w ago', '3mo ago', '2y ago'; each unit from its first whole one."""
    seconds = max(0.0, float(seconds))
    for unit, length in (
        ("y", 365 * 86400),
        ("mo", 30 * 86400),
        ("w", 7 * 86400),
        ("d", 86400),
        ("h", 3600),
        ("m", 60),
    ):
        if seconds >= length:
            return f"{int(seconds // length)}{unit} ago"
    return "now"
