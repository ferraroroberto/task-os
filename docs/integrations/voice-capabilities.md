# Voice capabilities

task-os is the `tasks` domain of the fleet's voice connector, which runs in app-launcher. The connector holds no task-os code. It reads the manifest task-os publishes at `GET /api/capabilities`, exposes it as two tools, `tasks_list_actions` and `tasks_run_action`, and calls each capability's own route on loopback. task-os owns everything else: how a spoken name becomes a task, how a date phrase becomes a day, which rule a change goes through, and the sentence read back. The contract is project-scaffolding's architecture decision "Apps publish a capability manifest and the voice connector only routes".

The `.fleet.toml` `[capabilities]` table (`domain = "tasks"`, a one-line `summary`) is how the connector finds the app, on the card's `port`. The domain's switch in app-launcher's Settings › Voice connector › Apps is off by default.

## The capabilities

| id | kind | what it does |
|---|---|---|
| `list` | read | Open tasks, filtered by `project` (title words), `person` (name), `status`, `priority`, `due` (`today` · `week` · `overdue`) or `q` (search words); 10 by default, at most 25, with the total |
| `today` | read | Overdue, due today and later this week, as the Today tab counts them |
| `get` | read | One task: status, dates, description, subtasks, comments and links |
| `add` | write | A new task: `title`, and optionally `due`, `priority`, `parent`, `description` |
| `set_dates` | write | Move or clear the `due` and `starts` dates |
| `edit` | write | A new `title`, `priority` or open `status` (`inbox` · `todo` · `standby`) |
| `assign` | write | Change who owns a task: `owner` is `me` (the caller's member), a member's name or a member id, in any case. An unknown or ambiguous one lists the members and writes nothing; the current owner is a no-op that says so. The owner is a member, never the person the task is about |
| `done` | write | Close a task; a repeating one moves on to its next date instead |
| `cancel` | write | The spoken "remove": the task is cancelled, never deleted, and can be reopened |
| `comment` | write | Add a comment |
| `link` | write | Attach a web address, with an optional label |

A read is a `GET` with its arguments in the query and a write a `POST` with a JSON body, each on its own path under `/api/voice/tasks/`; every manifest entry states its `method` beside its `kind` and `path`, and the connector drops an entry whose method is missing or does not match its kind. Because those paths are fixed, a task travels in the arguments: `task` (and `parent`, `project`) is a task's number, with or without `#`, or words of its title. Title words find open tasks only. A title equal to the whole phrase wins over partial matches; otherwise the words must fit exactly one task. Several matches are a `409 ambiguous` that names the first five, so the assistant can ask which one was meant. A closed task is reached by its number.

Date arguments are phrases for `src/core/dates.py`, the parser the quick-add line and the CLI use: *tomorrow*, *friday*, *next week*, an ISO date, or *none* to clear. An unknown phrase is a `422`, never a silently unset date.

## Answers

Every answer carries a `summary`, one sentence the connector reads back (*Added*, the task's number and title, and the day it is now due), plus the task fields it describes. An error keeps the app's one envelope, `{"error": {"code", "message"}}`, and repeats the message as a top-level `detail`, the field the connector speaks.

## What it never does

- **No delete.** No capability removes a row. The manifest test fails if a capability's id or path names one, or if a capability path answers anything but its own method.
- **No rule of its own.** Each route resolves names, parses dates and words the answer, then calls `tasks_repo`, the same functions the web app and the CLI use: recurrence rolls, cycle guards and the activity log all apply.
- **Writes are signed `voice`.** A created task's `created_by`, each activity row and a comment's author say `voice`. A comment's stored origin stays `ui`, because the schema has no `voice` origin.

## Access

The connector calls `127.0.0.1`, which the access gate treats as the owner, so no token is involved. The connector adds its own guards before a write reaches task-os: the armed window, the rate limit, a schema check of the arguments and a read-back the person confirms.

## Tests

`tests/tasks/test_voice_capabilities.py` checks that every entry meets the contract (id pattern, one line of at most 200 characters, kind and method, a path that is served, an argument schema) and that `.fleet.toml` names the same domain. It also runs each capability against a temp database seeded with the synthetic fixture.
