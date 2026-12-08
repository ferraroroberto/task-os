"""The diagnosis report: capacity, top-level folders and ranked cleanup candidates for one disk.

Built only from what folder-explorer answers (:mod:`.source`) plus the free
space the operating system reports for the root. Candidates are ranked by
allocated bytes, and allocated, logical and online-only bytes stay separate so
a cloud-only file never reads as space that deleting would free.
"""

from __future__ import annotations

import ntpath
import shutil
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from .classify import NAMED_ONLY, classify
from .source import DiskSource, NotConfirmed, ScanFacts

__all__ = ["DEFAULT_CUTOFF_DAYS", "DEFAULT_TOP_FILES", "SCHEMA_VERSION", "build_report", "executor_for"]

SCHEMA_VERSION = 1
#: Database backups younger than this are not candidates at all.
DEFAULT_CUTOFF_DAYS = 7.0
DEFAULT_TOP_FILES = 100
TOP_LEVEL_SHOWN = 15
_DAY_S = 86400.0

DiskUsage = Callable[[str], Any]


def executor_for(category: str, source: str) -> str:
    """The existing tool that acts on a category; this package never acts itself."""
    if source == "reclaim":
        return "folder-explorer Reclaimable (moves to the Recycle Bin after its own recheck)"
    return {
        "pip-cache": "pip cache purge (the resolved pip cache only)",
        "browser-cache": "the browser's own clear-cache action",
    }.get(category, "none: an exact named target, removed by the owner after the recheck")


def _age_days(mtime: Any, now: float) -> float | None:
    return round(max(now - float(mtime), 0.0) / _DAY_S, 1) if isinstance(mtime, (int, float)) else None


def _candidate(*, target: str, kind: str, disk: int, size: int, online: bool, mtime: Any, source: str, now: float,
               cutoff_days: float, category: str | None = None, movable: bool = True, blocked: str = "") -> dict[str, Any]:
    verdict = classify(target, is_file=kind == "file")
    age = _age_days(mtime, now)
    why_not = ""
    if online:
        why_not = "online-only: deleting it deletes the cloud copy and frees no disk space"
    elif verdict.level == "never":
        why_not = verdict.reason
    elif not movable:
        why_not = blocked or "folder-explorer does not offer it for a move"
    elif verdict.age_rule and (age is None or age < cutoff_days):
        why_not = f"newer than the {cutoff_days:g}-day cutoff" if age is not None else "no modified time to apply the cutoff to"
    return {
        "category": category or verdict.category, "level": verdict.level, "offered": not why_not, "blocked": why_not,
        "named_only": (category or verdict.category) in NAMED_ONLY,
        "target": target, "kind": kind, "disk": disk, "size": size, "online": online, "mtime": mtime, "age_days": age,
        "reason": verdict.reason, "source": source, "executor": executor_for(category or verdict.category, source),
        "recheck": {"size": size, "mtime": mtime},
    }


def _from_reclaim(rules: list[dict[str, Any]], now: float, cutoff_days: float) -> list[dict[str, Any]]:
    out = []
    for rule in rules:
        report_only = rule.get("action") == "report"
        for m in rule["matches"]:
            out.append(_candidate(
                target=ntpath.join(str(m.get("where") or ""), str(m.get("name") or "")), kind=str(m.get("kind") or "folder"),
                disk=int(m.get("disk") or 0), size=int(m.get("size") or 0), online=False, mtime=None, source="reclaim", now=now,
                cutoff_days=cutoff_days, category=str(rule.get("key")),
                movable=bool(m.get("movable")) and not report_only,
                blocked="folder-explorer reports this rule's size only" if report_only else str(m.get("reason") or "")))
    return out


def _from_files(files: list[dict[str, Any]], scan: ScanFacts, now: float, cutoff_days: float) -> list[dict[str, Any]]:
    return [_candidate(
        target=ntpath.join(scan.root_path, *[str(p) for p in f.get("path") or []], str(f.get("name") or "")), kind="file",
        disk=int(f.get("disk") or 0), size=int(f.get("size") or 0), online=bool(f.get("online")), mtime=f.get("mtime"),
        source="largest-files", now=now, cutoff_days=cutoff_days) for f in files]


