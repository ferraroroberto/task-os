"""``src/core/schema.py`` — versioned migrations: fresh, upgrade from v1, idempotent."""

from __future__ import annotations

import re
import sqlite3
from datetime import datetime
from pathlib import Path

import pytest

from src import tasks_repo
from src.core import db as dbmod
from src.core import schema

EXPECTED_TABLES = {
    "settings", "tasks", "links", "comments", "activity", "people", "issue_refs",
    "ai_suggestions", "archive_runs", "archive_items", "archive_corrections",
    "tasks_fts", "comments_fts", "mirror_state", "mirror_events", "task_blocks",
    "capture_keys", "time_areas", "time_categories", "time_entries", "time_timers", "time_guesses",
    "labels", "task_labels", "label_preps", "prep_buckets", "prep_items",
}


@pytest.fixture(autouse=True)
def _temp_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "tasks.db"
    monkeypatch.setenv(dbmod.DB_PATH_ENV, str(path))
    return path


def _open(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    return conn


def test_fresh_db_reaches_current_version(_temp_db: Path) -> None:
    assert dbmod.init_db() == schema.SCHEMA_VERSION == 26
    conn = dbmod.connect()
    try:
        assert schema.current_version(conn) == 26
        assert EXPECTED_TABLES <= schema.table_names(conn)
        idx = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'")}
        assert {"idx_tasks_parent", "idx_tasks_status", "idx_tasks_due",
                "idx_archive_items_filed"} <= idx
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    finally:
        conn.close()


def test_migrations_are_idempotent(_temp_db: Path) -> None:
    dbmod.init_db()
    conn = dbmod.connect()
    try:
        before = conn.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()[0]
        assert schema.migrate(conn) == 26
        assert schema.migrate(conn) == 26
        after = conn.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()[0]
        assert before == after
    finally:
        conn.close()
    assert dbmod.init_db() == 26


def test_upgrade_from_step1_v1_database(_temp_db: Path) -> None:
    """A Step-1 file (settings only, schema_version=1) is carried to the current version with the marker kept."""
    conn = _open(_temp_db)
    conn.executescript(
        "CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);"
        "INSERT INTO settings VALUES ('schema_version', '1');"
        "INSERT INTO settings VALUES ('theme', 'dark');"
    )
    conn.commit()
    conn.close()

    assert dbmod.init_db() == 26
    conn = dbmod.connect()
    try:
        assert schema.current_version(conn) == 26
        assert conn.execute("SELECT value FROM settings WHERE key='theme'").fetchone()[0] == "dark"
        assert "tasks" in schema.table_names(conn)
    finally:
        conn.close()


def test_v9_adds_the_recurrence_anchor_to_an_existing_database(_temp_db: Path) -> None:
    """A v8 file's recurring tasks survive and come out unanchored (#112)."""
    conn = _open(_temp_db)
    for target in range(1, 9):
        conn.executescript(schema.MIGRATIONS[target])
    conn.execute("INSERT INTO settings(key, value) VALUES ('schema_version', '8')")
    conn.execute(
        "INSERT INTO tasks(id, title, recurrence, due, created_at, updated_at)"
        " VALUES (1, 'Weekly review', 'weekly', '2026-08-21', 't', 't')"
    )
    conn.commit()
    conn.close()

    assert dbmod.init_db() == 26
    conn = dbmod.connect()
    try:
        row = conn.execute(
            "SELECT title, recurrence, recurrence_anchor FROM tasks WHERE id = 1"
        ).fetchone()
        assert tuple(row) == ("Weekly review", "weekly", None)
    finally:
        conn.close()


def test_failed_migration_leaves_previous_version(_temp_db: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    dbmod.init_db()
    next_version = schema.SCHEMA_VERSION + 1
    monkeypatch.setitem(schema.MIGRATIONS, next_version, "CREATE TABLE ok(x); CREATE TABLE ok(x);")  # second stmt fails
    conn = dbmod.connect()
    try:
        with pytest.raises(sqlite3.OperationalError):
            schema.migrate(conn)
        assert schema.current_version(conn) == schema.SCHEMA_VERSION
        assert "ok" not in schema.table_names(conn)
        assert not conn.in_transaction
    finally:
        conn.close()


def test_v5_rebuild_keeps_links_and_accepts_ai_kind(_temp_db: Path) -> None:
    """A v4 database's links survive the #77 rebuild byte-for-byte (ids kept)
    and the widened CHECK accepts 'ai' while still rejecting an unknown kind."""
    conn = _open(_temp_db)
    for target in (1, 2, 3, 4):
        conn.executescript(schema.MIGRATIONS[target])
    conn.execute("INSERT INTO settings(key, value) VALUES ('schema_version', '4')")
    conn.execute(
        "INSERT INTO tasks(id, title, created_at, updated_at) VALUES (1, 'x', 't', 't')"
    )
    conn.execute(
        "INSERT INTO links(id, task_id, url, label, kind) VALUES (7, 1, 'https://example.com', 'a', 'web')"
    )
    conn.execute(
        "INSERT INTO links(id, task_id, url, label, kind) VALUES (9, 1, '{onedrive}/x', NULL, 'folder')"
    )
    conn.commit()
    conn.close()

    assert dbmod.init_db() == 26
    conn = dbmod.connect()
    try:
        rows = conn.execute("SELECT id, url, kind FROM links ORDER BY id").fetchall()
        assert [(r["id"], r["url"], r["kind"]) for r in rows] == [
            (7, "https://example.com", "web"), (9, "{onedrive}/x", "folder"),
        ]
        conn.execute(
            "INSERT INTO links(task_id, url, kind) VALUES (1, 'https://claude.ai/code/session_01A', 'ai')"
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("INSERT INTO links(task_id, url, kind) VALUES (1, 'x', 'bogus')")
        idx = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'")}
        assert "idx_links_task" in idx
    finally:
        conn.close()


def test_check_constraints_reject_bad_enums(_temp_db: Path) -> None:
    dbmod.init_db()
    conn = dbmod.connect()
    try:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO tasks(title, status, created_at, updated_at) VALUES ('x', 'later', 't', 't')"
            )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO tasks(title, status, created_at, updated_at) VALUES ('x', 'doing', 't', 't')"
            )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO tasks(title, type, created_at, updated_at) VALUES ('x', 'epic', 't', 't')"
            )
    finally:
        conn.close()


