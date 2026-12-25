"""One process, one log file.

The tray and the uvicorn child it spawns are two processes. On Windows a
``RotatingFileHandler`` rolls over by renaming its file, which fails while the
other process holds it open, so every record that hits a rollover is dropped.
"""

from __future__ import annotations

import os
import subprocess
import sys
import types
from pathlib import Path

import pytest

from scripts import launcher
from src.logfiles.log_isolation import live_log_handlers
from src.no_window import NO_WINDOW
from src.remote_bind import Bind
from src.runtime import logger as logmod
from src.web.certs import BIND_STATE_ENV


@pytest.fixture
def logged(monkeypatch: pytest.MonkeyPatch) -> list[object]:
    """The ``log_file`` each ``configure_logging`` call of ``launcher.main`` asked for."""
    seen: list[object] = []
    monkeypatch.setattr(logmod, "configure_logging", lambda level=0, log_file=None: seen.append(log_file))
    return seen


def test_the_tray_logs_to_its_own_file(monkeypatch: pytest.MonkeyPatch, logged: list[object]) -> None:
    tray = types.ModuleType("app.tray.tray")
    tray.run_tray = lambda config: 0  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "app.tray.tray", tray)
    assert launcher.main(["launcher.py", "tray"]) == 0
    assert logged == [logmod.TRAY_LOG_FILE]
    assert logmod.TRAY_LOG_FILE != logmod.LOG_FILE


def test_the_webapp_keeps_the_default_file(monkeypatch: pytest.MonkeyPatch, logged: list[object]) -> None:
    monkeypatch.setattr("app.webapp.serve.run", lambda *args, **kwargs: None)
    monkeypatch.setattr("src.web.certs.resolve_app_bind", lambda _config, _python=None: Bind("127.0.0.1", 18448, "off"))
    monkeypatch.setenv(BIND_STATE_ENV, "unset")   # the launcher stamps the bind state into the environment; teardown restores it
    assert launcher.main(["launcher.py", "webapp"]) == 0
    assert logged == [None]   # → LOG_FILE, the file docs/reference/access.md points a sign-in review at


def test_no_handler_writes_under_this_checkout_during_tests() -> None:
    logmod.configure_logging()
    assert live_log_handlers() == []


def test_a_server_a_test_starts_stays_out_of_the_checkout_too() -> None:
    # A second interpreter, as the e2e instance is: the conftest line does not reach it.
    code = (
        "from src.runtime.logger import configure_logging; configure_logging(); "
        "from src.logfiles.log_isolation import live_log_handlers; print(len(live_log_handlers()))"
    )
    child = subprocess.run(
        [sys.executable, "-c", code], cwd=Path(__file__).resolve().parents[2], env=os.environ.copy(),
        capture_output=True, text=True, timeout=60, check=True, creationflags=NO_WINDOW,
    )
    assert child.stdout.strip() == "0"
