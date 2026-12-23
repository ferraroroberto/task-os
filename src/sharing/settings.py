"""The ``network_sharing`` and ``team_sync`` config blocks, parsed.

Kept here rather than in ``src/settings/config.py`` (which imports them), so the blocks have
no dependency on the config loader and the loader stays small. Parsing a block
imports none of the code that acts on it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class NetworkSharingConfig:
    """How this install lets another computer find it.

    ``host_ip_file``  a text file in a shared folder that a launcher on another
                      computer reads the host's address from. The path is
                      machine-local, so it lives in the gitignored real config
                      only and is kept out of this dataclass's ``repr``. Blank =
                      nothing to publish to (Settings says so).
    """

    host_ip_file: str = field(default="", repr=False)

    @classmethod
    def from_raw(cls, raw: Any) -> NetworkSharingConfig:
        """The block from its raw config value; anything but an object is the defaults."""
        if not isinstance(raw, dict):
            return cls()
        return cls(host_ip_file=str(raw.get("host_ip_file", "") or "").strip())


#: How often an open, visible page asks for a sync, and the range Settings accepts.
CHECK_SECONDS_DEFAULT = 120
#: How many days a batch stays on the share at least, however long ago everyone read it.
KEEP_DAYS_DEFAULT = 30
#: The range accepted for each number; a value outside it is brought to the nearest end.
BOUNDS: dict[str, tuple[int, int]] = {"check_seconds": (30, 3600), "keep_days": (7, 3650)}


@dataclass(frozen=True)
class TeamSyncConfig:
    """How this copy shares its tasks through a folder (the ``team_sync`` block).

    ``folder``         the shared folder every copy points at; machine-local, so
                       kept out of this dataclass's ``repr``. Blank = not set up.
    ``name``           what the other copies call this one, from before the name
                       followed ``you``; saving a name or picking You are blanks it.
                       Blank = the name this install acts as.
    ``check_seconds``  how often a visible page checks for other copies' changes.
    ``keep_days``      how many days this copy's batches stay on the share at least.
    """

    folder: str = field(default="", repr=False)
    name: str = ""
    check_seconds: int = CHECK_SECONDS_DEFAULT
    keep_days: int = KEEP_DAYS_DEFAULT

    @classmethod
    def from_raw(cls, raw: Any) -> TeamSyncConfig:
        """The block from its raw config value; anything but an object is the defaults."""
        if not isinstance(raw, dict):
            return cls()
        numbers: dict[str, int] = {}
        for key, (low, high) in BOUNDS.items():
            value = raw.get(key)
            if isinstance(value, int) and not isinstance(value, bool):
                numbers[key] = min(max(value, low), high)
        return cls(
            folder=str(raw.get("folder", "") or "").strip(), name=str(raw.get("name", "") or "").strip(), **numbers,
        )

    def to_raw(self) -> dict[str, Any]:
        """The config value :meth:`from_raw` reads back."""
        return {"folder": self.folder, "name": self.name, **{key: getattr(self, key) for key in BOUNDS}}
