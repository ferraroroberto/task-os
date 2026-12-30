# task-os

A personal, open-source task manager: one master list for everything, self-hosted on your own PC. Nested tasks that become projects by having children, comments with clickable links, an activity log, local-folder links that resolve per machine, GitHub/GitLab issues as first-class tasks, and one search box over tasks, folders, emails and issues. PC-first, with width following the shape of each view (the two-dimensional views span the window, Search and Settings keep the 772px measure); the phone gets the same views as an installable PWA over Tailscale; an LLM reaches it through a CLI, a JSON API and a markdown mirror.

Built step by step: each step is a GitHub issue with a user story that is proven on screen before it closes ([`docs/operations/validation.md`](docs/operations/validation.md)); the step list is the roadmap issue. Internal map: [`docs/architecture.mmd`](docs/architecture.mmd).

## Stack

Python 3.14 · FastAPI + uvicorn · stdlib `sqlite3` (WAL, FTS5) · vanilla-JS static PWA (no bundler, no framework) · pystray tray · Windows-first, no Docker. Visual identity and UI components come from the fleet design system (`project-scaffolding`'s vendored components, byte-for-byte — see `.fleet.toml` `[vendored]`).

## Install and update (Windows)

[Start here](docs/start-here.md) takes a fresh clone to a running app, step by step; [how it works behind the screens](docs/quick-reference.md) is one page, and updating, migrating and uninstalling are in [Install, update and migrate](docs/install.md).

## Features

One line each; the full reference for a feature is the page it links to.

| Feature | In short |
| --- | --- |
| [UX surface map](docs/ux-surfaces.yaml) | Every pane, menu, sheet, dialog, gesture and key in one checklist, with why each is shaped as it is; `python -m fleet_ratchets.ux_surface_map` writes it as a page with a diagram per area (`docs/ux-surface-map.md`, not committed) |
| [Views](docs/tasks/views.md) | List, Planner, Time, History, Search and Settings: the task row, filters, the drawer, quick-add; PC-first, with the phone as an adaptive second rendering |
| [Task workflow](docs/tasks/task-workflow.md) | Start dates, blocked-by dependencies, labels (managed in Settings, filtered by, cleared after a review) and a label's prep board for a review, the read-only calendar lane beside List, keyboard triage |
| [Inbox](docs/tasks/inbox.md) | New arrivals land in Inbox by themselves (flagged emails, marked messages); one-press AI triage through the local LLM hub |
| [Archive the Inbox](docs/tasks/inbox-archive.md) | Settings → Email archiving files the whole Outlook Inbox through folder-explorer's archive verbs and reports each row for review |
| [Voice quick-add](docs/integrations/voice.md) | Dictate a task from the add dialog; transcription goes browser → task-os → local LLM hub, nothing leaves the house |
| [Voice capabilities](docs/integrations/voice-capabilities.md) | The `tasks` domain of the fleet voice connector: list, read, add, reschedule, edit, assign, close, cancel, comment and link by voice, with no delete |
| [Time tracking](docs/tasks/time-tracking.md) | The Time tab: a per-person timer and a household comparison of who spends time on what |
| [Issues as tasks](docs/tasks/issues-as-tasks.md) | GitHub/GitLab issues assigned to you sync in as coding tasks; the sync is read-mostly |
| [Folders](docs/tasks/folders.md) | Folder links stored as portable refs and opened on any PC by the `taskos://` opener, healed through folder-explorer when the folder moves; screenshots pasted into a comment are filed in the task's folder |
| [AI conversation links](docs/integrations/ai-conversation-links.md) | A pasted AI-session URL becomes a bot chip on the row; its menu opens it on the web, or resumes it in App Launcher or a terminal; an agent attaches one with `tasks link` |
| [Search](docs/tasks/search.md) | One box over tasks, folders, emails and issues, grouped by kind |
| [Markdown mirror and backups](docs/operations/mirror-and-backups.md) | One `.md` file per task for editors and LLMs, a nightly database backup, the usage log |
| [CLI](docs/reference/cli.md) | `scripts\tasks.bat`: the whole app from a terminal, over HTTP when the app is up and directly on the database when it is not |
| [API](docs/reference/api.md) | The JSON API under `/api/`, one error envelope everywhere |
| [Phone access, sign-in and team mode](docs/reference/access.md) | remote access on by default (HTTPS by the PC's address, self-signed or Tailscale certificate), token / password sign-in, the installable PWA, and a shared install for a small team |
| [Shared folder](docs/integrations/team-sync.md) | Opt-in: several people share tasks, comments and links through a network folder, each on their own database, with no server |
| [Importing from Notion](docs/integrations/import-notion.md) | The one-shot, idempotent Notion importer |
| [Importing from SharePoint](docs/integrations/sharepoint-import.md) | The one-shot, idempotent SharePoint list importer: items, comments with replies, and the history of append-changes columns, from a browser export |

## Reference

| Page | Holds |
| --- | --- |
| [Setup and migration](docs/operations/setup-and-migration.md) | Running task-os on another computer, the exact list of state to copy across, and Settings → Available features |
| [Layout](docs/layout.md) | The repository tree, the structure ratchet and where new code goes |
| [Configuration](docs/reference/configuration.md) | Every key of `config/config.json` |
| [Data model](docs/reference/data-model.md) | The SQLite tables, the schema version and the rules the repo layer enforces; Settings → Data structure |
| [Validation](docs/operations/validation.md) | Each step's user story, its steps, screenshots and result |
| [Architecture](docs/architecture.mmd) | Mermaid map of clients, routes, repo layer and tables |

## Fixture data

`tests/fixtures/seed.py` is the **only** dataset allowed in tests, e2e runs and screenshots (the repo is public): a deterministic synthetic set — four projects nested to depth 3, ~40 tasks, three people, comments with web / folder / issue links, activity, recurring, done and cancelled tasks, one `coding` task. `python -m tests.fixtures.seed --db E:/tmp/tasks.db --reset [--anchor YYYY-MM-DD]` seeds a file; point `TASKOS_DB_PATH` at it (or `TASKOS_URL` at a disposable instance) to drive the CLI or the app against it. Never a real import.

## Verify, restart, prove

```powershell
& .\scripts\verify-before-ship.ps1     # byte-compile → ruff → ratchets (fleet_ratchets.run_ratchets; the static one needs Node) → pytest → test value ratchet → routed e2e (disposable instance) → gallery baseline
tray.bat --restart                     # orphan-proof reclaim-then-start; verifies /api/version git_sha == HEAD
```

Playwright browsers for the e2e suite: `& .\.venv\Scripts\python.exe -m playwright install chromium webkit` (once).

The gate's last stdout line is `GATE-RESULT: PASS` or `GATE-RESULT: FAIL` on every path that can still run code, and the exit code is 0 or 1 (`tests/unit/gates/test_gate_result.py`); never pipe the gate when its exit code matters, since a pipeline reports its last command's status, and a caller that cannot avoid a pipe asserts on that line (a run without it is not a pass).

The e2e suite boots its own disposable webapp on a free port with a temp DB; it never touches the live `:8448`. `TASKOS_E2E_LIVE=1` runs it read-only against the live instance instead. Screenshots the story tests save under `docs/screenshots/` are the on-screen proof linked from `docs/operations/validation.md` — captured through the conftest's `shot()`, on a frozen clock, so two runs of one commit produce the same files and a run months from now still produces the ones in the repo. `python -m scripts.shot_determinism` runs the suite twice and proves the capture is stable; `--check-tree` compares what a run rewrote against the committed gallery and restores it (the gate's last stage). `docs/operations/validation.md` states the five capture rules a new story inherits. The harness's own HTTP calls reuse one keep-alive connection per instance (`tests/e2e/_port_pool.py`), and a run that fails on `ERR_ADDRESS_IN_USE` reports `PORT POOL EXHAUSTED`, the host's loopback ports rather than a page defect; `docs/operations/validation.md` has the measured numbers.

`scripts/design_review_synthetic.py` is the instance `/design-review` and the fleet inventory sweep boot instead of the live app (`.fleet.toml [design.review.synthetic]`): the synthetic seed and a temp copy of the sample config on a free loopback port, `URL=<base>` printed once it answers, torn down with its temp directory when stdin closes. Run it by hand with `& .\.venv\Scripts\python.exe scripts\design_review_synthetic.py`, then end it with Ctrl+Z, Enter (or Ctrl+C).

### Project skill: `verify-task-os`

`.claude/skills/verify-task-os/` (scope: this repository) is the committed launch-and-drive skill: how to boot a disposable instance from an empty data directory, a read-only Doctor, one pytest node per feature, evidence rules and cleanup, plus `features/` with one file per view. Claude Code loads it natively from that path. For Codex or Pi, link it once per checkout (ignored, never committed): `New-Item -ItemType Junction -Path .agents\skills\verify-task-os -Target .claude\skills\verify-task-os` (after `New-Item -ItemType Directory -Force .agents\skills`).

The skill is generated, not hand-written: run project-scaffolding's `scripts/tools/gen_verify_skill.py --repo <this checkout>` after a `surface()` call, a `[[design.review.extra_steps]]` entry or `.fleet.toml [verify]` changes, and `--check` (add `--live-url` and `--junit` for the live half) reports `STATIC` / `MAINTAIN` `clean | changed | blocked`. Only the `## Gotchas` sections are hand-written.

### Project skill: `disk-cleanup`

`.claude/skills/disk-cleanup/` (scope: this repository) is a confirmation-first Windows disk cleanup playbook for an agent: pick a disk (default `C:`), diagnose it from folder-explorer's index, ask where to act (default nothing), build an exact dry-run plan, confirm each category against its target set, act through existing guarded tools, then verify with a measured before and after. folder-explorer must be running with a current finished scan of that disk, or the skill stops at `not confirmed`; it never falls back to a second disk walker.

The read-only half is `src/disk_cleanup`: `& .\.venv\Scripts\python.exe -m src.disk_cleanup report --disk C:` (add `--json`), `plan --category <name> | --target <exact path>` and `recheck <plan.json>`. It only reads (folder-explorer's HTTP API and the volume's free space) and holds no delete code; exit 3 and `DISK_REPORT=not-confirmed state=<state>` mean a fact could not be established.

## Roadmap

The roadmap issue in this repo lists the 13 steps (home v1 → integrations → a second site with a small team). Each step closes with its automated story test, on-screen screenshots and a `docs/operations/validation.md` entry.
