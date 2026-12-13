"""Day ranges in local time, shared by the command line and the viewer. Both ends are optional."""

from datetime import datetime, timedelta


def day_start(text: str | None) -> int | None:
    """YYYY-MM-DD (local time) -> Unix time of 00:00:00 that day; None or empty -> None (open)."""
    if not text:
        return None
    return int(datetime.strptime(text, "%Y-%m-%d").astimezone().timestamp())


def day_end(text: str | None) -> int | None:
    """YYYY-MM-DD (local time) -> Unix time of 23:59:59 that day; None or empty -> None (open)."""
    if not text:
        return None
    day = datetime.strptime(text, "%Y-%m-%d").astimezone()
    return int((day + timedelta(days=1)).timestamp()) - 1


def valid(text: str | None) -> bool:
    if not text:
        return True
    try:
        datetime.strptime(text, "%Y-%m-%d")
        return True
    except ValueError:
        return False
