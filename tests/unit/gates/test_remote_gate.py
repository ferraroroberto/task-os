"""`[ci.remote_gate]` covers the local gate: every stage runs on the host or is listed as not run."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

from fleet_ratchets.run_ratchets import enabled_stages

ROOT = Path(__file__).resolve().parents[3]
TABLE = tomllib.loads((ROOT / ".fleet.toml").read_text(encoding="utf-8"))["ci"]["remote_gate"]
COMMANDS = [" ".join(command) for command in TABLE["commands"]]
NOT_RUN = {entry.partition(":")[0]: entry.partition(":")[2].strip() for entry in TABLE["not_run"]}


def _runs(text: str) -> bool:
    return any(text in command for command in COMMANDS)


def test_every_enabled_ratchet_runs_on_the_host_or_says_why_not() -> None:
    modules = [f"fleet_ratchets.{stage}_ratchet" for stage in enabled_stages(ROOT)]
    assert modules
    assert [m for m in modules if m not in NOT_RUN and not _runs(f"-m {m}")] == []
    assert all(NOT_RUN.values())


def test_every_gate_script_step_runs_on_the_host_or_says_why_not() -> None:
    gate = (ROOT / "scripts" / "verify-before-ship.ps1").read_text(encoding="utf-8")
    # `& $py -m <module>` and `& $py "<script>"`: the steps the gate itself starts.
    steps = {m or s for m, s in re.findall(r'& \$py (?:-m ([\w.]+)|"([\w/.]+)")', gate)}
    # Routing and record helpers only choose what the gate runs; the host runs the whole suite.
    steps -= {"scripts/classify_e2e.py", "scripts/e2e_record_path.py"}
    # The ratchet runner is spelled out ratchet by ratchet, held by the test above.
    steps -= {"fleet_ratchets.run_ratchets"}
    not_run = {name.removesuffix(".py").replace("/", ".") for name in NOT_RUN}
    assert "compileall" in steps
    assert [s for s in sorted(steps) if not _runs(s) and s not in not_run] == []
