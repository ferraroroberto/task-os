"""The database triggers that notice a local edit, present only while the block is on.

They mark what changed and stamp it with the moment of the edit, in the edit's own
transaction, whoever makes it: a tap, the CLI with the app closed, an import. A
write the sync itself makes sets ``sync_meta.applying`` inside its transaction, so
no other connection ever sees the flag and nothing it writes is marked.

A task's deletion also keeps everything that hung on it (``sync_trash``), because
the cascade removes it before anyone could ask.
"""

from __future__ import annotations

import sqlite3

from src.tasks.shared_rows import TABLES
from src.team_sync.state import COLUMN, FIELDS

PREFIX = "sync_mark_"
ADDED, REMOVED = "*", "-"

_LOCAL = "(SELECT value FROM sync_meta WHERE key = 'applying') IS NOT '1'"
#: At least the wall clock in milliseconds, and always above every clock met so far.
_TICK = (
    "UPDATE sync_meta SET value = MAX(CAST(value AS INTEGER) + 1,"
    " CAST((julianday('now') - 2440587.5) * 86400000 AS INTEGER)) WHERE key = 'clock';"
)
_NOW = "(SELECT CAST(value AS INTEGER) FROM sync_meta WHERE key = 'clock')"
_MARK = "INSERT OR REPLACE INTO sync_dirty(uid, field, kind, clock)"

_TRASH = """
CREATE TRIGGER sync_mark_task_trash BEFORE DELETE ON tasks WHEN OLD.uid IS NOT NULL BEGIN
    INSERT OR REPLACE INTO sync_trash(uid, body) VALUES (OLD.uid, json_object(
        'external_id', OLD.external_id,
        'activity', json((SELECT json_group_array(json_object('ts', ts, 'actor', actor, 'field', field,
            'old_value', old_value, 'new_value', new_value)) FROM (SELECT * FROM activity
            WHERE task_id = OLD.id ORDER BY id))),
        'issue_refs', json((SELECT json_group_array(json_object('provider', provider, 'repo', repo,
            'number', number, 'state', state, 'url', url, 'last_synced', last_synced))
            FROM issue_refs WHERE task_id = OLD.id)),
        'blocker_id', json((SELECT json_group_array(t.uid) FROM task_blocks b JOIN tasks t ON t.id = b.blocker_id
            WHERE b.blocked_id = OLD.id)),
        'blocked_id', json((SELECT json_group_array(t.uid) FROM task_blocks b JOIN tasks t ON t.id = b.blocked_id
            WHERE b.blocker_id = OLD.id))));
END;
"""


def _statements() -> list[str]:
    out = [_TRASH]
    for kind, table in TABLES.items():
        out.append(
            f"CREATE TRIGGER {PREFIX}{kind}_added AFTER INSERT ON {table} WHEN {_LOCAL} BEGIN"
            f" UPDATE {table} SET uid = lower(hex(randomblob(16))) WHERE id = NEW.id AND uid IS NULL; {_TICK}"
            f" {_MARK} SELECT uid, '{ADDED}', '{kind}', {_NOW} FROM {table} WHERE id = NEW.id; END;"
        )
        for name in FIELDS[kind]:
            column = COLUMN.get(name, name) if kind == "task" else name
            out.append(
                f"CREATE TRIGGER {PREFIX}{kind}_{name} AFTER UPDATE OF {column} ON {table}"
                f" WHEN OLD.{column} IS NOT NEW.{column} AND NEW.uid IS NOT NULL AND {_LOCAL} BEGIN {_TICK}"
                f" {_MARK} VALUES (NEW.uid, '{name}', '{kind}', {_NOW}); END;"
            )
        out.append(
            f"CREATE TRIGGER {PREFIX}{kind}_removed AFTER DELETE ON {table} WHEN OLD.uid IS NOT NULL AND {_LOCAL}"
            f" BEGIN {_TICK} {_MARK} VALUES (OLD.uid, '{REMOVED}', '{kind}', {_NOW}); END;"
        )
    return out


def installed(conn: sqlite3.Connection) -> set[str]:
    """The names of the triggers this database has."""
    return {
        r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'").fetchall()
        if str(r["name"]).startswith(PREFIX)
    }


def complete(conn: sqlite3.Connection) -> bool:
    """Whether every trigger is in place."""
    return len(installed(conn)) == len(_statements())


def install(conn: sqlite3.Connection) -> None:
    """Put every trigger in place, replacing older ones, in the caller's transaction."""
    remove(conn)
    conn.execute("INSERT OR IGNORE INTO sync_meta(key, value) VALUES ('clock', '0')")
    for statement in _statements():
        conn.execute(statement)


def remove(conn: sqlite3.Connection) -> None:
    """Take every trigger out."""
    for name in installed(conn):
        # security-exempt: identifiers cannot be bound; names come from this database's sqlite_master, held to the sync prefix
        conn.execute(f"DROP TRIGGER {name}")
