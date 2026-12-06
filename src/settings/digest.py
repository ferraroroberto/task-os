"""The period digest's sections — which parts of the digest this machine builds.

One list for the Settings switches, the config key and the digest itself. The
machine-local choice is ``digest.sections`` in ``config/config.json``:
``{"<key>": false}`` switches a section off, ``{"<key>": true}`` switches on one
that is off by default.

A section that is off is not built at all, so none of its data reaches the card,
the copied text or the summary prompt. A section may read an outside source and
be on by default only where this install already points at that source: *Mail
filed* asks folder-explorer at ``search.folder_explorer_url``, and counts
task-os's own filings alone where it does not. A section that would bring in a
source the machine has not set up registers with ``default_on=False``.

*Calendar time* is such a section: it reads the private calendar the Today lane
reads (``calendar.ics_url``) and is on only where ``digest.sections.calendar`` is
``true``. Its two settings are machine-local too, under ``digest.calendar``:

``rules``    ``[{"category": "Admin", "keywords": ["invoice"], "ics_categories":
             ["Paperwork"]}]`` — an event takes the first rule one of whose
             keywords is a case-insensitive part of its title, or one of whose
             ``ics_categories`` is one of the event's own ``CATEGORIES``; an
             event no rule takes is *Uncategorised*.
``workday``  ``{"start": "09:00", "end": "17:30", "days": ["MO", …, "FR"]}`` — the
             hours a share is a share of.

A row that cannot be read is left out with a warning, and a workday that cannot
be read is the default one: a half-written block never breaks startup.
"""

from __future__ import annotations

import logging
from collections.abc import Collection
from dataclasses import dataclass, field
from datetime import time as clock_time

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class DigestSection:
    key: str
    label: str
    #: One line on what the section holds, shown under its row's title.
    summary: str
    #: ``False`` for a section that only an explicit ``true`` switches on.
    default_on: bool = True


#: In the order the digest's Markdown carries them.
SECTIONS: tuple[DigestSection, ...] = (
    DigestSection("tasks", "Tasks", "Closed, added, re-dated."),
    DigestSection("comments", "Comments", "What you wrote, task by task."),
    DigestSection("energy", "Energy and time", "Changes per folder and tracked time."),
    DigestSection("mail", "Mail filed", "How many mails went to each folder."),
    DigestSection(
        "calendar", "Calendar time", "Scheduled hours per category.",
        default_on=False,
    ),
    DigestSection("plan", "Plan vs reality", "How the period's opening plan went."),
    DigestSection("tangents", "Tangents", "Tasks you changed outside that plan."),
)


def section(key: str) -> DigestSection | None:
    """The section named ``key``, or ``None`` for a key that is not one."""
    return next((s for s in SECTIONS if s.key == key), None)


def default_sections() -> frozenset[str]:
    return frozenset(s.key for s in SECTIONS if s.default_on)


def ordered(on: Collection[str]) -> list[str]:
    """The keys in ``on``, in the registry's order."""
    return [s.key for s in SECTIONS if s.key in on]


def on_sections(raw: object) -> frozenset[str]:
    """The sections the ``digest.sections`` config value leaves on.

    Only a real ``true`` / ``false`` changes a section; a missing, malformed or
    stray value leaves its default, and a key that names no section is ignored.
    """
    chosen = raw if isinstance(raw, dict) else {}
    return frozenset(
        s.key for s in SECTIONS
        if (chosen[s.key] if isinstance(chosen.get(s.key), bool) else s.default_on)
    )


def sections_block(on: Collection[str]) -> dict[str, bool]:
    """The ``digest.sections`` config value: only the choices that differ from the default."""
    return {s.key: s.key in on for s in SECTIONS if (s.key in on) != s.default_on}


# ------------------------------------------------------------- calendar time
_WEEKDAYS = ("MO", "TU", "WE", "TH", "FR", "SA", "SU")


@dataclass(frozen=True)
class CalendarRule:
    """One category an event can fall in; see the module docstring."""

    category: str
    keywords: tuple[str, ...] = ()
    ics_categories: tuple[str, ...] = ()


@dataclass(frozen=True)
class Workday:
    """The hours a share is a share of: ``days`` are ``datetime.weekday()`` numbers."""

    start: clock_time = clock_time(9, 0)
    end: clock_time = clock_time(17, 30)
    days: frozenset[int] = frozenset(range(5))

    @property
    def minutes(self) -> int:
        return (self.end.hour - self.start.hour) * 60 + self.end.minute - self.start.minute

    def label(self) -> str:
        """``Mon–Fri 09:00–17:30`` for a run of days, else the names: what the Markdown says."""
        names = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
        days = sorted(self.days)
        run = days == list(range(days[0], days[-1] + 1)) and len(days) > 2
        shown = f"{names[days[0]]}–{names[days[-1]]}" if run else ", ".join(names[d] for d in days)
        return f"{shown} {self.start:%H:%M}–{self.end:%H:%M}"


@dataclass(frozen=True)
class CalendarDigest:
    """``digest.calendar``: the category rules and the working day."""

    rules: tuple[CalendarRule, ...] = ()
    workday: Workday = field(default_factory=Workday)


def _names(raw: object) -> tuple[str, ...]:
    values = raw if isinstance(raw, list) else []
    return tuple(v.strip() for v in values if isinstance(v, str) and v.strip())


def _rule(raw: object, position: int) -> CalendarRule | None:
    row = raw if isinstance(raw, dict) else {}
    category = row.get("category")
    keywords, ics_categories = _names(row.get("keywords")), _names(row.get("ics_categories"))
    if not isinstance(category, str) or not category.strip() or not (keywords or ics_categories):
        logger.warning(
            "⚠️ digest.calendar.rules[%d] ignored — it needs a category and at least one keyword or ics_categories entry",
            position,
        )
        return None
    return CalendarRule(category.strip(), keywords, ics_categories)


def _clock(raw: object) -> clock_time | None:
    try:
        return clock_time.fromisoformat(raw) if isinstance(raw, str) and len(raw) == 5 else None
    except ValueError:
        return None


def _workday(raw: object) -> Workday:
    if raw is None:
        return Workday()
    row = raw if isinstance(raw, dict) else {}
    start, end = _clock(row.get("start", "09:00")), _clock(row.get("end", "17:30"))
    names = [str(d).strip().upper() for d in row["days"]] if isinstance(row.get("days"), list) else list(_WEEKDAYS[:5])
    if start is None or end is None or start >= end or not names or not set(names) <= set(_WEEKDAYS):
        logger.warning("⚠️ digest.calendar.workday ignored — it needs HH:MM start before end and days among MO…SU")
        return Workday()
    days = frozenset(_WEEKDAYS.index(n) for n in names)
    return Workday(start, end, days)


def calendar_digest(raw: object) -> CalendarDigest:
    """The ``digest.calendar`` config value as :class:`CalendarDigest`; anything unreadable is left out."""
    block = raw if isinstance(raw, dict) else {}
    rows = block["rules"] if isinstance(block.get("rules"), list) else []
    rules = tuple(r for i, row in enumerate(rows) if (r := _rule(row, i)) is not None)
    return CalendarDigest(rules, _workday(block.get("workday")))
