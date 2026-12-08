"""Plain-text views of a report, a plan and a recheck, for the person at the terminal."""

from __future__ import annotations

from typing import Any

__all__ = ["human_bytes", "render_plan", "render_recheck", "render_report"]

CANDIDATE_ROWS = 25


def human_bytes(n: int | None) -> str:
    if n is None:
        return "unknown"
    value = float(n)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{n} B"


def render_report(report: dict[str, Any]) -> str:
    cap, idx, online = report["capacity"], report["indexed"], report["online_only"]
    lines = [
        f"Disk {report['disk']} — scan {report['scan']['scan_id']}, finished {report['scan']['age_hours']} h ago",
        f"Capacity: {human_bytes(cap['total'])} total, {human_bytes(cap['free'])} free, {human_bytes(cap['used'])} used",
        f"Indexed: {human_bytes(idx['allocated'])} allocated, {human_bytes(idx['logical'])} logical",
        f"Online-only: {online['files']} files, {human_bytes(online['logical'])} logical — {online['note']}",
        "", "Top-level folders (allocated):",
    ]
    lines += [f"  {human_bytes(f['disk']):>10}  {f['name']}" for f in report["top_level"]]
    if report["top_level_more"]:
        lines.append(f"  … {report['top_level_more']} more")
    if report["excluded"]:
        lines.append("Never cleaned here: " + ", ".join(report["excluded"]))
    lines += ["", "Categories (offered = could be put in a plan by name; named-only = by exact --target):"]
    lines += [f"  {c['category']:<26} {c['count']:>4} found {human_bytes(c['disk']):>10} · "
              f"{'named-only' if c['named_only'] else 'offered'} {c['offered_count']:>4} {human_bytes(c['offered_disk']):>10}"
              for c in report["categories"]]
    lines += ["", f"Largest candidates by allocated bytes (first {CANDIDATE_ROWS}):"]
    for c in report["candidates"][:CANDIDATE_ROWS]:
        state = "offered" if c["offered"] else "NOT offered: " + c["blocked"]
        lines += [f"  {human_bytes(c['disk']):>10}  [{c['category']}] {c['target']}",
                  f"              logical {human_bytes(c['size'])}{' · online-only' if c['online'] else ''} · {state}"]
    lines += ["", f"Offered by category: {human_bytes(report['offered_disk'])} allocated; "
                  f"{human_bytes(report['named_only_disk'])} more only by exact target. Nothing has been changed.", *report["notes"]]
    return "\n".join(lines)


def render_plan(plan: dict[str, Any]) -> str:
    lines = [f"Dry-run plan for {plan['disk']} (scan {plan['scan_id']}) — free before: {human_bytes(plan['free_before'])}",
             plan["approval"]]
    for s in plan["sections"]:
        lines += ["", f"[{s['category']}] {s['count']} target(s), expected {human_bytes(s['expected_disk'])}, "
                      f"digest {s['target_set_digest']}{' — confirm twice' if s['reconfirm'] else ''}"]
        lines += [f"  {t['target']}  ({human_bytes(t['disk'])}, {t['risk']}) -> {t['action']}" for t in s["targets"]]
    for u in plan["unresolved"]:
        lines.append(f"UNRESOLVED {u['selector']}: {u['reason']}")
    return "\n".join(lines)


def render_recheck(result: dict[str, Any]) -> str:
    lines = [f"  {r['state']:<12} {r['target']} — {r['detail']}" for r in result["results"]]
    lines.append("Counts: " + ", ".join(f"{k}={v}" for k, v in sorted(result["counts"].items())))
    return "\n".join(lines)
