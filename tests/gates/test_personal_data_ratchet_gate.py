"""The gate's personal-data-ratchet stage maps the vendored script's exit codes.

The committed baseline is pinned empty: the repo is published to other people, so a
finding is fixed or exempted with its reason, never recorded. `LICENSE` is the one file
out of scope, because it keeps its copyright holder's name and a published team copy
leaves it out. Nothing here reads the machine-local term list.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts import personal_data_ratchet_gate
from tests.gates._ratchet_gate_cases import (
    FLEET,
    REPO_ROOT,
    check_gate_runs_wrapper_after,
    check_only_exit_zero_passes,
    check_stage_enabled_vendored_and_unrouted,
    check_stage_verdict_follows_exit,
)


@pytest.mark.parametrize(("code", "passes"), [(0, True), (1, False), (2, False), (3, False), (-1, False)])
def test_only_exit_zero_passes(code: int, passes: bool) -> None:
    check_only_exit_zero_passes(personal_data_ratchet_gate, code, passes)


@pytest.mark.parametrize("code", [0, 1, 3])
def test_the_stage_verdict_follows_the_script_exit(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], code: int
) -> None:
    check_stage_verdict_follows_exit(
        personal_data_ratchet_gate, "personal_data_ratchet.py", "personal data ratchet",
        tmp_path, capsys, code,
    )


def test_the_gate_runs_the_wrapper_right_after_the_install_standard_ratchet() -> None:
    check_gate_runs_wrapper_after("personal data ratchet", "personal_data_ratchet", "install standard ratchet")


def test_the_stage_is_enabled_vendored_and_routed_to_no_browser_suite() -> None:
    check_stage_enabled_vendored_and_unrouted("personal_data_ratchet")


def test_every_rule_is_on_only_the_licence_is_excluded_and_the_baseline_is_empty() -> None:
    table = FLEET["personal_data_ratchet"]
    assert "rules" not in table
    assert table["exclude"] == ["LICENSE"]
    baseline = json.loads((REPO_ROOT / table["baseline"]).read_text(encoding="utf-8"))
    assert baseline["entries"] == []
