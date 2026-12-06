"""The period digest: where one person's effort went over a window of days.

A read-only aggregate over tables that already record the work — ``activity``
and ``comments`` (what changed), ``time_entries`` (tracked minutes) and
``archive_items`` (mail task-os filed) — shaped as sections and rendered as
Markdown, so the History tab can hand prompt + data to any LLM in one copy.

Mail filed also takes folder-explorer's own record of what it filed, when the
caller hands in that read (``filed``): mail filed in its sheet, window or macro
never reaches ``archive_items``. A mail in both is counted once, matched by
Message-ID or ``.msg`` path. Without that read the section says ``scope: own``,
task-os's filings only. A window starting before the first day folder-explorer has a full
record of (``since``) is still counted, marked ``partial_since`` — unknown is only for a
folder-explorer that does not answer.

Calendar time is the one section read from the calendar the Today lane reads, through
:mod:`src.tasks.digest_calendar`; it is off unless this machine switches it on.

Which sections there are, and which this machine builds, is
:mod:`src.settings.digest`. A section that is off is not read, and is absent
from the result, the Markdown and the prompt — never shown as zero or unknown.
The *comments* section lists each task I commented on in the window with how many
comments and the start of the latest one, and nowhere else carries a comment's
words. Energy still counts them per folder, as numbers.

The result's ``folders`` and ``time`` are the *energy* section; ``plan`` carries
the plan's outcomes, the *tangents* list, or both, as those two are on.

Each section carries ``state``: ``ok`` with its rows (an empty list is a real
"none"), or ``unknown`` with the reason it could not be read. A source that
cannot be read is never reported as zero, and neither is a period folder-explorer
did not record in full.

*Plan vs reality* compares the plan as it stood on the window's first day —
open tasks, created before it, that were due inside the window or high
priority then — against what happened to them: closed, moved (a new due),
worked on (any other change of mine), or untouched. A task's due, priority and
status on that day are rebuilt from the activity log: the first change to the
field on or after the day holds its old value, else the field never changed
since. Activity of mine on any task outside the plan is a *tangent*.

Every task line of the Markdown carries that task's own priority and status as
labels, so a model reading it never infers either from the list a task is in.
They are today's, except that a planned task's priority is the one it was
planned with.

The day of a change is the first ten characters of its local ISO timestamp,
the History feed's rule.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import tomllib
from collections.abc import Callable, Collection, Iterable, Sequence
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from src.clock import today
from src.placeholders import path_key
from src.settings.digest import default_sections, ordered
from src.tasks.history import comment_preview, parse_day
from src.tasks.schema import CLOSED_STATUSES, SourceUnreadable, ValidationError

logger = logging.getLogger(__name__)

#: Another filer's read of a window: ``(first fully recorded day, the mails filed between the
#: two days)``, or :class:`SourceUnreadable`.
FiledSource = Callable[[str, str], tuple[str, list[dict[str, Any]]]]

#: The calendar's read of a window: ``(first day, last day)`` → the section's data, or
#: :class:`SourceUnreadable`.
CalendarSource = Callable[[date, date], dict[str, Any]]

# A digest is counts and short lists, not a feed, so it reads a quarter at once.
MAX_WINDOW_DAYS = 92

# The default window: the last week, today included.
DEFAULT_DAYS = 7

# The prompt is text, not code: it lives with the other runtime text under assets/.
PROMPT_PATH = Path(__file__).resolve().parents[2] / "assets" / "prompts" / "period-digest.toml"

NO_FOLDER = "(no folder)"

# A Markdown list longer than this ends in "… and N more": the model needs the
# shape of the period, and a pasted prompt has to stay readable.
MD_LIST_CAP = 25

# A digest line holds the gist of a comment, shorter than the History feed's line.
COMMENT_DIGEST_CHARS = 120

_PLAN_OUTCOMES = ("done", "moved", "worked", "untouched")

# The sections built from my own changes in the window.
_FROM_CHANGES = frozenset({"tasks", "energy", "plan", "tangents"})


def _window(day_from: str | date | None, day_to: str | date | None) -> tuple[date, date]:
    end = parse_day(day_to, "to", today())
    start = parse_day(day_from, "from", end - timedelta(days=DEFAULT_DAYS - 1))
    if start > end:
        raise ValidationError("from must not be after to")
    if (end - start).days + 1 > MAX_WINDOW_DAYS:
        raise ValidationError(f"a digest window is at most {MAX_WINDOW_DAYS} days")
    return start, end


def _marks(values: Sequence[Any]) -> str:
    return ",".join("?" for _ in values)


def _section(read: Callable[[], dict[str, Any]]) -> dict[str, Any]:
    """Run one section's read; a table or column that is not there is unknown, never zero."""
    try:
        return {"state": "ok", **read()}
    except sqlite3.Error as exc:
        return {"state": "unknown", "reason": f"could not read it: {exc}"}
    except SourceUnreadable as exc:
        return {"state": "unknown", "reason": exc.reason}


