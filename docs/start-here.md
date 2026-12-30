# Start here: install and run task-os

This page takes task-os from a fresh clone to a running app, one step at a time. Each step has a command, a check that it worked, and what to do if it did not. Run the commands in PowerShell, from the checkout's folder once step 2 has made it. How the app works once it runs: [quick-reference.md](quick-reference.md). Updating, moving and uninstalling: [install.md](install.md).

## 1. Check the prerequisites

You need Windows 10 or 11, [Git](https://git-scm.com/download/win) and [Python 3.14](https://www.python.org/downloads/windows/) with the `py` launcher.

```powershell
git --version
py -3 --version
```

- **Check:** both print a version, and the Python one is 3.14.
- **If it fails:** install the missing tool, open a new terminal and run the check again.

Everything else is optional and switches on one feature each: [what each feature needs](operations/setup-and-migration.md#set-up-a-new-machine).

## 2. Clone and set up

```powershell
git clone https://github.com/ferraroroberto/task-os task-os
cd task-os
.\setup.bat
```

`setup.bat` creates `.venv`, installs the requirements, creates the config files from their samples and registers the folder opener when this user has none. `.\setup.bat -WhatIf` lists every change first and makes none.

- **Check:** the run ends with `Setup complete: every required item is ok.` and exits 0. An optional feature listed as `off` or `unknown` does not change that.
- **If it fails:** the report names the required item that is `missing` or `unknown`. Fix that item and run `.\setup.bat` again; a second run changes nothing that is already done.

## 3. Review the settings (human)

Do this before the first start: the sample carries stand-in values, and the mirror and issue sync act on them within seconds.

```powershell
notepad config\config.json
.\.venv\Scripts\python.exe -m src.install check config-reviewed
```

- `placeholders.onedrive`, `mirror.dir`, `mirror.backup_dir`: your own synced folder, or `""` in the two `mirror` keys to leave the mirror and backups off.
- `placeholders.user`, `time.people`, `team.people`: your own names.
- `issues.owner`: leave it blank until step 6.
- `port`: change it only if 8448 is taken.
- A block that cannot run on this PC (email and folders, local AI, calendar): [switch it off](operations/setup-and-migration.md#set-up-a-new-machine) in a `features` object.
- A second copy on the same PC opens the same database as the first: [where the database goes](operations/setup-and-migration.md#set-up-a-new-machine).

Every key: [configuration.md](reference/configuration.md).

- **Check:** the second command prints `[ok]`, or `[unknown]` naming only keys whose sample value you mean to keep.
- **If it fails:** `config/config.json is not valid JSON` names the problem; fix it and run the check again.

## 4. Start the app

```powershell
.\tray.bat
curl.exe http://127.0.0.1:8448/api/version
git rev-parse --short HEAD
```

`tray.bat` puts an icon in the notification area, and that tray starts the web app. Use your own port if you changed it.

- **Check:** the `git_sha` in the answer equals the last command's output. Left-click the tray icon: the app opens on an empty List.
- **If it fails:** wait a few seconds and ask again. Then read `webapp\webapp.log` (what the web app printed while starting) and `data\logs\task-os-tray.log`. A different `git_sha`, or an answer from something else, means another program holds the port: change `port`, quit the tray from its menu and run `.\tray.bat` again. A note that the shared tray helper is not found is not an error.

## 5. Add a first task

```powershell
.\scripts\tasks.bat add "First task" --due today
.\scripts\tasks.bat ls
```

- **Check:** the first command prints `added` with the new task's number and title, the second lists it, and it shows under List in the app. Then pick your name in Settings, You are.
- **If it fails:** run `.\scripts\tasks.bat -v ls`, which says whether it talked to the running app or opened the database directly, and read `data\logs\task-os.log`.

## 6. Optional: GitHub issue sync (human)

Open issues assigned to you come in as tasks. Install the [GitHub CLI](https://cli.github.com/), sign in, then set `issues.owner` in `config\config.json` to your account or organisation and choose **Restart webapp** on the tray menu. For GitLab, see [issues-as-tasks.md](tasks/issues-as-tasks.md).

```powershell
gh auth login
.\scripts\tasks.bat issues status
```

- **Check:** the status line names `github` with its sync interval, not `not configured`.
- **If it fails:** the line gives the reason. `gh auth status` shows whether the sign-in holds.

## 7. Optional: calendar, mail and folders (human)

- **Calendar:** put your calendar's private ICS address in `calendar.ics_url`. Anyone who holds that address can read the calendar, so it stays in this file.
- **Mail and folders:** install [folder-explorer](https://github.com/ferraroroberto/folder-explorer) and set up your mail there; task-os holds no mail sign-in of its own.
- **Notion import only:** the token goes in a `.env` file you create ([import-notion.md](integrations/import-notion.md)).

Choose **Restart webapp** on the tray menu, then:

```powershell
.\scripts\tasks.bat folders status
```

- **Check:** for mail and folders, the line reads `searched in folder-explorer at` an address and a search in the Search tab shows folder and email results with no error; for the calendar, Settings, Calendar shows your calendar's host.
- **If it fails:** the status line, the Search groups and the Settings rows each give their reason.

## 8. Optional: HTTPS and phone access (human)

This needs your Tailscale account (with HTTPS certificates enabled in its admin console) and your phone.

```powershell
.\.venv\Scripts\python.exe scripts\gen_tailscale_cert.py
.\.venv\Scripts\python.exe scripts\gen_token.py
```

The token is a secret: it is what the phone signs in with. Quit the tray from its menu and run `.\tray.bat` again, then follow [sign in and install](reference/access.md#phone-access--auth) on the phone.

- **Check:** `.\.venv\Scripts\python.exe -m src.install check certificate` and `.\.venv\Scripts\python.exe -m src.install check signin` both print `[ok]`. The app now answers on `https://`, not `http://`, and the phone reaches `https://<your-host>.ts.net:8448`.
- **If it fails:** the certificate script says what Tailscale refused. [access.md](reference/access.md) covers the sign-in.

## Next

- How the app works behind the screens: [quick-reference.md](quick-reference.md).
- Start the tray at log on: `.\setup.bat -Startup`.
- Update, migrate, uninstall: [install.md](install.md).
- Move to another PC: [setup-and-migration.md](operations/setup-and-migration.md#migrate-from-an-existing-machine).

## For an agent

Work the steps in order: 1 prerequisites, 2 clone and set up, 3 settings, 4 start, 5 first task, then 6, 7 and 8 only if the owner wants those features. Run each success check before the next step.

Stop and ask the owner at every step marked **human**:

- **3, settings:** which folders and names are theirs.
- **6, issue sync:** the GitHub sign-in and the account to sync.
- **7, calendar, mail and folders:** the calendar address, the mail sign-in and any `.env` secret.
- **8, HTTPS and phone:** Tailscale, the certificate, the token or password, and everything on the phone.

Never invent a secret, never write a value into `config/config.json` or `.env` the owner has not given, never print one back, and never delete a file to get past a failed step.
