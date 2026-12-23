"""Heal a folder ref whose folder was renamed or moved, through folder-explorer's resolve.

folder-explorer is the fleet's one folder index: its nightly scan records which
folders left their path, and ``GET /api/v1/folders/resolve`` answers where the
folder behind a path is now (``found`` · ``moved`` · ``candidates`` · ``gone``,
``docs/service-api.md`` there). task-os keeps no index of its own; this module
turns that answer into the one thing task-os owns, the stored ref:

- ``found``       the ref is fine; any old "moved, pick" mark is dropped;
- ``moved``       proven to be the same folder elsewhere: every task folder and folder
                  link storing the ref is rewritten to the new path, folded back onto
                  this install's placeholders (``healed``);
- ``candidates`` / ``gone``  not proven: the ref is marked for its owner to pick, with the
                  candidates and the nearest folder that still exists (``pick``). A
                  candidate is never chosen here.

Two outcomes are not answers about the folder and are never folded into one: a ref
whose placeholder this server does not know (``unmapped``, a setup fault, nothing is
asked) and folder-explorer not answering (``unavailable``, with its state and reason:
``not-configured`` · ``indexing`` · ``failed`` · ``unreachable``).

The paths folder-explorer names are this server's; the opener on another PC gets
refs back and expands them with its own placeholders.
"""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from typing import Any

from src.folders import placeholders
from src.notify import Notifier, NotifierError
from src.search.folder_explorer import FAILED, UNREACHABLE, FolderExplorerClient, Unavailable
from src.tasks import folder_checks

logger = logging.getLogger(__name__)

__all__ = [
    "HEAL_TIMEOUT_S", "HealOutcome", "check_all", "heal_ref", "pick_folder", "post_summary", "summary_line",
]

#: A resolve reads folder-explorer's index and confirms on disk: give it longer
#: than the Search tab's 1.8 s, but not so long that a click waits on a hung service.
HEAL_TIMEOUT_S = 8.0
FOUND, HEALED, PICK, UNMAPPED, UNAVAILABLE = "found", "healed", "pick", "unmapped", "unavailable"


@dataclass(frozen=True)
class HealOutcome:
    """What one ref came to: ``outcome`` is one of the five above; ``state`` folder-explorer's."""

    ref: str
    outcome: str
    state: str = "ok"
    reason: str | None = None
    answer: str | None = None
    new_ref: str | None = None
    nearest_ref: str | None = None
    candidates: list[dict[str, Any]] = field(default_factory=list)
    task_ids: list[int] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _windows_path(path: str) -> str:
    """folder-explorer's index spells paths the Windows way."""
    return path.replace("/", "\\")


def _ref_of(path: Any, ph: Mapping[str, str]) -> str | None:
    return placeholders.to_ref(str(path), ph) if path else None


def _candidates(body: dict[str, Any], ph: Mapping[str, str]) -> list[dict[str, Any]]:
    out = []
    for c in body.get("candidates") or []:
        if isinstance(c, dict) and c.get("path"):
            out.append({"ref": _ref_of(c["path"], ph), "path": placeholders.normalize_path(str(c["path"])),
                        "name": str(c.get("name") or ""),
                        "match": str(c.get("match") or "")})
    return out


def heal_ref(conn: sqlite3.Connection, client: FolderExplorerClient, ph: Mapping[str, str], ref: str) -> HealOutcome:
    """Ask folder-explorer where the folder behind ``ref`` is and act on its answer (module docstring)."""
    ref = (ref or "").strip()
    resolved = placeholders.resolve(ref, ph)
    if not resolved.resolved:
        missing = ", ".join("{" + t + "}" for t in resolved.unresolved) or "a placeholder"
        return HealOutcome(ref, UNMAPPED, reason=f"{missing} is not configured on this server")
    try:
        body = client.resolve_folder(_windows_path(resolved.path))
    except Unavailable as exc:
        return HealOutcome(ref, UNAVAILABLE, state=exc.state, reason=exc.reason)
    answer = body.get("answer")
    if answer == "found":
        folder_checks.clear_mark(conn, ref)
        return HealOutcome(ref, FOUND, answer=answer)
    if answer == "moved" and body.get("path"):
        new_ref = _ref_of(body["path"], ph) or ref
        ids = folder_checks.heal_folder_ref(conn, ref, new_ref)
        logger.info("ℹ️ folder heal: a moved folder was rewritten on task(s) %s", ids or "none")
        return HealOutcome(ref, HEALED, answer=answer, new_ref=new_ref, task_ids=ids)
    if answer in folder_checks.PICK_ANSWERS:
        candidates = _candidates(body, ph)
        nearest = _ref_of(body.get("nearest_existing"), ph)
        folder_checks.mark_for_pick(conn, ref, answer, candidates, nearest)
        return HealOutcome(ref, PICK, answer=answer, nearest_ref=nearest, candidates=candidates,
                           task_ids=folder_checks.tasks_storing(conn, ref))
    logger.warning("⚠️ folder heal: folder-explorer answered %r, not one of the documented answers", answer)
    return HealOutcome(ref, UNAVAILABLE, state=FAILED, reason=f"folder-explorer answered {answer!r}, not a known answer")