def _my_changes(conn: sqlite3.Connection, actors: Sequence[str], start: str, end: str) -> list[dict[str, Any]]:
    """My activity rows and comments in the window, with the task's title and folder, oldest first."""
    m = _marks(actors)
    rows = conn.execute(
        f"""
        SELECT a.task_id, a.ts, a.field, a.old_value, a.new_value,
               t.title, t.folder_ref, t.priority, t.status
        FROM activity a JOIN tasks t ON t.id = a.task_id
        WHERE a.actor IN ({m}) AND substr(a.ts, 1, 10) BETWEEN ? AND ?
        UNION ALL
        SELECT c.task_id, c.ts, 'comment', NULL, NULL,
               t.title, t.folder_ref, t.priority, t.status
        FROM comments c JOIN tasks t ON t.id = c.task_id
        WHERE c.author IN ({m}) AND substr(c.ts, 1, 10) BETWEEN ? AND ?
        ORDER BY 2
        """,
        (*actors, start, end, *actors, start, end),
    ).fetchall()
    return [dict(r) for r in rows]


def _is_close(row: dict[str, Any]) -> bool:
    return row["field"] == "done" or (row["field"] == "status" and row["new_value"] in CLOSED_STATUSES)


def _rolls(rows: Sequence[dict[str, Any]]) -> set[tuple[int, str]]:
    """``(task, ts)`` of each recurring completion: its due rolling on, logged at
    the same moment, is the completion and not a re-plan."""
    return {(r["task_id"], r["ts"]) for r in rows if r["field"] == "done"}


def _ref(row: dict[str, Any]) -> dict[str, Any]:
    """The task a change row belongs to, as a digest list names it."""
    return {"id": row["task_id"], "title": row["title"], "priority": row["priority"], "status": row["status"]}


def _tasks(changes: list[dict[str, Any]]) -> dict[str, Any]:
    closed: dict[int, dict[str, Any]] = {}
    added: dict[int, dict[str, Any]] = {}
    slips: dict[int, dict[str, Any]] = {}
    rolls = _rolls(changes)
    for r in changes:
        tid = r["task_id"]
        if _is_close(r):
            closed[tid] = _ref(r)
        elif r["field"] == "created":
            added[tid] = _ref(r)
        elif r["field"] == "due" and r["old_value"] and (tid, r["ts"]) not in rolls:
            slip = slips.setdefault(tid, {**_ref(r), "from": r["old_value"], "moves": 0})
            slip["to"] = r["new_value"]
            slip["moves"] += 1
    return {
        "closed": list(closed.values()),
        "added": list(added.values()),
        "slips": list(slips.values()),
    }


def _one_line(body: str) -> str:
    """A comment's start on one line, marked where it was cut."""
    text = " ".join(body.split())
    short = comment_preview(text, COMMENT_DIGEST_CHARS)
    return short if short == text else short.rstrip() + "…"


