"""The Recycle Bin writer: a real shell call, so Windows only."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.runtime import recycle

pytestmark = pytest.mark.windows_only


def test_a_file_goes_to_the_recycle_bin(tmp_path: Path) -> None:
    target = tmp_path / "shot.png"
    target.write_bytes(b"png")
    recycle.send_to_recycle_bin(target)
    assert not target.exists()


def test_a_missing_file_is_an_error_not_a_silent_pass(tmp_path: Path) -> None:
    with pytest.raises(OSError):
        recycle.send_to_recycle_bin(tmp_path / "never-there.png")
