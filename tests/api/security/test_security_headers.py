"""Every response from the app carries the frame, sniffing and referrer headers."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI, Response
from fastapi.testclient import TestClient

from src.core import db as dbmod
from src.web.security_headers import SECURITY_HEADERS, SecurityHeadersMiddleware


@pytest.fixture
def make_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[object]:
    monkeypatch.setenv(dbmod.DB_PATH_ENV, str(tmp_path / "tasks.db"))
    from app.webapp.server import create_app

    clients: list[TestClient] = []

    def _make(host: str) -> TestClient:
        c = TestClient(create_app(), client=(host, 50000))
        c.__enter__()
        clients.append(c)
        return c

    yield _make
    for c in clients:
        c.__exit__(None, None, None)


def _assert_stamped(headers) -> None:
    for name, value in SECURITY_HEADERS.items():
        assert headers.get(name) == value, name


def test_a_page_and_an_api_answer_carry_the_headers(make_client) -> None:
    client = make_client("127.0.0.1")
    _assert_stamped(client.get("/").headers)
    _assert_stamped(client.get("/healthz").headers)


def test_a_gate_refusal_carries_the_headers_too(make_client) -> None:
    # A non-loopback client with no token configured is refused by the gate before any route runs.
    r = make_client("100.101.102.103").get("/api/tasks")
    assert r.status_code in (401, 403)
    _assert_stamped(r.headers)


def test_a_header_a_route_already_set_is_kept() -> None:
    app = FastAPI()
    app.add_middleware(SecurityHeadersMiddleware)

    @app.get("/x")
    def _x(response: Response) -> dict:
        response.headers["Referrer-Policy"] = "no-referrer"
        return {}

    r = TestClient(app).get("/x")
    assert r.headers["Referrer-Policy"] == "no-referrer"
    assert r.headers["X-Content-Type-Options"] == "nosniff"
