# Setup and migration

How to run task-os on another computer from the same repository, with no fork, and how to move an existing install's state across. The code is identical on every machine; only the machine-local files below and Settings → Available features differ.

The lists here come from the code's own read and write paths (`src/settings/config.py`, `src/core/db.py`, `src/runtime_data.py`, `src/runtime/logger.py`, `src/web/certs.py`, `src/password.py`, `src/members/team.py`, `src/markdown_mirror/mirror.py`, `src/markdown_mirror/backup.py`, `src/folders/opener.py`, `scripts/import_notion.py`) and the gitignore rules, not from memory. If a path moves, this page moves with it.

## Set up a new machine

**Prerequisites**

- Windows, Python 3.14 (`py -m venv` must work) and `git`.
- Optional, by feature: the GitHub CLI `gh` (logged in) or `glab` for issue sync; Tailscale for phone access over HTTPS; a reachable local model hub for voice and AI triage; folder-explorer for folder and email search, flagged-mail capture and Inbox archiving. A feature whose dependency is missing is switched off (below), not worked around.
- Node.js (`npx`) is optional: the server uses it once at start to bundle the app's JavaScript into one file (`docs/reference/static-assets.md`), and without it the page loads the same modules one by one. It is also needed to run the verification gate.

**Install**

```powershell
git clone https://github.com/ferraroroberto/task-os <checkout>
cd <checkout>
.\setup.bat                 # -WhatIf first lists every change and makes none
```

`setup.bat` creates the `.venv`, installs the requirements, copies `config\config.json` from the sample when it is missing (an existing one keeps every value) and registers the folder opener when this user has none. It ends with a checklist; its *config reviewed for this PC* line names the keys below that still hold the sample's values. Details: [Install and update](../install.md).

Edit `config\config.json` **before the first run** (the keys are in [Configuration](../reference/configuration.md)). The sample carries stand-in values, so each of these needs a decision on this machine:

- `port`, and who you are (`you`, picked later in Settings → *You are*).
- `placeholders` (what `{onedrive}` and friends expand to here), `mirror.dir` and `mirror.backup_dir`. The sample points them at a synced folder of the author's. The mirror and the daily backup switch on as soon as the folder's parent exists, so a folder that exists here and belongs to another install is written into on the first start.
- `issues.owner`. The sample leaves it blank, so Issue sync stays off and says why. Set your own account or group to turn it on: with `gh` or `glab` logged in, the first pass runs seconds after the start and turns the open issues it can see for that owner into tasks.
- Any service address (`search.folder_explorer_url`, `voice`, `enrich`, `ai.base_url`, `calendar.ics_url`) that is not on this machine.

Without a `config.json` the app boots on the committed sample with the mirror and backup off, and Settings cannot save anything.

**Where the database goes.** The database defaults to `C:\sqlite\task-os\tasks.db` (see the table below for the full order), a per-machine folder, not the checkout. Two clones on one machine therefore open the same database. For a trial clone beside a running install, set `TASK_OS_DATA_DIR` (a folder) or `TASKOS_DB_PATH` (a file) for that clone's process; with `TASKOS_DB_PATH` set, the mirror and backup only run in the database's own folder.

**A linked git worktree has its own database.** A checkout made with `git worktree add` (its `.git` is a file, not a folder) is a test copy, so it opens `data\tasks.db` inside itself, gitignored, with the usage log and the restart status beside it. The app and the `tasks` CLI's direct (app-down) path both follow it, and it starts empty. `TASKOS_DB_PATH` and `TASK_OS_DATA_DIR` still win; `FLEET_DATA_ROOT` is ignored there, because it places the everyday database. While a worktree is on its own database, its mirror and backup only run inside that `data\` folder, whatever its config names. Removing the worktree removes the database with it.

**Switch off what cannot run here, before the first start.** Nothing is detected automatically: a block is on until this machine's `config.json` says otherwise, and its background work (Issue sync, flagged-mail capture) starts within seconds of the first run. To keep a block from ever starting, add a `features` object to `config\config.json` now:

```json
"features": { "email": false, "ai": false, "calendar": false }
```

