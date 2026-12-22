"""The dates of the demo world (docs/contracts/demo-world.md, section 1)."""

from __future__ import annotations

import datetime

# No generated business date is later than the demo date. The three planted
# ESG rows of section 7.6 are the one exception.
DEMO_DATE = datetime.date(2026, 12, 18)

# No availability moment (known_at) is later than this. seedlib.landing
# refuses to write a later moment.
LAST_KNOWN_AT = "2026-12-18T18:00:00Z"

# Static reference data is in force from this day.
REFERENCE_START = datetime.date(2025, 1, 1)


def iso(day: datetime.date) -> str:
    return day.isoformat()


def stamp(day: datetime.date, hour: int = 18) -> str:
    """A UTC moment on that day, written as the contracts write it."""
    return f"{day.isoformat()}T{hour:02d}:00:00Z"


def trading_days(count: int, last: datetime.date = DEMO_DATE) -> list[datetime.date]:
    """The last `count` days from Monday to Friday, ending on `last`, oldest first.

    The demo world has no holiday calendar: every weekday is a trading day.
    """
    days = []
    day = last
    while len(days) < count:
        if day.weekday() < 5:
            days.append(day)
        day -= datetime.timedelta(days=1)
    return days[::-1]


def month_ends(count: int, last: datetime.date = datetime.date(2026, 11, 30)) -> list[datetime.date]:
    """The last day of `count` months in a row, ending with the month of `last`, oldest first."""
    ends = []
    year, month = last.year, last.month
    for _ in range(count):
        first_of_next = datetime.date(year + (month == 12), month % 12 + 1, 1)
        ends.append(first_of_next - datetime.timedelta(days=1))
        year, month = (year - 1, 12) if month == 1 else (year, month - 1)
    return ends[::-1]


def add_days(day: datetime.date, count: int) -> datetime.date:
    return day + datetime.timedelta(days=count)


def next_weekday(day: datetime.date) -> datetime.date:
    """The day itself from Monday to Friday; the Monday after a Saturday or Sunday.

    Use it for a day on which people did something: an assessment, a meeting,
    a publication. The end of a month or of a quarter stays a calendar day.
    """
    while day.weekday() >= 5:
        day += datetime.timedelta(days=1)
    return day


# The two time values of static reference rows.
REFERENCE_FROM = iso(REFERENCE_START)
REFERENCE_PUBLISHED = stamp(REFERENCE_START, 9)