def pick_folder(conn: sqlite3.Connection, ph: Mapping[str, str], ref: str, picked: str) -> list[int]:
    """The owner picked the folder ``ref`` should name now (a ref or an absolute path); the tasks rewritten."""
    new_ref = placeholders.to_ref(picked, ph)
    ids = folder_checks.heal_folder_ref(conn, ref, new_ref)
    logger.info("ℹ️ folder heal: the owner picked a new folder for task(s) %s", ids or "none")
    return ids


def check_all(conn: sqlite3.Connection, client: FolderExplorerClient, ph: Mapping[str, str]) -> dict[str, Any]:
    """Resolve every stored folder ref once: heal the moved ones, mark the rest. Never deletes a link.

    Stops at the first ``unreachable`` (folder-explorer is down, so every later ref would
    say the same) and counts the refs it did not reach as ``unchecked``.
    """
    refs = folder_checks.stored_folder_refs(conn)
    counts = {FOUND: 0, HEALED: 0, PICK: 0, UNMAPPED: 0, UNAVAILABLE: 0}
    states: dict[str, int] = {}
    healed: list[int] = []
    pick: list[int] = []
    stopped: dict[str, str] | None = None
    done = 0
    for ref in refs:
        out = heal_ref(conn, client, ph, ref)
        done += 1
        counts[out.outcome] += 1
        if out.outcome == HEALED:
            healed += out.task_ids
        elif out.outcome == PICK:
            pick += out.task_ids
        elif out.outcome == UNAVAILABLE:
            states[out.state] = states.get(out.state, 0) + 1
            if out.state == UNREACHABLE:
                stopped = {"state": out.state, "reason": out.reason or ""}
                break
    pruned = folder_checks.prune_marks(conn)
    summary = {
        "checked": done, "total": len(refs), "unchecked": len(refs) - done, **counts,
        "unavailable_states": states, "stopped": stopped, "pruned_marks": pruned,
        "healed_task_ids": sorted(set(healed)), "pick_task_ids": sorted(set(pick)),
    }
    logger.info("ℹ️ folder link check: %s", summary_line(summary))
    return summary


def summary_line(s: dict[str, Any]) -> str:
    """The one short line the nightly check posts: healed N, need a pick M, and anything not confirmed."""
    line = f"task-os folder links: healed {s[HEALED]}, need a pick {s[PICK]} ({s['checked']} of {s['total']} checked)"
    extra = []
    if s.get(UNAVAILABLE):
        states = ", ".join(f"{k} {v}" for k, v in sorted((s.get("unavailable_states") or {}).items()))
        extra.append(f"not confirmed {s[UNAVAILABLE]}" + (f" ({states})" if states else ""))
    if s.get(UNMAPPED):
        extra.append(f"unknown placeholder {s[UNMAPPED]}")
    if s.get("stopped"):
        extra.append("stopped: folder-explorer " + str(s["stopped"].get("state")))
    return line + ("; " + "; ".join(extra) if extra else "")


def post_summary(summary: dict[str, Any], notifier: Notifier | None) -> str:
    """Send :func:`summary_line` to the owner's alert channel: ``sent``, ``off`` (none set) or ``failed``."""
    if notifier is None:
        logger.info("ℹ️ folder link check: no alert channel is set, the summary was not posted")
        return "off"
    try:
        notifier.send_text(summary_line(summary))
    except NotifierError as exc:
        logger.warning("⚠️ folder link check: the summary could not be posted (%s)", exc)
        return "failed"
    return "sent"