def test_v10_stamps_closed_at_on_cancelled_tasks(_temp_db: Path) -> None:
    """A v9 file's cancelled tasks gain ``done_at`` (#102): the time of their
    ``status → cancelled`` activity row when one was logged, ``updated_at``
    otherwise; done and open tasks are untouched."""
    conn = _open(_temp_db)
    for target in range(1, 10):
        conn.executescript(schema.MIGRATIONS[target])
    conn.execute("INSERT INTO settings(key, value) VALUES ('schema_version', '9')")
    rows = [
        (1, "Logged", "cancelled", "2026-08-20T10:00:00+02:00", None),
        (2, "Imported", "cancelled", "2026-08-01T08:00:00+02:00", None),
        (3, "Done", "done", "2026-07-02T08:00:00+02:00", "2026-07-01T08:00:00+02:00"),
        (4, "Open", "todo", "2026-07-02T08:00:00+02:00", None),
    ]
    conn.executemany(
        "INSERT INTO tasks(id, title, status, created_at, updated_at, done_at) VALUES (?, ?, ?, 'c', ?, ?)", rows
    )
    conn.execute(
        "INSERT INTO activity(task_id, ts, actor, field, old_value, new_value)"
        " VALUES (1, '2026-08-19T09:30:00+02:00', 'me', 'status', 'todo', 'cancelled')"
    )
    conn.commit()
    conn.close()

    assert dbmod.init_db() == 26
    conn = dbmod.connect()
    try:
        stamped = {r[0]: r[1] for r in conn.execute("SELECT id, done_at FROM tasks ORDER BY id").fetchall()}
        assert stamped == {
            1: "2026-08-19T09:30:00+02:00",   # the moment it was cancelled
            2: "2026-08-01T08:00:00+02:00",   # no log row → updated_at
            3: "2026-07-01T08:00:00+02:00",   # done: as it was
            4: None,
        }
    finally:
        conn.close()