def _comments(conn: sqlite3.Connection, actors: Sequence[str], start: str, end: str) -> dict[str, Any]:
    """The tasks I commented on in the window, the most commented first and, among
    equals, the latest commented: each with its count and its latest comment."""
    rows = conn.execute(
        f"""
        SELECT c.task_id, c.body, t.title, t.priority, t.status
        FROM comments c JOIN tasks t ON t.id = c.task_id
        WHERE c.author IN ({_marks(actors)}) AND substr(c.ts, 1, 10) BETWEEN ? AND ?
        ORDER BY c.ts DESC, c.id DESC
        """,
        (*actors, start, end),
    ).fetchall()
    by: dict[int, dict[str, Any]] = {}
    for r in rows:
        task = by.setdefault(r["task_id"], {**_ref(dict(r)), "count": 0, "latest": _one_line(r["body"])})
        task["count"] += 1
    return {"total": len(rows), "rows": sorted(by.values(), key=lambda c: -c["count"])}


def _folders(changes: list[dict[str, Any]]) -> dict[str, Any]:
    by: dict[str, dict[str, Any]] = {}
    for r in changes:
        folder = r["folder_ref"] or NO_FOLDER
        row = by.setdefault(folder, {"folder": folder, "changes": 0, "comments": 0})
        row["comments" if r["field"] == "comment" else "changes"] += 1
    rows = sorted(by.values(), key=lambda f: (-(f["changes"] + f["comments"]), f["folder"]))
    return {"rows": rows}


def _time(conn: sqlite3.Connection, people: Sequence[str], start: str, end: str) -> dict[str, Any]:
    rows = conn.execute(
        f"""
        SELECT a.name AS area, c.name AS category, SUM(e.minutes) AS minutes
        FROM time_entries e
        JOIN time_categories c ON c.id = e.category_id
        JOIN time_areas a ON a.id = c.area_id
        WHERE e.person IN ({_marks(people)}) AND e.day BETWEEN ? AND ?
        GROUP BY a.id, c.id
        ORDER BY minutes DESC, a.name, c.name
        """,
        (*people, start, end),
    ).fetchall()
    out = [dict(r) for r in rows]
    return {"total_minutes": sum(r["minutes"] for r in out), "rows": out}


def _by_folder(folders: Iterable[str | None]) -> dict[str, Any]:
    """One mail per entry, counted per destination folder, the busiest first."""
    by: dict[str, dict[str, Any]] = {}
    for folder in folders:
        name = folder or NO_FOLDER
        by.setdefault(path_key(name), {"folder": name, "count": 0})["count"] += 1
    rows = sorted(by.values(), key=lambda r: (-r["count"], r["folder"]))
    return {"total": sum(r["count"] for r in rows), "rows": rows}


def _file_keys(files_json: str | None) -> set[str]:
    """The paths an archive row says it wrote; none for a column that is empty or not JSON."""
    try:
        return {path_key(str(p)) for p in json.loads(files_json or "[]")}
    except (TypeError, ValueError):
        return set()


def _mail(conn: sqlite3.Connection, start: str, end: str, filed: FiledSource | None) -> dict[str, Any]:
    own = conn.execute(
        """
        SELECT i.message_id, i.chosen_folder, i.files_json
        FROM archive_items i JOIN archive_runs r ON r.id = i.run_id
        WHERE i.status IN ('archived', 'moved')
          AND substr(COALESCE(i.decided_at, r.started_at), 1, 10) BETWEEN ? AND ?
        ORDER BY i.id
        """,
        (start, end),
    ).fetchall()
    if filed is None:
        return {"scope": "own", **_by_folder(r["chosen_folder"] for r in own)}
    since, mails = filed(start, end)
    # a period starting before the record is a partial count, said so: what folder-explorer
    # does hold is still real, and task-os's own rows cover the earlier days
    partial = {"partial_since": since} if start < since else {}
    # task-os files through folder-explorer, so its own rows are in that list too
    ids = {m.get("message_id") for m in mails} - {None, ""}
    paths = {path_key(str(m.get("path") or "")) for m in mails} - {""}
    only_own = [r for r in own if r["message_id"] not in ids and not paths & _file_keys(r["files_json"])]
    logger.info(
        "ℹ️ digest mail %s..%s: %d from folder-explorer, %d more only in task-os (of %d own rows)",
        start, end, len(mails), len(only_own), len(own),
    )
    folders = [m.get("folder") for m in mails] + [r["chosen_folder"] for r in only_own]
    return {"scope": "all", **partial, **_by_folder(folders)}


