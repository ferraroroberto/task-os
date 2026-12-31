# Shared folder (team sync)

Several people share their tasks through one folder everyone can read and write, such as a network drive. There is no server and no cloud service. Each person's copy keeps its own local database, so the app is as fast as alone; the folder carries only the changes.

It is opt-in: Settings → Available features → **Shared folder**. While it is off nothing of it is imported, no thread runs, no route answers and no database trigger exists.

## Set it up

1. Make a folder everyone can read and write (`\\server\share\folder`, or a drive letter mapped to it).
2. On each computer: Settings → Available features → switch **Shared folder** on, then Settings → Shared folder → **Folder and sync**: type the folder's path and your name. The name is who *You are* on that computer (see below).
3. The first copy creates `task-os-sync` in it. Each further copy keeps the tasks it already had, adds them to everyone's, and receives everyone else's.

A copy of the database is written to the `team-sync` folder beside the database before the first merge with a share (the newest five are kept). Every copy sharing a folder needs a task-os version that reads the others' changes; one that meets a change from a newer version stops reading that copy and says so.

**Your name is one setting.** *Your name* (in this sheet) and Settings → *You are* are the same thing, kept as the member `you` picks: a name that is a member picks them, a name nobody has joins Team members (an install on its own gives it to its one unnamed member), and picking *You are* or renaming that member changes what the others see. *Mine* shows that member's tasks, and a new task, a captured email included, is theirs. A config written before that can hold two different names: nothing is changed by itself, **Folder and sync** says which two and asks which one you are.

When the members of each install are named the same (Settings → Team members), a task's owner is the same person in every copy. An owner one copy does not list is kept for the others and shown there as that install's own.

## What is shared and what stays local

| Shared | Local to each copy |
| --- | --- |
| tasks: every field, subtasks, deletion | the issue behind a coding task (elsewhere it is a plain task), blockers |
| who made a comment or a task, once someone sets it | who made a row with no name: each copy reads it as its own |
| people (name and email) | a person's picture |
| comments, links | activity: each copy logs a change from elsewhere under the person who made it |
| | the source id of a captured or imported task, capture history |
| | time tracker, email archiving, AI suggestions, mirror state, settings, members, the config file |

## How it works

**On the share**, `task-os-sync/` holds:

```
share.json                        the share's own id, written once
peers/<copy>.json                 one copy's heartbeat: how far its batches go, how far it has read the others
queue/<copy>/<nnnnn>/<n>.jsonl    one copy's batches of changes
snapshots/<copy>-<n>-<id>.db      one copy's own snapshot of the shared state
```

Only the copy a file is named after ever writes it. A batch is written whole under a temporary name, renamed, read back and then never changes. A reader takes the batch numbers from the heartbeat, so nothing is listed and a check costs one small file per person. A change counts as not sent until the heartbeat naming its batch is written, and a heartbeat that fails is tried again. A batch that is not complete, or not there yet, is not applied at all and is asked for again. No database is ever opened on the share and no lock is needed there.

**Snapshots.** Each copy publishes one of its own after its first sync and then every 500 changes, and keeps its newest two. It holds the shared state only, built from the list above, never a copy of the database. A copy that joins starts from the fullest one; a copy whose next batch is gone takes one that holds it. It is merged by the same rules as a batch, so it adds what is missing and takes nothing back. Nothing has to be consolidated and nobody has to agree on it.

**Growth.** The local database is the source of truth and a batch only carries changes to it, so old batches are removed. About every ten minutes of syncing, a copy looks at its own batches, never another copy's, and removes one only when all of this holds, read from the share itself:

- every copy listed in `peers/`, but a retired one, has a heartbeat saying it has read past the batch;
- the snapshot this copy's heartbeat names is on the share, byte for byte, and holds the batch;
- the file was written, and the changes in it were made, more than `team_sync.keep_days` days ago (30 unless the config says otherwise).

