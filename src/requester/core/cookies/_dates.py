"""Cookie date parsing and formatting (RFC 6265 section 5.1.1, the lenient algorithm)."""

import re
from datetime import UTC, datetime
from email.utils import format_datetime

__all__ = ["format_cookie_date", "parse_cookie_date"]

_TOKEN_RE = re.compile(r"[^\x09\x20-\x2f\x3b-\x40\x5b-\x60\x7b-\x7e]+")
_TIME_RE = re.compile(r"(\d{1,2}):(\d{1,2}):(\d{1,2})(?!\d)")
_DAY_RE = re.compile(r"(\d{1,2})(?!\d)")
_YEAR_RE = re.compile(r"(\d{2,4})(?!\d)")
_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")


def parse_cookie_date(text: str) -> datetime | None:
    """Parse the value of ``Expires`` into an aware UTC datetime; ``None`` if it is not a date."""
    time_parts: tuple[int, int, int] | None = None
    day: int | None = None
    month: int | None = None
    year: int | None = None
    for token in _TOKEN_RE.findall(text):
        if time_parts is None and (m := _TIME_RE.match(token)):
            time_parts = (int(m[1]), int(m[2]), int(m[3]))
        elif day is None and (m := _DAY_RE.match(token)):
            day = int(m[1])
        elif month is None and token[:3].lower() in _MONTHS:
            month = _MONTHS.index(token[:3].lower()) + 1
        elif year is None and (m := _YEAR_RE.match(token)):
            year = int(m[1])
    if time_parts is None or day is None or month is None or year is None:
        return None
    if 70 <= year <= 99:
        year += 1900
    elif 0 <= year <= 69:
        year += 2000
    hour, minute, second = time_parts
    if year < 1601 or not 1 <= day <= 31 or hour > 23 or minute > 59 or second > 59:
        return None
    try:
        return datetime(year, month, day, hour, minute, second, tzinfo=UTC)
    except ValueError:
        return None


def format_cookie_date(value: datetime) -> str:
    """Format an aware datetime as ``Wed, 01 Jan 2027 00:00:00 GMT``."""
    return format_datetime(value.astimezone(UTC), usegmt=True)
