"""``app/webapp/manager.py`` — a webapp that dies at boot leaves its traceback in a file (#375)."""

from __future__ import annotations

import socket
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.webapp import manager as mgr
from app.webapp.manager import WebappManager, WebappManagerConfig, _open_child_log
from src import remote_bind
from src.remote_bind import Bind
from src.web.certs import BIND_STATE_ENV

LOOPBACK_BIND = Bind("127.0.0.1", 18448, remote_bind.STATE_OFF)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def test_a_child_that_dies_at_boot_leaves_its_traceback_and_the_error_names_the_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(mgr, "resolve_app_bind", lambda _config, _python=None: LOOPBACK_BIND)
    log = tmp_path / "webapp" / "webapp.log"
    m = WebappManager(
        WebappManagerConfig(port=_free_port(), startup_timeout_seconds=15.0, poll_interval_seconds=0.05, remote_access=False),
        log_path=log,
    )
    boom = "import sys; print('boom to stdout'); sys.stderr.write('Traceback: boom to stderr\\n'); sys.exit(3)"
    monkeypatch.setattr(m, "_build_command", lambda _bind: [sys.executable, "-c", boom])

    with pytest.raises(RuntimeError, match="exited before becoming ready") as exc_info:
        m.start()

    assert str(log) in str(exc_info.value)
    text = log.read_text(encoding="utf-8")
    assert "boom to stdout" in text and "Traceback: boom to stderr" in text


def test_the_child_log_rolls_once_past_its_cap_and_survives_an_unwritable_path(tmp_path: Path) -> None:
    log = tmp_path / "webapp.log"
    log.write_bytes(b"x" * 50)
    handle = _open_child_log(log, max_bytes=10)
    assert handle is not None
    handle.close()
    assert (tmp_path / "webapp.log.1").read_bytes() == b"x" * 50
    assert log.read_text(encoding="utf-8").startswith("\n--- webapp start ")

    blocker = tmp_path / "a-file"
    blocker.write_text("not a directory", encoding="utf-8")
    assert _open_child_log(blocker / "webapp.log") is None   # discarded, not fatal


def test_command_launches_the_serve_module_with_the_configured_server() -> None:
    cmd = WebappManager(WebappManagerConfig(port=18448))._build_command(LOOPBACK_BIND)
    assert cmd[cmd.index("-m") + 1] == "app.webapp.serve"
    assert cmd[cmd.index("--server") + 1] == "hypercorn"
    fallback = WebappManager(WebappManagerConfig(port=18448, server="uvicorn"))._build_command(LOOPBACK_BIND)
    assert fallback[fallback.index("--server") + 1] == "uvicorn"


def test_command_carries_the_bind_the_fleet_rule_chose() -> None:
    """Host, port and the TLS pair come from ``remote_bind``, never from the manager's own config."""
    open_bind = Bind("0.0.0.0", 18448, remote_bind.STATE_SELF_SIGNED, Path("c.pem"), Path("k.pem"))
    cmd = WebappManager(WebappManagerConfig(port=18448))._build_command(open_bind)
    assert cmd[cmd.index("--host") + 1] == "0.0.0.0"
    assert cmd[cmd.index("--ssl-certfile") + 1] == "c.pem" and cmd[cmd.index("--ssl-keyfile") + 1] == "k.pem"
    local = WebappManager(WebappManagerConfig(port=18448))._build_command(LOOPBACK_BIND)
    assert local[local.index("--host") + 1] == "127.0.0.1" and "--ssl-certfile" not in local


def test_start_hands_the_child_the_bind_state_it_was_started_on(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, object] = {}
    monkeypatch.setattr(mgr, "resolve_app_bind", lambda _config, _python=None: Bind("0.0.0.0", 18448, remote_bind.STATE_NO_CERT))
    monkeypatch.setattr(mgr.subprocess, "Popen", lambda cmd, **kw: seen.update(cmd=cmd, env=kw["env"]) or SimpleNamespace(poll=lambda: None, pid=1))
    m = WebappManager(WebappManagerConfig(port=18448, remote_access=False), log_path=tmp_path / "webapp.log")
    monkeypatch.setattr(m, "status", lambda: mgr.WebappStatus(False, mgr.OWNERSHIP_NONE, None, 18448, "", ""))
    m.start(wait=False)
    assert seen["env"][BIND_STATE_ENV] == remote_bind.STATE_NO_CERT
    assert m.base_url == "http://127.0.0.1:18448"


def test_config_server_defaults_to_hypercorn_and_rejects_unknown_values(tmp_path: Path) -> None:
    from src.settings.config import load_config

    def load(body: str):
        path = tmp_path / "config.json"
        path.write_text(body, encoding="utf-8")
        return load_config(path)

    assert load("{}").server == "hypercorn"
    assert load('{"server": "uvicorn"}').server == "uvicorn"
    assert load('{"server": "gunicorn"}').server == "hypercorn"
