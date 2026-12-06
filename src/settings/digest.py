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
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass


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
