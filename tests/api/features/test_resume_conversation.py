"""Settings → Conversations and the link's resume lookup (#1106)."""

from __future__ import annotations

import json
import os
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.conversations import transcripts
from src.core import db as dbmod
from src.settings import config as cfgmod
from src.settings.conversations import (
    AddressError,
    ConversationsConfig,
    conversations_config,
    normalize_address,
    probe_launcher,
)
from tests.conftest import write_test_config

SESSION = "session_01SeedExampleDriftFix000"
OWNER = "0f3c1a2b-0000-4000-8000-00000000a001"
MENTION = "0f3c1a2b-0000-4000-8000-00000000a002"


def _transcript(root: Path, folder: str, uuid: str, lines: list[dict], mtime: float) -> Path:
    path = root / folder / f"{uuid}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(line, separators=(",", ":")) + "\n" for line in lines), encoding="utf-8")
    os.utime(path, (mtime, mtime))
    return path


@pytest.fixture
def projects(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "projects"
    root.mkdir()
    monkeypatch.setenv(transcripts.PROJECTS_ENV, str(root))
    monkeypatch.setattr(transcripts, "_cache", {})
    return root


# ------------------------------------------------------------------ the lookup
def test_the_transcript_that_records_the_link_is_the_conversation_not_one_that_mentions_it(projects: Path) -> None:
    _transcript(projects, "C--repo-a", OWNER, [
        {"type": "user", "cwd": "C:\\repo-a"},
        {"type": "system", "url": f"https://claude.ai/code/{SESSION}"},
    ], mtime=1_000)
    # newer, and only quotes the id (a handoff note): never the owner
    _transcript(projects, "C--repo-b", MENTION, [{"type": "user", "message": f"see {SESSION}"}], mtime=2_000)
    assert transcripts.find_conversation(SESSION) == OWNER


def test_an_unknown_or_malformed_session_has_no_conversation(projects: Path) -> None:
    _transcript(projects, "C--repo-a", OWNER, [{"type": "user"}], mtime=1_000)
    assert transcripts.find_conversation(SESSION) is None
    assert transcripts.find_conversation("../../etc") is None
    assert transcripts.find_conversation("") is None


def test_a_found_conversation_is_kept_until_its_transcript_goes(projects: Path) -> None:
    path = _transcript(projects, "C--repo-a", OWNER, [{"url": f"https://claude.ai/code/{SESSION}"}], mtime=1_000)
    assert transcripts.find_conversation(SESSION) == OWNER
    assert transcripts._cache[SESSION] == path
    path.unlink()
    assert transcripts.find_conversation(SESSION) is None


def test_no_projects_folder_means_no_conversation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(transcripts.PROJECTS_ENV, str(tmp_path / "missing"))
    monkeypatch.setattr(transcripts, "_cache", {})
    assert transcripts.find_conversation(SESSION) is None


# ------------------------------------------------------------- the config block
def test_the_block_defaults_to_the_cli_and_drops_an_unknown_target() -> None:
    assert conversations_config(None) == ConversationsConfig("cli", "")
    assert conversations_config({"resume_in": "app-launcher", "launcher_url": " 8445 "}) == ConversationsConfig("app-launcher", "8445")
    assert conversations_config({"resume_in": "elsewhere"}).resume_in == "cli"


@pytest.mark.parametrize(("typed", "expected"), [
    ("", ("", 8445)),
    ("9001", ("9001", 9001)),
    ("https://my-host.example:8445/", ("https://my-host.example:8445", 8445)),
    ("http://my-host.example", ("http://my-host.example", 80)),
])
def test_an_address_is_blank_a_port_or_scheme_host_and_port(typed: str, expected: tuple[str, int]) -> None:
    assert normalize_address(typed, "app-launcher") == expected


@pytest.mark.parametrize("typed", ["70000", "my-host:8445", "https://my-host.example:8445/sessions", "ftp://x"])
def test_an_address_that_cannot_be_a_launcher_is_refused(typed: str) -> None:
    with pytest.raises(AddressError):
        normalize_address(typed, "app-launcher")


def test_the_lite_launcher_has_its_own_default_port() -> None:
    assert normalize_address("", "app-launcher-lite") == ("", 8465)


# ------------------------------------------------------------------- the probe
class _Version(BaseHTTPRequestHandler):
    body: bytes = b'{"git_sha": "abc1234"}'

    def do_GET(self) -> None:  # noqa: N802 - http.server's name
        if self.path != "/api/version":
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(self.body)

    def log_message(self, *args: object) -> None:
        pass


@pytest.fixture
def launcher_port() -> Iterator[int]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Version)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server.server_address[1]
    server.shutdown()
    server.server_close()


