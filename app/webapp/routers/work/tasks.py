"""Tasks route family — CRUD, tree, move, done, comments, links, issue, activity.

    GET    /api/tasks                    filtered flat list (summaries); descriptions=false drops them (the boot)
    POST   /api/tasks                    create → 201; with an ``external_id``
                                         (a capture source's own id) the
                                         create is idempotent — a replay gets
                                         the same task back untouched on 200
    POST   /api/tasks/bulk               {ids, status?, due?, starts?, priority?, owner?} → per-id results
    POST   /api/tasks/bulk/delete        {ids} → per-id results (subtrees go with their root)
    GET    /api/tasks/tree?root=N        nested forest (or N's subtree); descriptions=false drops them (the boot)
    GET    /api/projects                 every task with children, closed too: {id, title, depth, status}
    GET    /api/tasks/{id}               detail: links, comments, activity, children, breadcrumb
    PATCH  /api/tasks/{id}               update fields (parent_id goes through the cycle guard)
    DELETE /api/tasks/{id}               delete the task and its subtree
    POST   /api/tasks/{id}/move          {parent_id | null}
    POST   /api/tasks/{id}/done          complete (recurring → roll due)
    GET    /api/tasks/{id}/comments      thread order
    POST   /api/tasks/{id}/comments      {body, origin?, author?, screens?: [base64 image]} → 201;
                                         a screenshot is filed in the task's folder (422 no_folder
                                         when it names none, folder_unreachable when it is not here)
    GET    /api/tasks/{id}/comments/{cid}/screens/{sid}   the file, from inside the task's folder only
    PATCH  /api/tasks/{id}/comments/{cid} {body, screens?, remove_screens?: [sid]} —
                                         text and screenshots in one save; author/ts/origin stay
    DELETE /api/tasks/{id}/comments/{cid}
    GET    /api/tasks/{id}/links
    POST   /api/tasks/{id}/links         {url, label?, kind?} → 201
    PATCH  /api/tasks/{id}/links/{lid}   {url?, label?}
    DELETE /api/tasks/{id}/links/{lid}
    PUT    /api/tasks/{id}/issue         {provider, repo, number, url?, state?} → type=coding
    DELETE /api/tasks/{id}/issue         detach → type=task
    GET    /api/tasks/{id}/blockers      the tasks that block this one
    POST   /api/tasks/{id}/blockers      {blocker_id} → add (409 on a cycle/self-block)
    DELETE /api/tasks/{id}/blockers/{bid} remove one blocker
    GET    /api/activity?task=N&limit=   newest first (all tasks when no task)
    GET    /api/history?from=&to=&kind=  the viewer's own changes + comments, by day then task
    GET    /api/digest?from=&to=         the viewer's period digest (the sections this machine
                                         has on) + its Markdown + the prompt for an LLM;
                                         ``summarize`` says this machine has AI set up
    POST   /api/digest/summary           {from?, to?} → that prompt + Markdown answered by the
                                         local AI (409 off · 503 unavailable · 504 timed out)
    POST   /api/parse                    {text} → quick-add split: title, due, parent
    GET    /api/dates?phrases=a,b        {today, dates: {phrase: ISO | null}} — what each
                                         date phrase means today (the date sheet)

Query filters on the list: ``status`` (repeatable, or ``open``), ``parent``
(id or ``root``), ``project`` (descendant-of), ``due`` (``today`` · ``week``
· ``overdue`` · date), ``due_from`` / ``due_to``, ``type``, ``person``
(repeatable / comma-separated ids), ``owner`` (repeatable / comma-separated
member ids; the install owner's include every task nobody gave one),
``q`` (full text), ``updated_since``
(date), ``updated_before`` (date — the stale windows' inverse twin),
``done_on`` (date), ``done_from`` / ``done_to`` (dates — the done journal's
window; newest closing first), ``include_closed``, ``limit``.

``status`` also takes the pseudo-value ``deferred`` — not a status but
a modifier: it flips the list from awake tasks to the sleeping ones (``starts``
still in the future), intersected with any real statuses alongside it. The
split happens here, in the one presentational place that knows the URL
vocabulary; the rule itself is ``list_tasks(deferred=…)``. ``status`` also
takes ``blocked``, the same shape: narrows to tasks with an open
blocker instead of following the default hide rule; ``list_tasks(blocked=…)``
owns the rule.

``due`` and ``starts`` on create / update accept the same
natural phrases the CLI does (``tomorrow``, ``next friday``, ``this
weekend``, ``in 2 weeks``, ISO) — resolved here through
``src.core.dates.parse_date`` so the repo layer only ever sees ISO dates; an
unknown phrase is a 422, never a silently unset date.

A new task's ``owner`` is the body's, else the viewer's — the member
whose credential made the request (``src.web.auth.resolve_viewer``: the member
this install acts as on plain loopback). A subtask is its creator's, never its parent's.

The actor written to ``activity`` / ``comments`` is the body's ``actor`` /
``author`` field, else the ``X-Actor`` header, else the configured default
(``_helpers.resolve_actor``). Domain errors surface as the shared JSON
envelope via the app-level ``RepoError`` handler.
"""