def test_v13_migrates_doing_tasks_to_todo_without_touching_related_data(_temp_db: Path) -> None:
    """A v12 database's retired Doing rows become Todo and keep their data."""
    dbmod.init_db()
    conn = dbmod.connect()
    try:
        # The current schema has the v13 guard already. Drop it while building
        # the fixture so this connection can represent a pre-v13 database
        # containing the value that the migration must retire.
        conn.execute("DROP TRIGGER tasks_reject_retired_doing")
        conn.execute("DROP TRIGGER tasks_reject_retired_doing_update")
        # Same reason for everything v13 and later added: the marker is about to
        # be rewound to 12, so the file has to look like a v12 file or the
        # replayed migrations collide with their own tables and columns (#157's
        # v14, #158's v15, #229's v16, #254's v17, #457's v19, #476's v20, #1020's v23, #1022's v24, #1082's v25, #1131's v26) — and put back
        # what v18 (#369) drops, so its replay has something to drop.
        conn.executescript(
            "DROP TABLE archive_corrections; DROP TABLE archive_items; DROP TABLE archive_runs;"
            " ALTER TABLE tasks DROP COLUMN recurrence_interval; DROP TABLE capture_keys;"
            " DROP TABLE time_guesses; DROP TABLE time_timers; DROP TABLE time_entries;"
            " DROP TABLE time_categories; DROP TABLE time_areas;"
            " ALTER TABLE tasks ADD COLUMN planned_on TEXT; ALTER TABLE tasks ADD COLUMN plan_order INTEGER;"
            " CREATE INDEX idx_tasks_planned_on ON tasks(planned_on);"
            " DROP INDEX idx_tasks_owner; ALTER TABLE tasks DROP COLUMN owner;"
            " DROP TABLE prep_items; DROP TABLE prep_buckets; DROP TABLE label_preps;"
            " DROP TABLE task_labels; DROP TABLE labels; DROP TABLE comment_attachments; DROP TABLE folder_checks;"
        )
        for table in ("tasks", "comments", "links", "people"):
            conn.execute(f"DROP INDEX idx_{table}_uid")
            conn.execute(f"ALTER TABLE {table} DROP COLUMN uid")
        for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name GLOB 'sync_*'").fetchall():
            conn.execute(f"DROP TABLE {r['name']}")
        conn.execute("PRAGMA ignore_check_constraints = ON")
        conn.execute("UPDATE settings SET value = '12' WHERE key = 'schema_version'")
        conn.execute(
            "INSERT INTO tasks(id, title, status, priority, created_at, updated_at)"
            " VALUES (1, 'In progress task', 'doing', 'high', 'created', 'updated')"
        )
        conn.execute(
            "INSERT INTO links(task_id, url, kind) VALUES (1, 'https://example.com', 'web')"
        )
        conn.execute(
            "INSERT INTO comments(task_id, ts, body) VALUES (1, 'commented', 'Keep this')"
        )
        conn.execute(
            "INSERT INTO activity(task_id, ts, field, old_value, new_value)"
            " VALUES (1, 'changed', 'title', 'old', 'In progress task')"
        )
        conn.commit()
    finally:
        conn.close()

    assert dbmod.init_db() == 26
    conn = dbmod.connect()
    try:
        task = conn.execute(
            "SELECT title, status, priority, created_at, updated_at FROM tasks WHERE id = 1"
        ).fetchone()
        assert tuple(task) == ("In progress task", "todo", "high", "created", "updated")
        assert conn.execute("SELECT COUNT(*) FROM links WHERE task_id = 1").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM comments WHERE task_id = 1").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM activity WHERE task_id = 1").fetchone()[0] == 1
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO tasks(title, status, created_at, updated_at) VALUES ('blocked', 'doing', 't', 't')"
            )
        assert schema.migrate(conn) == 26
    finally:
        conn.close()


