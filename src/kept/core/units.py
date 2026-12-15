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
