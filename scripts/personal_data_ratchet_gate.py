r"""Gate stage for the personal data ratchet: run the vendored script, label its exit code.

    & .\.venv\Scripts\python.exe -m scripts.personal_data_ratchet_gate

Exit 3 from `scripts/personal_data_ratchet.py` means a rule had nothing to match (no
machine-local term list, or a missing key in it) or a file could not be read, so the tree
was not established as clean; it fails here as NOT CONFIRMED, never a pass or a skip. The
runner is `static_ratchet_gate.run_script`.
"""

from __future__ import annotations

import sys
from pathlib import Path

from scripts.static_ratchet_gate import REPO_ROOT, run_script

SCRIPT = REPO_ROOT / "scripts" / "personal_data_ratchet.py"

# Reading the tracked tree takes a few seconds; the bound only turns a hung child into
# NOT CONFIRMED instead of a stuck gate.
RUN_TIMEOUT_S = 300

_FAIL_LABELS = {
    1: "a file has more personal data than the baseline allows, or the baseline is missing",
    2: "bad [personal_data_ratchet] table, term list, baseline or arguments",
    3: "NOT CONFIRMED -- a rule had nothing to match or a file could not be read, so nothing was established",
}


def classify_exit(code: int) -> tuple[bool, str]:
    """`(ok, label)` for one script exit code. Only 0 passes."""
    if code == 0:
        return True, "no personal data above the baseline"
    return False, _FAIL_LABELS.get(code, f"unexpected exit {code}")


def run(script: Path = SCRIPT) -> int:
    """The personal-data-ratchet stage: `script` judged by `classify_exit`."""
    return run_script(script, "personal data ratchet", classify_exit, RUN_TIMEOUT_S)


if __name__ == "__main__":
    sys.exit(run())