def _under(path: str, folder: str) -> bool:
    p, f = ntpath.normcase(ntpath.normpath(path)), ntpath.normcase(ntpath.normpath(folder))
    return p == f or p.startswith(f.rstrip("\\") + "\\")


def _merge(reclaim: list[dict[str, Any]], files: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Both lists ranked together, a large file inside a reclaim match counted once (in the match)."""
    held = [c["target"] for c in reclaim]
    alone = [c for c in files if not any(_under(c["target"], h) for h in held)]
    return sorted(reclaim + alone, key=lambda c: (-c["disk"], -c["size"], c["target"].casefold()))


def _categories(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    groups: dict[str, dict[str, Any]] = {}
    for c in candidates:
        g = groups.setdefault(c["category"], {"category": c["category"], "count": 0, "disk": 0, "offered_count": 0,
                                              "offered_disk": 0, "named_only": c["named_only"]})
        g["count"] += 1
        g["disk"] += c["disk"]
        if c["offered"]:
            g["offered_count"] += 1
            g["offered_disk"] += c["disk"]
    return sorted(groups.values(), key=lambda g: (-g["offered_disk"], -g["disk"], g["category"]))


def _capacity(scan: ScanFacts, disk_usage: DiskUsage) -> dict[str, Any]:
    try:
        usage = disk_usage(scan.root_path)
        total, free = int(usage.total), int(usage.free)
    except (OSError, AttributeError, ValueError) as exc:
        raise NotConfirmed("unknown", f"free space on {scan.root_path} could not be measured ({type(exc).__name__})") from exc
    return {"total": total, "free": free, "used": total - free}


def _top_level(source: DiskSource, scan: ScanFacts) -> tuple[list[dict[str, Any]], list[str]]:
    kids = source.top_level(scan)
    rows = [{"name": str(k.get("name")), "disk": int(k.get("disk") or 0), "size": int(k.get("size") or 0),
             "online_files": int(k.get("online_files") or 0)} for k in kids]
    excluded = [r["name"] for r in rows if classify(ntpath.join(scan.root_path, r["name"]), is_file=False).level == "never"]
    return rows, excluded


def build_report(source: DiskSource, disk: str, *, max_scan_age_hours: float, cutoff_days: float = DEFAULT_CUTOFF_DAYS,
                 top_files: int = DEFAULT_TOP_FILES, disk_usage: DiskUsage = shutil.disk_usage,
                 clock: Callable[[], float] = time.time) -> dict[str, Any]:
    """The full read-only report for ``disk``; raises :class:`NotConfirmed` when a needed fact is not established."""
    scan = source.confirm(disk, max_scan_age_hours)
    capacity = _capacity(scan, disk_usage)
    folders, excluded = _top_level(source, scan)
    now = clock()
    candidates = _merge(_from_reclaim(source.reclaim_rules(scan), now, cutoff_days),
                        _from_files(source.largest_files(scan, top_files), scan, now, cutoff_days))
    offered = [c for c in candidates if c["offered"] and not c["named_only"]]
    return {
        "schema_version": SCHEMA_VERSION,
        "disk": disk,
        "generated_at": datetime.fromtimestamp(now, UTC).isoformat(timespec="seconds"),
        "cutoff_days": cutoff_days,
        "scan": {"root": scan.root_key, "scan_id": scan.scan_id, "age_hours": round(scan.age_hours, 1),
                 "max_age_hours": max_scan_age_hours},
        "capacity": capacity,
        "indexed": {"allocated": scan.alloc, "logical": scan.size},
        "online_only": {"files": scan.online_files, "logical": scan.online_size,
                        "note": "cloud-only: no disk space is held, so none of it is recoverable"},
        "top_level": folders[:TOP_LEVEL_SHOWN],
        "top_level_more": max(len(folders) - TOP_LEVEL_SHOWN, 0),
        "excluded": excluded,
        "candidates": candidates,
        "categories": _categories(candidates),
        "offered_disk": sum(c["disk"] for c in offered),
        "named_only_disk": sum(c["disk"] for c in candidates if c["offered"] and c["named_only"]),
        "notes": ["The largest-files list is the top "
                  f"{top_files} by allocated bytes; many small files (a cache of thousands) appear only through folder-explorer's reclaim rules."],
    }