from __future__ import annotations

import base64
import sqlite3
from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from app.webapp.routers._helpers import require_feature, resolve_actor
from src import tasks_repo as repo
from src.ai.digest_summary import offers_summary, summarize_digest
from src.capture import quick_add
from src.core import clock
from src.core.dates import DateParseError, parse_date
from src.core.db import get_db
from src.search.folder_explorer import FILED_TIMEOUT_S, FolderExplorerClient
from src.tasks import attachments, digest_calendar

router = APIRouter(prefix="/api", tags=["tasks"])


class TaskCreate(BaseModel):
    title: str
    #: A capture source's own stable id for the thing this task came from
    #: ``email:{onedrive}/…/mail.msg``, a WhatsApp message id. Present
    #: → the create is idempotent: the first POST makes the task (201), every
    #: replay gets that same task back untouched (200). Absent → a plain create.
    external_id: str | None = None
    parent_id: int | None = None
    code: str | None = None
    type: str | None = None
    status: str | None = None
    priority: str | None = None
    due: str | None = None
    starts: str | None = None
    recurrence: str | None = None
    recurrence_anchor: str | None = None
    recurrence_interval: int | None = None
    description: str | None = None
    folder_ref: str | None = None
    next_action: str | None = None
    person_id: int | None = None
    #: a member id; omitted → the viewer
    owner: str | None = None
    #: label ids (quick-add's ``@name``); not applied to a capture replay
    labels: list[int] | None = None
    actor: str | None = None


class TaskUpdate(BaseModel):
    """Partial update — only fields present in the JSON body are applied."""

    parent_id: int | None = None
    code: str | None = None
    title: str | None = None
    type: str | None = None
    status: str | None = None
    priority: str | None = None
    due: str | None = None
    starts: str | None = None
    recurrence: str | None = None
    recurrence_anchor: str | None = None
    recurrence_interval: int | None = None
    description: str | None = None
    folder_ref: str | None = None
    next_action: str | None = None
    person_id: int | None = None
    owner: str | None = None
    actor: str | None = None


class BulkBody(BaseModel):
    """One change applied to many tasks — the Board/Today selection.

    ``status`` takes the same vocabulary as the row select, ``complete``
    included; ``due``, ``starts`` and ``priority`` take the same values as a
    single-task update (a natural phrase for the dates, ``null`` / ``""``
    clears them). They may travel together, except ``complete`` (which rolls
    the due itself) with an explicit ``due``.

    ``starts`` and ``priority`` joined the body with the single-key row
    actions: the same keystroke has to mean the same thing on a
    selection as on one row, and the row keys snooze and cycle priority.
    ``owner`` is the bar's Set owner…: a selection reassigned at once.
    """

    ids: list[int] = Field(min_length=1, max_length=500)
    status: str | None = None
    due: str | None = None
    starts: str | None = None
    priority: str | None = None
    owner: str | None = None
    #: the exact label ids every task in ``ids`` ends up with — the row
    #: actions' Labels… (and its Undo), which groups tasks by that set
    labels: list[int] | None = None
    actor: str | None = None