def _calendar(read: CalendarSource | None, first: date, last: date) -> dict[str, Any]:
    if read is None:
        raise SourceUnreadable("this request does not read the calendar")
    return read(first, last)


def _at_start(conn: sqlite3.Connection, start: str) -> dict[int, dict[str, Any]]:
    """Every task created before ``start`` with its due, priority and status as they were that day,
    beside today's priority and status."""
    tasks = {
        r["id"]: dict(r)
        for r in conn.execute(
            "SELECT id, title, due, priority, status, priority AS priority_now, status AS status_now "
            "FROM tasks WHERE substr(created_at, 1, 10) < ?",
            (start,),
        )
    }
    # the first change to each field on or after the day holds the value it had then
    firsts = conn.execute(
        """
        SELECT a.task_id, a.field, a.old_value FROM activity a
        JOIN (
            SELECT task_id, field, MIN(id) AS id FROM activity
            WHERE substr(ts, 1, 10) >= ? AND field IN ('due', 'priority', 'status')
            GROUP BY task_id, field
        ) f ON f.id = a.id
        """,
        (start,),
    ).fetchall()
    for r in firsts:
        task = tasks.get(r["task_id"])
        if task is not None:
            task[r["field"]] = r["old_value"]
    return tasks


def _plan(
    conn: sqlite3.Connection, changes: list[dict[str, Any]], start: str, end: str
) -> dict[str, Any]:
    plan = {
        tid: t for tid, t in _at_start(conn, start).items()
        if t["status"] not in CLOSED_STATUSES
        and ((t["due"] is not None and start <= t["due"] <= end) or t["priority"] == "high")
    }
    # closing and re-dating count whoever did them; "worked" is my own touch
    rows = [
        dict(r) for r in conn.execute(
            "SELECT task_id, ts, field, new_value FROM activity WHERE substr(ts, 1, 10) BETWEEN ? AND ? "
            "AND field IN ('done', 'status', 'due')",
            (start, end),
        )
    ]
    rolls = _rolls(rows)
    closed = {r["task_id"] for r in rows if _is_close(r)}
    moved = {r["task_id"] for r in rows if r["field"] == "due" and (r["task_id"], r["ts"]) not in rolls}
    touched: dict[int, int] = {}
    refs: dict[int, dict[str, Any]] = {}
    for r in changes:
        touched[r["task_id"]] = touched.get(r["task_id"], 0) + 1
        refs[r["task_id"]] = _ref(r)

    out: dict[str, list[dict[str, Any]]] = {k: [] for k in _PLAN_OUTCOMES}
    for tid, t in sorted(plan.items(), key=lambda kv: (kv[1]["due"] or "9999", kv[0])):
        item = {k: t[k] for k in ("title", "due", "priority", "priority_now", "status_now")}
        item["id"] = tid
        if tid in closed:
            out["done"].append(item)
        elif tid in moved:
            out["moved"].append(item)
        elif tid in touched:
            out["worked"].append(item)
        else:
            out["untouched"].append(item)
    tangents = [
        {**refs[tid], "changes": n}
        for tid, n in sorted(touched.items(), key=lambda kv: (-kv[1], kv[0]))
        if tid not in plan
    ]
    return {"planned": len(plan), **out, "tangents": tangents}


