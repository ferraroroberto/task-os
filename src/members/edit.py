"""The rules for editing the install's members (Settings → Team members, You are).

Each function takes the running :class:`~src.config.AppConfig` and answers the
new ``(people, you)`` pair, which :func:`src.config.save_members` writes. Rows
and sign-ins key on a member's id, so an id is made once (the slug of the first
name) and never changes: a rename changes only ``name``, and shows everywhere at
once. The first member is the install owner and cannot be removed. Names stay
unique (ignoring case), because team mode's name step and a team sign-in find a
member by name.
"""

from __future__ import annotations

from src.config import AppConfig
from src.members.people import Person, clean_member_name, new_member_id
from src.tasks.schema import NotFound, RepoError, ValidationError

Members = tuple[tuple[Person, ...], str]


class NameTaken(RepoError):
    """Another member already has that name."""

    code = "name_taken"
    http_status = 409


class OwnerRequired(RepoError):
    """The install owner is the first member and stays one."""

    code = "owner_required"
    http_status = 409


def _member(config: AppConfig, member_id: str) -> Person:
    person = config.person(member_id)
    if person is None:
        raise NotFound(f"no member {member_id!r}")
    return person


def _unique_name(config: AppConfig, raw: str, *, other_than: str | None = None) -> str:
    try:
        name = clean_member_name(raw)
    except ValueError as exc:
        raise ValidationError(str(exc)) from exc
    if any(p.name.casefold() == name.casefold() and p.id != other_than for p in config.people):
        raise NameTaken(f"{name} is already a member")
    return name


def add_member(config: AppConfig, name: str) -> tuple[Members, Person]:
    """A new member after the others, with an id made from the name."""
    clean = _unique_name(config, name)
    person = Person(new_member_id(clean, config.people), clean)
    return ((*config.people, person), config.you), person


def rename_member(config: AppConfig, member_id: str, name: str) -> Members:
    """The same member under a new name; the id, and every row naming it, stay."""
    _member(config, member_id)
    clean = _unique_name(config, name, other_than=member_id)
    people = tuple(Person(p.id, clean) if p.id == member_id else p for p in config.people)
    return people, config.you


def remove_member(config: AppConfig, member_id: str) -> Members:
    """The members without ``member_id``; when it was You are, that falls back
    to the first member. The caller moves the member's tasks first."""
    _member(config, member_id)
    if member_id == config.owner.id:
        raise OwnerRequired("the install owner is the first member and cannot be removed")
    people = tuple(p for p in config.people if p.id != member_id)
    return people, "" if config.you == member_id else config.you


def check_reassign_target(config: AppConfig, member_id: str, target: str) -> Person:
    """The member a leaving member's tasks move to: someone who stays."""
    person = config.person(target)
    if person is None or target == member_id:
        raise ValidationError("reassign_to must be another member")
    return person


def pick_you(config: AppConfig, member_id: str) -> Members:
    """You are: the member this install acts as."""
    _member(config, member_id)
    return config.people, member_id
