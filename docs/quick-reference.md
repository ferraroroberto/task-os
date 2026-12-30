# Quick reference: how task-os works

task-os is a personal task manager on your own PC: a tray icon owns a local web app, the app keeps everything in one SQLite database, and a browser, an installed phone app and the `tasks` CLI are its clients. Installing it: [start-here.md](start-here.md).

## Processes

| Process | Started by | Does |
|---|---|---|
| Tray | `.\tray.bat`, or at log on after `.\setup.bat -Startup` | Icon and menu (open, copy URL, restart webapp, status, quit). Starts the web app, or adopts one already listening on the port, and respawns it if it dies. A second `.\tray.bat` is a no-op |
| Web app | The tray; `scripts\webapp.bat` runs it in the foreground without a tray | Serves the pages and the JSON API, and runs the background work: mirror, backups, issue sync, flagged-mail capture and the shared folder, each only when configured and switched on |
| CLI | You: `.\scripts\tasks.bat` | Talks to the web app over HTTP; when nothing answers, opens the database directly |
| Folder opener | A click on a folder chip (`taskos://`) | Opens the folder on the PC you clicked on |

## Ports

| Port | Serves | Notes |
|---|---|---|
| 8448 | The web app | `port` in `config/config.json`. HTTPS once a certificate pair exists in `webapp/certificates/`, plain HTTP before. This PC needs no sign-in; every other client does |

The app also calls out, each address optional and set in config: folder-explorer (search and mail, `https://127.0.0.1:8453` unless set), a local model hub (voice and AI, at this PC's [hub address](reference/configuration.md#hub-address)) and your calendar's ICS address.

## Where state lives

Everything below is outside git, so an update never overwrites it.

| State | Location |
|---|---|
| Settings, sign-in token, calendar address | `config/config.json` |
| Sign-in password hash | `config/app_password.json` |
| Notion import token | `.env` |
| Database | `tasks.db` in the `task-os` runtime-data folder, outside the checkout; `TASKOS_DB_PATH` or `TASK_OS_DATA_DIR` moves it, and a linked git worktree uses its own `data/`. [The full order](operations/setup-and-migration.md#migrate-from-an-existing-machine) |
| Usage log | `usage.sqlite3` beside the database |
| Markdown mirror | The folder `mirror.dir` names: one `.md` per task, editable, rebuilt from the database |
| Database backups | The folder `mirror.backup_dir` names: one dated copy a day, the newest 30 kept |
| Certificate | `webapp/certificates/` |
| Team avatars | `data/avatars/` |
| Logs | `data/logs/task-os.log` (app), `data/logs/task-os-tray.log` (tray), `webapp/webapp.log` (what a tray-started app printed), `webapp/watchdog.log` (start and respawn attempts) |

## Restart matrix

| You changed | Restart |
|---|---|
| Python under `src/` or `app/` | The tray and the app: `.\tray.bat --restart` |
| Files under `app/webapp/static/` | The app: they are stamped and bundled at start |
| `config/config.json` by hand | The app: **Restart webapp** on the tray menu |
| `port`, or a new certificate | The tray and the app |
| A setting changed inside the app | Nothing |
| `requirements.txt` or `config/config.sample.json` (after a pull) | `.\setup.bat`, then the tray and the app |
| Docs or tests | Nothing |

`.\tray.bat --restart` needs the shared tray helper that `setup.bat` reports on; without it, quit from the tray menu and run `.\tray.bat`. An agent restarts with `.\.venv\Scripts\python.exe -m src.restart_check restart --port 8448`, which fails unless a new process serves the checked-out commit. A database schema change migrates itself at start.

The build the running process serves: `GET /api/version` returns its `git_sha`. Compare it with `git rev-parse --short HEAD` before calling a change live; `/healthz` answering is not that proof.

## Go deeper

- [architecture.mmd](architecture.mmd): clients, routes, domain code and tables.
- [layout.md](layout.md): the repository tree and where new code goes.
- [configuration.md](reference/configuration.md): every config key and environment override.
- [mirror-and-backups.md](operations/mirror-and-backups.md): the mirror, backups and the usage log.
- [access.md](reference/access.md): HTTPS, sign-in, the phone and team mode.
- [data-model.md](reference/data-model.md): the tables and the rules on them.
- [cli.md](reference/cli.md) and [api.md](reference/api.md): the terminal and the JSON API.
- [static-assets.md](reference/static-assets.md): how the pages are served.
- [install.md](install.md): update, migrate, uninstall.
