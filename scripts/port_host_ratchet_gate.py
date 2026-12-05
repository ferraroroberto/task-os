r"""Gate stage for the port host ratchet: run the vendored script, label its exit code.

    & .\.venv\Scripts\python.exe -m scripts.port_host_ratchet_gate

Exit 3 from `scripts/port_host_ratchet.py` means `git` could not list the tree, or a file
could not be read or parsed, so nothing was checked; it fails here as NOT CONFIRMED, never
a pass or a skip. The runner is `static_ratchet_gate.run_script`.
"""

from __future__ import annotations

import sys
from pathlib import Path

from scripts.static_ratchet_gate import REPO_ROOT, run_script

SCRIPT = REPO_ROOT / "scripts" / "port_host_ratchet.py"

# One `git` listing and a line scan takes seconds; the bound only turns a hung child
# into NOT CONFIRMED instead of a stuck gate.
RUN_TIMEOUT_S = 300

_FAIL_LABELS = {
    1: "a new port, host or hub address literal beyond the baseline, or the baseline is missing",
    2: "bad [port_host_ratchet] table, baseline or arguments",
    3: "NOT CONFIRMED -- the tree or a file could not be read, so nothing was checked",
}


def classify_exit(code: int) -> tuple[bool, str]:
    """`(ok, label)` for one script exit code. Only 0 passes."""
    if code == 0:
        return True, "no port, host or hub address literal beyond the baseline"
    return False, _FAIL_LABELS.get(code, f"unexpected exit {code}")


def run(script: Path = SCRIPT) -> int:
    """The port-host-ratchet stage: `script` judged by `classify_exit`."""
    return run_script(script, "port host ratchet", classify_exit, RUN_TIMEOUT_S)


if __name__ == "__main__":
    sys.exit(run())
