"""The disposable start ``[clean_tree_ratchet]`` runs: the real webapp entry point, cut off from this PC.

The ratchet records ``git status``, runs this as ``--port {port} --data-dir
{data_dir}``, waits for ``/healthz``, stops it and compares. The app starts
over a database, log folder and copy of the sample config in the run's own data
dir, with every external service blank or off, so it never touches the live
instance, its data, the real config or another app. What the start writes
into the checkout is what the ratchet counts.
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))


def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--data-dir", type=Path, required=True)
    args = ap.parse_args()

    # Importing it blanks the hub address and makes an empty password dir; the
    # ratchet kills this process, so that dir is removed here, not at exit.
    from tests.conftest import write_test_config

    shutil.rmtree(Path(os.environ["APP_PASSWORD_FILE"]).parent, ignore_errors=True)
    data = args.data_dir.resolve()
    os.environ.update(
        APP_PASSWORD_FILE=str(data / "app_password.json"),
        TASKOS_DB_PATH=str(data / "tasks.db"),
        TASKOS_CONFIG_PATH=str(write_test_config(data / "config.json")),
        TASKOS_CLAUDE_PROJECTS=str(data / "claude-projects"),
        TASKOS_ISSUE_PROVIDER="none",
        # The app's log file is under the checkout, where a live instance also writes.
        FLEET_TEST_LOG_DIR=str(data / "logs"),
        # The bundle build downloads esbuild; the update check fetches the remote.
        TASKOS_JS_BUNDLE="off",
        TASKOS_STARTUP_UPDATE_CHECK="off",
    )

    from app.webapp import serve

    return serve.main(["--port", str(args.port)])


if __name__ == "__main__":
    sys.exit(main())
