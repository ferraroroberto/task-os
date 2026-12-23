"""``python -m src.disk_cleanup report|plan|recheck``: the read-only half of the disk cleanup playbook.

Exit codes: 0 the answer is established, 1 a recheck found a target that is not
unchanged, 2 a usage error, 3 a fact could not be established (``not confirmed``).
A text ``report`` or ``plan`` ends with ``DISK_REPORT=confirmed``; any run that
cannot establish its facts prints ``DISK_REPORT=not-confirmed state=<state> reason=<reason>``.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import warnings
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from urllib3.exceptions import InsecureRequestWarning

from src.search.folder_explorer import FolderExplorerClient
from src.settings.config import load_config

from .plan import build_plan, recheck
from .render import render_plan, render_recheck, render_report
from .report import DEFAULT_CUTOFF_DAYS, DEFAULT_TOP_FILES, build_report
from .source import DEFAULT_MAX_SCAN_AGE_HOURS, DiskSource, NotConfirmed

logger = logging.getLogger(__name__)

EXIT_RECHECK_DIFFERS, EXIT_USAGE, EXIT_NOT_CONFIRMED = 1, 2, 3


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m src.disk_cleanup", description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="command", required=True)
    for name in ("report", "plan"):
        s = sub.add_parser(name, help=f"{name} for one disk, read-only")
        s.add_argument("--disk", default="C:", help="a drive letter or an exact folder-explorer root key (default C:)")
        s.add_argument("--max-scan-age-hours", type=float, default=DEFAULT_MAX_SCAN_AGE_HOURS)
        s.add_argument("--cutoff-days", type=float, default=DEFAULT_CUTOFF_DAYS, help="backups newer than this are not candidates")
        s.add_argument("--top-files", type=int, default=DEFAULT_TOP_FILES)
        s.add_argument("--json", action="store_true", help="machine-readable output")
    plan = sub.choices["plan"]
    plan.add_argument("--category", action="append", default=[], help="a category name from the report; repeat for several")
    plan.add_argument("--target", action="append", default=[], help="one exact target path from the report; repeat for several")
    check = sub.add_parser("recheck", help="re-stat a plan's targets (plan JSON on stdin or a file)")
    check.add_argument("plan_file", nargs="?", default="-", help="a plan JSON file, or - for stdin")
    check.add_argument("--json", action="store_true")
    return p


def _report(args: argparse.Namespace) -> dict[str, Any]:
    client = FolderExplorerClient(load_config().search.folder_explorer_url)
    return build_report(DiskSource(client), args.disk, max_scan_age_hours=args.max_scan_age_hours,
                        cutoff_days=args.cutoff_days, top_files=args.top_files)


def _emit(args: argparse.Namespace, body: dict[str, Any], text: str) -> None:
    # JSON stays pipeable into ``recheck``: its exit code carries the state instead of a trailer line.
    sys.stdout.write(json.dumps(body, indent=2) + "\n" if args.json else text + "\nDISK_REPORT=confirmed\n")


def _recheck(args: argparse.Namespace) -> int:
    raw = sys.stdin.read() if args.plan_file == "-" else Path(args.plan_file).read_text(encoding="utf-8")
    try:
        plan = json.loads(raw)
    except ValueError:
        sys.stderr.write("recheck: the input is not plan JSON\n")
        return EXIT_USAGE
    if not isinstance(plan, dict) or plan.get("kind") != "disk-cleanup-plan":
        sys.stderr.write("recheck: the input is not a disk-cleanup plan\n")
        return EXIT_USAGE
    result = recheck(plan)
    sys.stdout.write((json.dumps(result, indent=2) if args.json else render_recheck(result)) + "\n")
    return 0 if result["all_unchanged"] else EXIT_RECHECK_DIFFERS


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    # folder-explorer's certificate names the tailnet host, so the shared client skips verification on loopback by design.
    warnings.simplefilter("ignore", InsecureRequestWarning)
    if args.command == "recheck":
        return _recheck(args)
    if args.command == "plan" and not (args.category or args.target):
        sys.stderr.write("plan: name at least one --category or --target; no default selects anything\n")
        return EXIT_USAGE
    try:
        report = _report(args)
    except NotConfirmed as exc:
        logger.warning("⚠️ disk report not confirmed: %s", exc)
        sys.stdout.write(f"DISK_REPORT=not-confirmed state={exc.state} reason={exc.reason}\n")
        return EXIT_NOT_CONFIRMED
    if args.command == "report":
        _emit(args, report, render_report(report))
    else:
        plan = build_plan(report, args.category, args.target)
        _emit(args, plan, render_plan(plan))
    return 0


if __name__ == "__main__":
    sys.exit(main())
