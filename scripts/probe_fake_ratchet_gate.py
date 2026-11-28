r"""Gate stage for the probe fake ratchet: run the vendored script, label its exit code.

    & .\.venv\Scripts\python.exe -m scripts.probe_fake_ratchet_gate

Exit 3 from `scripts/probe_fake_ratchet.py` means `git` could not list the tree or find the
merge base, or a file could not be read or parsed, so nothing was checked; it fails here as
NOT CONFIRMED, never a pass or a skip. The script's `MAC_NIGHTLY: unverified` line passes
through to the gate output. The runner is `static_ratchet_gate.run_script`.
"""

from __future__ import annotations

import sys
from pathlib import Path

from scripts.static_ratchet_gate import REPO_ROOT, run_script

SCRIPT = REPO_ROOT / "scripts" / "probe_fake_ratchet.py"

# A few `git` reads and an `ast` pass over the test modules takes seconds; the bound only
# turns a hung child into NOT CONFIRMED instead of a stuck gate.
RUN_TIMEOUT_S = 300

_FAIL_LABELS = {
    1: "a probe lacks a platform fake beyond the baseline, changed with no test change, or the baseline is missing",
    2: "bad [probe_fake_ratchet] table, baseline or arguments",
    3: "NOT CONFIRMED -- the tree, the diff or a file could not be read, so nothing was checked",
}


def classify_exit(code: int) -> tuple[bool, str]:
    """`(ok, label)` for one script exit code. Only 0 passes."""
    if code == 0:
        return True, "no declared probe lacks a platform fake beyond the baseline"
    return False, _FAIL_LABELS.get(code, f"unexpected exit {code}")


def run(script: Path = SCRIPT) -> int:
    """The probe-fake-ratchet stage: `script` judged by `classify_exit`."""
    return run_script(script, "probe fake ratchet", classify_exit, RUN_TIMEOUT_S)


if __name__ == "__main__":
    sys.exit(run())
