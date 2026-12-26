"""Day ranges in local time, shared by the command line and the viewer. Both ends are optional.

A search's `after:` and `before:` also take Grafana's relative times (D226): `now`, `now-1M`, `now-7d`, `now+2h`,
with `/unit` rounding to the start of that unit (`now-1M/M`: the first of last month), or, at the end of a range, to its
end (`before:now-1M/M`: before this month). `now` and the minus may be left out: `1M`, `7d/d`, `/d`. Units as Grafana's: s m h d w M y (`m` minutes, `M` months); a week starts
on Monday. Months and years move by the calendar (31 March - 1M is 28 or 29 February), in local time.
"""

import calendar
import re
from datetime import datetime, timedelta

# `now` optional and the sign minus unless given (the user: "just after:1M should be enough"): 1M = -1M = now-1M
RELATIVE = re.compile(r"(?=.)(?:now)?(?:([+-])?(\d{1,5})([smhdwMy]))?(?:/([smhdwMy]))?")
_CLOCK = {"s": "seconds", "m": "minutes", "h": "hours", "d": "days", "w": "weeks"}


def moment(text: str | None, end: bool = False, now: datetime | None = None) -> int | None:
    """A search's time as Unix time: YYYY-MM-DD the start of that day (local time), or a relative time from `now`
    (a naive local time; the clock's by default). `end`: a rounded unit gives its end (the next one's start), as an
    exclusive end. None or empty -> None (open)."""
    if not text:
        return None
    found = RELATIVE.fullmatch(text)
    if not found:
        return day_start(text)
    sign, amount, unit, rounding = found.groups()
    at = now or datetime.now()  # naive local time: days and months move by the calendar, across a clock change too
    if amount:
        at = _moved(at, int(amount) * (1 if sign == "+" else -1), unit)  # back in time unless + is written
    if rounding:
        at = _started(at, rounding)
        if end:
            at = _moved(at, 1, rounding)
    return int(at.astimezone().timestamp())


def valid_moment(text: str | None) -> bool:
    """YYYY-MM-DD or a relative time (`now-1M`), as `moment` takes them."""
    return bool(not text or RELATIVE.fullmatch(text)) or valid(text)


def _moved(at: datetime, amount: int, unit: str) -> datetime:
    if unit in "smh":  # elapsed time, across a clock change too
        return (at.astimezone() + timedelta(**{_CLOCK[unit]: amount})).astimezone().replace(tzinfo=None)
    if unit in _CLOCK:  # days and weeks by the calendar: the same time of day
        return at + timedelta(**{_CLOCK[unit]: amount})
    months = at.month - 1 + amount * (12 if unit == "y" else 1)
    year, month = at.year + months // 12, months % 12 + 1
    return at.replace(year=year, month=month, day=min(at.day, calendar.monthrange(year, month)[1]))


def _started(at: datetime, unit: str) -> datetime:
    """The start of the second, minute, hour, day, week (Monday), month or year `at` falls in."""
    at = at.replace(microsecond=0)
    if unit == "s":
        return at
    at = at.replace(second=0)
    if unit == "m":
        return at
    at = at.replace(minute=0)
    if unit == "h":
        return at
    at = at.replace(hour=0)
    if unit == "d":
        return at
    if unit == "w":
        return at - timedelta(days=at.weekday())
    return at.replace(day=1, month=1 if unit == "y" else at.month)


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