def test_only_schema_spells_the_closed_pair() -> None:
    """``CLOSED_STATUSES`` has to be the only place the pair is written down.

    The constant and its SQL form (:data:`schema.CLOSED_SQL`) exist so that
    adding a third closed status is one edit. A module that restates
    ``'done', 'cancelled'`` inline opts out of that silently — it keeps working
    and keeps being wrong — so the rule is pinned here rather than left to
    review (#186).
    """
    root = Path(__file__).resolve().parent.parent
    offenders: list[str] = []
    for path in sorted([*root.joinpath("src").rglob("*.py"), *root.joinpath("app").rglob("*.py")]):
        if path == root / "src" / "core" / "schema.py":
            continue
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if "'done', 'cancelled'" in line or '"done", "cancelled"' in line:
                offenders.append(f"{path.relative_to(root).as_posix()}:{n}")
    assert offenders == [], "restates the closed pair instead of reading schema.CLOSED_STATUSES/CLOSED_SQL"


def test_every_migration_has_a_version_history_line() -> None:
    """The module docstring's "Version history" is the readable record of the
    schema, so a new ``MIGRATIONS`` step cannot ship without its line there."""
    history = (schema.__doc__ or "").split("Version history:", 1)[1].split("Contract", 1)[0]
    documented = {int(m) for m in re.findall(r"^ {4}(\d+) ", history, flags=re.MULTILINE)}
    assert sorted(set(schema.MIGRATIONS) - documented) == [], "add a 'Version history' line to src/core/schema.py"
    assert sorted(documented - set(schema.MIGRATIONS)) == []


# (id, title, due, recurrence, anchor) → the due ``done()`` rolled to on Mon
# 17 Aug 2026 *before* #229 — each value read off origin/main's src/core/dates.py.
_PRE_229_ROLLS = [
    (1, "Water the plants", "2026-08-14", "weekly", None, "2026-08-21"),
    (2, "Weekly review", "2026-08-14", "weekly", "fri", "2026-08-21"),
    (3, "Pay the rent", "2026-07-31", "monthly", "day-31", "2026-08-31"),
    (4, "Dentist check-up", "2026-08-17", "quarterly", None, "2026-11-17"),
    (5, "Book club", "2026-07-24", "monthly", "last-fri", "2026-08-28"),
    (6, "Stretch", None, "daily", None, "2026-08-18"),
]


def test_v16_adds_the_interval_without_touching_existing_recurring_tasks(_temp_db: Path) -> None:
    """A v15 file's recurring tasks — anchored or not — survive v16 untouched,
    carry no interval, keep their cascading children, and roll exactly as before (#229)."""
    conn = _open(_temp_db)
    conn.execute("PRAGMA foreign_keys = ON")
    for target in range(1, 16):
        conn.executescript(schema.MIGRATIONS[target])
    conn.execute("INSERT INTO settings(key, value) VALUES ('schema_version', '15')")
    for tid, title, due, cadence, anchor, _ in _PRE_229_ROLLS:
        conn.execute(
            "INSERT INTO tasks(id, title, status, due, recurrence, recurrence_anchor, created_at, updated_at)"
            " VALUES (?, ?, 'todo', ?, ?, ?, 'created', 'updated')",
            (tid, title, due, cadence, anchor),
        )
        conn.execute("INSERT INTO links(task_id, url, kind) VALUES (?, 'https://example.com', 'web')", (tid,))
        conn.execute("INSERT INTO comments(task_id, ts, body) VALUES (?, 'ts', 'keep me')", (tid,))
        conn.execute(
            "INSERT INTO activity(task_id, ts, field, old_value, new_value) VALUES (?, 'ts', 'title', 'a', 'b')",
            (tid,),
        )
    conn.commit()
    # v18 (#369) later drops the plan columns from this same file, so the
    # before/after comparison is over everything else
    kept = [r["name"] for r in conn.execute("PRAGMA table_info(tasks)") if r["name"] not in ("planned_on", "plan_order")]
    before_rows = [tuple(r) for r in conn.execute(f"SELECT {', '.join(kept)} FROM tasks ORDER BY id")]
    before_sql = conn.execute("SELECT sql FROM sqlite_master WHERE name = 'tasks'").fetchone()[0]
    before_sql = before_sql.replace(", planned_on TEXT", "").replace(", plan_order INTEGER", "")
    conn.close()

    assert dbmod.init_db() == 26
    conn = dbmod.connect()
    try:
        after_sql = conn.execute("SELECT sql FROM sqlite_master WHERE name = 'tasks'").fetchone()[0]
        # a plain ADD COLUMN: the recurrence CHECK is the shipped one, the table was not rebuilt
        assert after_sql.startswith(before_sql[: before_sql.rfind(")")].rstrip())
        assert "recurrence_interval INTEGER" in after_sql
        # v20 (#476) adds owner after it, so the columns are named, not starred
        after_rows = [tuple(r) for r in conn.execute(
            f"SELECT {', '.join(kept)}, recurrence_interval FROM tasks ORDER BY id")]
        assert [row[:-1] for row in after_rows] == before_rows
        assert {row[-1] for row in after_rows} == {None}
        for table in ("links", "comments", "activity"):
            assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == len(_PRE_229_ROLLS)

        with tasks_repo.use_clock(lambda: datetime(2026, 8, 17, 9, 0, 0).astimezone()):
            for tid, _title, _due, _cadence, _anchor, expected in _PRE_229_ROLLS:
                assert tasks_repo.done(conn, tid)["due"] == expected
    finally:
        conn.close()


