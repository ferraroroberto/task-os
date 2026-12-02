"""Fixtures for the tests that remove old batches: copies on one temp share, tidying at every cycle."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from tests.team_sync._copies import Copy


@pytest.fixture
def every_cycle(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every cycle tidies and publishes a snapshot, and a share that refuses is not waited for."""
    monkeypatch.setattr("src.team_sync.engine.TIDY_SECONDS", 0)
    monkeypatch.setattr("src.team_sync.engine.SNAPSHOT_EVENTS", 1)
    monkeypatch.setattr("src.team_sync.share.WAIT_SECONDS", 0.01)


@pytest.fixture
def share(tmp_path: Path) -> Path:
    return tmp_path / "share"


@pytest.fixture
def make(tmp_path: Path, share: Path) -> Iterator[Callable[..., Copy]]:
    """Copies made on ``share``, each closed after the test."""
    made: list[Copy] = []

    def _make(name: str) -> Copy:
        made.append(Copy(tmp_path, share, name))
        return made[-1]

    yield _make
    for copy in made:
        copy.conn.close()