def digest(
    conn: sqlite3.Connection,
    actors: Sequence[str],
    *,
    day_from: str | date | None = None,
    day_to: str | date | None = None,
    people: Sequence[str] = (),
    sections: Collection[str] | None = None,
    filed: FiledSource | None = None,
    calendar: CalendarSource | None = None,
) -> dict[str, Any]:
    """The digest for ``actors`` between two local days (both inclusive; default
    the last seven). ``people`` are the time-tracker ids whose minutes count as
    theirs; none means the time section is unknown, not zero. ``sections`` are
    the ones to build (default: those on by default). ``filed`` is
    folder-explorer's filed-mail read; ``None`` where this machine does not ask it.
    ``calendar`` is the calendar's read; ``None`` makes the calendar section unknown."""
    if not actors:
        raise ValidationError("a digest needs at least one actor")
    start_d, end_d = _window(day_from, day_to)
    start, end = start_d.isoformat(), end_d.isoformat()
    on = default_sections() if sections is None else frozenset(sections)
    out: dict[str, Any] = {
        "from": start,
        "to": end,
        "days": (end_d - start_d).days + 1,
        "actors": list(actors),
        "sections": ordered(on),
    }

    changes: dict[str, Any] = {}
    if on & _FROM_CHANGES:
        changes = _section(lambda: {"rows": _my_changes(conn, actors, start, end)})

    def from_changes(build: Callable[[list[dict[str, Any]]], dict[str, Any]]) -> dict[str, Any]:
        return _section(lambda: build(changes["rows"])) if changes["state"] == "ok" else changes

    if "tasks" in on:
        out["tasks"] = from_changes(_tasks)
    if "comments" in on:
        out["comments"] = _section(lambda: _comments(conn, actors, start, end))
    if "energy" in on:
        out["folders"] = from_changes(_folders)
        if people:
            out["time"] = _section(lambda: _time(conn, people, start, end))
        else:
            out["time"] = {"state": "unknown", "reason": "this request is not signed in as a time-tracker member"}
    if "mail" in on:
        out["mail"] = _section(lambda: _mail(conn, start, end, filed))
    if "calendar" in on:
        out["calendar"] = _section(lambda: _calendar(calendar, start_d, end_d))
    if on & {"plan", "tangents"}:
        out["plan"] = from_changes(lambda mine: _plan_parts(_plan(conn, mine, start, end), on))
    out["markdown"] = to_markdown(out)
    return out


def _plan_parts(plan: dict[str, Any], on: Collection[str]) -> dict[str, Any]:
    """Only the halves of the plan read that are on: the outcomes, the tangents."""
    parts = {k: v for k, v in plan.items() if k != "tangents"} if "plan" in on else {}
    if "tangents" in on:
        parts["tangents"] = plan["tangents"]
    return parts


def prompt(sections: Collection[str] | None = None) -> str:
    """The instruction that goes in front of the data, assembled from the versioned
    file ``PROMPT_PATH`` so it names and asks about the sections that are on only."""
    on = default_sections() if sections is None else frozenset(sections)
    text = tomllib.loads(PROMPT_PATH.read_text(encoding="utf-8"))
    holds, questions = text["holds"], text["questions"]

    clauses = [holds[k] for k in ("tasks", "comments", "energy", "mail", "calendar") if k in on]
    if "plan" in on:
        clauses.append(holds["plan"] + (holds["plan_tangents"] if "tangents" in on else ""))
    elif "tangents" in on:
        clauses.append(holds["tangents"])
    if len(clauses) > 1:
        clauses[-1] = "and " + clauses[-1]

    asked = [questions["energy"]] if "energy" in on else []
    if on & {"tasks", "plan"}:
        asked.append(questions["outcome_after_energy" if "energy" in on else "outcome"])
    if "plan" in on:
        asked.append(questions["plan_tangents" if "tangents" in on else "plan"])
    elif "tangents" in on:
        asked.append(questions["tangents"])
    if "calendar" in on:
        asked.append(questions["calendar"])
    asked.append(questions["change"])

    rules = [text["labels"]] if on & {"tasks", "comments", "plan", "tangents"} else []
    if "calendar" in on:
        rules.append(text["calendar_rule"])
    return "\n\n".join([
        text["intro"].format(holds="; ".join(clauses)),
        text["lead"],
        "\n".join(f"{n}. {q}" for n, q in enumerate(asked, 1)),
        *rules,
        text["answer_only"],
        text["close"],
    ])


# ------------------------------------------------------------- markdown