def test_v17_backfills_the_capture_keys_of_tasks_captured_before_it(_temp_db: Path) -> None:
    """An install upgraded past #254 must not re-land a task it captured earlier
    and deletes afterwards: every captured task's key is recorded. An *imported*
    task (its create row rewritten to ``imported``) reconciles on purpose and
    is left out; a plain task has no key to record."""
    conn = _open(_temp_db)
    for target in range(1, 17):
        conn.executescript(schema.MIGRATIONS[target])
    conn.execute("INSERT INTO settings(key, value) VALUES ('schema_version', '16')")
    rows = [
        (1, "Captured mail", "email:{onedrive}/mail/a.msg", "created"),
        (2, "Captured message", "wa:msg-1", "created"),
        (3, "Imported page", "notion:abc", "imported"),
        (4, "Hand-made", None, "created"),
    ]
    for tid, title, ext, field in rows:
        conn.execute(
            "INSERT INTO tasks(id, title, external_id, created_at, updated_at)"
            " VALUES (?, ?, ?, '2026-09-01T08:00:00+02:00', 'u')",
            (tid, title, ext),
        )
        conn.execute(
            "INSERT INTO activity(task_id, ts, field, new_value) VALUES (?, 't', ?, ?)",
            (tid, field, ext),
        )
    conn.commit()
    conn.close()

    assert dbmod.init_db() == 26
    conn = dbmod.connect()
    try:
        keys = dict(conn.execute("SELECT external_id, captured_at FROM capture_keys").fetchall())
        assert keys == {
            "email:{onedrive}/mail/a.msg": "2026-09-01T08:00:00+02:00",
            "wa:msg-1": "2026-09-01T08:00:00+02:00",
        }
        tasks_repo.delete_task(conn, 1)
        assert tasks_repo.capture_task(
            conn, external_id="email:{onedrive}/mail/a.msg", title="Captured mail", actor="t"
        ) == (None, "dismissed")
    finally:
        conn.close()


