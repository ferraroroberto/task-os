"""Settings → Data structure: ``GET /api/schema`` for the vendored viewer.

The reading is the vendored ``src/schema_routes.py``'s: structure only, never a
row of data or a path, and nothing written beside a database. The route is this
app's own so that it can read again when it catches the database mid-close.
"""

from __future__ import annotations

import time
from typing import Any

from fastapi import APIRouter, Depends, Response

from app.webapp.routers._helpers import require_signed_in
from src.core.db import db_path, usage_db_path
from src.schema_routes import NEEDS_RECOVERY, SchemaDatabase, database_payload

router = APIRouter(dependencies=[Depends(require_signed_in)])

# Every request opens and closes its own connection, and for an instant a last
# close leaves the write-ahead log without its index: what a crashed database
# looks like. A really crashed one still reads so after every try.
_TRIES = 5
_PAUSE_SECONDS = 0.02


def _read(database: SchemaDatabase) -> dict[str, Any]:
    payload = database_payload(database)
    for _ in range(_TRIES - 1):
        if payload["reason"] != NEEDS_RECOVERY:
            break
        time.sleep(_PAUSE_SECONDS)
        payload = database_payload(database)
    return payload


# A plain `def`: the read blocks on the disk, so it runs off the event loop.
@router.get("/api/schema")
def get_schema(response: Response) -> dict[str, Any]:
    """The tables and links of the task database and of the usage log."""
    response.headers["Cache-Control"] = "no-store"
    return {"databases": [
        _read(SchemaDatabase("tasks", "Tasks", db_path())),
        _read(SchemaDatabase("usage", "Usage log", usage_db_path())),
    ]}
