"""The e2e suite names no Chromium: the Mac nightly installs WebKit only."""

from __future__ import annotations

import ast
from pathlib import Path

E2E = Path(__file__).resolve().parents[2] / "e2e"


def test_no_e2e_step_launches_chromium_by_name() -> None:
    """A leg that wants the run's engine takes `browser` / `browser.browser_type`."""
    modules = sorted(E2E.rglob("*.py"))
    assert modules, f"no e2e modules under {E2E}"
    hits = [
        f"{path.relative_to(E2E).as_posix()}:{node.lineno}"
        for path in modules
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if isinstance(node, ast.Attribute) and node.attr == "chromium"
    ]
    assert hits == [], hits