def test_v18_drops_the_plan_columns_and_keeps_every_task(_temp_db: Path) -> None:
    """#369: a v17 file that planned tasks loses only ``planned_on``,
    ``plan_order`` and v8's index — every task, its other fields, its
    children and its history survive, through to the current version."""
    conn = _open(_temp_db)
    conn.execute("PRAGMA foreign_keys = ON")
    for target in range(1, 18):
        conn.executescript(schema.MIGRATIONS[target])
    conn.execute("INSERT INTO settings(key, value) VALUES ('schema_version', '17')")
    rows = [
        (1, "Planned today", "2026-08-17", "todo", "high", 1),
        (2, "Planned yesterday", "2026-08-10", "inbox", "none", 2),
        (3, "Never planned", None, "standby", "low", None),
    ]
    for tid, title, due, status, priority, order in rows:
        conn.execute(
            "INSERT INTO tasks(id, title, due, status, priority, planned_on, plan_order, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, 'created', 'updated')",
            (tid, title, due, status, priority, "2026-08-17" if order else None, order),
        )
        conn.execute("INSERT INTO comments(task_id, ts, body) VALUES (?, 'ts', 'keep me')", (tid,))
        conn.execute(
            "INSERT INTO activity(task_id, ts, field, old_value, new_value)"
            " VALUES (?, 'ts', 'planned_on', NULL, '2026-08-17')",
            (tid,),
        )
    conn.commit()
    conn.close()

    assert dbmod.init_db() == 26
    conn = dbmod.connect()
    try:
        columns = {r["name"] for r in conn.execute("PRAGMA table_info(tasks)")}
        assert "planned_on" not in columns and "plan_order" not in columns
        assert "recurrence_interval" in columns
        index_names = {r["name"] for r in conn.execute("PRAGMA index_list(tasks)")}
        assert "idx_tasks_planned_on" not in index_names
        kept = [
            (r["id"], r["title"], r["due"], r["status"], r["priority"])
            for r in conn.execute("SELECT * FROM tasks ORDER BY id")
        ]
        assert kept == [(tid, title, due, status, priority) for tid, title, due, status, priority, _ in rows]
        # the history rows that mention the dropped field stay as history
        assert conn.execute("SELECT COUNT(*) FROM activity WHERE field = 'planned_on'").fetchone()[0] == 3
        assert conn.execute("SELECT COUNT(*) FROM comments").fetchone()[0] == 3
        # the FTS triggers still fire on the rewritten table
        tasks_repo.update_task(conn, 3, title="Renamed task")
        assert [t["id"] for t in tasks_repo.search(conn, "Renamed")] == [3]
    finally:
        conn.close()


def test_v19_adds_the_time_tables_with_their_seed_areas(_temp_db: Path) -> None:
    """#457: a v18 file gains the five time tables and the four seed areas —
    Home with the prototype's ten categories, every other area one ``general``
    — and every task it already held is untouched."""
    conn = _open(_temp_db)
    conn.execute("PRAGMA foreign_keys = ON")
    for target in range(1, 19):
        conn.executescript(schema.MIGRATIONS[target])
    conn.execute("INSERT INTO settings(key, value) VALUES ('schema_version', '18')")
    conn.execute("INSERT INTO tasks(id, title, created_at, updated_at) VALUES (1, 'Keep me', 'c', 'u')")
    conn.commit()
    conn.close()

    assert dbmod.init_db() == 26
    conn = dbmod.connect()
    try:
        assert conn.execute("SELECT title FROM tasks").fetchall()[0][0] == "Keep me"
        areas = [tuple(r) for r in conn.execute("SELECT slug, name, position FROM time_areas ORDER BY position")]
        assert areas == [("home", "Home", 0), ("work", "Work", 1), ("personal", "Personal", 2), ("health", "Health", 3)]
        home = [r[0] for r in conn.execute(
            "SELECT c.slug FROM time_categories c JOIN time_areas a ON a.id = c.area_id "
            "WHERE a.slug = 'home' ORDER BY c.position")]
        assert home == ["kids-care", "kids-school", "kids-driving", "cooking", "cleaning", "laundry",
                        "shopping", "home", "planning", "other"]
        others = {tuple(r) for r in conn.execute(
            "SELECT a.slug, c.slug FROM time_categories c JOIN time_areas a ON a.id = c.area_id "
            "WHERE a.slug <> 'home'")}
        assert others == {("work", "general"), ("personal", "general"), ("health", "general")}
        cat = conn.execute("SELECT id FROM time_categories LIMIT 1").fetchone()[0]
        # a clock range is both ends or neither; minutes stay within one day
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO time_entries(person, category_id, day, minutes, started_at, created_at, updated_at)"
                " VALUES ('p1', ?, '2026-10-17', 30, '2026-10-17T09:00:00+02:00', 'c', 'u')", (cat,))
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO time_entries(person, category_id, day, minutes, created_at, updated_at)"
                " VALUES ('p1', ?, '2026-10-17', 1441, 'c', 'u')", (cat,))
        # an area with categories cannot be deleted: archived, never deleted
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("DELETE FROM time_areas WHERE slug = 'home'")
    finally:
        conn.close()
