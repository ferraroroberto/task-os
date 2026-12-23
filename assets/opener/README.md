# task-os folder opener

Why this exists: a browser tab cannot touch the file system, so a web-only click could open a folder only on the machine that runs the server. task-os stores folder refs **unresolved** — `{onedrive}/house/kitchen`, `{user}/code/garden-bot`, `{sharepoint:docs}/plans` — and the folder chip on every task is a link `taskos://open?ref=%7Bonedrive%7D%2Fhouse%2Fkitchen`. Windows hands that URL to this tiny per-PC handler, which resolves the placeholders from what **this** PC knows and opens **its own** synced copy in Explorer. Same mechanism on the server PC, on a laptop, on any machine where the folder is synced.

## Files

| File | What |
| --- | --- |
| `opener.js` | The **launcher** — what the URL scheme is registered to run, under `wscript.exe` (a windowless program, see *Why Windows Script Host* below). It takes the URL as an argument and does the whole job in that one process: refuses a quote, decodes the ref, expands the placeholders, applies the same what-opens rules as `opener.cmd`, and hands the path to Windows — a folder through the folder-only `opennewwindow` verb with a trailing backslash (a bare folder path can start a same-named program beside it). A notice (not synced here, a refused link) is a popup. Every link writes one info line with the time it took to `%LOCALAPPDATA%\task-os\opener.log` (one previous file kept past 256 KB). `taskos://resume?session=…` is handed to `opener.ps1` with a hidden console, and a PC that cannot run it says so. |
| `opener.ps1` | Resumes sessions on every PC, and is the **registered command where Windows Script Host is off**, wrapped in `conhost.exe --headless` (see *The PowerShell shape is headless* below). There it takes the URL as an argument, refuses one carrying a quote, and hands it to `opener.cmd` through the environment (`TASKOS_OPENER_URL`); a notice shows as a popup, and it captures `opener.cmd`'s own output and pops that up too on a non-zero exit. See *Why a launcher* below. The one job it does itself is `taskos://resume?session=…` (#77): it searches `%USERPROFILE%\.claude\projects\**\*.jsonl` for the transcript carrying that web session id and reopens the session in **one** terminal tab (`wt` when installed, else PowerShell) running `claude --resume <local-uuid>` in the repo the transcript records (`"cwd"`); a session this PC never saw opens the conversation on the web instead, with a popup notice. The search walks the transcripts **newest first and stops at the first owner** — the session-url marker sits near the top of a transcript, so a recent session resolves in ~1 s against a 12k-file / 4.5 GB corpus where filtering before sorting cost ~170 s (#227); the bare-id fallback for older transcript shapes is recorded during that same pass, so a miss costs one traversal rather than two. The tab's command is handed over as a single `-EncodedCommand` base64 token, because `;` is Windows Terminal's own new-tab delimiter and it splits on one *before* the quoting of the argument is considered — a `;`-separated `-Command` became three tabs, only one of which had `-d` (#227). `TASKOS_OPENER_PROJECTS` overrides the transcript root and `TASKOS_OPENER_WT=1/0` forces the `wt` branch (tests); dry-run prints `resume: <uuid> in <dir>` + `resume-exec: <argv>` / `resume-web: <url>` and never pops a window. |
| `opener.cmd` | The handler behind `opener.ps1`, and the registered command where a policy blocks both launchers. Pure `cmd` (no execution policy applies, no Python): URL-decodes the ref, expands `{onedrive}` → `%OneDriveCommercial%` (when set) else `%OneDrive%`, `{user}` → `%USERNAME%`, `{sharepoint:<name>}` → the `<name>=<path>` line in `opener.env`, flips the slashes and runs `start "" explorer "<path>"` (a document opens with its default app; any other file is shown selected in its folder — see *Folders and documents on this PC only* below). A path that does not exist on this PC shows a notice — *not synced on this PC* — with the resolved path to copy: a popup via the launcher, a visible console (`pause`) on the fallback registration, where it genuinely is a console. On the fallback (`.cmd`-only) registration a `taskos://resume` URL gets a visible *needs the PowerShell opener* notice — resume never degrades silently. |
| `install.txt` | The **one inline PowerShell command** to paste (downloads the three files to `%LOCALAPPDATA%\task-os\`, creates `opener.env`, probes which launcher runs, registers `HKCU\Software\Classes\taskos` via `New-Item` / `Set-ItemProperty`) and the matching uninstall line. Settings → *Folder opener* in the app shows it with this server's address filled in. |
| `install_opener.py` | The same install through `winreg` for a PC that has Python: `--dry-run` prints the registry plan, `--uninstall` removes it, `--scheme` registers a throwaway scheme (the tests). |

## Why a launcher, and not the handler directly

A URL scheme registered straight onto a `.cmd` reaches it as a **command-interpreter string**, and that string is re-parsed before the handler starts: a quote inside the URL ends the argument, and whatever follows becomes a second command. Measured on Windows 11 for task-os#40, against a throwaway scheme and a harmless payload:

| Registered `shell\open\command` | URL carries a raw `"` | URL carries `%22` |
| --- | --- | --- |
| `cmd.exe /c ""opener.cmd" "%1""` | **runs the injected command** | inert |
| `"opener.cmd" "%1"` (no wrapper) | **runs the injected command** | inert |
| either, plus `UseOriginalUrlEncoding=1` | **runs the injected command** | inert |
| `cmd /s /c …`, unquoted `%1`, `^"%1^"` | **runs the injected command** | inert |
| `powershell.exe -File opener.ps1 -Url "%1"` | safe | safe |
| `wscript.exe //nologo //E:JScript opener.js "%1"` | safe (refused: the quote splits the argument in two) | safe (refused) |

Read it as two facts. **No `cmd`-based shape is safe** — each of them injects at *some* number of quotes in the URL, and the caller picks that number; `UseOriginalUrlEncoding` changes nothing. **An executable that takes the URL as an argument is safe** at every quote count, because no command interpreter ever parses the string. That is why a launcher is the registered command and the `.cmd`, where it is used at all, is reached through the environment, where `cmd`'s delayed expansion (`!VAR!`) never re-tokenises the value.

Percent-encoded input is inert in every shape, which is what keeps ordinary use safe: browsers percent-encode, and every ref this app builds goes through `quote(ref, safe='')` (`src/folders/placeholders.py::opener_url`). The exposure the launcher closes is a `taskos://` URL that did **not** come from task-os and was handed to `ShellExecute` unencoded — a `.url`/`.lnk` file, or another app relaying it raw.

## Why Windows Script Host

A folder link should feel instant, and PowerShell cannot: it starts in most of a second, then starts `cmd`, and for an accented path a second PowerShell. `wscript.exe` is a windowless program on every Windows, so no console is allocated and nothing else is started. Click to visible Explorer window, interleaved runs on one PC under load, seven per cell:

| Registered command | Plain path (median, max) | Accented path (median, max) |
| --- | --- | --- |
| `conhost.exe --headless powershell.exe … opener.ps1` | 948 ms, 1003 ms | 1696 ms, 2472 ms |
| `wscript.exe … opener.js` | 252 ms, 577 ms | 727 ms, 1016 ms |
| no opener at all: the shell opening the folder itself (the floor) | 552 ms, 602 ms | 610 ms, 892 ms |

The last row is Explorer's own time to show a window, which is what remains. Under heavier load the PowerShell shape reached 2.4 s (plain) and 6.8 s (accented). One residue of the host: a link that carries a raw quote can also carry a `//` host option, which `wscript` takes for itself; the link is still refused and nothing else runs.

**The `cmd` fallback keeps its console.** Wrapping it in `conhost.exe --headless` would hide it, but that rebuilds the command line without the quotes around the URL, and a plain `&` (legal in a URL, and not encoded by a browser) would then start a second command. Settings says so on a PC in that mode.

## The PowerShell shape is headless

`powershell.exe` is a console-subsystem executable — `ShellExecute` allocates a console for it before a line of the script runs, and on this PC (Windows 11, Windows Terminal as the default terminal) that console is a full WT window. Measured, not assumed, with a throwaway-scheme probe registering each candidate and polling for new top-level windows during a real invocation:

| Registered `shell\open\command` | Visible window? |
| --- | --- |
| `powershell.exe -File opener.ps1 -Url "%1"` (the old shape) | flashes a Windows Terminal window (~400–900 ms) |
| `powershell.exe -WindowStyle Hidden -File opener.ps1 -Url "%1"` | **still flashes** — the console exists before the flag is honoured, and WT does not collapse it |
| `conhost.exe --headless powershell.exe -File opener.ps1 -Url "%1"` | none observed |

`conhost.exe --headless` wins, at the cost of one thing: the pseudo-console it creates makes the *caller's* stdout capture come back empty (verified with a `subprocess.run(...).stdout` probe) — a process spawned through it still runs to completion and its own children can still capture *its* output normally, but whoever launched `conhost.exe --headless` itself cannot read what came out. That is exactly what `install_opener.py`'s self-test and `install.txt`'s `$ok=` probe need to do (read `TASKOS_OPENER_PS_OK` back), so both keep probing the **bare**, unwrapped `powershell.exe -File opener.ps1 -Url taskos://selftest` form — only the *registered* command gets the `conhost.exe --headless` wrap. The probe only needs to know the script can run at all; it was never checking whether `ShellExecute` would hide the console.

Because nothing is on screen once that launcher runs headless, every notice that used to pause a console (`Read-Host` / `pause`) now shows as a `WScript.Shell` popup instead — `opener.ps1` for its own notices, and by capturing `opener.cmd`'s output and popping it up on a non-zero exit. `TASKOS_OPENER_DRYRUN=1` keeps the old plain-text behaviour and never pops a window, so the test suite stays hermetic. The fallback `.cmd` registration is unaffected — it is a console by construction (`cmd.exe /c "…" "%1"`), out of scope here, and keeps its `pause` lines.

## Install on a PC — 30 s, no admin

Paste the first command from `install.txt` into PowerShell (replace `<base-url>` with your task-os address; the Settings card does that for you). Then click any folder chip: the browser asks once *"Open task-os opener?"* — tick *always allow* — and Explorer opens the folder. Or test without the app: `start taskos://open?ref=%7Bonedrive%7D` in a terminal.

`opener.env` (`%LOCALAPPDATA%\task-os\opener.env`) holds the placeholders this PC needs beyond the two Windows already knows — one `name=path` line each, e.g. `docs=C:\Users\me\Tenant\docs - Documents` for `{sharepoint:docs}`; a line named `onedrive=…` or `user=…` overrides the environment-derived value. Values may use `%VARS%`. Settings → *Folder opener* shows a template with the names this install's config uses.

## Platform facts

Measured on Windows 11 with Windows Terminal as the default terminal. The full dated walk record, including what the second (locked-down) PC does and does not cover, lives in [`docs/validation/story-09-folders.md`](../docs/validation/story-09-folders.md).

- Per-user `HKCU\Software\Classes\<scheme>` registration works through the **registry API** (`New-Item` / `Set-ItemProperty`, Python `winreg`) even where `reg.exe` / regedit are disabled ("Registry editing has been disabled by your administrator").
- A PowerShell machine policy of `AllSigned` blocks `.ps1` **files** but not an inline command pasted into the console — hence one line, no script file.
- A `.cmd` in `%LOCALAPPDATA%` runs, and `start explorer` opens a folder from it.
- Edge hands `scheme://…` to the registered handler after a one-time *open?* prompt.
- `%OneDriveCommercial%` / `%OneDrive%` resolve to the local sync roots.
- The window-visibility probe table above holds: `-WindowStyle Hidden` still flashes a Windows Terminal window; `conhost.exe --headless` does not.
- A `WScript.Shell` popup shown from a script launched through `conhost.exe --headless` is fully visible and dismissible, and the process exits cleanly afterward — no leftover process waiting on stdin.
- Output piped internally between processes under `conhost.exe --headless` (`$out = & $handler 2>&1`) still captures correctly; only the *caller's* own capture of the headless-wrapped process itself comes back empty, which is why the self-test probe stays unwrapped (see *Why headless* above).
- The real, installed `taskos://` scheme, invoked the same way a browser does (`ShellExecute`, via `Start-Process taskos://…`): a valid ref opens Explorer with no console at any point; an unresolvable ref pops the notice and leaves no process behind after dismissal. **Not verified this way: the click-through from an actual browser tab.** CDP-driven automation cannot complete the native *"Open task-os opener?"* permission dialog — a known limit of automating a click that leaves the page.

## Caveats

- **First click per browser** shows an *Open task-os opener?* prompt — tick *always allow*. If the opener is not installed, nothing happens; the app shows a one-time hint under the chip pointing at Settings → *Folder opener*.
- **The path must be synced on this PC.** The opener cannot fetch anything; a folder that only exists on another machine gets the visible *not synced* notice with the resolved path.
- **A folder that moved.** Before that notice, `opener.js` asks task-os where the folder went (`POST /api/folders/heal`, the address in `TASKOS_OPENER_SERVER`, else an `opener.env` line `taskos_server=<address>`, else this PC's task-os on loopback, https then http). A proven move opens its new folder (dry-run `healed: <path>`); an unproven one, or folder-explorer not answering, opens the nearest folder that still exists and says why (dry-run `nearest: <path>`). No answer keeps the notice, which then says the move was not checked. `opener.ps1` and `opener.cmd` do not ask: they are the shapes for a PC without Windows Script Host. See [Folders that moved](../../docs/tasks/folders.md#folders-that-moved).
- **Phone / tablet:** no Explorer to open — the chip shows the resolved path with a *Copy* button (and the web URL when the task carries one).
- Percent sequences beyond the common set (accented letters) hand the whole job to one inline PowerShell command (same placeholder rules, no script file); a `!` inside a path is lost (cmd's delayed expansion) — rename the folder or use the copy fallback.
- **Folders and documents on this PC only.** A file opens with its default app only when its type is on the `DOCS` list in `opener.cmd` (PDF, text, Office, images, audio/video, `.msg`/`.eml`, `.zip`). Any other file — a program, a script, a name with no extension — is shown **selected in its folder** instead (dry-run `reveal: <path>`), never started; open it from there if you mean to. A ref that starts at another computer (`\\host\…`) before any placeholder is expanded, names a stream past the file (`a.txt:x`) or carries a wildcard (`*`, `?`), gets a *Nothing was opened* notice (exit 6) before anything touches the path. Folder or file is decided by the path's attributes, so a file under a placeholder that maps to a network share is treated as a file too. A placeholder this PC maps in `opener.env` may still point at a share — that value is this PC's own config.
- **A quote in the link is refused, never opened.** No ref this app builds contains one, so a link carrying a quote (raw or as `%22`) was crafted or mangled elsewhere; the opener stops and says so rather than acting on half a path.
- **PowerShell mode.** Where Windows Script Host is switched off the installers register `opener.ps1` instead: just as safe and no console, only slower. They say `POWERSHELL`, and Settings → *Folder opener* shows a `PowerShell mode (slow to open)` chip, which a PC installed before `opener.js` existed also gets until its install command is run again.
- **Fallback mode on a locked-down PC.** Where a policy blocks PowerShell script files too, the installers fall back to registering `opener.cmd` directly, with a console on every link — the shape with the re-parse described above. That install is **not** silent: `install_opener.py` prints `mode: FALLBACK`, the pasted one-liner ends in `FALLBACK mode`, and Settings → *Folder opener* shows a `fallback mode` chip. In that mode, treat a `taskos://` link from anywhere but this app as untrusted.
- **A PC still registered with the earlier launcher shape** (`powershell.exe -File opener.ps1 -Url "%1"`, no `conhost.exe --headless` wrap) still works — it is just as safe against the quote-injection described above — but flashes a console on every open. Settings → *Folder opener* reports it as `launcher mode (old, visible console)` and points at re-running the install command below.
- Uninstall (second line in `install.txt` / `install_opener.py --uninstall`) removes the scheme and the three files; your `opener.env` stays.

## Tests

`tests/test_opener.py` runs `opener.cmd` for real through `cmd.exe`, `opener.js` through `cscript.exe` (the console twin of `wscript`, which can print) over the same table of refs, and `opener.ps1` through `powershell.exe`, with the environment pointed at a temp tree (`OneDrive`, `USERNAME`, `LOCALAPPDATA`) and `TASKOS_OPENER_DRYRUN=1`, which makes them print `open: <path>` / `missing: <path>` / `reveal: <path>` / `refused: <path>` instead of launching anything (and never pops a window): decoding, placeholder expansion, `opener.env`, the missing-path notice, the heal answers against a stub task-os (healed, pick, unavailable, found, a placeholder this PC lacks, no answer), the quote refusal, the document allow-list (anything else revealed, another computer refused), that both installers prefer `opener.js`, then `opener.ps1`, and announce anything else, that the registered command names no console program while the self-test probes stay unwrapped, the log line, `registration_mode()`'s `launcher` / `powershell` / `launcher-stale` / `fallback` split, `install_opener.py --dry-run`, and — since `TASKOS_OPENER_DRYRUN` prints the argv it would launch — that the resume tab carries no bare `;`, opens on `-d <repo>`, and decodes back to both echoes plus `claude --resume <uuid>`. Windows-only; skipped elsewhere. The window-visibility and popup-behaviour tables above came from throwaway-scheme probes run by hand — the tests pin the resulting design, they do not re-run the probes, and the "no window" fact itself is verified by a headed walk (`docs/operations/validation.md`), not by the suite.
