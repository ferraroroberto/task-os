"""The voice capability manifest — the ``tasks`` domain of the voice connector.

    GET  /api/capabilities              → {"contract": 1, "domain": "tasks", "capabilities": [...]}
    GET  /api/voice/tasks/list|today|get    reads: arguments in the query
    POST /api/voice/tasks/add|set_dates|edit|assign|done|cancel|comment|link
                                         writes: arguments as the JSON body

The contract is project-scaffolding's architecture decision "Apps publish a
capability manifest and the voice connector only routes": the connector calls a
capability's fixed ``path`` on loopback, so the task travels in the arguments
(``task``: an id, or words of its title, through ``tasks_repo.resolve_task_ref``).
Every route here only resolves names, parses date phrases with ``src.core.dates`` and
words the answer: each one carries a spoken ``summary`` line, and every rule is
the repo layer's. Writes are logged with the actor ``voice``. Nothing deletes:
"remove" is ``cancel``. An error keeps the one envelope and adds a top-level
``detail``, the field the connector reads back.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

from src import tasks_repo as repo
from src.core.dates import DateParseError, parse_date
from src.core.db import get_db
from src.core.schema import TASK_PRIORITIES, TaskStatus
from src.settings.config import Person

router = APIRouter(tags=["capabilities"])

CONTRACT = 1
DOMAIN = "tasks"
ACTOR = "voice"
PREFIX = "/api/voice/tasks"
#: The statuses an edit may set; closing goes through ``done`` and ``cancel``.
OPEN_STATUSES = (TaskStatus.INBOX.value, TaskStatus.TODO.value, TaskStatus.STANDBY.value)
DUE_WINDOWS = ("today", "week", "overdue")
#: A spoken list stays short; the total says how many more there are.
LIST_DEFAULT, LIST_MAX = 10, 25
#: What one spoken answer reads of a long text.
SAY_MAX = 280

_TASK_ARG = {"type": ["integer", "string"], "description": "The task: its number, or words of its title."}
_DATE_ARG = "A date phrase such as today, tomorrow, friday, next week, 2027-01-15, or none to clear it."


def _args(properties: dict[str, Any], required: tuple[str, ...] = ()) -> dict[str, Any]:
    return {"type": "object", "properties": properties, "required": list(required), "additionalProperties": False}


CAPABILITIES: list[dict[str, Any]] = [
    {"id": "list", "kind": "read", "description": "List open tasks, filtered by project, person, status, priority, due window or words.",
     "args": _args({
         "project": {"type": "string", "description": "Words of the project's title."},
         "person": {"type": "string", "description": "The person the tasks are about."},
         "status": {"type": "string", "enum": list(OPEN_STATUSES)},
         "priority": {"type": "string", "enum": list(TASK_PRIORITIES)},
         "due": {"type": "string", "enum": list(DUE_WINDOWS)},
         "q": {"type": "string", "description": "Words to search titles, descriptions and comments for."},
         "limit": {"type": "integer", "minimum": 1, "maximum": LIST_MAX},
     })},
    {"id": "today", "kind": "read", "description": "What is up today: overdue tasks, tasks due today and those due later this week.",
     "args": _args({})},
    {"id": "get", "kind": "read", "description": "Read one task: its status, dates, description, subtasks, comments and links.",
     "args": _args({"task": _TASK_ARG}, ("task",))},
    {"id": "add", "kind": "write", "description": "Add a task with a title and, optionally, a due date, priority, parent task and description.",
     "args": _args({
         "title": {"type": "string", "minLength": 1},
         "due": {"type": "string", "description": _DATE_ARG},
         "priority": {"type": "string", "enum": list(TASK_PRIORITIES)},
         "parent": {**_TASK_ARG, "description": "The parent task: its number, or words of its title."},
         "description": {"type": "string"},
     }, ("title",))},
    {"id": "set_dates", "kind": "write", "description": "Move a task's due date or start date, or clear either one.",
     "args": _args({"task": _TASK_ARG, "due": {"type": "string", "description": _DATE_ARG},
                    "starts": {"type": "string", "description": _DATE_ARG}}, ("task",))},
    {"id": "edit", "kind": "write", "description": "Rename a task, or change its priority or its open status (inbox, todo, standby).",
     "args": _args({"task": _TASK_ARG, "title": {"type": "string", "minLength": 1},
                    "priority": {"type": "string", "enum": list(TASK_PRIORITIES)},
                    "status": {"type": "string", "enum": list(OPEN_STATUSES)}}, ("task",))},
    {"id": "assign", "kind": "write", "description": "Assign a task to a member: change who owns it, not the person it is about.",
     "args": _args({"task": _TASK_ARG,
                    "owner": {"type": "string", "minLength": 1,
                              "description": "The member: me, or their name or id."}}, ("task", "owner"))},
    {"id": "done", "kind": "write", "description": "Mark a task done; a repeating task moves on to its next date instead.",
     "args": _args({"task": _TASK_ARG}, ("task",))},
    {"id": "cancel", "kind": "write", "description": "Remove a task from the list by cancelling it; nothing is deleted and it can be reopened.",
     "args": _args({"task": _TASK_ARG}, ("task",))},
    {"id": "comment", "kind": "write", "description": "Add a comment to a task.",
     "args": _args({"task": _TASK_ARG, "text": {"type": "string", "minLength": 1}}, ("task", "text"))},
    {"id": "link", "kind": "write", "description": "Attach a link (a web address) to a task, with an optional label.",
     "args": _args({"task": _TASK_ARG, "url": {"type": "string", "minLength": 1}, "label": {"type": "string"}},
                   ("task", "url"))},
]
for _cap in CAPABILITIES:
    _cap["method"] = "GET" if _cap["kind"] == "read" else "POST"  # the contract's pairing; the connector drops a mismatch
    _cap["path"] = f"{PREFIX}/{_cap['id']}"


@router.get("/api/capabilities")
def capabilities() -> dict[str, Any]:
    return {"contract": CONTRACT, "domain": DOMAIN, "capabilities": CAPABILITIES}


# ------------------------------------------------------------------ wording


def _answer(fn: Callable[[], dict[str, Any]]) -> dict[str, Any] | JSONResponse:
    """Run one capability; a domain or date error becomes the envelope plus
    the top-level ``detail`` the connector speaks."""
    try:
        return fn()
    except repo.RepoError as exc:
        status, code, message = exc.http_status, exc.code, str(exc)
    except DateParseError as exc:
        status, code, message = 422, "validation_error", str(exc)
    return JSONResponse({"error": {"code": code, "message": message}, "detail": message}, status_code=status)


def _say_date(iso: str | None) -> str:
    if not iso:
        return "no date"
    d = date.fromisoformat(iso[:10])
    return f"{d.strftime('%A')} {d.day} {d.strftime('%B')}" + ("" if d.year == repo.today().year else f" {d.year}")


def _clip(text: str | None) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= SAY_MAX else text[: SAY_MAX - 1].rstrip() + "…"


def _brief(t: dict[str, Any]) -> dict[str, Any]:
    return {"id": t["id"], "title": t["title"], "status": t["status"], "priority": t["priority"],
            "due": t.get("due"), "starts": t.get("starts")}


def _name(t: dict[str, Any]) -> str:
    return f"#{t['id']} {t['title']}"


def _phrase(value: str | None) -> str | None:
    """A spoken date → ISO, ``None`` for "no date"."""
    d = parse_date(value)
    return d.isoformat() if d else None


def _spoken_member(ref: str, people: tuple[Person, ...], me: str) -> Person:
    """A spoken member → one of ``people``: ``me``, a display name or an id, in
    any case. No match or several name the members, so nobody is guessed."""
    said = " ".join(ref.split()).casefold()
    if said == "me":
        hits = [p for p in people if p.id == me]
    else:
        hits = [p for p in people if said in (p.id.casefold(), " ".join(p.name.split()).casefold())]
    if len(hits) == 1:
        return hits[0]
    members = f"the members are {', '.join(p.name for p in people)}"
    if hits:
        raise repo.AmbiguousMatch(f"{len(hits)} members match {ref!r}: {members}")
    raise repo.NotFound(f"no member is called {ref!r}: {members}")


# ------------------------------------------------------------------ reads


@router.get(f"{PREFIX}/list")
def list_tasks(
    project: str | None = None, person: str | None = None, status: str | None = None,
    priority: str | None = None, due: str | None = None, q: str | None = None,
    limit: int = LIST_DEFAULT, db: sqlite3.Connection = Depends(get_db),
) -> Any:
    def run() -> dict[str, Any]:
        if status is not None and status not in OPEN_STATUSES:
            raise repo.ValidationError(f"status must be one of {', '.join(OPEN_STATUSES)}")
        if due is not None and due not in DUE_WINDOWS:
            raise repo.ValidationError(f"due must be one of {', '.join(DUE_WINDOWS)}")
        items = repo.list_tasks(
            db, status=status or "open", due=due, q=q or None, descriptions=False,
            project=repo.resolve_task_ref(db, project) if project else None,
            person_id=repo.resolve_person_ref(db, person) if person else None,
        )
        if priority:
            items = [t for t in items if t["priority"] == priority]
        shown = items[: max(1, min(limit, LIST_MAX))]
        head = f"{len(items)} open task{'s' if len(items) != 1 else ''}"
        tail = f", the first {len(shown)}" if len(shown) < len(items) else ""
        body = "; ".join(_name(t) + (f", due {_say_date(t['due'])}" if t.get("due") else "") for t in shown)
        return {"total": len(items), "items": [_brief(t) for t in shown],
                "summary": f"{head}{tail}: {body}." if shown else f"{head}."}

    return _answer(run)


@router.get(f"{PREFIX}/today")
def today(db: sqlite3.Connection = Depends(get_db)) -> Any:
    def run() -> dict[str, Any]:
        view = repo.today_view(db)
        due = [t for group in view["due"] for t in group["items"]]
        week = [t for group in view["week"] for t in group["items"]]
        overdue = [t for t in due if t["due"] < view["today"]]
        now = [t for t in due if t["due"] == view["today"]]
        parts = [f"{len(overdue)} overdue", f"{len(now)} due today", f"{len(week)} later this week"]
        named = "; ".join(_name(t) for t in overdue + now)
        return {"today": view["today"], "overdue": [_brief(t) for t in overdue], "due_today": [_brief(t) for t in now],
                "week": [_brief(t) for t in week],
                "summary": ", ".join(parts) + (f". {named}." if named else ".")}

    return _answer(run)


@router.get(f"{PREFIX}/get")
def get(task: str, db: sqlite3.Connection = Depends(get_db)) -> Any:
    def run() -> dict[str, Any]:
        t = repo.get_task(db, repo.resolve_task_ref(db, task))
        out = {**_brief(t), "description": _clip(t.get("description")),
               "children": [_brief(c) for c in t["children"]],
               "comments": [{"author": c.get("author"), "ts": c.get("ts"), "body": _clip(c.get("body"))} for c in t["comments"]],
               "links": [{"label": link.get("label"), "url": link["url"], "kind": link["kind"]} for link in t["links"]]}
        dates = f"due {_say_date(t.get('due'))}" if t.get("due") else "no due date"
        out["summary"] = (f"{_name(t)}, {t['status']}, priority {t['priority']}, {dates}; "
                          f"{len(t['children'])} subtasks, {len(t['comments'])} comments, {len(t['links'])} links.")
        return out

    return _answer(run)


# ------------------------------------------------------------------ writes


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AddBody(_Body):
    title: str
    due: str | None = None
    priority: str | None = None
    parent: int | str | None = None
    description: str | None = None


class DatesBody(_Body):
    task: int | str
    due: str | None = None
    starts: str | None = None


class EditBody(_Body):
    task: int | str
    title: str | None = None
    priority: str | None = None
    status: str | None = None


class TaskBody(_Body):
    task: int | str


class AssignBody(_Body):
    task: int | str
    owner: str


class CommentBody(_Body):
    task: int | str
    text: str


class LinkBody(_Body):
    task: int | str
    url: str
    label: str | None = None


def _written(t: dict[str, Any], what: str) -> dict[str, Any]:
    return {"task": _brief(t), "summary": f"{what} {_name(t)}."}


@router.post(f"{PREFIX}/add")
def add(body: AddBody, db: sqlite3.Connection = Depends(get_db)) -> Any:
    def run() -> dict[str, Any]:
        fields: dict[str, Any] = {"priority": body.priority, "description": body.description}
        if body.due:
            fields["due"] = _phrase(body.due)
        if body.parent is not None:
            fields["parent_id"] = repo.resolve_task_ref(db, body.parent)
        t = repo.create_task(db, body.title, actor=ACTOR, **fields)
        due = f", due {_say_date(t['due'])}" if t.get("due") else ""
        return {"task": _brief(t), "summary": f"Added {_name(t)}{due}."}

    return _answer(run)


@router.post(f"{PREFIX}/set_dates")
def set_dates(body: DatesBody, db: sqlite3.Connection = Depends(get_db)) -> Any:
    def run() -> dict[str, Any]:
        sent = body.model_dump(exclude_unset=True)
        changes = {k: _phrase(sent[k]) for k in ("due", "starts") if k in sent}
        if not changes:
            raise repo.ValidationError("say a due date, a start date or both")
        t = repo.update_task(db, repo.resolve_task_ref(db, body.task), actor=ACTOR, **changes)
        said = ", ".join(f"{'due' if k == 'due' else 'starts'} {_say_date(t.get(k))}" for k in changes)
        return {"task": _brief(t), "summary": f"{_name(t)} now {said}."}

    return _answer(run)


@router.post(f"{PREFIX}/edit")
def edit(body: EditBody, db: sqlite3.Connection = Depends(get_db)) -> Any:
    def run() -> dict[str, Any]:
        changes = body.model_dump(exclude_unset=True, exclude={"task"})
        if not changes:
            raise repo.ValidationError("say a new title, priority or status")
        if changes.get("status") is not None and changes["status"] not in OPEN_STATUSES:
            raise repo.ValidationError(f"status must be one of {', '.join(OPEN_STATUSES)}; use done or cancel to close")
        t = repo.update_task(db, repo.resolve_task_ref(db, body.task), actor=ACTOR, **changes)
        said = ", ".join(f"{k} {t[k]}" for k in changes if k != "title")
        return _written(t, "Updated" + (f" {said} on" if said else ""))

    return _answer(run)


@router.post(f"{PREFIX}/assign")
def assign(body: AssignBody, request: Request, db: sqlite3.Connection = Depends(get_db)) -> Any:
    def run() -> dict[str, Any]:
        config = request.app.state.config
        viewer = getattr(request.state, "viewer", None)
        me = viewer.id if viewer is not None and viewer.id else config.acting.id
        task_id = repo.resolve_task_ref(db, body.task)
        member = _spoken_member(body.owner, config.people, me)
        t = repo.get_task(db, task_id)
        if t["owner"] == member.id:
            return {"task": _brief(t), "summary": f"{_name(t)} is already assigned to {member.name}."}
        t = repo.update_task(db, task_id, actor=ACTOR, owner=member.id)
        return {"task": _brief(t), "summary": f"Assigned {_name(t)} to {member.name}."}

    return _answer(run)


@router.post(f"{PREFIX}/done")
def done(body: TaskBody, db: sqlite3.Connection = Depends(get_db)) -> Any:
    def run() -> dict[str, Any]:
        t = repo.done(db, repo.resolve_task_ref(db, body.task), actor=ACTOR)
        if t["status"] != TaskStatus.DONE:
            return {"task": _brief(t), "summary": f"{_name(t)} repeats: next due {_say_date(t.get('due'))}."}
        return _written(t, "Done:")

    return _answer(run)


@router.post(f"{PREFIX}/cancel")
def cancel(body: TaskBody, db: sqlite3.Connection = Depends(get_db)) -> Any:
    def run() -> dict[str, Any]:
        t = repo.set_status(db, repo.resolve_task_ref(db, body.task), TaskStatus.CANCELLED.value, actor=ACTOR)
        return _written(t, "Cancelled")

    return _answer(run)


@router.post(f"{PREFIX}/comment")
def comment(body: CommentBody, db: sqlite3.Connection = Depends(get_db)) -> Any:
    def run() -> dict[str, Any]:
        task_id = repo.resolve_task_ref(db, body.task)
        repo.add_comment(db, task_id, body.text, author=ACTOR)
        return _written(repo.get_task(db, task_id), "Commented on")

    return _answer(run)


@router.post(f"{PREFIX}/link")
def link(body: LinkBody, db: sqlite3.Connection = Depends(get_db)) -> Any:
    def run() -> dict[str, Any]:
        task_id = repo.resolve_task_ref(db, body.task)
        repo.add_link(db, task_id, body.url, label=body.label)
        return _written(repo.get_task(db, task_id), "Linked to")

    return _answer(run)