def _hm(minutes: int) -> str:
    h, m = divmod(minutes, 60)
    return f"{h}h {m:02d}m" if h else f"{m}m"


def _n(count: int, noun: str) -> str:
    return f"{count} {noun}" + ("" if count == 1 else "s")


def _bullets(items: list[str]) -> list[str]:
    if not items:
        return ["- none"]
    lines = [f"- {s}" for s in items[:MD_LIST_CAP]]
    if len(items) > MD_LIST_CAP:
        lines.append(f"- … and {len(items) - MD_LIST_CAP} more")
    return lines


def _task(title: str, priority: str | None, status: str) -> str:
    return f"{title} [priority: {priority or 'none'}; status: {status}]"


def _named(t: dict[str, Any]) -> str:
    return _task(t["title"], t["priority"], t["status"])


def _unknown(section: dict[str, Any]) -> list[str] | None:
    return None if section["state"] == "ok" else [f"Unknown — {section['reason']}"]


def _md_tasks(s: dict[str, Any]) -> list[str]:
    if (u := _unknown(s)) is not None:
        return u
    lines = [f"### Closed ({len(s['closed'])})", *_bullets([_named(t) for t in s["closed"]])]
    lines += ["", f"### Added ({len(s['added'])})", *_bullets([_named(t) for t in s["added"]])]
    lines += ["", f"### Due dates moved ({len(s['slips'])})"]
    lines += _bullets([
        f"{_named(t)} — {t['from']} → {t['to']}" + (f" ({t['moves']} moves)" if t["moves"] > 1 else "")
        for t in s["slips"]
    ])
    return lines


def _md_comments(s: dict[str, Any]) -> list[str]:
    if (u := _unknown(s)) is not None:
        return u
    head = [f"Total: {s['total']}"] if s["rows"] else []
    return head + _bullets([f"{_named(c)} — {_n(c['count'], 'comment')}, latest: “{c['latest']}”" for c in s["rows"]])


def _md_energy(folders: dict[str, Any], time: dict[str, Any]) -> list[str]:
    lines = ["### Changes per folder"]
    lines += _unknown(folders) or _bullets([
        f"{f['folder']} — {_n(f['changes'], 'change')}, {_n(f['comments'], 'comment')}" for f in folders["rows"]
    ])
    lines += ["", "### Tracked time"]
    if (u := _unknown(time)) is not None:
        return lines + u
    lines.append(f"Total: {_hm(time['total_minutes'])}" if time["rows"] else "- none")
    if time["rows"]:
        lines += _bullets([f"{r['area']} / {r['category']} — {_hm(r['minutes'])}" for r in time["rows"]])
    return lines


def _md_mail(s: dict[str, Any]) -> list[str]:
    if (u := _unknown(s)) is not None:
        return u
    head = [] if s["scope"] == "all" else [
        "Only mail filed through task-os: folder-explorer is not asked on this machine.",
    ]
    if "partial_since" in s:
        head.append(
            f"Partial: folder-explorer has a full record from {s['partial_since']} on, so mail filed "
            "before then outside task-os is not counted."
        )
    head += [f"Total: {s['total']}"] if s["rows"] else []
    return head + _bullets([f"{r['folder']} — {r['count']}" for r in s["rows"]])


