"""The gate's ratchets: which stages run, and what each needs in order to run.

`scripts/run_ratchets.py` (vendored) runs every `[<name>_ratchet]` table with
`enabled = true`, so a table, a script or a baseline that goes missing is a stage
that changed without anyone saying so. These checks hold this repo's list and its
files; how the runner behaves is the scaffold's to test.
"""

from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path

import pytest

from scripts import classify_e2e, run_ratchets

REPO_ROOT = Path(__file__).resolve().parents[2]
FLEET = tomllib.loads((REPO_ROOT / ".fleet.toml").read_text(encoding="utf-8"))

STAGES = (
    "static", "comment", "docs", "structure", "instruction", "doc_refs", "dead_code", "conventions",
    "runtime_write", "usage_track", "ux_surface", "design_lint", "request_budget", "windows_only",
    "probe_fake", "port_host", "install_standard", "personal_data", "glossary", "security",
)

#: Modules a stage's script loads from beside itself.
READERS = ("request_budget_scan", "runtime_write_resolve", "usage_track_scan")


def _baseline(stage: str) -> Path:
    return REPO_ROOT / FLEET[f"{stage}_ratchet"].get("baseline", f".ratchets/{stage.replace('_', '-')}.json")


def test_every_stage_is_switched_on() -> None:
    assert sorted(run_ratchets.enabled_stages(REPO_ROOT)) == sorted(STAGES)


@pytest.mark.parametrize("stage", STAGES)
def test_a_stage_has_its_vendored_script_and_its_baseline(stage: str) -> None:
    assert (REPO_ROOT / FLEET["vendored"][f"{stage}_ratchet"]["dest"]).is_file()
    assert _baseline(stage).is_file()


# `.fleet.toml [e2e]` has no rule for the design lint or glossary baselines, so those two
# fall to the full suite.
@pytest.mark.parametrize("stage", [s for s in STAGES if s not in ("design_lint", "glossary")])
def test_a_baseline_alone_runs_no_browser_suite(stage: str) -> None:
    config = classify_e2e.load_config(REPO_ROOT / ".fleet.toml")
    baseline = _baseline(stage).relative_to(REPO_ROOT).as_posix()
    assert classify_e2e.classify([baseline], config).tier == "skip"


@pytest.mark.parametrize("reader", READERS)
def test_the_modules_a_stage_loads_are_vendored_too(reader: str) -> None:
    assert (REPO_ROOT / FLEET["vendored"][reader]["dest"]).is_file()


def test_the_gate_runs_the_runner_and_brackets_its_tests_with_the_write_probe() -> None:
    ps1 = (REPO_ROOT / "scripts" / "verify-before-ship.ps1").read_text(encoding="utf-8")
    stages = re.findall(r'^Invoke-Stage "([^"]+)"\s+\{(.*)\}\s*$', ps1, flags=re.MULTILINE)
    names = [name for name, _ in stages]
    assert dict(stages)["ratchets"].strip() == '& $py "scripts/run_ratchets.py"'
    order = ("ratchets", "runtime write probe (snapshot)", "pytest (unit, non-e2e)", "runtime write probe")
    assert [name for name in names if name in order] == list(order)


@pytest.mark.parametrize("script", ["raise SystemExit(3)\n", None], ids=["exit-3", "script-missing"])
def test_a_stage_that_establishes_nothing_is_not_confirmed(
    script: str | None, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / ".fleet.toml").write_text("[docs_ratchet]\nenabled = true\n", encoding="utf-8")
    if script is not None:
        (tmp_path / "scripts").mkdir()
        (tmp_path / "scripts" / "docs_ratchet.py").write_text(script, encoding="utf-8")
    assert run_ratchets.run(tmp_path, None, 60) == 3
    assert "run ratchets: NOT CONFIRMED" in capsys.readouterr().out


def test_the_structure_stage_knows_the_repo_shape() -> None:
    assert FLEET["shape"] == "webapp-tray"


def test_every_personal_data_rule_is_on_only_the_licence_is_excluded_and_the_baseline_is_empty() -> None:
    table = FLEET["personal_data_ratchet"]
    assert "rules" not in table
    assert table["exclude"] == ["LICENSE"]
    baseline = json.loads((REPO_ROOT / table["baseline"]).read_text(encoding="utf-8"))
    assert baseline["entries"] == []


def test_the_tree_holds_no_request_budget_debt_and_every_declared_loop_is_real() -> None:
    """The baseline is empty, so the tree must hold no hit at all; a loop declaration that
    no loop matches any more would excuse nothing and only hide the next one."""
    from scripts import request_budget_ratchet as ratchet

    cfg, vendored = ratchet.load_config(REPO_ROOT)
    assert cfg is not None
    tree = ratchet.scan_tree(REPO_ROOT, cfg, vendored)
    assert tree.found == {}
    assert tree.stale_loops == []
    assert set(cfg.loops) == {
        "app/tray/tray.py", "app/webapp/manager.py", "src/mirror.py", "src/poller.py", "src/team_sync/service.py",
    }
    assert {(path, rule) for path, _line, rule, _why in tree.exempted} == {
        ("app/webapp/static/js/time/frame.js", "fixed-rate-poll"),
        ("app/webapp/static/js/time/frame.js", "poll-floor"),
    }