Anything that cannot be read or confirmed keeps the batch. A copy that has not synced for long, or has gone for good, therefore holds back what it has not read: **Folder and sync** shows when each other copy last synced. A removed batch is forgotten locally first, so it is never written again as lost, and each removal is logged (copy, batch numbers, bytes). A copy that joins, or comes back on an older database, starts from a snapshot and misses nothing. What stays is about a month of batches, those since the last snapshot and two snapshots per copy: usually a few megabytes per person.

**Retiring a copy.** A copy that is gone for good (an old computer, a reinstall under a new id) would hold back what it has not read for ever. **Folder and sync** lists every other copy with when it last synced, and **Retire** on one of them, after a confirmation, records it in this copy's own heartbeat as `retired: {<copy>: <when its heartbeat said it last synced>}`, so every copy sees it and none counts it for removing batches. A copy cannot retire itself (409 `own_copy`). A retirement holds only while the retired copy's heartbeat still says that time: a copy that syncs again counts again at once on every copy, the copy that retired it drops the entry and logs it, and the returning copy catches up from a snapshot like any copy that was away, so nothing is lost.

The same look counts the folder for Settings: how many batches, the size, the oldest batch. A count that failed is shown as unknown.

**Noticing a local edit.** Database triggers mark what changed and stamp it with the moment of the edit, in the edit's own transaction, whoever makes it (the app, the CLI with the app closed, an import). `activity` cannot serve for this: a deletion takes its rows along, and comments, links and people write none.

**Agreeing.** Every change carries a clock that is at least the time of day and always above every clock its copy has met, plus the copy's id. For each field the highest `(clock, copy)` wins, so every copy ends on the same value whatever order it reads in and however far its own clock is off. Deleted rows keep their shared state too, so the result depends only on which changes arrived, never on when.

**Deleting.** A deletion carries what its author had read of each copy. It stands only when that covers every change made to the task, its comments and its subtasks; a change its author had not read brings the task back, with its comments, activity, issue and blockers, and the Conflicts list says so. Nothing a deletion removes is thrown away: what it took is kept in the database.

**Moves.** Two moves that would put a task inside itself are settled the same way everywhere: the older one is not applied, and applies later if the loop goes.

**Conflicts** only report. When two people set the same field without having seen each other, the later value is already in place everywhere, and the copy whose value lost, or had not left yet, lists both: **Keep mine** or **Take theirs** is an ordinary edit that everyone receives, **Leave as is** just clears the entry.

**Who made it.** A new comment or task carries the name of its author. Settings → Team members → **Names in the data** can change that name; the change travels as an ordinary edit to the same rows, so no copy deletes or recreates one. It is written in a newer change format (2; every other change stays at 1): a copy of task-os that cannot apply it stops reading that queue, says so, and reads on from the same place once it is updated. A name set while Shared folder is off is sent when it is on again.

**Nobody's tasks.** A task nobody owns reads as each install's own, and naming or renaming an install never makes that an edit: it stays nobody's for everyone until someone sets an owner.

**Raw values.** A change from elsewhere is written as it is. The rules that run on an edit (a start date carrying the due date, the closing time) already ran in the copy that made it and do not run again.

**When.** A visible page asks for a sync when it opens and then at the interval set in Settings (two minutes unless changed); **Sync now** asks at once; a local edit is sent a few seconds after it is made. The sync has its own thread, the only thing that ever touches the share, so a tap never waits on it.

**States**, each its own: `connected`, `unreachable` (the folder does not respond; edits wait and are sent when it is back) and `unknown` (not asked yet, or it answered with something that cannot be right). A folder that was in use and comes back empty is never taken for a new one.

**A restored or copied database** is recognised by the share knowing more of it than it does itself: from its own heartbeat, or from what the others say they read of it when that is gone. It then goes on as a new copy and reads what its other self wrote.

## Files

`src/team_sync/` holds the engine, one module per part (its `__init__` lists them); `src/tasks/shared_rows.py` the raw writes; `app/webapp/team_sync.py` the switch; `app/webapp/routers/admin/team_sync.py` the routes; `static/js/settings/sharedfolder.js` the Settings group. The tables are `sync_*` in [the data model](../reference/data-model.md).