class BulkDeleteBody(BaseModel):
    """The Select bar's delete — its own body, so a delete can
    never travel with a status or a date in the same request."""

    ids: list[int] = Field(min_length=1, max_length=500)


class MoveBody(BaseModel):
    parent_id: int | None = None
    actor: str | None = None


class ActorBody(BaseModel):
    actor: str | None = None


class CommentBody(BaseModel):
    #: may be empty when the comment is screenshots alone
    body: str = ""
    origin: str = "ui"
    author: str | None = None
    #: pasted images, base64 (a ``data:`` prefix is tolerated); filed in the task's folder
    screens: list[str] = []


class CommentEditBody(BaseModel):
    #: An edit corrects the text and the screenshots — author / ts / origin stay as they were.
    body: str
    #: pasted images to add, base64, as on a new comment
    screens: list[str] = []
    #: ids of the comment's screenshots to remove (files to the Recycle Bin)
    remove_screens: list[int] = []


class LinkBody(BaseModel):
    url: str
    label: str | None = None
    #: omitted → inferred from the URL by ``repo.infer_link_kind``
    kind: str | None = None


class LinkEditBody(BaseModel):
    #: a field left out is kept
    url: str | None = None
    label: str | None = None


class ParseBody(BaseModel):
    text: str
    today: str | None = None


#: The pseudo-values the status multi-select adds — see the module docstring.
DEFERRED = "deferred"
BLOCKED = "blocked"


def _resolve_dates(fields: dict[str, Any]) -> dict[str, Any]:
    """Natural date phrases → ISO (in place); ``None`` / ``""`` clear them.

    Covers every date field a client may set (``due``, ``starts``), so the two
    can never drift into accepting different vocabularies.
    """
    for field in repo.DATE_FIELDS:
        if field not in fields:
            continue
        value = fields[field]
        if value is None or str(value).strip() == "":
            fields[field] = None
            continue
        try:
            d = parse_date(str(value))
        except DateParseError as exc:
            raise repo.ValidationError(str(exc)) from exc
        fields[field] = d.isoformat() if d else None
    return fields


def _split_deferred(statuses: list[str]) -> tuple[list[str], str | None]:
    """``[…, "deferred"] → (the real statuses, "only")``; otherwise ``None``,
    which lets ``list_tasks`` follow ``include_closed``."""
    if DEFERRED not in statuses:
        return statuses, None
    return [s for s in statuses if s != DEFERRED], "only"


def _split_blocked(statuses: list[str]) -> tuple[list[str], str | None]:
    """``[…, "blocked"] → (the real statuses, "only")`` — the same
    split as ``deferred``, its own pseudo-value on the same status list."""
    if BLOCKED not in statuses:
        return statuses, None
    return [s for s in statuses if s != BLOCKED], "only"


class BlockerBody(BaseModel):
    blocker_id: int
    actor: str | None = None


class IssueBody(BaseModel):
    provider: str = "github"
    repo: str
    number: int = Field(gt=0)
    url: str | None = None
    state: str | None = None
    actor: str | None = None


# ------------------------------------------------------------------ list


