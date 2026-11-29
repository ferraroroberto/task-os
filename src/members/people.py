"""Who the install's members are: :class:`Person`, the implicit owner, and the
rules every member name and id follows — wherever they are read (the config
load) or written (Settings → Team members, ``src.members.edit``)."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Person:
    """One member of the install: ``id`` is what every row stores and
    what ``auth.people`` keys a secret by, ``name`` only what the screen shows."""

    id: str
    name: str


#: Who uses the install when the config names nobody: the owner, on their own.
IMPLICIT_PERSON = Person(id="me", name="Me")


MAX_MEMBER_NAME = 80


def clean_member_name(value: Any) -> str:
    """``value`` as a member name to store: trimmed, inner whitespace collapsed.
    Blank, over :data:`MAX_MEMBER_NAME` characters or with a control character
    raises ``ValueError`` — the name is written into one-line mirror comments and
    the activity feed, so a newline would corrupt both."""
    name = " ".join(str(value or "").split())
    if not name:
        raise ValueError("a name cannot be blank")
    if len(name) > MAX_MEMBER_NAME:
        raise ValueError(f"a name is at most {MAX_MEMBER_NAME} characters")
    if any(not ch.isprintable() for ch in name):
        raise ValueError("a name cannot contain control characters")
    return name


def new_member_id(name: str, people: tuple[Person, ...]) -> str:
    """The id a member named ``name`` is given once and keeps for good: the slug
    of the name, with ``-2``, ``-3`` … when that slug is already a member's."""
    base = re.sub(r"[^a-z0-9]+", "-", name.casefold()).strip("-") or "member"
    taken = {p.id for p in people}
    candidate, n = base, 2
    while candidate in taken:
        candidate, n = f"{base}-{n}", n + 1
    return candidate


def resolve_you(people: tuple[Person, ...], you: Any, legacy_name: Any) -> tuple[tuple[Person, ...], str]:
    """The members and the ``you`` id, migrating a legacy free-text ``your_name``.

    A ``you`` that names a member wins. Otherwise a ``your_name`` that matches a
    member's name (ignoring case) picks that member; on an install with only the
    implicit member it becomes that member's name (the id stays ``me``, so no row
    changes); else it joins as a new member. So no name is lost, and the result is
    the same on every load until a save writes it down."""
    picked = str(you or "").strip()
    if picked and any(p.id == picked for p in people):
        return people, picked
    if picked:
        logger.warning("⚠️ config: you %r is not a member — ignored", picked)
    name = " ".join(str(legacy_name or "").split())
    if not name:
        return people, ""
    match = next((p for p in people if p.name.casefold() == name.casefold()), None)
    if match is not None:
        return people, match.id
    if people == (IMPLICIT_PERSON,):
        return (Person(IMPLICIT_PERSON.id, name),), IMPLICIT_PERSON.id
    added = Person(new_member_id(name, people), name)
    return (*people, added), added.id
