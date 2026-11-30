"""A git worktree's copy of the config reaches none of this PC's real folders, mail or services.

The fleet worktree helper copies ``config/config.json`` into a new worktree,
removes the keys ``.fleet.toml [worktree] secret_config_keys`` names and empties
the ones ``blank_config_keys`` names. Naming a list turns off the helper's own
guess at what is a path, so a key left out reaches the worktree with this PC's
real value in it.
"""

from __future__ import annotations

import json
import re
import tomllib
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from src import config as cfgmod

ROOT = Path(__file__).resolve().parents[2]

_PATH_NAME = re.compile(r"(^|_)(dir|folder|file|path|roots?)$")
_PATH_VALUE = re.compile(r"\{onedrive\}|^[A-Za-z]:[\/]", re.IGNORECASE)

# Keys an older config may still carry, which the sample no longer shows.
_RETIRED_PATH_KEYS = {"search.folder_roots", "search.email_db", "archive.repo"}

# A live install's settings that act on, or read, something outside the checkout. Synthetic values.
_OUTSIDE_STATE: dict[str, dict[str, Any]] = {
    "archive": {"enabled": True},
    "search": {"email_deep_url": "https://explorer.example.invalid/"},
    "issues": {"provider": "github", "owner": "example-owner"},
    "calendar": {"ics_url": "https://calendar.example.invalid/private.ics"},
    "alerts": {"notifier": "telegram", "telegram_bot_token": "synthetic-token", "telegram_chat_id": "1"},
}


def _worktree_table() -> dict[str, Any]:
    return tomllib.loads((ROOT / ".fleet.toml").read_text(encoding="utf-8")).get("worktree", {})


def _path_keys(node: Any, prefix: str = "") -> Iterator[str]:
    if not isinstance(node, dict):
        return
    for key, value in node.items():
        dotted = f"{prefix}{key}"
        if isinstance(value, dict):
            yield from _path_keys(value, f"{dotted}.")
        elif _PATH_NAME.search(key) or (isinstance(value, str) and _PATH_VALUE.search(value)):
            yield dotted


def _provision(raw: dict[str, Any]) -> dict[str, Any]:
    """What the fleet helper does with the declared lists: remove, then empty
    strings and lists. A key the file lacks stays absent; a switch is not emptied."""
    table = _worktree_table()
    out = json.loads(json.dumps(raw))
    for dotted in table.get("secret_config_keys", []):
        parent, _, leaf = dotted.rpartition(".")
        out.get(parent, {}).pop(leaf, None)
    for dotted in table.get("blank_config_keys", []):
        parent, _, leaf = dotted.rpartition(".")
        node = out.get(parent, {})
        if isinstance(node.get(leaf), (str, list)) and node[leaf]:
            node[leaf] = type(node[leaf])()
    return out


def _load_from_checkout(root: Path, raw: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> cfgmod.AppConfig:
    path = root / "config" / "config.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(raw), encoding="utf-8")
    monkeypatch.setattr(cfgmod, "PROJECT_ROOT", root)
    monkeypatch.setattr(cfgmod, "CONFIG_DIR", path.parent)
    return cfgmod.load_config(path)


def test_every_folder_key_is_blanked_in_a_worktree_config() -> None:
    declared = set(_worktree_table().get("blank_config_keys", []))
    sample = json.loads((ROOT / "config" / "config.sample.json").read_text(encoding="utf-8"))

    in_sample = set(_path_keys(sample))

    assert "team_sync.folder" in in_sample  # the walk still finds the shared folder
    assert sorted((in_sample | _RETIRED_PATH_KEYS) - declared) == []


@pytest.mark.parametrize("address", [None, "https://explorer.example.invalid"], ids=["address-absent", "address-set"])
def test_a_worktree_config_reaches_no_mail_or_outside_service(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, address: str | None,
) -> None:
    live = json.loads(json.dumps(_OUTSIDE_STATE))
    if address:
        live["search"]["folder_explorer_url"] = address
    (tmp_path / ".git").write_text("gitdir: elsewhere\n", encoding="utf-8")  # a linked worktree

    config = _load_from_checkout(tmp_path, _provision(live), monkeypatch)

    assert config.archive.enabled is False
    assert config.search.folder_explorer_url == ""
    assert config.search.email_deep_url == ""
    assert config.issues.owner == ""
    assert config.calendar.ics_url == ""
    assert config.alerts == cfgmod.AlertsConfig()


def test_the_primary_checkout_keeps_the_local_folder_explorer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / ".git").mkdir()

    config = _load_from_checkout(tmp_path, {}, monkeypatch)

    assert config.search.folder_explorer_url == cfgmod.DEFAULT_FOLDER_EXPLORER_URL
