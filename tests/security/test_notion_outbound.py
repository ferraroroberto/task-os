"""The Notion importer's one REST call goes through `safe_outbound`, with its retry rules intact."""

from __future__ import annotations

import json

import pytest

from scripts import import_notion as imp
from src import safe_outbound


def _res(status: int, body: object, headers: dict[str, str] | None = None) -> safe_outbound.Response:
    return safe_outbound.Response(status, headers or {}, json.dumps(body).encode("utf-8"), "https://x")


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    slept: list[float] = []
    monkeypatch.setattr(imp.time, "sleep", slept.append)
    return slept


def test_a_call_is_fetched_with_the_token_and_returns_the_json(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict = {}

    def fake_fetch(url, **kw):
        seen.update(url=url, **kw)
        return _res(200, {"ok": True})

    monkeypatch.setattr(safe_outbound, "fetch", fake_fetch)
    out = imp.NotionClient("secret-token").api("POST", "/databases/d/query", {"page_size": 1})
    assert out == {"ok": True}
    assert seen["url"] == f"{imp.API_ROOT}/databases/d/query"
    assert seen["method"] == "POST"
    assert seen["headers"]["Authorization"] == "Bearer secret-token"
    assert json.loads(seen["body"]) == {"page_size": 1}


def test_a_rate_limit_is_retried_after_the_retry_after_wait(
    monkeypatch: pytest.MonkeyPatch, _no_sleep: list[float]
) -> None:
    answers = iter([_res(429, {}, {"retry-after": "3"}), _res(200, {"ok": 1})])
    monkeypatch.setattr(safe_outbound, "fetch", lambda url, **kw: next(answers))
    assert imp.NotionClient("t").api("GET", "/users") == {"ok": 1}
    assert _no_sleep == [3.0]


def test_a_client_error_is_not_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    def fake_fetch(url, **kw):
        calls.append(url)
        return _res(404, {"message": "gone"})

    monkeypatch.setattr(safe_outbound, "fetch", fake_fetch)
    with pytest.raises(imp.NotionError, match="404"):
        imp.NotionClient("t").api("GET", "/pages/x")
    assert len(calls) == 1


def test_a_refused_destination_is_not_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    def fake_fetch(url, **kw):
        calls.append(url)
        raise safe_outbound.OutboundRefused("private_address", "x")

    monkeypatch.setattr(safe_outbound, "fetch", fake_fetch)
    with pytest.raises(imp.NotionError, match="private_address"):
        imp.NotionClient("t").api("GET", "/users")
    assert len(calls) == 1