The keys are the blocks in [Available features](#available-features); only an explicit `false` switches one off. After the first run the same switches are in Settings → Available features, and the choice is made once per machine.

**First run**

```powershell
tray.bat                      # tray icon owning the webapp on the configured port
```

Left-click the tray icon to open the app. A fresh install opens on an empty List. `scripts/webapp.bat` runs the same server in the foreground instead. On a machine without the other fleet repos, `tray.bat` prints a note and starts the tray on its own; only `tray.bat --restart` needs the shared helper (see Update).

**Optional, per machine**

- Phone access: `scripts\gen_tailscale_cert.py`, `scripts\gen_token.py`, `python -m src.password set` — see [Phone access, sign-in and team mode](../reference/access.md).
- The folder opener for `taskos://` links: `setup.bat` registers it when this user has none (a per-user handler and an `opener.env` of this machine's placeholders); Settings → Folder opener holds the same install command for a PC without the checkout.
- Starting the tray at sign-in: `setup.bat -Startup`.
- The `tasks` CLI: put its `scripts\` folder on `PATH`, or call `scripts\tasks.bat` by its full path.

**Update**

```powershell
git pull --ff-only
tray.bat --restart            # reclaims the configured port, starts fresh, checks the served build against HEAD
```

No other step: every file a run writes is gitignored, so the pull never meets a local edit. Re-running `setup.bat` afterwards is safe and picks up a new requirement or config key.

`GET /api/version` reports the served `git_sha`; it must equal `git rev-parse --short HEAD` after a restart. A schema change migrates itself at startup.

`tray.bat --restart` needs the shared tray helper that the author's other repos install under `%USERPROFILE%\.claude\tray`; without it the command stops with an error rather than start over a stale build. On a machine without it, choose Quit from the tray menu, run `git pull --ff-only`, then `tray.bat`, and check `/api/version` the same way.

## Migrate from an existing machine

A copy already on **this** PC is moved by one `setup.bat` call: [Install, update and migrate](../install.md#migrate). This section is the move to another PC.

Stop the app on the old machine first (tray menu → Quit), so the database is checkpointed and no file is mid-write. Then copy, relative to the old checkout unless a path says otherwise.

| What | Where it lives | Needed? |
| --- | --- | --- |
| Settings | `config/config.json` | Required. Holds the machine-local choices, including the secrets below. Copy it, then edit it (next section). |
| Sign-in password hash | `config/app_password.json` | Optional. Without it, set a password again with `python -m src.password set`. Never commit it. |
| The database | `tasks.db` in the runtime-data folder: `TASKOS_DB_PATH` if set, else `<TASK_OS_DATA_DIR>`, else `<FLEET_DATA_ROOT>\task-os`, else `C:\sqlite\task-os` on Windows (a linked worktree differs: above) | Required. This is all your tasks, comments and activity. Copy `tasks.db` alone: the `-wal` and `-shm` files next to it are empty after a clean stop. `tasks backup` makes a consistent copy while the app runs. |
| The usage log | `usage.sqlite3` beside the database | Optional. Local view and tap counts only. |
| Dated database copies | the folder `mirror.backup_dir` names | Optional. Already on a synced folder, they are not copied; the new machine points at the same folder. |
| The markdown mirror | the folder `mirror.dir` names | Do not copy. It is rebuilt from the database on the first start, and a folder another install wrote into is treated as foreign edits. Point the new machine's `mirror.dir` at the same synced folder, or at an empty one. |
| Team avatars | `data/avatars/` | Optional, team mode only. |
| HTTPS certificate | `webapp/certificates/{cert,key}.pem` | Do not copy. A tailnet certificate is issued for one machine's name, and the self-signed one names one PC's addresses; the new machine makes its own self-signed pair at its first start with a password set, or run `scripts\gen_tailscale_cert.py` there for a tailnet one. |
| Folder opener | `%LOCALAPPDATA%` task-os folder and a per-user registry entry | Do not copy. `setup.bat` registers it on the new machine; it is per machine. |
| Notion import token | `.env` keys `NOTION_API_TOKEN` and `NOTION_TASKS_DB_ID` | Only if you re-run the one-shot Notion import. Create `.env` by hand on the new machine; its values never travel through the repository. |
| SharePoint column map | `config/sharepoint-mapping.json` | Only if you re-run the one-shot SharePoint import. |

**Rebuildable, never copied:** `.venv/` (recreate it), `data/logs/` (the webapp's and the tray's rotating logs), `webapp/watchdog.log`, `webapp/webapp.log`, and everything under `mirror/` in the checkout.

**Edit after copying `config/config.json`:**

- `port`, if the new machine already uses the old one.
- `placeholders` and `web_roots`: the paths that `{onedrive}` and the other tokens expand to on this machine.
- `mirror.dir` and `mirror.backup_dir`: this machine's synced folders (the parent folder must exist).
- `search.folder_explorer_url`, `voice`, `enrich`, `ai.base_url`, `calendar.ics_url`: hosts and addresses as they are reached from here. The three hub addresses are better left empty, with the hub named once for the whole PC ([Hub address](../reference/configuration.md#hub-address)); a config that already holds an address keeps using it until you empty it.
- `issues.provider`, `issues.owner`, `issues.host`: the forge this machine's CLI is logged in to.
- `auth` and `alerts`: the secrets. Keep them only if the same people sign in; otherwise rotate with `scripts\gen_token.py --force` and sign every device in again.
- `features`: the switched-off blocks of the old machine. Review them for this one.

**Check that the copy worked**

1. `tray.bat` starts, and `GET /api/version` shows the current `git_sha` and a `schema_version`.
2. List and Planner show your tasks; the task count matches the old machine.
3. Settings: the mirror and backup rows say `on` (or `off` with the reason you expect), and every block in Available features is as you intended.
4. `tasks mirror status` and `tasks issues status` report what Settings reports.
5. On a phone, the Settings → Phone access row reads `https` and signed in.

## Available features

Settings → Available features lists the coarse blocks of the app that sit on one source or primitive. Every block is on by default except one opt-in block (below). Switching one off hides its screens, stops its background work and polling, and makes its backend routes answer `409 feature_off`; switching it on restores all three with no restart. A block that is on but has nothing to run on here (no address configured, the CLI missing) says why on its row instead of failing silently. A block whose status cannot be read says *status unknown* with the error class, and the other rows and every switch still work; the traceback is in the webapp log.

| Block | Covers |
| --- | --- |
| Time tracker | The Time tab and its Settings rows; `/api/time/*`. |
| Calendar lane | The calendar beside List and its refresh; no feed is fetched. |
| Issue sync | The forge sync poller, the drawer's issue panel, the issues group of Search; the Sync commands. |
| Email and folders | Everything that reads through folder-explorer: the folders and emails groups of Search, the folder picker's search, the flagged-mail capture poller and Inbox archiving. |
| Local AI | Everything that reads through the local model hub: voice quick-add, spoken-line enrichment, AI Inbox triage and History's period summary. |
| Mirror and backups | The markdown mirror and its watcher, and the daily database copy. |
| Publish host address | **Off by default.** Writes this PC's address to a shared-folder file at startup; see below. It owns no screen and no route. |

The state is the `features` block of `config/config.json`, one `false` per switched-off block (and `true` for the opt-in block when it is on), so it is machine-local, gitignored and survives a restart. It is written by Settings only: a hand edit is read at startup. The app writes it only to a real `config.json`, never to the committed sample.

### Publishing the host address

Another computer can reach this install through a small launcher kept in a shared folder: the launcher reads the host's address from a text file next to it. The host's address changes from time to time, so the **Publish host address** switch keeps that file current. It only writes the file: no port is opened, no login or firewall rule changes, and the password and bearer gate stays the only way in.

1. Set `network_sharing.host_ip_file` in `config\config.json` to the file's path (a UNC path, or a drive letter mapped to the share).
2. Turn the switch on in Settings → Available features. It publishes once at once; after that, at every start, through both the tray and `scripts/webapp.bat`.

The row shows the last outcome: *Published* (the address was written), *Unchanged* (the file already held it, and was left alone), *Unavailable* with the reason (a blank or unusable path, a file that is not on a share, an ambiguous route, a server that is this computer) or *Failed* with the reason (the share could not be read or written). Turning the switch off stops future writes and leaves the file as it is. There is no watcher: an address that changes while the app is running is published at the next start. A slow or missing share never delays startup: the write runs on its own thread.
