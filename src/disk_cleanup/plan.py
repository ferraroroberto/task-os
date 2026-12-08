"""An exact dry-run plan from a report, and a read-only recheck of a plan's targets.

A plan is not an approval: it lists the exact targets a person is asked to
confirm, per category, with a digest of the target set so a confirmation can
only match the set that was shown. ``recheck`` re-stats each target and says
whether it still is what the plan recorded; it never opens, changes or removes
anything.
"""

from __future__ import annotations

import hashlib
import json
import ntpath
import os
from collections.abc import Callable, Iterable
from typing import Any

from .classify import classify

__all__ = ["RECONFIRM", "build_plan", "recheck"]

#: Categories whose confirmation is asked a second time: broad, or hard to rebuild.
RECONFIRM = frozenset({"copilot-session-backup", "environment", "database-backup", "model-cache"})
#: Seconds two modified times may differ by and still be the same (file systems round differently).
MTIME_TOLERANCE_S = 2.0
PLAN_KIND = "disk-cleanup-plan"
#: The section holding targets the person named one by one.
NAMED_TARGET = "named-target"


def _digest(targets: list[dict[str, Any]]) -> str:
    rows = sorted((t["target"].casefold(), t["size"], t["mtime"]) for t in targets)
    return hashlib.sha256(json.dumps(rows, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def _entry(c: dict[str, Any]) -> dict[str, Any]:
    return {
        "target": c["target"], "kind": c["kind"], "category": c["category"], "disk": c["disk"], "size": c["size"],
        "mtime": c["mtime"], "age_days": c["age_days"], "risk": c["level"], "reason": c["reason"],
        "action": c["executor"], "recheck": c["recheck"], "exclusions": [],
    }


def build_plan(report: dict[str, Any], categories: Iterable[str], targets: Iterable[str] = ()) -> dict[str, Any]:
    """The dry-run plan for the named categories and exact targets.

    A name that matches no offered candidate exactly is ``unresolved``: a
    wildcard, a broad name or a stale row is never widened into a target set.
    """
    candidates = report["candidates"]
    chosen: dict[str, list[dict[str, Any]]] = {}
    unresolved: list[dict[str, str]] = []
    for name in dict.fromkeys(categories):
        rows = [c for c in candidates if c["category"] == name and c["offered"] and not c["named_only"]]
        if rows:
            chosen[name] = rows
            continue
        found = [c for c in candidates if c["category"] == name]
        if not found:
            reason = "not a category in the report"
        elif found[0]["named_only"]:
            reason = "this category is acted on by exact --target only"
        else:
            reason = "no target in it passes the rules"
        unresolved.append({"selector": name, "reason": reason})
    for path in dict.fromkeys(targets):
        match = next((c for c in candidates if c["target"].casefold() == path.casefold()), None)
        if match is None:
            unresolved.append({"selector": path, "reason": "not an exact target in the report"})
        elif not match["offered"]:
            unresolved.append({"selector": path, "reason": match["blocked"]})
        else:
            chosen.setdefault(NAMED_TARGET, []).append(match)
    sections = []
    for name, rows in chosen.items():
        entries = [_entry(c) for c in rows]
        sections.append({
            "category": name, "reconfirm": name == NAMED_TARGET or name in RECONFIRM or any(c["category"] in RECONFIRM for c in rows),
            "count": len(entries), "expected_disk": sum(e["disk"] for e in entries), "target_set_digest": _digest(entries),
            "targets": entries,
        })
    return {
        "schema_version": report["schema_version"], "kind": PLAN_KIND, "disk": report["disk"],
        "scan_id": report["scan"]["scan_id"], "generated_at": report["generated_at"], "cutoff_days": report["cutoff_days"],
        "free_before": report["capacity"]["free"], "sections": sections, "unresolved": unresolved,
        "approval": "none: a plan is not an approval; each category is confirmed against its target_set_digest",
    }


def _same_path(a: str, b: str) -> bool:
    return ntpath.normcase(ntpath.normpath(a)) == ntpath.normcase(ntpath.normpath(b))


def _check(entry: dict[str, Any], stat: Callable[[str], os.stat_result], real: Callable[[str], str]) -> tuple[str, str]:
    target = entry["target"]
    if classify(target, is_file=entry["kind"] == "file").level == "never":
        return "out-of-scope", "the target falls under a path no cleanup may touch"
    try:
        st = stat(target)
    except FileNotFoundError:
        return "missing", "already absent"
    except OSError as exc:
        return "unknown", f"could not be read ({type(exc).__name__})"
    if not _same_path(real(target), target):
        return "out-of-scope", "it resolves somewhere else (a link or junction)"
    want = entry["recheck"]
    if isinstance(want.get("mtime"), (int, float)) and abs(st.st_mtime - float(want["mtime"])) > MTIME_TOLERANCE_S:
        return "changed", "modified since the scan"
    if entry["kind"] == "file":
        if st.st_size != want.get("size"):
            return "changed", f"size is {st.st_size}, the plan recorded {want.get('size')}"
        return "unchanged", "size and modified time match the plan"
    return "unknown", "a folder's contents are not re-measured here: rescan in folder-explorer and plan again, or let its move recheck"


def recheck(plan: dict[str, Any], *, stat: Callable[[str], os.stat_result] = os.stat,
            real: Callable[[str], str] = os.path.realpath) -> dict[str, Any]:
    """Each plan target's current state: ``unchanged``, ``changed``, ``missing``, ``out-of-scope`` or ``unknown``.

    Whether a file is open elsewhere is not established here (that would mean
    opening it): the executing tool reports an in-use target as a failure.
    """
    results = []
    for section in plan.get("sections", []):
        for entry in section["targets"]:
            state, why = _check(entry, stat, real)
            results.append({"category": section["category"], "target": entry["target"], "state": state, "detail": why})
    counts: dict[str, int] = {}
    for r in results:
        counts[r["state"]] = counts.get(r["state"], 0) + 1
    return {"kind": "disk-cleanup-recheck", "results": results, "counts": counts,
            "all_unchanged": bool(results) and set(counts) == {"unchanged"}}
