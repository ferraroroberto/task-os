"""Where voice, enrichment and AI send their calls when the hub address is not saved.

Each test names its own machine file in a temp directory and drops the variable
``tests/conftest`` pins, so nothing here reads this PC's file or reaches its hub.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from src import hub_endpoint
from src.ai.client import AIClient
from src.ai.digest_summary import summary_client
from src.capture.enrich import EnrichClient
from src.capture.voice import VoiceClient
from src.settings.config import AIConfig, AppConfig, EnrichConfig, VoiceConfig, load_config
from tests.conftest import SAMPLE_CONFIG
from tests.fixtures.anthropic_fake import FakeAnthropic
from tests.fixtures.chat_fake import FakeChat
from tests.fixtures.whisper_fake import FakeWhisper

WAV = b"RIFF\x24\x00\x00\x00WAVEfmt "


@pytest.fixture
def machine_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Write ``~/.fleet/endpoints.toml``'s stand-in; call it with the hub's address."""
    path = tmp_path / "endpoints.toml"
    monkeypatch.delenv(hub_endpoint.env_var(hub_endpoint.LOCAL_LLM_HUB), raising=False)
    monkeypatch.setattr(hub_endpoint, "endpoints_path", lambda: path)

    def write(url: str) -> None:
        path.write_text(f"{hub_endpoint.LOCAL_LLM_HUB} = {json.dumps(url)}\n", encoding="utf-8")

    return write


def config(*, voice: str = "", enrich: str = "", ai: str = "") -> AppConfig:
    return AppConfig(
        voice=VoiceConfig(transcribe_url=voice),
        enrich=EnrichConfig(url=enrich, model="fake", timeout_seconds=5),
        ai=AIConfig(base_url=ai, model="fake", timeout_seconds=5),
    )


def test_with_nothing_saved_every_call_reaches_the_machine_files_hub(machine_file) -> None:
    with FakeWhisper(text="water the plants") as hub:
        machine_file(f"http://127.0.0.1:{hub.port}")
        voice = VoiceClient(config())
        assert voice.transcribe(WAV) == "water the plants"
        assert hub.requests[-1]["path"] == "/v1/audio/transcriptions"
        assert voice.status()["source"] == "machine"
    with FakeChat(content='{"title": "Water the plants", "description": ""}') as hub:
        machine_file(f"http://127.0.0.1:{hub.port}/")
        enrich = EnrichClient(config())
        assert enrich.fields("water the plants", today=date(2026, 1, 5))["title"] == "Water the plants"
        assert hub.requests[-1]["path"] == "/v1/chat/completions"
        assert enrich.status()["source"] == "machine"
    with FakeAnthropic(lambda _body: "ok") as hub:
        machine_file(hub.url)
        ai = AIClient(config())
        assert ai.complete(system="s", user="u", max_tokens=10) == "ok"
        assert len(hub.requests) == 1
        status = ai.status()
        assert (status["url"], status["source"]) == (hub.url, "machine")


def test_a_saved_address_wins_over_the_machine_file(machine_file) -> None:
    machine_file("http://127.0.0.1:1")
    with FakeWhisper(text="saved") as whisper, FakeChat() as chat, FakeAnthropic(lambda _body: "ok") as ai_hub:
        saved = config(voice=whisper.url, enrich=chat.url, ai=ai_hub.url)
        voice, enrich, ai = VoiceClient(saved), EnrichClient(saved), AIClient(saved)
        assert (voice.primary, enrich.url, ai.base_url) == (whisper.url, chat.url, ai_hub.url)
        assert {voice.source, enrich.source, ai.source} == {"saved"}
        assert voice.transcribe(WAV) == "saved"


def test_a_broken_machine_file_is_unknown_never_a_default(machine_file) -> None:
    machine_file("ftp://not-a-hub")
    for status in (
        VoiceClient(config()).status(), EnrichClient(config()).status(), AIClient(config()).status(),
    ):
        assert status["enabled"] is False
        assert (status["url"], status["source"]) == ("", "unknown")
        assert status["reason"].startswith("hub address unknown: ")
        assert "not an http(s) URL" in status["reason"]


def test_the_sample_config_saves_no_hub_address() -> None:
    sample = load_config(SAMPLE_CONFIG)
    assert (sample.voice.transcribe_url, sample.enrich.url, sample.ai.base_url) == ("", "", "")
    assert (VoiceConfig().transcribe_url, EnrichConfig().url, AIConfig().base_url) == ("", "", "")


def test_every_hub_request_names_the_feature_that_sent_it() -> None:
    """The hub's observability ring can only say which feature called it from this header."""
    with FakeWhisper(text="x") as whisper, FakeChat(content="{}") as chat, FakeAnthropic(lambda _body: "ok") as ai_hub:
        saved = config(voice=whisper.url, enrich=chat.url, ai=ai_hub.url)
        VoiceClient(saved).transcribe(WAV)
        EnrichClient(saved).fields("water the plants", today=date(2026, 1, 5))
        AIClient(saved).complete(system="s", user="u", max_tokens=10)
        summary_client(saved).complete(system="s", user="u", max_tokens=10)
        AIClient(saved, feature="archive-rank").complete(system="s", user="u", max_tokens=10)
        assert whisper.requests[-1]["client_id"] == "task-os/voice"
        assert chat.requests[-1]["client_id"] == "task-os/enrich"
        assert ai_hub.client_ids == ["task-os/triage", "task-os/digest-summary", "task-os/archive-rank"]
