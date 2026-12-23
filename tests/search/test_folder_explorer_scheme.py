"""An ``https://`` loopback setting against a folder-explorer that serves plain http.

The fake speaks plain http and refuses a TLS handshake, so each case drives the
real client over a real socket. A folder-explorer that is down must keep reading
as unreachable.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
import requests

from src.folders.explorer_window import front_explorer_folder
from src.search import folder_explorer as fx
from src.search.emails_adapter import EmailsAdapter
from src.search.folders_adapter import FoldersAdapter
from tests.fixtures.folder_explorer_fake import FakeFolderExplorer

SAID = "folder-explorer answers on http, not https: set search.folder_explorer_url to "


@pytest.fixture
def fake() -> Iterator[FakeFolderExplorer]:
    f = FakeFolderExplorer(folders=["C:/Files/kitchen"])
    yield f
    f.stop()


def _https(fake: FakeFolderExplorer) -> fx.FolderExplorerClient:
    return fx.FolderExplorerClient(fake.url.replace("http://", "https://", 1))


def test_search_and_explorer_window_work_over_http_and_settings_names_the_mismatch(fake: FakeFolderExplorer) -> None:
    fake.explorer = ("ok", "C:/Files/kitchen")
    client = _https(fake)

    assert [h.title for h in FoldersAdapter(client).search("kitchen", 5)] == ["kitchen"]
    assert EmailsAdapter(client).search("kitchen", 5) == []
    assert front_explorer_folder(client) == "C:/Files/kitchen"
    for adapter in (FoldersAdapter(client), EmailsAdapter(client)):
        state, _, note = adapter.availability()
        assert state == fx.OK and SAID + fake.url in str(note)

    fake.set_state("emails", "indexing", "first build running")
    state, reason, _ = EmailsAdapter(client).availability()
    assert state == fx.INDEXING and str(reason).startswith("first build running · " + SAID)


def test_the_explorer_window_alone_finds_the_plain_http_server(fake: FakeFolderExplorer) -> None:
    fake.explorer = ("ok", "C:/Files/kitchen")
    assert front_explorer_folder(_https(fake)) == "C:/Files/kitchen"


def test_a_write_reaches_the_plain_http_server_exactly_once(fake: FakeFolderExplorer) -> None:
    assert _https(fake).post("/api/v1/archive/apply", {}, 5.0).status_code == 200
    assert [r for r in fake.requests if r.startswith("POST")] == ["POST /api/v1/archive/apply"]


def test_a_folder_explorer_that_is_down_is_unreachable_not_a_mismatch(fake: FakeFolderExplorer) -> None:
    never_up = _https(fake)
    went_down = _https(fake)
    went_down.folders("kitchen", 5)
    fake.stop()

    for client in (never_up, went_down):
        state, reason, _ = FoldersAdapter(client).availability()
        assert state == fx.UNREACHABLE and "did not answer" in str(reason)
        assert client.mismatch is None


def test_only_a_loopback_address_is_ever_asked_over_http(monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[str] = []

    def refuse(method: str, url: str, **kwargs: object) -> requests.Response:
        asked.append(url)
        raise requests.exceptions.SSLError("handshake")

    monkeypatch.setattr(fx, "pooled_request", refuse)
    with pytest.raises(fx.Unavailable) as caught:
        fx.FolderExplorerClient("https://files.example.test:8453").status()
    assert caught.value.state == fx.UNREACHABLE
    assert asked == ["https://files.example.test:8453/api/v1/search/status"]