def _md_calendar(s: dict[str, Any]) -> list[str]:
    if (u := _unknown(s)) is not None:
        return u
    wd = s["workday"]
    lines = [
        "Scheduled calendar time per category, event by event: events that overlap each add their full length, "
        "all-day events have no hours, and an event no rule takes is Uncategorised.",
        f"A share is the time inside the working day ({wd['label']}) over all {_hm(s['capacity_minutes'])} of "
        "working hours in the period"
        + (f", counted up to {s['through'][:10]} {s['through'][11:16]}" if s["through"] else "") + ".",
    ]
    if not s["rules"]:
        lines.append("No category rules are set, so every event is Uncategorised.")
    if s["stale"]:
        lines.append(
            "Read from the last copy of the calendar"
            + (f" (fetched {s['fetched_at'][:16].replace('T', ' ')})" if s["fetched_at"] else "")
            + f": {s['stale_reason'] or 'it is due for a refresh'}."
        )
    if s["rows"]:
        lines.append(f"Total: {_hm(s['total_minutes'])}")
        lines += _bullets([
            f"{r['category']} — {_hm(r['minutes'])}, {_n(r['events'], 'event')}"
            + (f", {round(r['share'] * 100)}% of the working day" if r["share"] is not None else "")
            for r in s["rows"]
        ])
        lines.append(f"Outside the working day: {_hm(s['outside_workday_minutes'])}")
    else:
        lines.append("- none")
    if s["all_day"]:
        lines.append(f"All-day events: {s['all_day']} (no hours counted).")
    gaps = []
    if s["recurring_not_counted"]:
        gaps.append(f"{_n(s['recurring_not_counted'], 'recurring event')} could not be expanded")
    if s["unreadable"]:
        gaps.append(f"{_n(s['unreadable'], 'event')} could not be read")
    if s["feed_starts"]:
        gaps.append(f"the calendar feed has nothing before {s['feed_starts']}")
    if gaps:
        lines.append(f"Not counted: {'; '.join(gaps)}. These hours are a minimum.")
    return lines


def _md_plan(s: dict[str, Any]) -> list[str]:
    def label(t: dict[str, Any]) -> str:
        line = _task(t["title"], t["priority"], t["status_now"])
        notes = [f"due {t['due']}"] if t["due"] else []
        if t["priority_now"] != t["priority"]:
            notes.append(f"now priority: {t['priority_now']}")
        return f"{line} ({', '.join(notes)})" if notes else line

    lines = [
        f"Planned at the start: {_n(s['planned'], 'task')} (due in the period, whatever the priority, "
        "or high priority).",
        "A planned task's priority is the one it had at the start.",
    ]
    for key, title in (
        ("done", "Done"), ("moved", "Moved to a new date"), ("worked", "Worked on, still open"),
        ("untouched", "Untouched"),
    ):
        # the count is stated: a small model counts a list badly
        high = sum(t["priority"] == "high" for t in s[key])
        count = f"{len(s[key])}; high priority: {high}" if s[key] else "0"
        lines += ["", f"### {title} ({count})", *_bullets([label(t) for t in s[key]])]
    return lines


_TANGENTS_TITLE = "Tangents — activity outside the plan"


def _md_tangents(s: dict[str, Any], level: str) -> list[str]:
    return [
        f"{level} {_TANGENTS_TITLE} ({len(s['tangents'])})",
        *_bullets([f"{_named(t)} — {_n(t['changes'], 'change')}" for t in s["tangents"]]),
    ]


def _md_plan_and_tangents(s: dict[str, Any], on: Collection[str]) -> list[str]:
    """Tangents sit under the plan when both are on, and under their own heading alone."""
    unknown = _unknown(s)
    if "plan" not in on:
        return [f"## {_TANGENTS_TITLE}", *unknown] if unknown else _md_tangents(s, "##")
    lines = ["## Plan vs reality", *(unknown or _md_plan(s))]
    if not unknown and "tangents" in on:
        lines += ["", *_md_tangents(s, "###")]
    return lines


def to_markdown(d: dict[str, Any]) -> str:
    """The digest as Markdown: the data half of what Copy for AI puts on the clipboard."""
    lines = [f"# My period digest: {d['from']} to {d['to']} ({d['days']} days)"]
    if "tasks" in d:
        lines += ["", "## Tasks", *_md_tasks(d["tasks"])]
    if "comments" in d:
        lines += ["", "## Comments written", *_md_comments(d["comments"])]
    if "folders" in d:
        lines += ["", "## Energy", *_md_energy(d["folders"], d["time"])]
    if "mail" in d:
        lines += ["", "## Mail filed", *_md_mail(d["mail"])]
    if "calendar" in d:
        lines += ["", "## Calendar time", *_md_calendar(d["calendar"])]
    if "plan" in d:
        lines += ["", *_md_plan_and_tangents(d["plan"], d["sections"])]
    return "\n".join(lines) + "\n"
