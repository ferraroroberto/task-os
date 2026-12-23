"""A linked git worktree opens its own database, never the everyday one.

Only paths are resolved here: nothing opens a database.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.core import db as dbmod
from src.markdown_mirror.mirror import resolve_dir


def _checkout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, git: str) -> Path:
    """A synthetic checkout of one kind, with no database override in the environment."""
    root = tmp_path / "checkout"
    root.mkdir()
    if git == "file":
        (root / ".git").write_text("gitdir: elsewhere\n", encoding="utf-8")
    elif git == "folder":
        (root / ".git").mkdir()
    monkeypatch.delenv(dbmod.DB_PATH_ENV, raising=False)
    monkeypatch.delenv("TASK_OS_DATA_DIR", raising=False)
    monkeypatch.setattr(dbmod, "PROJECT_ROOT", root, raising=False)
    return root


@pytest.mark.parametrize("fleet_root", [False, True], ids=["default-root", "fleet-root-set"])
def test_a_linked_worktree_opens_a_database_inside_itself(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fleet_root: bool,
) -> None:
    root = _checkout(tmp_path, monkeypatch, "file")
    if fleet_root:
        monkeypatch.setenv("FLEET_DATA_ROOT", str(tmp_path / "everyday"))

    assert dbmod.db_path() == root / "data" / "tasks.db"
    assert dbmod.usage_db_path() == root / "data" / dbmod.USAGE_DB_NAME


@pytest.mark.parametrize("git", ["folder", "none"], ids=["primary-or-clone", "no-git"])
def test_any_other_checkout_keeps_the_runtime_data_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, git: str,
) -> None:
    _checkout(tmp_path, monkeypatch, git)

    assert dbmod.db_path() == dbmod.DEFAULT_DB_PATH


def test_an_explicit_override_still_wins_in_a_worktree(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _checkout(tmp_path, monkeypatch, "file")

    # the data-folder override is resolved into DEFAULT_DB_PATH by src/runtime_data.py
    monkeypatch.setenv("TASK_OS_DATA_DIR", str(tmp_path / "chosen"))
    assert dbmod.db_path() == dbmod.DEFAULT_DB_PATH

    monkeypatch.setenv(dbmod.DB_PATH_ENV, str(tmp_path / "named.db"))
    assert dbmod.db_path() == tmp_path / "named.db"


def test_a_worktree_database_only_mirrors_beside_itself(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = _checkout(tmp_path, monkeypatch, "file")
    (root / "data").mkdir()
    synced = tmp_path / "synced"
    synced.mkdir()

    outside, why = resolve_dir(str(synced / "mirror"), {}, label="mirror.dir")
    inside, reason = resolve_dir(str(root / "data" / "mirror"), {}, label="mirror.dir")

    assert outside is None and "linked worktree" in why
    assert not (synced / "mirror").exists()
    assert inside == root / "data" / "mirror" and reason == ""
