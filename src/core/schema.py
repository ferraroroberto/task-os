"""Versioned schema migrations — the one place DDL lives.

``MIGRATIONS`` maps a target version to the SQL that upgrades a database from
``version - 1``. ``migrate(conn)`` reads ``settings.schema_version`` (0 when
the table is missing), applies every step above it inside one transaction
each, and stamps the new version in the same transaction — a crash leaves the
DB at the last fully-applied version, and re-running is a no-op.

Version history:

    1  settings(key, value) + schema_version marker                (Step 1)
    2  tasks / links / comments / activity / people / issue_refs   (Step 2)
       + FTS5 external-content indexes over tasks(title, description) and
       comments(body) kept in sync by triggers, + indices on parent_id /
       status / due.
    3  tasks.external_id + comments.external_id (partial unique indexes)  (Step 3)
       — the source-system key an importer (Notion) is idempotent on:
       a re-run finds the row by external_id and updates instead of duplicating.
    4  mirror_state(task_id, path, exported_at, file_mtime_ns, content_hash)  (Step 6)
       — one row per task file the markdown mirror last wrote: the watcher
       compares a file's mtime against ``file_mtime_ns`` to spot an edit,
       ``exported_at`` is the conflict baseline ("did the DB change after the
       file was written?"), ``content_hash`` skips no-op rewrites. No FK
       cascade on purpose: the exporter needs the old ``path`` after a task is
       deleted so it can remove the file, then drops the row itself.
    5  links.kind gains 'ai' — an AI-conversation link (Claude, ChatGPT,
       Gemini, Copilot — one kind, no per-provider split). SQLite
       cannot widen a CHECK in place, so the step rebuilds ``links`` and
       recreates its index; v2's DDL stays frozen on the shipped kind list.
    6  mirror_events(id, task_id, kind, field, file_value, kept_value, ts)
       — a conflicting or rejected mirror import value, recorded here instead
       of as a comment on the task. Deduped on (task_id, field, file_value)
       so a permanently unresolvable value produces one standing row, not one
       per import pass; ``src/markdown_mirror/mirror.py`` clears a task's row for a field once
       that field imports cleanly. No existing comment is touched or removed.
    7  tasks.starts (TEXT date, nullable) + its index
       — the day a task starts mattering. Until it arrives the task is
       *deferred*: ``src/tasks_repo.py``'s ``list_tasks`` hides it from the
       working views (Board · Today · Table · ``tasks ls``) while the Tree and
       search still show it. Snooze is this column worn as a row control, not
       a second mechanism. The recurrence roll never touches it — see the
       contract note below.
    8  tasks.planned_on (TEXT date, nullable) + tasks.plan_order (INTEGER,
       nullable) + an index on planned_on
       — the day a task was committed to ("My plan" on Today) and its position
       inside that day's plan. ``planned_on`` is a first-class task field
       (activity-logged, mirrored); ``plan_order`` is presentation-level
       ordering managed by ``src/tasks_repo.py`` only (appended on plan,
       cleared on unplan, rewritten by ``plan_reorder``) — never PATCHed
       directly, never mirrored.
    9  tasks.recurrence_anchor (TEXT, nullable)
       — the fixed day a recurrence lands on, beside the cadence rather than
       inside it (the iCalendar split: ``FREQ=WEEKLY;BYDAY=FR``). ``weekly``
       takes a weekday list (``fri``, ``mon,tue,wed,thu,fri``), ``monthly``
       takes ``day-N`` or ``<1..4|last>-<weekday>``; the other cadences take
       none. NULL keeps the plain offset roll. Grammar and arithmetic live in
       ``src/core/dates.py``, validation in ``src/tasks_repo.py``.
    10 tasks.done_at backfilled for cancelled tasks — no DDL
       — ``done_at`` becomes the *closed-at* stamp: set when a task enters
       ``done`` **or** ``cancelled``, cleared when it reopens. The done
       journal groups both by that day. Rows cancelled before this step carry
       the timestamp of their ``status → cancelled`` activity row (the moment
       it actually happened), or ``updated_at`` when no such row exists (an
       import that arrived already cancelled).
    11 task_blocks(blocker_id, blocked_id) + its two indexes
       — a *blocks* edge, separate from the parent tree: ``blocker_id`` must
       close before ``blocked_id`` counts as unblocked. ``ON DELETE CASCADE``
       on both columns drops a task's edges when it (or the other end) is
       deleted. A second graph, so its cycle guard (``src/tasks_repo.py``)
       walks ``task_blocks`` alone — a blocks-edge may cross parent subtrees
       freely, unlike ``move()``'s parent-tree guard.
    12 ai_suggestions(id, task_id, payload, status, created_at, resolved_at)
       + its two indexes
       — staged AI suggestions. A resolved row is durable history; only one
       ``pending`` row may exist per task, and a new triage run replaces it.
    13 Doing retired — no DDL
       — existing ``doing`` rows are moved to ``todo``, and a guard trigger
       rejects any further insert or update into that value (SQLite cannot
       narrow ``tasks``'s CHECK in place because of its cascading child
       tables; a fresh database gets the narrower CHECK directly).
    14 archive_runs(id, started_at, finished_at, status, planned, archived,
       needs_review, failed, error) + archive_items(id, run_id, message_id,
       …) + their indexes
       — batch archiving of the Outlook Inbox through email-archiver. One
       ``archive_runs`` row per batch run, one ``archive_items`` row per mail
       it decided on; the partial unique index on ``message_id`` enforces a
       mail is filed exactly once.
    15 archive_corrections(id, item_id, message_id, …) + its index +
       archive_runs.agreement (REAL, nullable)
       — the local model's few-shot memory: one row each time a human
       overrules or confirms a filing choice. ``agreement`` is the share of
       model-ranked mails the archiver's own suggester would have filed the
       same way; NULL means the model ranked nothing that run, never 0.0.
    16 tasks.recurrence_interval (INTEGER, nullable)
       — repeat every N cadences ("every 7 weeks on Saturday"), beside the
       cadence and its anchor for v9's reason. NULL = every cadence, so every
       existing recurring task rolls exactly as before. Validation (NULL or
       2–999) and the phase rule for an anchored interval live in
       ``src/core/dates.py``.
    17 capture_keys(external_id, captured_at) + backfill
       — every source id a *capture* ever landed, kept apart from the task
       row so deleting the task dismisses the capture instead of resetting
       it: the source (a still-flagged ``.msg``) keeps offering the id, and
       ``tasks_repo.capture_task`` answers ``dismissed`` rather than landing it
       again. Backfilled from every keyed task that was not *imported* (an
       import reconciles on purpose and has no tombstone).
    18 drops tasks.planned_on, tasks.plan_order and v8's index
       — the "My plan" feature was removed. Every other column and row is
       untouched; v8 stays as shipped so an old database still reaches here.
    19 time_areas / time_categories / time_entries / time_timers /
       time_guesses + their indexes, seeded areas and categories
       — the time tracker, written only by ``src/tasks/time_repo.py``. An area holds
       categories and both are archived, never deleted, so a past entry keeps
       its category. ``person`` is a ``time.people`` id, never a display name;
       an entry's clock range is both columns or neither.
    20 tasks.owner (TEXT, nullable) + idx_tasks_owner
       — the member whose task it is, a ``people`` id and never the ``person_id``
       contact a task is about. NULL reads as the install owner, so every
       existing row keeps working untouched.
    21 comments.origin gains 'sharepoint' — the SharePoint list importer's
       comments. SQLite cannot widen a CHECK in place, so the step rebuilds
       ``comments`` (ids kept, so ``comments_fts`` stays valid) and recreates
       its indexes and FTS triggers; v2's DDL stays frozen on the shipped
       origin list.
    22 tasks / comments / links / people gain ``uid`` (TEXT, nullable) + the sync_*
       tables — team sync's id shared between copies and its own bookkeeping
       (``src/team_sync/``). All empty until the block is switched on.
    23 labels(name unique ignoring case, colour, position) + task_labels join
       — the owner's own tags, several per task and independent of dates and
       status (``src/tasks/labels.py``). Both cascade on delete; per install,
       not synced.
    24 comment_attachments(comment_id, rel_path, size, width, height,
       created_at) + its index
       — the screenshots pasted into a comment: a row per file, the file itself
       kept under the task's folder (``rel_path`` is relative to it), never the
       bytes. Cascades with the comment; per install, not synced
       (``src/tasks/attachments.py``).
    25 label_preps · prep_buckets · prep_items — a label's prep for a review
       (buckets, hand order, notes, covered ticks); one per label, cascading
       with it, never writing a task; per install, not synced (``src/tasks/prep.py``).
    26 folder_checks(ref, answer, candidates, nearest_ref, checked_at)
       — a stored folder ref folder-explorer could not follow to one folder:
       the card asks its owner to pick (``src/tasks/folder_checks.py``). Keyed
       on the ref, so a task folder and a folder link share one row; per
       install, not synced.

Contract (plan §04): a task with children is a project; ``coding`` ⇔ an
``issue_refs`` row exists (enforced in ``src/tasks_repo.py``); every due /
status / parent / priority change writes ``activity``; recurrence rolls the
same task's due forward on done — to the first occurrence that is after both
the completed due *and* today, so an overdue task never rolls into another
overdue date — and leaves ``starts`` alone: a
start date is an absolute one-time gate that always eventually arrives, so a
snoozed recurring task wakes on its start day and rolls normally from then on
rather than being hidden forever by a gate that moves with it.
"""