@router.get("/tasks")
def list_tasks(
    status: list[str] | None = Query(default=None),
    parent: str | None = None,
    project: int | None = None,
    due: str | None = None,
    due_from: str | None = None,
    due_to: str | None = None,
    type: str | None = None,
    person: list[str] | None = Query(default=None),
    owner: list[str] | None = Query(default=None),
    labels: list[str] | None = Query(default=None),
    label_match: str | None = None,
    q: str | None = None,
    updated_since: str | None = None,
    updated_before: str | None = None,
    done_on: str | None = None,
    done_from: str | None = None,
    done_to: str | None = None,
    include_closed: bool = False,
    descriptions: bool = True,
    limit: int | None = Query(default=None, ge=1, le=1000),
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    statuses: list[str] = []
    for s in status or []:
        statuses.extend(p.strip() for p in s.split(",") if p.strip())
    statuses, deferred = _split_deferred(statuses)
    statuses, blocked = _split_blocked(statuses)
    people: list[int] = []
    for s in person or []:
        for p in s.split(","):
            if p.strip():
                try:
                    people.append(int(p))
                except ValueError as exc:
                    raise repo.ValidationError(f"person must be an id, got {p!r}") from exc
    owners = [o.strip() for s in owner or [] for o in s.split(",") if o.strip()]
    label_ids: list[int | str] = []
    for s in labels or []:
        for p in s.split(","):
            p = p.strip()
            if not p:
                continue
            if p == "none":
                label_ids.append(p)
                continue
            try:
                label_ids.append(int(p))
            except ValueError as exc:
                raise repo.ValidationError(f"labels must be ids or 'none', got {p!r}") from exc
    if label_match not in (None, "any", "all"):
        raise repo.ValidationError(f"label_match must be 'any' or 'all', got {label_match!r}")
    parent_id: int | str | None = None
    if parent is not None:
        try:
            parent_id = "root" if parent in ("root", "none", "null", "") else int(parent)
        except ValueError as exc:
            raise repo.ValidationError(f"parent must be an id or 'root', got {parent!r}") from exc
    items = repo.list_tasks(
        db,
        status=statuses or None,
        parent_id=parent_id,
        project=project,
        due=due,
        due_from=due_from,
        due_to=due_to,
        type=type,
        person_id=people or None,
        owner=owners or None,
        q=q,
        include_closed=include_closed,
        limit=limit,
        done_on=done_on,
        done_from=done_from,
        done_to=done_to,
        updated_since=updated_since,
        updated_before=updated_before,
        deferred=deferred,
        blocked=blocked,
        descriptions=descriptions,
        labels=label_ids or None,
        label_match=label_match,
    )
    return {"items": items, "count": len(items)}


@router.post("/tasks", status_code=201)
def create_task(
    body: TaskCreate, request: Request, response: Response, db: sqlite3.Connection = Depends(get_db)
) -> dict[str, Any]:
    """Create a task — idempotent when the body carries an ``external_id``.

    A capture source (the email poller here, an external one over HTTP) posts the
    source's own id; the first call creates (**201**), a replay gets the same
    task back **untouched** on **200**, so a retry after a timeout can never
    make a second Inbox task. A replay after that task was deleted is **410**
    ``capture_dismissed`` — the delete stands. Without ``external_id``
    nothing changes.
    """
    fields = _resolve_dates(
        body.model_dump(exclude={"title", "actor", "external_id", "labels"}, exclude_none=True)
    )
    if "owner" not in fields:
        viewer = getattr(request.state, "viewer", None)
        if viewer is not None and viewer.id is not None:
            fields["owner"] = viewer.id
    actor = resolve_actor(request, body.actor)
    if body.labels:
        # Checked before the create, so a stale id never leaves a half-made task.
        known = {lab["id"] for lab in repo.list_labels(db)}
        missing = [i for i in body.labels if i not in known]
        if missing:
            raise repo.ValidationError(f"no such label: {', '.join(map(str, missing))}")
    if body.external_id is None:
        task = repo.create_task(db, body.title, actor=actor, **fields)
        if body.labels:
            repo.set_task_labels(db, task["id"], body.labels, actor=actor)
            task = repo.get_task(db, task["id"])
        return task
    task, outcome = repo.capture_task(
        db, external_id=body.external_id, title=body.title, actor=actor, **fields
    )
    if outcome == "dismissed":
        raise repo.CaptureDismissed(
            f"the task captured under {body.external_id!r} was deleted; it will not be captured again"
        )
    if outcome == "unchanged":
        response.status_code = 200
    return task


@router.post("/tasks/bulk")
def bulk_tasks(
    body: BulkBody, request: Request, db: sqlite3.Connection = Depends(get_db)
) -> dict[str, Any]:
    """Apply one change to a selection of tasks.

    Declared before ``/tasks/{task_id}`` so the literal path always wins.
    ``due`` / ``starts`` are resolved **once** here: an unparseable phrase is
    one 422 for the request, not the same error repeated per id. Per-*task*
    failures (an id deleted in another tab, a status the task refuses) are
    data, not an error — they come back as ``ok: false`` rows on a 200 so the
    caller can say which ids failed and keep them selected for a retry.
    """
    changes = body.model_dump(exclude={"ids", "actor", "status", "labels"}, exclude_unset=True)
    complete = body.status == "complete"
    labels = body.labels if "labels" in body.model_fields_set else None
    if body.status is None and not changes and labels is None:
        raise repo.ValidationError(
            "a bulk change needs a status, a due date, a start date, a priority, an owner or labels"
        )
    if complete and "due" in changes:
        raise repo.ValidationError("'complete' rolls the due date itself — don't set one too")
    if body.status is not None and not complete:
        changes["status"] = body.status
    _resolve_dates(changes)
    actor = resolve_actor(request, body.actor)
    if body.status is not None or changes:
        results = repo.bulk_update(db, body.ids, actor=actor, complete=complete, **changes)
    else:
        results = [{"id": i, "ok": True} for i in body.ids]
    if labels is not None:
        results = [_apply_labels(db, r, labels or [], actor) if r["ok"] else r for r in results]
    updated = sum(1 for r in results if r["ok"])
    return {"results": results, "updated": updated, "failed": len(results) - updated}


def _apply_labels(db: sqlite3.Connection, result: dict[str, Any], labels: list[int], actor: str) -> dict[str, Any]:
    """One bulk row's label write, folded into the same per-id result shape."""
    try:
        repo.set_task_labels(db, result["id"], labels, actor=actor)
        return {"id": result["id"], "ok": True, "task": repo.get_task(db, result["id"])}
    except repo.RepoError as exc:
        # security-exempt: a RepoError message is the repo's own validation text, written for the caller
        return {"id": result["id"], "ok": False, "error": {"code": exc.code, "message": str(exc)}}


@router.post("/tasks/bulk/delete")
def bulk_delete_tasks(
    body: BulkDeleteBody, db: sqlite3.Connection = Depends(get_db)
) -> dict[str, Any]:
    """Delete a selection of tasks, subtrees included.

    Per-id results like the bulk change: an id already gone is a named
    ``ok: false`` row on a 200, never a lost batch. ``deleted`` counts every
    row that went — a selected project's children are in it even when they
    were not ticked, because the cascade does not ask.
    """
    results = repo.bulk_delete(db, body.ids)
    deleted = sum(int(r.get("deleted", 0)) for r in results if r["ok"])
    failed = sum(1 for r in results if not r["ok"])
    return {"results": results, "deleted": deleted, "failed": failed}


@router.get("/tasks/tree")
def tree(
    root: int | None = None,
    include_closed: bool = False,
    descriptions: bool = True,
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    return {"items": repo.tree(db, root, include_closed=include_closed, descriptions=descriptions)}


@router.get("/projects")
def projects(db: sqlite3.Connection = Depends(get_db)) -> dict[str, Any]:
    return {"items": repo.projects(db)}


# ---------------------------------------------------------------- detail


@router.get("/tasks/{task_id}")
def get_task(task_id: int, db: sqlite3.Connection = Depends(get_db)) -> dict[str, Any]:
    return repo.get_task(db, task_id)


@router.patch("/tasks/{task_id}")
def update_task(
    task_id: int, body: TaskUpdate, request: Request, db: sqlite3.Connection = Depends(get_db)
) -> dict[str, Any]:
    changes = _resolve_dates(body.model_dump(exclude={"actor"}, exclude_unset=True))
    return repo.update_task(db, task_id, actor=resolve_actor(request, body.actor), **changes)


@router.delete("/tasks/{task_id}")
def delete_task(task_id: int, db: sqlite3.Connection = Depends(get_db)) -> dict[str, Any]:
    return repo.delete_task(db, task_id)


@router.post("/tasks/{task_id}/move")
def move_task(
    task_id: int, body: MoveBody, request: Request, db: sqlite3.Connection = Depends(get_db)
) -> dict[str, Any]:
    return repo.move(db, task_id, body.parent_id, actor=resolve_actor(request, body.actor))


@router.post("/tasks/{task_id}/done")
def done_task(
    task_id: int,
    request: Request,
    body: ActorBody | None = None,
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    actor = resolve_actor(request, body.actor if body else None)
    return repo.done(db, task_id, actor=actor)


# -------------------------------------------------------------- comments


@router.get("/tasks/{task_id}/comments")
def list_comments(task_id: int, db: sqlite3.Connection = Depends(get_db)) -> dict[str, Any]:
    repo.get_task(db, task_id)  # 404 on an unknown task rather than an empty list
    return {"items": repo.list_comments(db, task_id)}


@router.post("/tasks/{task_id}/comments", status_code=201)
def add_comment(
    task_id: int, body: CommentBody, request: Request, db: sqlite3.Connection = Depends(get_db)
) -> dict[str, Any]:
    return repo.add_comment(
        db, task_id, body.body, author=resolve_actor(request, body.author), origin=body.origin,
        screens=[_decode_screen(raw) for raw in body.screens],
    )


def _decode_screen(raw: str) -> bytes:
    """One base64 image out of the JSON body; a ``data:image/…;base64,`` prefix is dropped."""
    try:
        return base64.b64decode(raw.split(",", 1)[-1], validate=True)
    except ValueError as exc:
        raise repo.ValidationError("a screenshot is not valid base64") from exc


@router.get("/tasks/{task_id}/comments/{comment_id}/screens/{screen_id}")
def comment_screen(
    task_id: int, comment_id: int, screen_id: int, db: sqlite3.Connection = Depends(get_db)
) -> FileResponse:
    """One screenshot's file, served only from inside the task's own folder."""
    task = repo.get_task(db, task_id)
    path, media_type = attachments.resolve_screen(db, task_id, comment_id, screen_id, task.get("folder_ref"))
    return FileResponse(path, media_type=media_type, headers={"Cache-Control": "private, no-cache"})


@router.patch("/tasks/{task_id}/comments/{comment_id}")
def update_comment(
    task_id: int, comment_id: int, body: CommentEditBody, db: sqlite3.Connection = Depends(get_db)
) -> dict[str, Any]:
    return repo.update_comment(
        db, task_id, comment_id, body.body,
        screens=[_decode_screen(raw) for raw in body.screens], remove_screens=body.remove_screens,
    )


@router.delete("/tasks/{task_id}/comments/{comment_id}")
def delete_comment(
    task_id: int, comment_id: int, db: sqlite3.Connection = Depends(get_db)
) -> dict[str, Any]:
    repo.delete_comment(db, task_id, comment_id)
    return {"id": comment_id, "deleted": 1}


# ----------------------------------------------------------------- links


@router.get("/tasks/{task_id}/links")
def list_links(task_id: int, db: sqlite3.Connection = Depends(get_db)) -> dict[str, Any]:
    repo.get_task(db, task_id)
    return {"items": repo.list_links(db, task_id)}


@router.post("/tasks/{task_id}/links", status_code=201)
def add_link(task_id: int, body: LinkBody, db: sqlite3.Connection = Depends(get_db)) -> dict[str, Any]:
    return repo.add_link(db, task_id, body.url, label=body.label, kind=body.kind)


@router.patch("/tasks/{task_id}/links/{link_id}")
def update_link(task_id: int, link_id: int, body: LinkEditBody, db: sqlite3.Connection = Depends(get_db)) -> dict[str, Any]:
    return repo.update_link(db, task_id, link_id, **body.model_dump(exclude_unset=True))


@router.delete("/tasks/{task_id}/links/{link_id}")
def remove_link(task_id: int, link_id: int, db: sqlite3.Connection = Depends(get_db)) -> dict[str, Any]:
    repo.remove_link(db, task_id, link_id)
    return {"id": link_id, "deleted": 1}


# ---------------------------------------------------------------- blockers


@router.get("/tasks/{task_id}/blockers")
def list_blockers(task_id: int, db: sqlite3.Connection = Depends(get_db)) -> dict[str, Any]:
    return {"items": repo.list_blockers(db, task_id)}


@router.post("/tasks/{task_id}/blockers", status_code=201)
def add_blocker(
    task_id: int, body: BlockerBody, request: Request, db: sqlite3.Connection = Depends(get_db)
) -> dict[str, Any]:
    return repo.add_blocker(
        db, task_id, body.blocker_id, actor=resolve_actor(request, body.actor)
    )


@router.delete("/tasks/{task_id}/blockers/{blocker_id}")
def remove_blocker(
    task_id: int, blocker_id: int, request: Request, db: sqlite3.Connection = Depends(get_db)
) -> dict[str, Any]:
    return repo.remove_blocker(db, task_id, blocker_id, actor=resolve_actor(request))


# ----------------------------------------------------------------- issue


@router.put("/tasks/{task_id}/issue")
def set_issue(
    task_id: int, body: IssueBody, request: Request, db: sqlite3.Connection = Depends(get_db)
) -> dict[str, Any]:
    return repo.set_issue_ref(
        db,
        task_id,
        provider=body.provider,
        repo=body.repo,
        number=body.number,
        url=body.url,
        state=body.state,
        actor=resolve_actor(request, body.actor),
    )


@router.delete("/tasks/{task_id}/issue")
def remove_issue(
    task_id: int, request: Request, db: sqlite3.Connection = Depends(get_db)
) -> dict[str, Any]:
    return repo.remove_issue_ref(db, task_id, actor=resolve_actor(request))


# -------------------------------------------------------------- activity


@router.get("/activity")
def activity(
    task: int | None = None,
    limit: int | None = Query(default=200, ge=1, le=5000),
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    if task is not None:
        repo.get_task(db, task)
    return {"items": repo.list_activity(db, task, limit=limit)}


def _own_actors(request: Request) -> list[str]:
    """The names the viewer's own writes are signed with: the one this request
    would write as, plus the repo's unnamed default when that is the owner's
    fallback name — a change made before the install had a name is still theirs."""
    actor = resolve_actor(request)
    config = getattr(request.app.state, "config", None)
    owner_actor = getattr(config, "install_name", None) or repo.DEFAULT_ACTOR
    if actor == owner_actor and actor != repo.DEFAULT_ACTOR:
        return [actor, repo.DEFAULT_ACTOR]
    return [actor]


@router.get("/history")
def history(
    request: Request,
    day_from: str | None = Query(default=None, alias="from"),
    day_to: str | None = Query(default=None, alias="to"),
    kind: str | None = None,
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    return repo.history(db, _own_actors(request), day_from=day_from, day_to=day_to, kind=kind)


def _own_time_people(request: Request) -> list[str]:
    """The time-tracker id whose minutes are the viewer's: none when the
    viewer is nobody established or tracks no time, so the digest says unknown."""
    viewer = getattr(request.state, "viewer", None)
    config = getattr(request.app.state, "config", None)
    if viewer is None or viewer.id is None or config is None or viewer.id not in config.time.ids:
        return []
    return [str(viewer.id)]


def _filed_mail(request: Request) -> repo.FiledSource | None:
    """folder-explorer's filed-mail read, or ``None`` where this machine does not ask it:
    the block is switched off, or no address is set."""
    config = request.app.state.config
    if "email" in config.features_off:
        return None
    client = FolderExplorerClient(config.search.folder_explorer_url, timeout_s=FILED_TIMEOUT_S)
    return client.filed if client.configured else None


def _own_digest(
    db: sqlite3.Connection, request: Request, day_from: str | None, day_to: str | None
) -> dict[str, Any]:
    """The viewer's digest, of this machine's sections: the one source for what is
    copied and what is summarized."""
    return repo.digest(
        db, _own_actors(request), day_from=day_from, day_to=day_to, people=_own_time_people(request),
        sections=request.app.state.config.digest_sections, filed=_filed_mail(request),
        calendar=digest_calendar.source(request.app.state.calendar, request.app.state.config.digest_calendar),
    )


def _can_summarize(request: Request) -> bool:
    """Whether this machine has AI set up."""
    if "ai" in request.app.state.config.features_off:
        return False
    return offers_summary(request.app.state.digest_ai)


@router.get("/digest")
def digest(
    request: Request,
    day_from: str | None = Query(default=None, alias="from"),
    day_to: str | None = Query(default=None, alias="to"),
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    out = _own_digest(db, request, day_from, day_to)
    return {**out, "prompt": repo.digest_prompt(out["sections"]), "summarize": _can_summarize(request)}


class DigestSummaryBody(BaseModel):
    day_from: str | None = Field(default=None, alias="from")
    day_to: str | None = Field(default=None, alias="to")


@router.post("/digest/summary", dependencies=[Depends(require_feature("ai"))])
def digest_summary(
    body: DigestSummaryBody, request: Request, db: sqlite3.Connection = Depends(get_db)
) -> dict[str, Any]:
    out = _own_digest(db, request, body.day_from, body.day_to)
    if not out["sections"]:
        raise repo.ValidationError("every digest section is switched off in Settings: nothing to summarize")
    client = request.app.state.digest_ai
    text = summarize_digest(client, prompt=repo.digest_prompt(out["sections"]), data=out)
    return {
        "from": out["from"], "to": out["to"], "sections": out["sections"], "summary": text, "model": client.model,
    }


# ------------------------------------------------------------- quick-add


@router.post("/parse")
def parse_quick_add(body: ParseBody, db: sqlite3.Connection = Depends(get_db)) -> dict[str, Any]:
    """Split a quick-add line: ``{title, due, due_phrase, starts, starts_phrase,
    parent, parent_ref, labels, label_ids, unknown_labels}``.

    ``parent`` is the resolved ``{id, title}`` (or ``None`` when the reference
    names nothing — the UI shows that rather than guessing); ``today`` pins
    the reference date (tests / a client in another zone).
    """
    today = None
    if body.today:
        try:
            today = date.fromisoformat(body.today)
        except ValueError as exc:
            raise repo.ValidationError(f"today must be YYYY-MM-DD (got {body.today!r})") from exc
    names = [lab["name"] for lab in repo.list_labels(db)]
    parsed = quick_add.parse(body.text, today, label_names=names)
    parsed["parent"] = quick_add.resolve_parent(db, parsed["parent_ref"])
    # Names, not ids, in the parse: the client turns them into chips and
    # sends the ids it resolves from ``GET /api/labels`` with the create.
    parsed["label_ids"] = repo.resolve_label_names(db, parsed["labels"])[0]
    return parsed


#: The most phrases one ``GET /api/dates`` resolves — the date sheet asks for four.
MAX_DATE_PHRASES = 20


@router.get("/dates")
def resolve_dates(phrases: str = Query(..., min_length=1)) -> dict[str, Any]:
    """What each date phrase resolves to today: ``{today, dates: {phrase: ISO | null}}``.

    The date sheet shows the date beside every phrase it offers. The
    phrase is still what a pick sends, so this is the same ``parse_date`` the
    write path runs, on the same clock: the date shown is the date written. An
    unknown phrase is a 422, never a blank beside it.
    """
    wanted = [p.strip() for p in phrases.split(",") if p.strip()]
    if not wanted or len(wanted) > MAX_DATE_PHRASES:
        raise repo.ValidationError(f"phrases takes 1–{MAX_DATE_PHRASES} comma-separated date phrases")
    resolved: dict[str, str | None] = {}
    for phrase in wanted:
        try:
            d = parse_date(phrase)
        except DateParseError as exc:
            raise repo.ValidationError(str(exc)) from exc
        resolved[phrase] = d.isoformat() if d else None
    return {"today": clock.today().isoformat(), "dates": resolved}
