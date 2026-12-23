"""Summarize: the period digest answered by the local AI (a fake hub, no network).

The endpoint must hand the model exactly what Copy for AI copies, and name
which way it failed: unreachable, timed out, or not set up at all.
"""

from __future__ import annotations

import json
import logging
import socket
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.ai.digest_summary import CUT_OFF_NOTE, SUMMARY_MAX_TOKENS
from src.archive import archive_store
from src.core import db as dbmod
from src.settings import config as cfgmod
from tests.conftest import write_test_config
from tests.fixtures.anthropic_fake import FakeAnthropic

WINDOW = {"from": "2026-08-17", "to": "2026-08-23"}


@pytest.fixture
def app_with(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """The owner's client over an install whose ``ai`` block is the given one."""

    @contextmanager
    def _open(**ai: object) -> Iterator[TestClient]:
        path = write_test_config(tmp_path / "config.json", ai_enabled=True, ai_model="fake")
        raw = json.loads(path.read_text(encoding="utf-8"))
        raw["ai"].update(ai)
        path.write_text(json.dumps(raw), encoding="utf-8")
        monkeypatch.setenv(cfgmod.CONFIG_PATH_ENV, str(path))
        monkeypatch.setenv(dbmod.DB_PATH_ENV, str(tmp_path / "tasks.db"))
        from app.webapp.server import create_app

        with TestClient(create_app(), client=("127.0.0.1", 50000)) as client:
            yield client

    return _open


def test_summary_sends_what_copy_for_ai_copies(app_with) -> None:
    with FakeAnthropic(lambda _body: "You spent it on the garden.") as hub, app_with(base_url=hub.url) as c:
        c.post("/api/tasks", json={"title": "Water the plants"})
        copied = c.get("/api/digest", params=WINDOW).json()
        assert copied["summarize"] is True
        out = c.post("/api/digest/summary", json=WINDOW)
        assert out.status_code == 200
        assert out.json() == {
            **WINDOW, "sections": copied["sections"], "summary": "You spent it on the garden.", "model": "gemma4_e4b",
        }
        sent = hub.requests[-1]
        assert sent["system"] == copied["prompt"]
        assert sent["messages"] == [{"role": "user", "content": copied["markdown"]}]
        assert sent["max_tokens"] == SUMMARY_MAX_TOKENS
        assert sent["model"] == "gemma4_e4b"
        # its own, longer bound: not the 30 s a triage gets
        assert c.app.state.digest_ai.timeout == 180
        assert c.app.state.digest_ai is not c.app.state.ai


def test_a_normal_priority_task_called_high_is_corrected(app_with, caplog) -> None:
    answer = "1. Water the plants (high priority) was added."
    with FakeAnthropic(lambda _body: answer) as hub, app_with(base_url=hub.url) as c:
        task = c.post("/api/tasks", json={"title": "Water the plants", "priority": "medium"}).json()
        caplog.set_level(logging.INFO)
        summary = c.post("/api/digest/summary", json={}).json()["summary"]
    assert summary == "1. Water the plants (medium priority) was added."
    assert f"corrected a priority claim about task(s) {task['id']}" in caplog.text
    assert "Water the plants" not in "".join(r.message for r in caplog.records if r.name == "src.ai.priority_claims")


def test_a_claude_ai_model_is_never_the_summary_model(app_with) -> None:
    with FakeAnthropic(lambda _body: "ok") as hub, app_with(base_url=hub.url, model="claude_haiku") as c:
        assert c.post("/api/digest/summary", json=WINDOW).json()["model"] == "gemma4_e4b"
        assert [r["model"] for r in hub.requests] == ["gemma4_e4b"]
        assert c.app.state.ai.model == "claude_haiku"  # the other AI features keep it


def test_a_configured_summary_model_is_the_one_asked(app_with) -> None:
    with FakeAnthropic(lambda _body: "ok") as hub, app_with(base_url=hub.url, summary_model="my_local") as c:
        assert c.post("/api/digest/summary", json=WINDOW).json()["model"] == "my_local"
        assert hub.requests[-1]["model"] == "my_local"


@pytest.mark.parametrize("empty", ["", "   ", None])
def test_an_empty_summary_model_is_refused_by_name(app_with, caplog, empty: str | None) -> None:
    with (
        FakeAnthropic(lambda _body: "no") as hub,
        app_with(base_url=hub.url, model="claude_haiku", summary_model=empty) as c,
    ):
        assert "ai.summary_model is empty" in caplog.text
        # still offered, so the press can say what is wrong
        assert c.get("/api/digest", params=WINDOW).json()["summarize"] is True
        out = c.post("/api/digest/summary", json=WINDOW)
        assert out.status_code == 409
        assert out.json()["error"]["message"] == "no ai.summary_model in config"
        assert hub.requests == []  # never a fall back to ai.model


def test_a_summary_cut_off_by_the_budget_says_so(app_with) -> None:
    with (
        FakeAnthropic(lambda _body: "Half an answ", stop_reason="max_tokens") as hub,
        app_with(base_url=hub.url) as c,
    ):
        assert c.post("/api/digest/summary", json=WINDOW).json()["summary"].endswith(CUT_OFF_NOTE)


def test_an_unreachable_hub_is_named(app_with) -> None:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    with app_with(base_url=f"http://127.0.0.1:{port}") as c:
        # still offered: the failure is for the summary to name
        assert c.get("/api/digest", params=WINDOW).json()["summarize"] is True
        out = c.post("/api/digest/summary", json=WINDOW)
        assert out.status_code == 503
        assert out.json()["error"] == {
            "code": "ai_unavailable", "message": "local AI hub unavailable", "detail": "APIConnectionError",
        }


def test_a_hub_that_is_too_slow_is_a_timeout(app_with) -> None:
    release = threading.Event()

    def slow(_body: dict) -> str:
        release.wait(10)
        return "too late"

    with FakeAnthropic(slow) as hub, app_with(base_url=hub.url, summary_timeout_seconds=0.5) as c:
        try:
            out = c.post("/api/digest/summary", json=WINDOW)
        finally:
            release.set()
        assert out.status_code == 504
        assert out.json()["error"]["code"] == "ai_timeout"
        assert out.json()["error"]["message"] == "local AI hub did not finish in time"


def test_an_empty_answer_is_an_error_never_an_empty_summary(app_with) -> None:
    with FakeAnthropic(lambda _body: "  ") as hub, app_with(base_url=hub.url) as c:
        out = c.post("/api/digest/summary", json=WINDOW)
        assert out.status_code == 502 and out.json()["error"]["code"] == "ai_empty_response"


def test_ai_off_offers_no_summary_and_answers_none(app_with) -> None:
    with app_with(enabled=False) as c:
        assert c.get("/api/digest", params=WINDOW).json()["summarize"] is False
        out = c.post("/api/digest/summary", json=WINDOW)
        assert out.status_code == 409 and out.json()["error"]["code"] == "ai_disabled"


def test_the_switched_off_feature_offers_no_summary(app_with) -> None:
    with app_with() as c:
        assert c.put("/api/features/ai", json={"enabled": False}).status_code == 200
        assert c.get("/api/digest", params=WINDOW).json()["summarize"] is False
        out = c.post("/api/digest/summary", json=WINDOW)
        assert out.status_code == 409 and out.json()["error"]["code"] == "feature_off"


def test_a_bad_window_never_reaches_the_model(app_with) -> None:
    with FakeAnthropic(lambda _body: "no") as hub, app_with(base_url=hub.url) as c:
        out = c.post("/api/digest/summary", json={"from": "2026-01-01", "to": "2026-12-31"})
        assert out.status_code == 422 and hub.requests == []


def test_a_section_switched_off_never_reaches_the_copy_or_the_summary(app_with, tmp_path: Path) -> None:
    with FakeAnthropic(lambda _body: "ok") as hub, app_with(base_url=hub.url) as c:
        c.post("/api/tasks", json={"title": "Water the plants"})
        conn = dbmod.connect(tmp_path / "tasks.db")
        archive_store.insert_item(
            conn, archive_store.create_run(conn)["id"], message_id="m1", chosen_folder="Quiet Folder",
            status="archived",
        )
        conn.commit()
        conn.close()
        assert "Quiet Folder" in c.get("/api/digest").json()["markdown"]

        rows = c.put("/api/digest/sections/mail", json={"enabled": False}).json()["sections"]
        assert [r["key"] for r in rows if not r["enabled"]] == ["mail", "calendar"]   # calendar is off by default
        copied = c.get("/api/digest").json()
        assert "mail" not in copied and "mail" not in copied["sections"]
        assert c.post("/api/digest/summary", json={}).json()["sections"] == copied["sections"]
        sent = hub.requests[-1]
        assert sent["system"] == copied["prompt"]
        assert sent["messages"] == [{"role": "user", "content": copied["markdown"]}]
        for text in (copied["prompt"], copied["markdown"]):
            assert "Quiet Folder" not in text and "mail" not in text.lower()
        assert "Water the plants" in copied["markdown"]

        # the choice is this machine's config: only what differs from the default, the rest kept
        saved = json.loads((tmp_path / "config.json").read_text(encoding="utf-8"))
        assert saved["digest"] == {"sections": {"mail": False}} and saved["ai"]["model"] == "fake"
        assert cfgmod.load_config(tmp_path / "config.json").digest_sections == frozenset(copied["sections"])
        c.put("/api/digest/sections/mail", json={"enabled": True})
        assert "digest" not in json.loads((tmp_path / "config.json").read_text(encoding="utf-8"))


def test_comments_switched_off_never_reach_the_copy_or_the_summary(app_with) -> None:
    with FakeAnthropic(lambda _body: "ok") as hub, app_with(base_url=hub.url) as c:
        tid = c.post("/api/tasks", json={"title": "Water the plants"}).json()["id"]
        c.post(f"/api/tasks/{tid}/comments", json={"body": "Quiet words about the fern."})
        assert "Quiet words" in c.get("/api/digest").json()["markdown"]

        assert c.put("/api/digest/sections/comments", json={"enabled": False}).status_code == 200
        copied = c.get("/api/digest").json()
        assert "comments" not in copied and "comments" not in copied["sections"]
        assert c.post("/api/digest/summary", json={}).status_code == 200
        sent = hub.requests[-1]
        assert sent["system"] == copied["prompt"]
        assert sent["messages"] == [{"role": "user", "content": copied["markdown"]}]
        for text in (copied["prompt"], copied["markdown"]):
            assert "Quiet words" not in text and "comments I wrote" not in text
        assert "## Comments written" not in copied["markdown"]


def test_every_section_off_asks_the_model_nothing(app_with) -> None:
    with FakeAnthropic(lambda _body: "no") as hub, app_with(base_url=hub.url) as c:
        for key in c.get("/api/digest").json()["sections"]:
            assert c.put(f"/api/digest/sections/{key}", json={"enabled": False}).status_code == 200
        assert c.get("/api/digest").json()["sections"] == []
        out = c.post("/api/digest/summary", json={})
        assert out.status_code == 422 and "switched off" in out.json()["error"]["message"]
        assert hub.requests == []
        assert c.put("/api/digest/sections/nope", json={"enabled": False}).status_code == 404
