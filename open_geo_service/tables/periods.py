"""Table periods: the first day a period is stored by, its last day, and the label it is read by.

A table stores each period as its first day; these turn any day into that start, a start into
the period's last day and its label (`2026-01`, `2026-Q1`), and sets of starts into ranges.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import UTC, date, datetime, timedelta


def start_of_period(day: date, period_type: str | None) -> date:
    """The first day of the *period_type* period that contains *day*; *day* itself for any other.

    Producers label a period by different days: pandas resampling dates a month by its last day
    and a week by its Sunday, while OGS stores date them by their first. Storing the start keeps
    one key per period, so a revision replaces a value rather than standing beside it.
    """
    from open_geo_service.shared.time import dekad_start

    if period_type == "weekly":
        return day - timedelta(days=day.weekday())
    if period_type == "dekadal":
        return dekad_start(day)
    if period_type == "monthly":
        return day.replace(day=1)
    if period_type == "quarterly":
        return day.replace(month=3 * ((day.month - 1) // 3) + 1, day=1)
    if period_type == "yearly":
        return day.replace(month=1, day=1)
    return day


def end_of_period(start: date, period_type: str | None) -> date | None:
    """The last day, inclusive, of the *period_type* period starting on *start*; None for a type without one."""
    import calendar

    from open_geo_service.shared.time import dekad_bounds

    if period_type == "daily":
        return start
    if period_type == "weekly":
        return start + timedelta(days=6)
    if period_type == "dekadal":
        return dekad_bounds(start)[1]
    if period_type in ("monthly", "quarterly"):
        month = start.month + (2 if period_type == "quarterly" else 0)
        return start.replace(month=month, day=calendar.monthrange(start.year, month)[1])
    if period_type == "yearly":
        return start.replace(month=12, day=31)
    return None


def period_label(day: date, period_type: str | None) -> str:
    """How OGS names the period starting on *day*, as raster datasets name theirs: `2026-01`, `2026-W01`, `2026`.

    For reading only: storage, filters and the key use the date. A dekad is named by its first
    day, as in raster datasets; a period type OGS has no name for keeps the ISO date.
    """
    from open_geo_service.shared.time import datetime_to_period_string

    if period_type == "quarterly":
        return f"{day.year:04d}-Q{(day.month - 1) // 3 + 1}"
    if period_type in ("daily", "dekadal", "weekly", "monthly", "yearly"):
        return datetime_to_period_string(datetime(day.year, day.month, day.day), period_type)
    return day.isoformat()


def period_ranges(starts: Iterable[date], period_type: str | None) -> list[tuple[str, str]]:
    """The periods starting on *starts* as ranges of labels: each run of consecutive periods as one, first and last.

    An update event's ``changes`` (docs/automation/dataset-updates.md). Built from the periods' first days,
    so every period type a table can have, quarters and dekads included, is stepped the same way.
    """
    ranges: list[tuple[date, date]] = []
    for start in sorted(set(starts)):
        last = end_of_period(ranges[-1][1], period_type) if ranges else None
        if last is not None and last + timedelta(days=1) == start:
            ranges[-1] = (ranges[-1][0], start)
        else:
            ranges.append((start, start))
    return [(period_label(first, period_type), period_label(final, period_type)) for first, final in ranges]


def start_of_label(label: str, period_type: str | None) -> date:
    """The first day of the period labelled *label*, as `period_label` names it: `2026-01`, `2026-Q1`."""
    from open_geo_service.shared.time import period_days

    quarter = re.fullmatch(r"(\d{4})-Q([1-4])", label)
    day = (
        date(int(quarter[1]), 3 * int(quarter[2]) - 2, 1)
        if quarter
        else date.fromisoformat(period_days(label, label)[0])
    )
    return start_of_period(day, period_type)


def starts_inside(starts: Iterable[date], period_type: str | None, first: datetime, end: datetime) -> list[date]:
    """The days of *starts* whose periods lie wholly inside the UTC instants from *first* to *end*, exclusive."""
    inside: list[date] = []
    for start in starts:
        after = (end_of_period(start, period_type) or start) + timedelta(days=1)
        if _midnight(start) >= first and _midnight(after) <= end:
            inside.append(start)
    return inside


def _midnight(day: date) -> datetime:
    return datetime.combine(day, datetime.min.time(), UTC)
