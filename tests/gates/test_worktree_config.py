"""A git worktree's copy of the config starts with every folder key empty.

The fleet worktree helper copies ``config/config.json`` into a new worktree and
empties the keys ``.fleet.toml [worktree] blank_config_keys`` names. Naming a
list turns off the helper's own guess at what is a path, so a folder key left
out of the list reaches the worktree with this PC's real folder in it.
"""

from __future__ import annotations

import json
import re
import tomllib
from collections.abc import Iterator
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]

_PATH_NAME = re.compile(r"(^|_)(dir|folder|file|path|roots?)$")
_PATH_VALUE = re.compile(r"\{onedrive\}|^[A-Za-z]:[\\/]", re.IGNORECASE)

# Keys an older config may still carry, which the sample no longer shows.
_RETIRED_PATH_KEYS = {"search.folder_roots", "search.email_db", "archive.repo"}


def _path_keys(node: Any, prefix: str = "") -> Iterator[str]:
    if not isinstance(node, dict):
        return
    for key, value in node.items():
        dotted = f"{prefix}{key}"
        if isinstance(value, dict):
            yield from _path_keys(value, f"{dotted}.")
        elif _PATH_NAME.search(key) or (isinstance(value, str) and _PATH_VALUE.search(value)):
            yield dotted


def test_every_folder_key_is_blanked_in_a_worktree_config() -> None:
    fleet = tomllib.loads((ROOT / ".fleet.toml").read_text(encoding="utf-8"))
    declared = set(fleet.get("worktree", {}).get("blank_config_keys", []))
    sample = json.loads((ROOT / "config" / "config.sample.json").read_text(encoding="utf-8"))

    in_sample = set(_path_keys(sample))

    assert "team_sync.folder" in in_sample  # the walk still finds the shared folder
    assert sorted((in_sample | _RETIRED_PATH_KEYS) - declared) == []
