"""Diagnosis and planning write nothing: no mutating verb is asked of folder-explorer and the source has no delete code."""

from __future__ import annotations

import ast
import io
import json
from pathlib import Path

import pytest

from src.disk_cleanup import __main__ as cli
from src.disk_cleanup.report import build_report
from src.disk_cleanup.source import DiskSource

from . import _fakes as fx

PACKAGE = Path(__file__).resolve().parents[2] / "src" / "disk_cleanup"
#: Every way this package could remove, move, write or run something, as a called name or an imported module.
MUTATING_CALLS = frozenset({
    "unlink", "rmdir", "rmtree", "remove", "removedirs", "rename", "truncate", "chmod", "write_text", "write_bytes",
    "makedirs", "mkdir", "system", "Popen", "run", "move", "copy", "copy2", "copytree", "post", "put", "delete", "patch",
    "send2trash", "open",
})
MUTATING_MODULES = frozenset({"subprocess", "send2trash"})


def test_a_report_and_a_plan_only_ask_folder_explorer_for_reads() -> None:
    client = fx.FakeClient()
    build_report(DiskSource(client, clock=lambda: fx.NOW), "C:", max_scan_age_hours=24, disk_usage=fx.usage(), clock=lambda: fx.NOW)
    assert client.calls[0] == "STATUS"
    assert all(c.startswith("GET /api/") for c in client.calls[1:])
    assert {c.split("?")[0].split(" ", 1)[1] for c in client.calls[1:]} == {"/api/roots", "/api/tree", "/api/top", "/api/reclaim"}


def test_the_package_contains_no_code_that_deletes_moves_writes_or_runs_a_program() -> None:
    hits = []
    for path in PACKAGE.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call):
                func = node.func
                called = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
                if called in MUTATING_CALLS:
                    hits.append(f"{path.name}:{node.lineno}: {called}()")
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""]
                hits += [f"{path.name}:{node.lineno}: import {n}" for n in names if n.split(".")[0] in MUTATING_MODULES]
    assert hits == []


def _run(monkeypatch: pytest.MonkeyPatch, client: fx.FakeClient, argv: list[str]) -> tuple[int, str]:
    monkeypatch.setattr(cli, "FolderExplorerClient", lambda _url: client)
    monkeypatch.setattr(cli, "load_config", lambda: type("C", (), {"search": type("S", (), {"folder_explorer_url": "https://folder-explorer.invalid"})()})())
    real = cli.DiskSource
    monkeypatch.setattr(cli, "DiskSource", lambda c: real(c, clock=lambda: fx.NOW))
    monkeypatch.setattr(cli, "build_report", lambda *a, **k: build_report(*a, disk_usage=fx.usage(), clock=lambda: fx.NOW, **k))
    out = io.StringIO()
    monkeypatch.setattr(cli.sys, "stdout", out)
    return cli.main(argv), out.getvalue()


def test_the_cli_report_ends_confirmed(monkeypatch: pytest.MonkeyPatch) -> None:
    code, out = _run(monkeypatch, fx.FakeClient(), ["report"])
    assert code == 0 and out.rstrip().endswith("DISK_REPORT=confirmed") and "Nothing has been changed." in out


def test_the_cli_defaults_the_disk_to_c(monkeypatch: pytest.MonkeyPatch) -> None:
    client = fx.FakeClient(roots=[fx.root(key="d", path="D:\\")])
    code, out = _run(monkeypatch, client, ["report"])
    assert code == cli.EXIT_NOT_CONFIRMED and "DISK_REPORT=not-confirmed state=no-index" in out


def test_the_cli_reports_not_confirmed_with_exit_three_and_no_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    client = fx.FakeClient(status_error=fx.unreachable())
    code, out = _run(monkeypatch, client, ["report", "--disk", "C:"])
    assert code == 3 and out.startswith("DISK_REPORT=not-confirmed state=unreachable")
    assert client.calls == ["STATUS"]


def test_plan_json_pipes_into_recheck(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    code, out = _run(monkeypatch, fx.FakeClient(), ["plan", "--category", "pip-cache", "--json"])
    plan = json.loads(out)
    assert code == 0 and plan["kind"] == "disk-cleanup-plan" and plan["sections"][0]["category"] == "pip-cache"
    plan_file = tmp_path / "plan.json"
    plan_file.write_text(out, encoding="utf-8")
    code, text = _run(monkeypatch, fx.FakeClient(), ["recheck", str(plan_file)])
    assert code == cli.EXIT_RECHECK_DIFFERS and "unchanged" not in text  # the invented path is absent or unreadable here, never a pass


def test_plan_with_no_selection_is_a_usage_error_and_selects_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    client = fx.FakeClient()
    code, _ = _run(monkeypatch, client, ["plan"])
    assert code == cli.EXIT_USAGE and client.calls == []


def test_recheck_rejects_input_that_is_not_a_plan(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    bad = tmp_path / "x.json"
    bad.write_text("{}", encoding="utf-8")
    code, _ = _run(monkeypatch, fx.FakeClient(), ["recheck", str(bad)])
    assert code == cli.EXIT_USAGE