from __future__ import annotations

import logging
import sqlite3
from enum import StrEnum

logger = logging.getLogger(__name__)

TASK_TYPES = ("task", "coding", "note")


class TaskStatus(StrEnum):
    """Where a task is, as every reader sees it: the ``tasks.status`` column's ``CHECK``.

    The one declared task state. Any status may move to any other (a reopened
    task is the same row), so the guard is the value set itself: the column and
    the repo's field validation refuse anything outside it, and the browser's
    mirror (``static/js/tasks/status.js``) is kept equal by a test.
    """

    INBOX = "inbox"          # arrived on its own (a capture) and not triaged yet
    TODO = "todo"            # on the list
    STANDBY = "standby"      # parked on purpose
    DONE = "done"            # finished
    CANCELLED = "cancelled"  # dropped


TASK_STATUSES = tuple(s.value for s in TaskStatus)
#: The two statuses a task leaves the working views in — both stamp ``done_at``
#: . Here beside the enum rather than in ``tasks_repo`` so the CLI's
#: formatters read it without importing the domain module on the HTTP path.
CLOSED_STATUSES = (TaskStatus.DONE.value, TaskStatus.CANCELLED.value)
#: :data:`CLOSED_STATUSES` as the body of a SQL ``IN (…)``, built from the tuple
#: so no query anywhere restates the pair. Lives beside the tuple rather than in
#: one consumer, because four modules ask this same question in SQL.
CLOSED_SQL = ", ".join(f"'{s}'" for s in CLOSED_STATUSES)
#: Where a task starts when nobody said. **To Do**, not Inbox: Inbox is
#: the arrivals tray for what came in on its own — a flagged email, a marked
#: WhatsApp message — and a task you typed or spoke has already been triaged by
#: the act of writing it. Every hand-driven surface reads this one name
#: (``tasks_repo.create_task``, quick-add, the CLI's own formatting), so the UI
#: and the terminal cannot disagree about what "no status given" means.
DEFAULT_STATUS = TaskStatus.TODO.value
#: What a capture lands in, for the reason above. ``tasks_repo.capture_task``
#: names it explicitly rather than inheriting :data:`DEFAULT_STATUS`, so the
#: arrivals tray does not move when the hand-made default does.
CAPTURE_STATUS = TaskStatus.INBOX.value
TASK_PRIORITIES = ("high", "medium", "low", "none")
RECURRENCES = ("daily", "weekly", "monthly", "quarterly", "yearly")
LINK_KINDS = ("web", "folder", "email", "issue", "ai")
COMMENT_ORIGINS = ("ui", "cli", "md", "notion", "import", "sync", "sharepoint")
ISSUE_PROVIDERS = ("github", "gitlab")


