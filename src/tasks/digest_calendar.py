"""Calendar time: the period digest's look-back at how the calendar's hours were spent.

One section of :mod:`src.tasks.digest`, off by default (:mod:`src.settings.digest`):
the timed events of the private calendar the Today lane reads, over the period,
as scheduled hours per category and each category's share of the working day.

How the hours are counted, all of it stated again in the Markdown so a reader of
the copy is never left to guess:

- **Look back only.** The period stops at the moment the digest is read, so
  an event later today is not time that was spent.
- **Per event.** Events are summed one by one: two that overlap each add their
  full length. An event with no length has no hours and is not listed; an
  all-day event is counted (``all_day``) and given no hours.
- **First match wins.** An event takes the first rule in ``digest.calendar.rules``
  that one of its keywords (a case-insensitive part of the title) or one of its
  ``ics_categories`` (an exact, case-insensitive ``CATEGORIES`` value) matches;
  an event no rule takes is :data:`UNCATEGORISED`. Titles never leave this
  module: only the rules' own category names reach the section.
- **Share of the working day** is the time *inside* ``digest.calendar.workday``
  over every working hour of the period, so the shares of a period add to at
  most the hours the calendar filled; time outside the working day is stated
  on its own line (``outside_workday_minutes``).
- **A gap is stated, never dropped.** A recurring event whose rule is not
  expanded (:mod:`src.capture.ics`) and an event whose start cannot be read are
  counted in ``recurring_not_counted`` / ``unreadable``, and a period that
  starts before the feed's first event says so in ``feed_starts`` — each makes
  the hours a minimum.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import Any

from src.capture import ics
from src.capture.calendar_lane import CalendarFetchError, CalendarService, WindowRead
from src.core import clock
from src.settings.digest import CalendarDigest, CalendarRule
from src.tasks.schema import SourceUnreadable

logger = logging.getLogger(__name__)

UNCATEGORISED = "Uncategorised"

_DAY_NAMES = ("MO", "TU", "WE", "TH", "FR", "SA", "SU")


def category_of(occurrence: ics.Occurrence, rules: tuple[CalendarRule, ...]) -> str:
    """The category of the first rule the event matches, else :data:`UNCATEGORISED`."""
    title = occurrence.summary.casefold()
    own = {c.casefold() for c in occurrence.categories}
    for rule in rules:
        if any(k.casefold() in title for k in rule.keywords) or any(c.casefold() in own for c in rule.ics_categories):
            return rule.category
    return UNCATEGORISED


def _seconds(start: datetime, end: datetime) -> float:
    return max(0.0, (end - start).total_seconds())


def _overlap(start: datetime, end: datetime, lo: datetime, hi: datetime) -> float:
    return _seconds(max(start, lo), min(end, hi))


def _days(first: date, last: date) -> list[date]:
    return [first + timedelta(days=k) for k in range((last - first).days + 1)]


def build(read: WindowRead, config: CalendarDigest, first: date, last: date, now: datetime) -> dict[str, Any]:
    """The section's data for ``first`` … ``last`` (the window ``read`` was made over), as of ``now``."""
    window, workday = read.window, config.workday
    span_start = window.at(first)
    full_end = window.at(last + timedelta(days=1))
    span_end = min(full_end, now)

    totals: dict[str, list[float]] = {}   # category → [events, seconds, seconds inside the working day]
    for occ in window.timed:
        start, end = max(occ.start, span_start), min(occ.end, span_end)
        if end <= start:
            continue
        row = totals.setdefault(category_of(occ, config.rules), [0, 0.0, 0.0])
        row[0] += 1
        row[1] += _seconds(start, end)
        row[2] += sum(
            _overlap(start, end, window.at(d, workday.start), window.at(d, workday.end))
            for d in _days(start.date(), end.date()) if d.weekday() in workday.days
        )

    capacity = sum(
        _overlap(span_start, span_end, window.at(d, workday.start), window.at(d, workday.end))
        for d in _days(first, last) if d.weekday() in workday.days
    )
    rows = [
        {
            "category": name, "events": int(events), "minutes": round(secs / 60), "workday_minutes": round(inside / 60),
            "share": round(inside / capacity, 4) if capacity else None,
        }
        for name, (events, secs, inside) in totals.items()
    ]
    rows.sort(key=lambda r: (-r["minutes"], r["category"] == UNCATEGORISED, r["category"].casefold()))
    feed_starts = window.earliest if window.earliest is not None and window.earliest > first else None
    total = sum(r["minutes"] for r in rows)
    inside_total = sum(r["workday_minutes"] for r in rows)
    return {
        "source": read.source,
        "stale": read.stale,
        "stale_reason": read.error,
        "fetched_at": read.fetched_at,
        "through": span_end.isoformat(timespec="minutes") if span_end < full_end else None,
        "total_minutes": total,
        "outside_workday_minutes": total - inside_total,
        "capacity_minutes": round(capacity / 60),
        "workday": {
            "start": f"{workday.start:%H:%M}", "end": f"{workday.end:%H:%M}",
            "days": [_DAY_NAMES[d] for d in sorted(workday.days)], "label": workday.label(),
        },
        "rules": len(config.rules),
        "rows": rows,
        "all_day": window.all_day,
        "recurring_not_counted": window.skipped_recurring,
        "unreadable": window.unreadable,
        "feed_starts": feed_starts.isoformat() if feed_starts else None,
        "minimum": bool(window.skipped_recurring or window.unreadable or feed_starts),
    }


def source(service: CalendarService, config: CalendarDigest) -> Callable[[date, date], dict[str, Any]]:
    """The digest's read of the calendar: ``(first, last) → the section's data``, or
    :class:`SourceUnreadable` with the lane's own reason (host only, never the address)."""

    def read(first: date, last: date) -> dict[str, Any]:
        try:
            got = service.window(first, last)
        except CalendarFetchError as exc:
            logger.info("ℹ️ digest calendar %s..%s: %s — %s", first, last, exc.code, exc.message)
            raise SourceUnreadable(exc.message) from None
        return build(got, config, first, last, clock.now())

    return read