def _free_port() -> int:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Version)
    port = server.server_address[1]
    server.server_close()
    return port


def test_the_probe_reads_the_build_of_what_answers_on_that_port(launcher_port: int) -> None:
    assert probe_launcher(launcher_port) == "abc1234"


def test_the_probe_refuses_a_port_where_nothing_answers() -> None:
    with pytest.raises(AddressError, match="nothing answers"):
        probe_launcher(_free_port())


# ------------------------------------------------------------------- the routes
def _client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    path = write_test_config(tmp_path / "config.json")
    monkeypatch.setenv(cfgmod.CONFIG_PATH_ENV, str(path))
    monkeypatch.setenv(dbmod.DB_PATH_ENV, str(tmp_path / "tasks.db"))
    from app.webapp.server import create_app

    return TestClient(create_app(), client=("127.0.0.1", 50000))


def _saved(tmp_path: Path) -> dict:
    return json.loads((tmp_path / "config.json").read_text(encoding="utf-8")).get("conversations", {})


def test_a_launcher_that_answers_is_saved_and_read_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, launcher_port: int,
) -> None:
    with _client(tmp_path, monkeypatch) as c:
        assert c.get("/api/conversations/settings").json()["resume_in"] == "cli"
        res = c.put("/api/conversations/settings", json={"resume_in": "app-launcher", "launcher_url": str(launcher_port)})
        assert res.status_code == 200, res.text
        assert res.json()["resume_in"] == "app-launcher"
        assert [x["port"] for x in res.json()["launchers"]] == [8445, 8465]
        assert c.get("/api/conversations/settings").json()["launcher_url"] == str(launcher_port)
    assert _saved(tmp_path) == {"resume_in": "app-launcher", "launcher_url": str(launcher_port)}


def test_a_wrong_address_is_refused_with_its_reason_and_nothing_is_saved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    with _client(tmp_path, monkeypatch) as c:
        dead = c.put("/api/conversations/settings", json={"resume_in": "app-launcher", "launcher_url": str(_free_port())})
        assert dead.status_code == 422 and dead.json()["error"]["code"] == "launcher_unreachable"
        assert "nothing answers" in dead.json()["error"]["message"]
        bad = c.put("/api/conversations/settings", json={"resume_in": "app-launcher", "launcher_url": "not an address"})
        assert bad.status_code == 422 and bad.json()["error"]["code"] == "launcher_address"
        assert c.get("/api/conversations/settings").json()["resume_in"] == "cli"
    assert _saved(tmp_path) == {"resume_in": "cli", "launcher_url": ""}


def test_the_cli_checks_nothing_and_keeps_the_last_good_address(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, launcher_port: int,
) -> None:
    with _client(tmp_path, monkeypatch) as c:
        c.put("/api/conversations/settings", json={"resume_in": "app-launcher", "launcher_url": str(launcher_port)})
        res = c.put("/api/conversations/settings", json={"resume_in": "cli", "launcher_url": "junk"})
        assert res.status_code == 200
    assert _saved(tmp_path) == {"resume_in": "cli", "launcher_url": str(launcher_port)}


def test_resolve_names_the_conversation_or_says_this_pc_has_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, projects: Path,
) -> None:
    _transcript(projects, "C--repo-a", OWNER, [{"url": f"https://claude.ai/code/{SESSION}"}], mtime=1_000)
    with _client(tmp_path, monkeypatch) as c:
        assert c.get("/api/conversations/resolve", params={"session": SESSION}).json() == {"conversation_id": OWNER}
        missing = c.get("/api/conversations/resolve", params={"session": "session_01NothingHere000000"})
        assert missing.status_code == 404 and missing.json()["error"]["code"] == "conversation_not_found"