def _in(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{v}'" for v in values)


# ``tasks.status`` below still reads ``DEFAULT 'inbox'`` while the application
# default is ``todo`` (``tasks_repo.DEFAULT_STATUS``). Deliberate, and not
# drift: **no insert path ever omits ``status``** — ``create_task`` is the only
# writer and it always supplies one — so the column default is unreachable, and
# changing a column default in SQLite means a whole table-rebuild migration for
# a value nothing reads. Editing a shipped migration is forbidden in any case.


_V1 = """
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

# The three triggers that keep the external-content ``comments_fts`` in step
# with ``comments``: v2 creates them, and v21 recreates them after its rebuild
# drops the table (and with it, the triggers).
_COMMENTS_FTS_TRIGGERS = """CREATE TRIGGER comments_ai AFTER INSERT ON comments BEGIN
    INSERT INTO comments_fts(rowid, body) VALUES (new.id, new.body);
END;
CREATE TRIGGER comments_ad AFTER DELETE ON comments BEGIN
    INSERT INTO comments_fts(comments_fts, rowid, body) VALUES ('delete', old.id, old.body);
END;
CREATE TRIGGER comments_au AFTER UPDATE OF body ON comments BEGIN
    INSERT INTO comments_fts(comments_fts, rowid, body) VALUES ('delete', old.id, old.body);
    INSERT INTO comments_fts(rowid, body) VALUES (new.id, new.body);
END;
"""

_V2 = f"""
CREATE TABLE people (
    id          INTEGER PRIMARY KEY,
    name        TEXT NOT NULL,
    email       TEXT,
    avatar_path TEXT,
    external_id TEXT
);

CREATE TABLE tasks (
    id          INTEGER PRIMARY KEY,
    parent_id   INTEGER REFERENCES tasks(id) ON DELETE CASCADE,
    code        TEXT,
    title       TEXT NOT NULL,
    type        TEXT NOT NULL DEFAULT 'task'  CHECK (type IN ({_in(TASK_TYPES)})),
    status      TEXT NOT NULL DEFAULT 'inbox' CHECK (status IN ({_in(TASK_STATUSES)})),
    priority    TEXT NOT NULL DEFAULT 'none'  CHECK (priority IN ({_in(TASK_PRIORITIES)})),
    due         TEXT,
    recurrence  TEXT CHECK (recurrence IS NULL OR recurrence IN ({_in(RECURRENCES)})),
    description TEXT NOT NULL DEFAULT '',
    folder_ref  TEXT,
    next_action TEXT,
    person_id   INTEGER REFERENCES people(id) ON DELETE SET NULL,
    created_by  TEXT,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL,
    done_at     TEXT
);
CREATE INDEX idx_tasks_parent   ON tasks(parent_id);
CREATE INDEX idx_tasks_status   ON tasks(status);
CREATE INDEX idx_tasks_due      ON tasks(due);
CREATE INDEX idx_tasks_person   ON tasks(person_id);

CREATE TABLE links (
    id      INTEGER PRIMARY KEY,
    task_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    url     TEXT NOT NULL,
    label   TEXT,
    kind    TEXT NOT NULL DEFAULT 'web' CHECK (kind IN ('web', 'folder', 'email', 'issue'))
);
CREATE INDEX idx_links_task ON links(task_id);

CREATE TABLE comments (
    id      INTEGER PRIMARY KEY,
    task_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    author  TEXT,
    ts      TEXT NOT NULL,
    body    TEXT NOT NULL,
    origin  TEXT NOT NULL DEFAULT 'ui' CHECK (origin IN ('ui', 'cli', 'md', 'notion', 'import', 'sync'))
);
CREATE INDEX idx_comments_task ON comments(task_id, ts);

CREATE TABLE activity (
    id        INTEGER PRIMARY KEY,
    task_id   INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    ts        TEXT NOT NULL,
    actor     TEXT,
    field     TEXT NOT NULL,
    old_value TEXT,
    new_value TEXT
);
CREATE INDEX idx_activity_task ON activity(task_id, ts);

CREATE TABLE issue_refs (
    task_id     INTEGER PRIMARY KEY REFERENCES tasks(id) ON DELETE CASCADE,
    provider    TEXT NOT NULL CHECK (provider IN ({_in(ISSUE_PROVIDERS)})),
    repo        TEXT NOT NULL,
    number      INTEGER NOT NULL,
    state       TEXT,
    url         TEXT,
    last_synced TEXT
);

-- Full-text search: external-content FTS5 over tasks(title, description) and
-- comments(body); triggers keep both in sync (the FTS5-documented pattern).
CREATE VIRTUAL TABLE tasks_fts USING fts5(
    title, description,
    content='tasks', content_rowid='id',
    tokenize='unicode61 remove_diacritics 2'
);
CREATE TRIGGER tasks_ai AFTER INSERT ON tasks BEGIN
    INSERT INTO tasks_fts(rowid, title, description) VALUES (new.id, new.title, new.description);
END;
CREATE TRIGGER tasks_ad AFTER DELETE ON tasks BEGIN
    INSERT INTO tasks_fts(tasks_fts, rowid, title, description)
        VALUES ('delete', old.id, old.title, old.description);
END;
CREATE TRIGGER tasks_au AFTER UPDATE OF title, description ON tasks BEGIN
    INSERT INTO tasks_fts(tasks_fts, rowid, title, description)
        VALUES ('delete', old.id, old.title, old.description);
    INSERT INTO tasks_fts(rowid, title, description) VALUES (new.id, new.title, new.description);
END;

CREATE VIRTUAL TABLE comments_fts USING fts5(
    body,
    content='comments', content_rowid='id',
    tokenize='unicode61 remove_diacritics 2'
);
{_COMMENTS_FTS_TRIGGERS}"""

_V3 = """
ALTER TABLE tasks ADD COLUMN external_id TEXT;
CREATE UNIQUE INDEX idx_tasks_external_id ON tasks(external_id) WHERE external_id IS NOT NULL;
ALTER TABLE comments ADD COLUMN external_id TEXT;
CREATE UNIQUE INDEX idx_comments_external_id ON comments(external_id) WHERE external_id IS NOT NULL;
"""

_V4 = """
CREATE TABLE mirror_state (
    task_id       INTEGER PRIMARY KEY,
    path          TEXT NOT NULL,
    exported_at   TEXT NOT NULL,
    file_mtime_ns INTEGER NOT NULL,
    content_hash  TEXT NOT NULL
);
"""

# links.kind gains 'ai'. A CHECK cannot be altered in place: rebuild the
# table (dropping a child table trips nothing — only tasks is referenced) and
# recreate its one index. v2 above keeps the shipped kind list verbatim.
_V5 = f"""
CREATE TABLE links_new (
    id      INTEGER PRIMARY KEY,
    task_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    url     TEXT NOT NULL,
    label   TEXT,
    kind    TEXT NOT NULL DEFAULT 'web' CHECK (kind IN ({_in(LINK_KINDS)}))
);
INSERT INTO links_new(id, task_id, url, label, kind)
    SELECT id, task_id, url, label, kind FROM links;
DROP TABLE links;
ALTER TABLE links_new RENAME TO links;
CREATE INDEX idx_links_task ON links(task_id);
"""

_V6 = """
CREATE TABLE mirror_events (
    id         INTEGER PRIMARY KEY,
    task_id    INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    kind       TEXT NOT NULL CHECK (kind IN ('conflict', 'rejected')),
    field      TEXT NOT NULL,
    file_value TEXT NOT NULL,
    kept_value TEXT NOT NULL,
    ts         TEXT NOT NULL
);
CREATE UNIQUE INDEX idx_mirror_events_dedupe ON mirror_events(task_id, field, file_value);
CREATE INDEX idx_mirror_events_ts ON mirror_events(ts);
"""

# tasks.starts — a plain nullable column, so an existing database gains
# it with every task awake (NULL = no gate). The index carries the deferral
# clause every list query now adds.
_V7 = """
ALTER TABLE tasks ADD COLUMN starts TEXT;
CREATE INDEX idx_tasks_starts ON tasks(starts);
"""

# tasks.planned_on + tasks.plan_order — plain nullable columns, so an
# existing database gains them with nothing planned. The index serves the
# plan-group and candidate queries (planned_on = today / < today).
_V8 = """
ALTER TABLE tasks ADD COLUMN planned_on TEXT;
ALTER TABLE tasks ADD COLUMN plan_order INTEGER;
CREATE INDEX idx_tasks_planned_on ON tasks(planned_on);
"""

# tasks.recurrence_anchor — a plain nullable column, so an existing
# database gains it with every recurring task unanchored (NULL = the offset
# roll it has always had). The fixed day lives beside the cadence rather than
# inside it because widening ``tasks.recurrence``'s CHECK would mean rebuilding
# ``tasks`` — and ``DROP TABLE tasks`` with foreign keys on fires the
# ON DELETE CASCADE of links / comments / activity / issue_refs, while
# ``PRAGMA foreign_keys`` is a no-op inside the transaction this step runs in.
# (v5's ``links`` rebuild was safe only because nothing references ``links``.)
# No index: the column is never a query predicate, only carried on the row.
_V9 = """
ALTER TABLE tasks ADD COLUMN recurrence_anchor TEXT;
"""

# done_at for cancelled tasks — a data step, no DDL. Until here only
# ``done`` stamped ``done_at``; the journal reads it as "closed at", so a
# cancelled task needs one too. The activity log knows when the cancellation
# happened; ``updated_at`` is the honest fallback for a row that never logged
# one (created cancelled by an importer). Idempotent: only NULLs are touched.
_V10 = """
UPDATE tasks
   SET done_at = COALESCE(
       (SELECT MAX(a.ts) FROM activity a
         WHERE a.task_id = tasks.id AND a.field = 'status' AND a.new_value = 'cancelled'),
       updated_at)
 WHERE status = 'cancelled' AND done_at IS NULL;
"""

# task_blocks — a *blocks* edge (blocker_id must close before
# blocked_id counts as unblocked), separate from the parent tree. Both FKs
# cascade: deleting either end of an edge drops the edge with it. Indexed on
# both columns — blocked_id for "who blocks me" (the visibility clause),
# blocker_id for "who do I block" (freed on delete, the cycle-guard walk).
_V11 = """
CREATE TABLE task_blocks (
    blocker_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    blocked_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    PRIMARY KEY (blocker_id, blocked_id)
);
CREATE INDEX idx_task_blocks_blocked ON task_blocks(blocked_id);
CREATE INDEX idx_task_blocks_blocker ON task_blocks(blocker_id);
"""

# Staged AI suggestions. A resolved row is durable history; only one
# pending row may exist for a task, and a new triage run replaces that row.
_V12 = """
CREATE TABLE ai_suggestions (
    id          INTEGER PRIMARY KEY,
    task_id     INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    payload     TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'pending'
                    CHECK (status IN ('pending', 'accepted', 'rejected')),
    created_at  TEXT NOT NULL,
    resolved_at TEXT
);
CREATE UNIQUE INDEX idx_ai_suggestions_pending
    ON ai_suggestions(task_id) WHERE status = 'pending';
CREATE INDEX idx_ai_suggestions_task ON ai_suggestions(task_id, id DESC);
"""

# Retire the Doing stage. Existing rows are moved into Todo before the
# application stops accepting the old value. SQLite cannot alter the
# CHECK on an existing table safely because tasks has cascading child tables,
# so the migration also installs a guard trigger for already-created tables;
# fresh databases get the narrower CHECK from the current TASK_STATUSES tuple.
_V13 = """
UPDATE tasks SET status = 'todo' WHERE status = 'doing';
CREATE TRIGGER IF NOT EXISTS tasks_reject_retired_doing
BEFORE INSERT ON tasks
WHEN NEW.status = 'doing'
BEGIN
    SELECT RAISE(ABORT, 'status doing is retired');
END;
CREATE TRIGGER IF NOT EXISTS tasks_reject_retired_doing_update
BEFORE UPDATE OF status ON tasks
WHEN NEW.status = 'doing'
BEGIN
    SELECT RAISE(ABORT, 'status doing is retired');
END;
"""

# Batch archiving of the Outlook Inbox through email-archiver. One
# ``archive_runs`` row per run of the archiver's batch CLI, one
# ``archive_items`` row per mail that run decided on.
#
# The partial unique index is the point: a mail is filed **once**. Identity is
# the Internet Message-ID (the archiver's own identity — an Outlook EntryID is
# rewritten by the very move ``apply`` performs), and the index covers only the
# two states in which the mail is actually filed somewhere, so a reverted mail
# is free to be archived again by a later run while a second run over a mail
# already filed cannot write a second row even if the archiver's index has not
# caught up yet.
#
# ``candidates_json`` keeps ``plan``'s ranked list verbatim so Step 2
# can re-rank without re-planning and Step 3 can offer the discarded
# folders. ``date_prefix`` is the archiver's own per-folder naming inference,
# stored so a later move hands the same value back.
_V14 = """
CREATE TABLE archive_runs (
    id           INTEGER PRIMARY KEY,
    started_at   TEXT NOT NULL,
    finished_at  TEXT,
    status       TEXT NOT NULL DEFAULT 'running'
                     CHECK (status IN ('running', 'done', 'failed')),
    planned      INTEGER NOT NULL DEFAULT 0,
    archived     INTEGER NOT NULL DEFAULT 0,
    needs_review INTEGER NOT NULL DEFAULT 0,
    failed       INTEGER NOT NULL DEFAULT 0,
    error        TEXT
);
CREATE TABLE archive_items (
    id              INTEGER PRIMARY KEY,
    run_id          INTEGER NOT NULL REFERENCES archive_runs(id) ON DELETE CASCADE,
    message_id      TEXT NOT NULL,
    entry_id        TEXT,
    subject         TEXT,
    sender          TEXT,
    sent_at         TEXT,
    attachments     INTEGER NOT NULL DEFAULT 0,
    candidates_json TEXT,
    chosen_folder   TEXT,
    chosen_rank     INTEGER,
    confidence      REAL,
    reason          TEXT,
    date_prefix     INTEGER NOT NULL DEFAULT 0,
    files_json      TEXT,
    sequence        TEXT,
    status          TEXT NOT NULL
                        CHECK (status IN ('archived', 'needs_review', 'failed',
                                          'reverted', 'moved')),
    error           TEXT,
    decided_at      TEXT
);
CREATE INDEX idx_archive_items_run ON archive_items(run_id, id);
CREATE UNIQUE INDEX idx_archive_items_filed
    ON archive_items(message_id) WHERE status IN ('archived', 'moved');
"""

# The local model picks the folder among the archiver's candidates.
#
# ``archive_corrections`` is the memory: one row every time a human overrules
# the system — a ``move`` into another folder, or an ``accept`` that confirms
# the folder a below-threshold mail was heading for. The last N rows ride the
# next run's prompt as few-shot examples, so the same mistake is made once.
# ``item_id`` is ON DELETE SET NULL rather than CASCADE on purpose: deleting a
# run must not delete what it taught, and every field the prompt needs
# (subject, sender, both folders, the hint) is copied into the row.
#
# ``archive_runs.agreement`` is the share of model-ranked mails filed where the
# archiver's own suggester would have filed them. NULL is its own state — the
# model ranked nothing this run — never 0.0, which would read as total
# disagreement.
_V15 = """
CREATE TABLE archive_corrections (
    id               INTEGER PRIMARY KEY,
    item_id          INTEGER REFERENCES archive_items(id) ON DELETE SET NULL,
    message_id       TEXT NOT NULL,
    subject          TEXT,
    sender           TEXT,
    suggested_folder TEXT,
    chosen_folder    TEXT,
    hint             TEXT,
    created_at       TEXT NOT NULL
);
CREATE INDEX idx_archive_corrections_item ON archive_corrections(item_id);
ALTER TABLE archive_runs ADD COLUMN agreement REAL;
"""

# tasks.recurrence_interval — the "every N" beside the cadence, a plain
# nullable column for exactly v9's reason: folding it into ``tasks.recurrence``
# would widen that CHECK, which means rebuilding ``tasks`` and firing its
# ON DELETE CASCADEs. NULL = every cadence, so no existing row changes meaning
# and none is touched. No index — carried on the row, never a predicate.
_V16 = """
ALTER TABLE tasks ADD COLUMN recurrence_interval INTEGER;
"""

# capture_keys — the capture key outlives the task. ``tasks.external_id``
# alone made "capture lands once" true only while the row existed: a delete
# took the key with it and the next poll landed the same still-flagged mail
# again. No FK to ``tasks`` on purpose — surviving the delete is the point.
# The backfill covers every keyed task except an import's (its ``created``
# activity row was rewritten to ``imported``), so an install upgraded past
# this step can delete what it captured earlier and keep it gone.
_V17 = """
CREATE TABLE capture_keys (
    external_id TEXT PRIMARY KEY,
    captured_at TEXT NOT NULL
);
INSERT INTO capture_keys(external_id, captured_at)
    SELECT external_id, created_at FROM tasks
     WHERE external_id IS NOT NULL
       AND NOT EXISTS (SELECT 1 FROM activity a
                        WHERE a.task_id = tasks.id AND a.field = 'imported');
"""

# "My plan" is gone: v8's two columns and its index are dropped. v8
# itself stays frozen above — a database that already passed it still runs it
# on a fresh install, and this step then undoes it. The index goes first
# because SQLite refuses to drop an indexed column. DROP COLUMN rewrites no
# row and touches no other column; the activity rows that mention
# ``planned_on`` stay as history.
_V18 = """
DROP INDEX idx_tasks_planned_on;
ALTER TABLE tasks DROP COLUMN planned_on;
ALTER TABLE tasks DROP COLUMN plan_order;
"""

# The time tracker: its own five tables, written only by
# ``src/tasks/time_repo.py``. Two levels — an area holds categories — and both are
# archived, never deleted, so every past entry keeps a category and its
# totals (RESTRICT is the guard). ``person`` is a ``time.people`` id from the
# config, never a display name. An entry's clock range is both columns or
# neither: an entry imported from the prototype has a duration and no range,
# and must never gain one. ``source_id`` is the prototype document id the
# importer dedupes on. One running timer per person is the timers PK. The
# step seeds the four areas and the Home area's ten categories (generic labels).
_V19 = """
CREATE TABLE time_areas (
    id          INTEGER PRIMARY KEY,
    slug        TEXT NOT NULL UNIQUE,
    name        TEXT NOT NULL,
    position    INTEGER NOT NULL DEFAULT 0,
    archived_at TEXT
);
CREATE TABLE time_categories (
    id          INTEGER PRIMARY KEY,
    area_id     INTEGER NOT NULL REFERENCES time_areas(id) ON DELETE RESTRICT,
    slug        TEXT NOT NULL,
    name        TEXT NOT NULL,
    hint        TEXT NOT NULL DEFAULT '',
    position    INTEGER NOT NULL DEFAULT 0,
    archived_at TEXT,
    UNIQUE (area_id, slug)
);
CREATE TABLE time_entries (
    id          INTEGER PRIMARY KEY,
    person      TEXT NOT NULL,
    category_id INTEGER NOT NULL REFERENCES time_categories(id) ON DELETE RESTRICT,
    day         TEXT NOT NULL CHECK (day GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
    minutes     INTEGER NOT NULL CHECK (minutes BETWEEN 1 AND 1440),
    started_at  TEXT,
    ended_at    TEXT,
    note        TEXT NOT NULL DEFAULT '' CHECK (length(note) <= 140),
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL,
    source_id   TEXT UNIQUE,
    CHECK ((started_at IS NULL) = (ended_at IS NULL))
);
CREATE INDEX idx_time_entries_day ON time_entries(day);
CREATE INDEX idx_time_entries_person_day ON time_entries(person, day);
CREATE TABLE time_timers (
    person      TEXT PRIMARY KEY,
    category_id INTEGER NOT NULL REFERENCES time_categories(id) ON DELETE RESTRICT,
    started_at  TEXT NOT NULL
);
CREATE TABLE time_guesses (
    person      TEXT PRIMARY KEY,
    pct         INTEGER NOT NULL CHECK (pct BETWEEN 0 AND 100),
    updated_at  TEXT NOT NULL
);
INSERT INTO time_areas(slug, name, position) VALUES
    ('home', 'Home', 0), ('work', 'Work', 1), ('personal', 'Personal', 2), ('health', 'Health', 3);
INSERT INTO time_categories(area_id, slug, name, hint, position)
    SELECT a.id, c.slug, c.name, c.hint, c.position
      FROM time_areas a
      JOIN (SELECT 'kids-care' AS slug, 'Kids: care and play' AS name,
                   'meals, bath, bedtime, playing' AS hint, 0 AS position
            UNION ALL SELECT 'kids-school', 'Kids: school, therapy, medical', 'homework, appointments, therapy', 1
            UNION ALL SELECT 'kids-driving', 'Kids: driving and activities', 'school runs, classes, pickups', 2
            UNION ALL SELECT 'cooking', 'Cooking and dishes', 'meals, clearing up, dishwasher', 3
            UNION ALL SELECT 'cleaning', 'Cleaning and tidying', 'floors, bathrooms, picking up', 4
            UNION ALL SELECT 'laundry', 'Laundry and ironing', 'wash, hang, fold, put away', 5
            UNION ALL SELECT 'shopping', 'Shopping and errands', 'groceries, post, returns', 6
            UNION ALL SELECT 'home', 'Home repairs and upkeep', 'fixing, garden, contractors', 7
            UNION ALL SELECT 'planning', 'Planning and admin', 'school forms, bookings, bills, lists', 8
            UNION ALL SELECT 'other', 'Other', 'anything else', 9) c
     WHERE a.slug = 'home';
INSERT INTO time_categories(area_id, slug, name, position)
    SELECT id, 'general', 'General', 0 FROM time_areas WHERE slug <> 'home';
"""

# A task's owner: the member whose task it is — a ``people`` /
# ``time.people`` id from the config, never a display name, and never the
# ``person_id`` contact a task is *about*. Purely additive: no existing row is
# rewritten, so every task already here keeps NULL, which
# ``src/tasks_repo.py`` reads as the install owner (the first member).
_V20 = """
ALTER TABLE tasks ADD COLUMN owner TEXT;
CREATE INDEX idx_tasks_owner ON tasks(owner);
"""

# comments.origin gains 'sharepoint'. A CHECK cannot be altered in place, so the
# table is rebuilt (nothing references ``comments``, so dropping it cascades
# nothing — the ``DROP TABLE tasks`` hazard of v9 does not arise). Ids are kept,
# which keeps the external-content ``comments_fts`` rows valid; the drop takes
# the three FTS triggers and both indexes with it, so they are recreated. v2
# above keeps the shipped origin list as a literal.
_V21 = f"""
CREATE TABLE comments_new (
    id          INTEGER PRIMARY KEY,
    task_id     INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    author      TEXT,
    ts          TEXT NOT NULL,
    body        TEXT NOT NULL,
    origin      TEXT NOT NULL DEFAULT 'ui' CHECK (origin IN ({_in(COMMENT_ORIGINS)})),
    external_id TEXT
);
INSERT INTO comments_new(id, task_id, author, ts, body, origin, external_id)
    SELECT id, task_id, author, ts, body, origin, external_id FROM comments;
DROP TABLE comments;
ALTER TABLE comments_new RENAME TO comments;
CREATE INDEX idx_comments_task ON comments(task_id, ts);
CREATE UNIQUE INDEX idx_comments_external_id ON comments(external_id) WHERE external_id IS NOT NULL;
{_COMMENTS_FTS_TRIGGERS}"""

# Team sync. An integer id means something in one copy only, so a shared row
# also carries a ``uid``, filled when the block is switched on. Every ``sync_``
# table is local bookkeeping: ``sync_rows`` is the shared state of each row, the
# deleted ones too, ``sync_dirty`` the local edits since (written by triggers that
# exist only while the block is on), ``sync_outbox`` the numbered events and the
# batch each went out in, ``sync_cursors`` how far each other copy was read,
# ``sync_touch`` each copy's newest change to a row and ``sync_tombs`` its
# deletions, ``sync_trash`` what hung on a deleted task and never travels,
# ``sync_changed`` the rows to bring the local tables to, ``sync_held`` a shared
# value this copy cannot show, ``sync_parked`` events whose row has not arrived.
_V22 = """
ALTER TABLE tasks ADD COLUMN uid TEXT;
ALTER TABLE comments ADD COLUMN uid TEXT;
ALTER TABLE links ADD COLUMN uid TEXT;
ALTER TABLE people ADD COLUMN uid TEXT;
CREATE UNIQUE INDEX idx_tasks_uid ON tasks(uid) WHERE uid IS NOT NULL;
CREATE UNIQUE INDEX idx_comments_uid ON comments(uid) WHERE uid IS NOT NULL;
CREATE UNIQUE INDEX idx_links_uid ON links(uid) WHERE uid IS NOT NULL;
CREATE UNIQUE INDEX idx_people_uid ON people(uid) WHERE uid IS NOT NULL;
CREATE TABLE sync_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE sync_rows (
    uid      TEXT PRIMARY KEY,
    kind     TEXT NOT NULL CHECK (kind IN ('person', 'task', 'comment', 'link')),
    task_uid TEXT,
    parent   TEXT,
    data     TEXT NOT NULL,
    clocks   TEXT NOT NULL,
    info     TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX idx_sync_rows_task ON sync_rows(task_uid);
CREATE TABLE sync_dirty (
    uid   TEXT NOT NULL,
    field TEXT NOT NULL,
    kind  TEXT NOT NULL,
    clock INTEGER NOT NULL,
    PRIMARY KEY (uid, field)
);
CREATE TABLE sync_outbox (seq INTEGER PRIMARY KEY, line TEXT NOT NULL, batch INTEGER);
CREATE TABLE sync_cursors (
    peer     TEXT PRIMARY KEY,
    last_seq INTEGER NOT NULL DEFAULT 0,
    batch    INTEGER NOT NULL DEFAULT 0,
    clock    INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE sync_held (
    uid    TEXT NOT NULL,
    field  TEXT NOT NULL,
    local  TEXT NOT NULL,
    remote TEXT NOT NULL,
    PRIMARY KEY (uid, field)
);
CREATE TABLE sync_conflicts (
    id     INTEGER PRIMARY KEY,
    uid    TEXT NOT NULL,
    field  TEXT NOT NULL,
    kind   TEXT NOT NULL CHECK (kind IN ('edit', 'delete', 'cycle')),
    mine   TEXT NOT NULL,
    theirs TEXT NOT NULL,
    peer   TEXT NOT NULL,
    ts     TEXT NOT NULL,
    UNIQUE (uid, field)
);
CREATE TABLE sync_changed (uid TEXT PRIMARY KEY);
CREATE TABLE sync_touch (
    uid   TEXT NOT NULL,
    peer  TEXT NOT NULL,
    clock INTEGER NOT NULL,
    PRIMARY KEY (uid, peer)
);
CREATE TABLE sync_tombs (
    uid     TEXT NOT NULL,
    peer    TEXT NOT NULL,
    clock   INTEGER NOT NULL,
    seen    TEXT NOT NULL,
    flagged INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (uid, peer)
);
CREATE TABLE sync_trash (uid TEXT PRIMARY KEY, body TEXT NOT NULL);
CREATE TABLE sync_parked (id INTEGER PRIMARY KEY, uid TEXT NOT NULL, line TEXT NOT NULL);
"""

# Labels: the owner's own tags, several per task, independent of dates and
# status. ``position`` is the hand-set order every surface lists them in; the
# name is unique ignoring case so a rename onto an existing name is a merge,
# never a twin. A label lives on this install only: no ``uid``, no sync kind.
_V23 = """
CREATE TABLE labels (
    id         INTEGER PRIMARY KEY,
    name       TEXT NOT NULL COLLATE NOCASE UNIQUE CHECK (length(trim(name)) > 0),
    colour     TEXT NOT NULL DEFAULT 'grey'
               CHECK (colour IN ('blue', 'green', 'amber', 'red', 'purple', 'teal', 'pink', 'grey')),
    position   INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE task_labels (
    task_id  INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    label_id INTEGER NOT NULL REFERENCES labels(id) ON DELETE CASCADE,
    PRIMARY KEY (task_id, label_id)
);
CREATE INDEX idx_task_labels_label ON task_labels(label_id);
"""

# Screenshots pasted into a comment. The image lives in the task's own folder
# (``rel_path`` is relative to the folder the task names), so the row holds the
# link, the byte size and the pixel size, and no image bytes. ``ON DELETE
# CASCADE`` drops the rows with their comment (and with the task, through it);
# the files are the Recycle Bin's to take, which a trigger cannot do.
_V24 = """
CREATE TABLE comment_attachments (
    id         INTEGER PRIMARY KEY,
    comment_id INTEGER NOT NULL REFERENCES comments(id) ON DELETE CASCADE,
    rel_path   TEXT NOT NULL CHECK (length(trim(rel_path)) > 0),
    size       INTEGER NOT NULL CHECK (size > 0),
    width      INTEGER NOT NULL CHECK (width > 0),
    height     INTEGER NOT NULL CHECK (height > 0),
    created_at TEXT NOT NULL
);
CREATE INDEX idx_comment_attachments_comment ON comment_attachments(comment_id);
"""

# A label's prep. Nothing points into ``tasks`` beyond the id, so clearing it
# (deleting the ``label_preps`` row, which cascades) touches no task; a removed
# bucket leaves its rows with a NULL bucket, back in *Not sorted*.
_V25 = """
CREATE TABLE label_preps (
    label_id   INTEGER PRIMARY KEY REFERENCES labels(id) ON DELETE CASCADE,
    note       TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE prep_buckets (
    id       INTEGER PRIMARY KEY,
    label_id INTEGER NOT NULL REFERENCES label_preps(label_id) ON DELETE CASCADE,
    name     TEXT NOT NULL CHECK (length(trim(name)) > 0),
    colour   TEXT NOT NULL DEFAULT 'grey'
             CHECK (colour IN ('blue', 'green', 'amber', 'red', 'purple', 'teal', 'pink', 'grey')),
    note     TEXT NOT NULL DEFAULT '',
    position INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX idx_prep_buckets_label ON prep_buckets(label_id);
CREATE TABLE prep_items (
    label_id  INTEGER NOT NULL REFERENCES label_preps(label_id) ON DELETE CASCADE,
    task_id   INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    bucket_id INTEGER REFERENCES prep_buckets(id) ON DELETE SET NULL,
    position  INTEGER NOT NULL DEFAULT 0,
    note      TEXT NOT NULL DEFAULT '',
    covered   INTEGER NOT NULL DEFAULT 0 CHECK (covered IN (0, 1)),
    PRIMARY KEY (label_id, task_id)
);
CREATE INDEX idx_prep_items_bucket ON prep_items(bucket_id);
"""

# A folder ref whose folder left its path and that folder-explorer could not
# follow to exactly one new place (``candidates`` or ``gone``). The row is the
# card's "moved, pick" mark; healing or re-pointing the ref drops it. No FK:
# the ref lives in ``tasks.folder_ref`` and ``links.url`` alike.
_V26 = """
CREATE TABLE folder_checks (
    ref         TEXT PRIMARY KEY CHECK (length(trim(ref)) > 0),
    answer      TEXT NOT NULL CHECK (answer IN ('candidates', 'gone')),
    candidates  TEXT NOT NULL DEFAULT '[]',
    nearest_ref TEXT,
    checked_at  TEXT NOT NULL
);
"""

#: version → SQL script that upgrades from version - 1.
MIGRATIONS: dict[int, str] = {
    1: _V1, 2: _V2, 3: _V3, 4: _V4, 5: _V5, 6: _V6, 7: _V7, 8: _V8, 9: _V9, 10: _V10, 11: _V11,
    12: _V12, 13: _V13, 14: _V14, 15: _V15, 16: _V16, 17: _V17, 18: _V18, 19: _V19,
    20: _V20, 21: _V21, 22: _V22, 23: _V23, 24: _V24, 25: _V25, 26: _V26,
}

#: The version a freshly migrated database carries.
SCHEMA_VERSION = max(MIGRATIONS)


def current_version(conn: sqlite3.Connection) -> int:
    """The stored ``schema_version``; 0 when the settings table does not exist yet."""
    try:
        row = conn.execute("SELECT value FROM settings WHERE key = 'schema_version'").fetchone()
    except sqlite3.OperationalError:
        return 0
    return int(row[0]) if row else 0


def migrate(conn: sqlite3.Connection) -> int:
    """Apply every pending migration in order; return the resulting version.

    Each step runs as one transaction with its version stamp, so a failure
    mid-script rolls that step back and leaves the stamp at the previous
    version. Idempotent: a current DB is left untouched.
    """
    start = current_version(conn)
    version = start
    for target in sorted(MIGRATIONS):
        if target <= version:
            continue
        # executescript() issues an implicit COMMIT first, so open the
        # transaction inside the script and stamp before it ends.
        script = (
            "BEGIN;\n"
            + MIGRATIONS[target]
            + "\nINSERT INTO settings(key, value) VALUES('schema_version', "
            f"'{target}') ON CONFLICT(key) DO UPDATE SET value = excluded.value;\n"
            "COMMIT;"
        )
        try:
            # security-exempt: the migration text and its number are constants of this repo
            conn.executescript(script)
        except sqlite3.Error:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            logger.error("❌ db: migration to schema_version %d failed (stays at %d)", target, version)
            raise
        version = target
    if version != start:
        logger.info("ℹ️ db: schema_version %d → %d", start, version)
    return version


def table_names(conn: sqlite3.Connection) -> set[str]:
    """Every table + virtual table name (handy for tests and health checks)."""
    rows = conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    return {r[0] for r in rows}
