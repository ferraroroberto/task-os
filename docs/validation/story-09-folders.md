# Story 09 — Open a folder

**Issue:** #10 (Step 9/13). **Test:** `tests/e2e/test_story_09_folders.py` (one Chromium walk: 1440×900 desktop, then a 390-wide touch context) against a **seeded disposable instance whose `{onedrive}` placeholder points at a temp tree** (so the seed's refs resolve to folders that exist and a fake folder-explorer has folders to serve — never a real synced folder). Unit coverage for the gate: `tests/test_placeholders.py` (resolve / to_ref / config flattening / `GET /api/resolve` / `folder_resolved` + `folder_url` on task payloads / `/api/status` folders + opener + placeholders / the public `/opener/opener.cmd`), `tests/search/test_search_adapters.py` (folder search through a fake folder-explorer, its states, the API and `tasks folders` CLI), `tests/test_opener.py` (**runs `opener.cmd` for real through `cmd.exe`** with `OneDrive` / `OneDriveCommercial` / `USERNAME` / `LOCALAPPDATA` pointed at a temp tree and `TASKOS_OPENER_DRYRUN=1`: URL-decoding incl. `%20 %23 %25 %26 %2B %2C %3A %2F %5C %7B %7D` and more, both URL forms, `{onedrive}` / `{user}` / `{sharepoint:name}` from `opener.env` incl. `%VARS%` and overrides, `OneDriveCommercial` precedence, a file ref, an unknown placeholder, the real missing-path notice, `install_opener.py --dry-run` printing the registry plan, `install.txt`'s two lines).

**Steps → expected**

1. The *Kitchen* task's drawer shows its folder chip: an `<a class="chip chip-folder">` with `href="taskos://open?ref=%7Bonedrive%7D%2Fhouse%2Fkitchen"` (same tab, no `target`), tooltip = the path **this server** resolves (`…/od/house/kitchen`, from `folder_resolved` in the payload — the page never resolves a ref itself).
2. Click the chip → the browser hands the URL to the OS (`taskos://` scheme; intercepted in the automated walk, real in the headed one) → the row does **not** open → a popover appears under the chip, once per browser: *Nothing opened? **Install the opener — 30 s*** + the resolved path + **Copy path**. Escape closes it; a second click shows no hint (`localStorage task-os.opener-hint`).
3. The hint's link → **Settings → Folder opener & folder index**: the one-line PowerShell install command from `assets/opener/install.txt` with this instance's address filled in (`…/opener/opener.cmd`, `HKCU:\Software\Classes\taskos`), a Copy button, the uninstall line, the `opener.env` template with this install's placeholders (`# onedrive=…`), the folder-index row (`ready · {onedrive} · N folder(s) · last indexed …`) and **Reindex folders now**.
4. Drawer (`#task/2`): the **Folder** section shows the chip + the resolved path + **Copy path**; typing an **absolute path** (`…\od\admin\car`, backslashes) in the field and pressing Enter stores `{onedrive}/admin/car` (folded onto the placeholder by `GET /api/resolve`), toast *Stored as {onedrive}/admin/car*, the chip's href follows.
5. **Find in folder index…** → type `kitchen plans` → one hit `plans · {onedrive}/house/kitchen/plans` → Enter attaches it: `folder_ref` = `{onedrive}/house/kitchen/plans`, an `activity` row `folder_ref → …`.
6. Dark theme, same drawer.
7. Phone (390 wide, touch = coarse pointer): tapping the chip does **not** navigate — the popover shows *Folder — path on the server PC*, the resolved path and **Copy path**.
8. **Real opener on PC #1** (headed walk, not automatable): the chip click in a real Chrome hands `taskos://open?ref=%7Bonedrive%7D%2Ftask-os` to `%LOCALAPPDATA%\task-os\opener.cmd` (installed with `python assets\opener\install_opener.py`), which expands `{onedrive}` from `%OneDrive%` and opens **Explorer on `{onedrive}\task-os`**.

**Screenshots (1440×900 unless noted) — 1–7 saved by the test, 8–9 from the headed walk**

| Step | Shot |
| --- | --- |
| 1 the drawer's folder chip is a `taskos://` link | [story-09-folders-1-desktop.png](../screenshots/story-09-folders-1-desktop.png) |
| 2 the one-time hint under the chip | [story-09-folders-2-desktop.png](../screenshots/story-09-folders-2-desktop.png) |
| 3 Settings: Folder opener card + install command + `opener.env` template | [story-09-folders-3-desktop.png](../screenshots/story-09-folders-3-desktop.png) |
| 4 drawer: absolute path → `{onedrive}/…` ref | [story-09-folders-4-desktop.png](../screenshots/story-09-folders-4-desktop.png) |
| 5 drawer: folder-index picker with the hit | [story-09-folders-5-desktop.png](../screenshots/story-09-folders-5-desktop.png) |
| 6 drawer after the pick (dark) | [story-09-folders-6-desktop.png](../screenshots/story-09-folders-6-desktop.png) |
| 7 phone: copy popover with the resolved path (390×844) | [story-09-folders-7-phone.png](../screenshots/story-09-folders-7-phone.png) |
| 8 **real Chrome on PC #1**: the page right after the click (chip `{onedrive}/task-os`, hint shown) | [story-09-folders-8-desktop.png](../screenshots/story-09-folders-8-desktop.png) |
| 9 **the Explorer window the opener opened** — `{onedrive}\task-os` (navigation pane cropped away) | [story-09-folders-9-desktop.png](../screenshots/story-09-folders-9-desktop.png) |

**Result — 2026-08-17: verified on PC #1 (browser → opener → Explorer); second PC not verified.**

- [x] Automated: `verify-before-ship.ps1` green — byte-compile (incl. `opener/`), ruff, the unit suite (incl. `test_placeholders`, `test_folder_index`, `test_opener` — the last one drives `cmd.exe` on the real handler), the routed e2e (full tier: smoke + stories 01, 04, 05, 06, 07, 09).
- [x] Opener installed for real on this PC: `python assets\opener\install_opener.py --dry-run` printed the plan, then the real run wrote `%LOCALAPPDATA%\task-os\opener.cmd` + `opener.env` and `HKCU\Software\Classes\taskos` (`URL Protocol`, `DefaultIcon`, `shell\open\command = cmd.exe /c ""…\opener.cmd" "%1""`), all read back with `Get-ItemProperty`. `Start-Process taskos://open?ref=%7Bonedrive%7D%2Ftask-os` (the ShellExecute path) opened Explorer on `{onedrive}\task-os` (`Shell.Application.Windows()` → `file:///<synced root>/task-os`). **Superseded 2026-08-20** — the registered command is now the launcher (`powershell.exe -NoProfile -ExecutionPolicy Bypass -File …\opener.ps1 -Url "%1"`); see the amendment at the end of this file.
- [x] Browser → opener on PC #1: a disposable seeded instance of this build on a free port (`{onedrive}` = the real synced root, the *Kitchen* task's ref set to `{onedrive}/task-os` — an existing folder holding only the mirror/backup subfolders, nothing personal), opened in **real Google Chrome** (a fresh temporary profile whose Preferences pre-allowed the `taskos` scheme for that origin — the equivalent of ticking *always allow* on the first-time prompt) → click on the folder chip → **Explorer opened `{onedrive}\task-os`** (shots 8–9), the hint popover appeared under the chip once. Nothing else on the page changed; the row did not open.
- [x] Folder index on the real config: `tasks --local folders reindex` over a real synced folder → `data/folder_index.txt`; `tasks folders` reports the roots, the count and the timestamp. (Real content stays off screen; the e2e index is the temp tree.)
- [x] `opener.cmd` edge cases by hand (dry-run) beyond the tests: `taskos://open/{onedrive}/…` path form, an already-absolute `E:\…` ref, `%25` last so `100%25` decodes once, `café` through the inline PowerShell fallback, the `not synced on this PC` console notice with `pause`.
- [ ] **Not verified — needs a second PC.** The story's second leg: install the opener on another machine and click from there → **its own** synced copy opens. Exact steps for the owner, on any other Windows PC that syncs the same folder:
  1. Open task-os from that PC (over the tailnet: `https://<host>.ts.net:8448`, sign in) → Settings → **Folder opener & folder index** → **Copy command** → paste into PowerShell (Win+X → Terminal), Enter → expect `task-os opener installed: C:\Users\<you>\AppData\Local\task-os\opener.cmd — placeholders in …\opener.env`. On a locked-down PC (script files blocked, `reg.exe` disabled) this is the route that was probe-verified on 2026-08-17; nothing here needs admin.
  2. If that PC's OneDrive is signed in with a second account, `%OneDriveCommercial%` wins over `%OneDrive%` automatically; if a ref uses `{sharepoint:<name>}`, add `name=<that PC's synced path>` to `opener.env` (the Settings card shows the template).
  3. Click a folder chip → the browser asks *Open task-os opener?* once (tick *always allow*) → **Explorer opens the folder in that PC's synced copy**. Screenshot pair to keep on the private issue: the page + the Explorer window.
  4. Negative check: click a chip whose folder is not synced there → the black console *task-os opener — This folder is not synced on this PC* with the resolved path, waiting on a key.
  5. Phone: tap a chip → the copy popover (already verified in the browser at 390 wide; the real device is the same leg story 07 left open).
- Not verified in this step, by design: the first-time *Open task-os opener?* prompt itself (a native browser dialog — Chrome's Preferences were pre-seeded to skip it; Edge showed the same prompt on the probe PC and handed the URL over after *always allow*); Windows-only handler (no macOS/Linux opener — the copy popover is the fallback there); a `!` inside a folder name (lost by cmd's delayed expansion — documented in `assets/opener/README.md`).
- Incidental: `tests/test_mirror.py::test_appended_comment_lines_become_md_comments` carried a fixed `2026-08-17T12:00:00+02:00` timestamp that started sorting *before* "now" at noon today; the line now uses now + 1 h (same intent, no date-bomb).

---

## Amendment — 2026-08-20: the URL scheme is registered to a launcher (#40)

The story is unchanged (click a folder chip → Explorer opens **this** PC's synced copy); what changed is *what Windows runs* when the chip is clicked, and why.

**Reproduction, run for real on this machine before any code changed.** A throwaway scheme (`taskosprobe`, `HKCU` only, deleted afterwards, real `taskos` key read back unchanged before and after) registered against a probe handler that records its arguments, fired through `Start-Process`, `[Diagnostics.Process]::Start` and `cmd /c start`, with a harmless payload (`echo` into a temp file):

| Registered `shell\open\command` | URL with a raw `"` | URL with `%22` |
| --- | --- | --- |
| `cmd.exe /c ""probe.cmd" "%1""` (the shape story 09 shipped) | payload ran | inert, handler saw the URL still encoded |
| `"probe.cmd" "%1"` | payload ran | inert |
| both of the above `+ UseOriginalUrlEncoding=1` | payload ran | inert |
| `cmd /s /c …` · unquoted `%1` · `^"%1^"` | payload ran (at some quote count) | — |
| `powershell.exe -File probe.ps1 -Url "%1"` | **nothing ran**, handler got the URL | **nothing ran** |

Two results, both measured, not reasoned: **percent-encoded input is inert in every shape** (so browsers, and every ref this app builds via `quote(ref, safe='')`, are safe), and **no `cmd`-based shape survives a raw quote** — each injects at some quote count and the caller picks the count, so five shapes were tried against three counts and all five broke. Only an executable taking the URL as an argument held at every count.

**What shipped.** `assets/opener/opener.ps1` is now the registered command; it refuses a URL containing a quote and passes the rest to `opener.cmd` in `TASKOS_OPENER_URL`, which `cmd`'s delayed expansion never re-tokenises. Where a machine policy blocks running a script file, both installers fall back to the old `.cmd` registration and **say so** — `mode: FALLBACK` from `install_opener.py`, `FALLBACK mode` at the end of the pasted one-liner, a `fallback mode` chip in Settings → *Folder opener*.

- [x] Automated: `verify-before-ship.ps1` green — byte-compile, ruff, the unit suite (`test_opener` now drives `opener.ps1` through `powershell.exe` as well as `opener.cmd` through `cmd.exe`), routed e2e.
- [x] The three new tests were run against the pre-fix tree (`git stash push -u`, tests restored on top) and **all three failed**; they pass on the fixed tree. Note honestly what each proves: they pin the fixed *design* (launcher registered, quote refused, fallback announced). The injection itself is reproduced by the probe above, not by the suite — the suite does not register schemes or ShellExecute.
- [x] Handler behaviour unchanged through the new path, by hand and in dry-run: `{onedrive}/house/kitchen (2024)` → `open: …`, `{sharepoint:docs}/plans` → `open: …`, `café` through the inline-PowerShell branch → `missing: …`, and a link carrying a quote → the refusal notice with nothing opened, raw **and** as `%22` (the encoded one used to reach `[uri]::UnescapeDataString` and die on a raw `Test-Path` exception — an exception is not a state, so it refuses now too).
- [x] Installed for real on this PC with the new installer: `mode: launcher`, `HKCU\Software\Classes\taskos\shell\open\command` read back as `powershell.exe -NoProfile -ExecutionPolicy Bypass -File C:\Users\<you>\AppData\Local\task-os\opener.ps1 -Url "%1"`, then `Start-Process taskos://open?ref=%7Bonedrive%7D%2Ftask-os` opened Explorer on the same folder as before.
- [ ] **Not verified — needs the locked-down second PC.** That the fallback branch is the one taken where script files are blocked, and that it prints `FALLBACK mode` there. The probe on 2026-08-17 established that such a PC blocks `.ps1` **files** while allowing an inline pasted command, which is exactly the case the fallback exists for — but the branch itself has only been exercised here by forcing it, not by a real policy.

---

## Amendment — 2026-09-04: the launcher runs headless, notices become popups (#130)

The story is unchanged (click a folder chip → Explorer opens **this** PC's synced copy); what changed is that the launcher registered for #40 flashed a **Windows Terminal window** on the way — the console `ShellExecute` allocates for `powershell.exe` before a line of the script runs. The happy path is now silent; a notice that must be read (not synced here, a refused quote) shows as a popup instead of pausing a console nobody can see.

**Reproduction, run for real on this machine before any code changed.** A throwaway-scheme probe (registered against each candidate, deleted afterwards, real `taskos` key read back unchanged before and after) fired through `Start-Process` (the same `ShellExecute` path a browser uses), polling for new top-level windows at 15 ms resolution for 3 s:

| Registered `shell\open\command` | Visible window? |
| --- | --- |
| `powershell.exe -File opener.ps1 -Url "%1"` (the #40 shape) | flashes a Windows Terminal window (~400–900 ms) |
| `powershell.exe -WindowStyle Hidden -File opener.ps1 -Url "%1"` | **still flashes** — the console exists before the flag is honoured, and WT does not collapse it |
| `conhost.exe --headless powershell.exe -File opener.ps1 -Url "%1"` | none observed in 3 s |

`conhost.exe --headless` won, with one measured cost: the *caller's* own `subprocess.run(...).stdout` capture of a process launched through it comes back empty (verified with a direct Python probe — 0.04 s elapsed, no output), even though the wrapped process runs to completion and *its own* children can still capture *its* output normally (`$out = & $handler 2>&1` inside `opener.ps1` — verified separately). That is exactly what `install_opener.py`'s self-test and `install.txt`'s `$ok=` probe need (read `TASKOS_OPENER_PS_OK` back), so both were deliberately left unwrapped — only the *registered* command gets the `conhost.exe --headless` wrap.

**What shipped.** `assets/opener/install_opener.py::launcher_command_line` and `install.txt` register `conhost.exe --headless powershell.exe -NoProfile -ExecutionPolicy Bypass -File …\opener.ps1 -Url "%1"`. Every `Read-Host` / `pause` that used to keep a console open is gone from the path the launcher reaches (`opener.ps1`'s own `Show-Notice`, and `opener.cmd`'s notices when `VIAPS` is set) — `opener.ps1` now captures the handler's output and shows it in a `WScript.Shell` popup on a non-zero exit instead. The pure-`cmd` fallback registration is unaffected (a console by construction, out of scope) and keeps its `pause` lines, guarded on `VIAPS` so a launcher-invoked run never hits them. `src/folders/opener.py::registration_mode()` gains a third state, `launcher-stale` — a launcher registered before this landed, still safe against #40, but still flashing — so Settings tells that PC to re-run the install command, same as a `fallback` install.

- [x] Automated: `verify-before-ship.ps1` green — byte-compile, ruff, the unit suite (411 tests, incl. two new/changed `test_opener.py` cases and one relaxed `test_placeholders.py` assertion), the routed e2e (full tier, 15 passed — this diff touched `settings.js`). One e2e failure on the first run (`test_story_07_phone.py::test_phone_install_metadata_and_story`, an unrelated "access control checks" console error) reproduced as flaky — passed alone and on a clean re-run of the full suite; not caused by this change.
- [x] The two new/changed `test_opener.py` cases were run against the pre-fix tree (`git stash push -u`, then the new test code restored on top with `git checkout stash@{0} -- tests/`) and **both failed** as expected (`preferred.startswith("conhost.exe --headless …")` false; `registration_mode()` returned `"launcher"` where `"launcher-stale"` was expected) before the fix landed; both pass after `git stash pop`. The relaxed `test_placeholders.py` assertion is a widened allow-list (`launcher-stale` added), not a fix-pinning test, so it was not run this way.
- [x] Installed for real on this PC with the new installer: `mode: launcher`, `HKCU\Software\Classes\taskos\shell\open\command` read back as `conhost.exe --headless powershell.exe -NoProfile -ExecutionPolicy Bypass -File C:\Users\<you>\AppData\Local\task-os\opener.ps1 -Url "%1"` (this PC was on the #40 shape beforehand — `registration_mode()` correctly read it as `launcher-stale` first, which is what caught the missing case in `test_placeholders.py`'s allow-list).
- [x] Real `ShellExecute` invocation of the live `taskos://` scheme on this PC (`Start-Process taskos://open?ref=%7Bonedrive%7D`, window-polled the same way as the probe): **only Explorer opened** (`onedrive - File Explorer`), no console/terminal window at any point.
- [x] The not-synced popup, for real: `Start-Process taskos://open?ref=%7Bonedrive%7D%2Fnot-a-real-folder-probe-130` produced a visible `WScript.Shell` popup titled *task-os opener* (found within 326 ms), and dismissing it (`SendKeys "{ENTER}"`) left no process behind — `Get-Process` clean immediately after. Read the popup's own text back with UI Automation on a second run: exactly `opener.cmd`'s notice, unmangled — *"This folder is not synced on this PC (or a placeholder is missing): {onedrive}\not-a-real-folder-probe-130-again … add its placeholder to C:\Users\<you>\AppData\Local\task-os\opener.env"*.
- [x] A disposable seeded instance (synthetic data, temp `{onedrive}` tree, never the live app) opened in a real, extension-driven Chromium tab, with this PC's `opener.env` temporarily pointed at the same temp tree so the real per-PC opener would resolve it. **Not verified — the click-through itself.** Four attempts to click the Kitchen task's folder chip via CDP-driven automation (different coordinates, an element-ref click, a full before/after `EnumWindows` diff catching every visible top-level window by handle — not just one per process — plus an `Shell.Application.Windows()` check for a same-process Explorer tab) never produced a **single** new window of any kind: no console, no Explorer, no permission dialog, no app-level hint popover. One earlier attempt froze the tab's own screenshot capture for 30 s, but the later clean `EnumWindows` diffs (zero new windows, before and after) show that wasn't a stuck dialog either. Conclusion: this automation-controlled browser session does not reach `ShellExecute` for a custom `taskos://` href at all — a known category of restriction on scripted/remote-debugged Chromium, not something this fix could plausibly cause or fix. The mechanism a real click *would* invoke on approval is exactly the `ShellExecute` path already verified directly above (same registered command, same code path, run for real via `Start-Process`), so the *console-hiding fix* is verified even though the *literal browser click* is not — matching story 09's original note that the native permission dialog itself is "not verified... by design".
- [x] `opener.env` and the disposable instance were reverted / stopped after the walk — this PC's opener is left on the real, correct (non-stale) registration with an empty `opener.env`, same as before the walk except upgraded.

**2026-10-05 (#350):** the Table view (grid and Tree) was removed. Steps 1–3 click the drawer's folder chip: a row's folder glyph is passive since #311, and the grid's clickable chip went with the Table. Its one-time hint and the Settings hand-off are unchanged.

**2026-10-05 (#339):** Escape on the folder popover closes the popover and stops there; the drawer under it stays open. The popover registered its Escape listener on first open, after app.js's document-level one, so the same key also closed the drawer. It now takes Escape in the capture phase while it is open. Step 2 presses Escape on the hint and checks the drawer and the `#task/N` hash survive, seen red first (the drawer closed).

**2026-10-10 (#394):** steps 1–3 click the folder chip in the drawer's link pills, where it now leads; the Folder editor (step 4 on), the link editor (step 8) and the phone's two-line folder check (step 7) open More fields first. The AI chip of step 8 is clicked in the pills too. Result: **verified** (e2e desktop + phone).

**Re-proved 2026-11-10 (#631, step 2/4 of folder-explorer#113).** The drawer's folder picker and the Settings Folder opener card read folder-explorer's v1 folder search instead of a task-os folder index: the e2e instance serves a fake folder-explorer (`tests/fixtures/folder_explorer_fake.py`) over the temp tree. Step 3's card row now says *answered by folder-explorer at …* (the address only, so `/api/status` never waits on it) and the *rescan folders* button and palette command are gone, folder-explorer owning the scan. Shot 3 re-baselined.

- [x] Automated: `tests/e2e/test_story_09_folders.py` green, the picker still attaching `{onedrive}/house/kitchen/plans` on Enter.
- [ ] **Not verified — a headed walk with the picker against the real folder-explorer.**

**Added 2026-11-18 (#767): the Folder field's From Explorer window.** On the PC itself the drawer's Folder field offers a button that fills the field with the folder of the front File Explorer window. task-os asks folder-explorer for it (`POST /api/folders/explorer-window` → folder-explorer's `GET /api/v1/explorer/folder`), so the Windows window read stays in one place.

**Steps → expected** (continuing step 5's drawer)

9. With no File Explorer folder window open (the fake folder-explorer answers `no_explorer_folder`), click **From Explorer window** → a toast says *No Explorer folder is open…*, the field and the task's `folder_ref` are unchanged.
10. With a window in front (the fake answers a folder path) → the field fills with that path and a note under the line shows it in full (*not saved yet*), `folder_ref` is still the previous one (nothing saved), then **Set folder** (Enter) stores `{onedrive}/house/garden`. The same pick back to `kitchen/plans` restores the ref the later steps expect.
11. Phone width (390, still the PC's own browser here): the button is a glyph at every width (its name and tooltip say *From Explorer window*), reachable, and the line stays one line with no side-scroll.

| Step | Shot |
| --- | --- |
| 10 the front Explorer window's folder in the Folder field, before saving | [story-09-folders-10-desktop.png](../screenshots/story-09-folders-10-desktop.png) |

**Result — 2026-11-18: automated legs pass; the real window read is not verified.**

- [x] Automated: `tests/search/test_explorer_window.py` (the route's every outcome and code against a fake folder-explorer, the PC-only refusal that never reaches folder-explorer, `/api/me`'s `pc`, `is_this_pc`) and `tests/e2e/test_story_09_folders.py` steps 9–11 above; the gallery shots whose drawer line gained the button (4, 5, 7 and story 11's 3) were re-baselined.
- [ ] **Not verified — the real window read.** folder-explorer's existing `POST /api/archive/explorer` answers only for a folder inside the email folders (`outside_email_folders` otherwise), so a general `GET /api/v1/explorer/folder` is filed as ferraroroberto/folder-explorer#274. Until that ships, the button on a real PC says *This folder-explorer can't report the Explorer window yet: update it and try again* (`folder_explorer_outdated`), never an empty field. To check on the PC once it has: open any folder in File Explorer, open a task's drawer → More fields → **From Explorer window** → the field shows that folder → **Set folder**.

---

## Amendment — 2026-11-22: the Links row leaves out links the comments already show

12. A task imported with a long thread has each URL both as a comment and as a stored web link, so its Links row repeated the thread as dozens of look-alike chips. Open such a task (the walk builds one: three comments each holding a URL, the same three stored as links — one under a trailing-slash spelling — plus a hand-added link and an issue link no comment carries) → the Links row shows only the **Brochure** and **garden-bot#12** pills; the three comment URLs appear once, in the thread. The **+** editor still lists all five stored links (label edit, remove), and `GET /api/tasks/{id}/links` still returns five: the rule is display only, nothing stored changes. A task whose every link a comment carries shows **None** in the row.

The cause, confirmed in `src/imports/sharepoint.py`: the import writes a `web` link for every URL it finds in the text columns and keeps the version history as comments, so the same URL lands in both. Hand-added links, the folder, an issue link and an email capture write no comment, so they stay.

**Result — 2026-11-22: automated legs pass; the real-instance walk follows the restart.**

- [x] `tests/tasks/test_comment_rows_js.py::test_the_links_row_leaves_out_what_a_comment_already_shows` (the matching rule: trailing punctuation and slash, folder refs, email refs, no comments) and step 12 of `tests/e2e/test_story_09_folders.py`, which failed against the pre-fix JS (five chips where two were expected) and passes with it, in a 1440×900 desktop and a 390×844 phone context, light and dark. The four proof shots are written to the run's own work folder, not the committed gallery.
- [ ] Not verified: a real imported task on the live instance; the row's pill count is the only count the row shows, so it matches what is displayed by construction.

---

## Amendment — 2026-11-25: quick add takes the Explorer window's folder too

13. Open the **+** dialog on the PC: the Folder label line carries **Find in folder index** and, beside it, **From Explorer window** (the drawer's own button, the same shared function). With a window in front, it fills the Folder field with that window's folder in full and creates nothing; **Add** stores it like a typed path. With no window open, or Windows unable to say, the server's own message shows as a toast and the field keeps what it held. Off the PC the button is absent. At 390 wide it is a glyph beside the picker's glyph, light and dark.

| Step | Shot |
| --- | --- |
| 13 quick add: the Explorer window's folder in the Folder field | [story-09-folders-11-desktop.png](../screenshots/story-09-folders-11-desktop.png) |
| 13 phone, light (390×844) | [story-09-folders-12-phone.png](../screenshots/story-09-folders-12-phone.png) |
| 13 phone, dark | [story-09-folders-13-phone.png](../screenshots/story-09-folders-13-phone.png) |

**Result — 2026-11-25: automated legs pass; the real window read is not verified.**

- [x] Step 13 of `tests/e2e/test_story_09_folders.py` against the fake folder-explorer: the fill, the no-window and Windows-could-not-say messages with the field untouched, the glyph button at 390 wide without horizontal overflow, light and dark, all seen in the saved shots.
- [ ] Not verified: a real File Explorer window in front, as for the drawer's button above.

**2026-11-26 (#880).** Step 5 gains the picker's guess case (no new test function): with the fake folder-explorer answering `closest`, the list sits under *Closest matches*, nothing is pre-selected, Enter attaches nothing and `↓` selects the first.

- [x] Automated: step 5 of `tests/e2e/test_story_09_folders.py`.
- [ ] Not verified: a hand walk of the picker against the real folder-explorer.

**2026-12-01 (#930).** Steps 2, 3 and 7 gain a plain-HTTP leg (no new test function): with no clipboard API, **Copy command** and the `opener.env` **Copy** inside the Settings sheet, and **Copy path** in the phone's folder popover, copy their text and say *Copied*.

- [x] Automated: `tests/e2e/test_story_09_folders.py`, which failed against the pre-fix `format.js` (**Copy command** copied nothing) and passes with the fix. With the textarea left outside the open sheet it fails too.
- [x] Walked headless in Chromium against a disposable instance on the synthetic seed, opened under a host name that is not localhost (a real insecure page, no clipboard API), 1440 wide light and 390 wide dark: the folder popover's **Copy path**, both Folder opener buttons and **Copy Mermaid** each pasted back by Ctrl+V. Before the fix the first three said *Copy failed* and pasted nothing new.
- [ ] Not verified: a real second device over plain HTTP, and Safari on an iPhone.

**2026-12-01 (#943).** The opener opens a folder without a console and without waiting for a shell: `wscript.exe` runs `opener.js`, registered by the install command (no new e2e function).

- [x] Automated: `tests/test_opener.py` runs the ref table through `opener.js` as well as `opener.cmd`; the registration, installer-probe, `registration_mode` and download-route tests failed against the pre-fix files and pass with the fix.
- [x] Measured through a registered scheme and `ShellExecute`, as a browser hands it over, seven interleaved runs each, the box under load: plain path 948 ms → 252 ms (median), accented path 1696 ms → 727 ms; the shell opening the same folders with no opener at all took 552 and 610 ms. Apart from Explorer's own, no other window appeared.
- [x] Walked through the registered throwaway scheme: a folder beside a same-named `.cmd` and `.exe` (nothing ran), a folder named `prog.exe`, an awkward name, a program revealed and not started, the not-synced popup, two links with a raw quote (refused, nothing ran), a folder already open (a new window). The pasted install line ran in Windows PowerShell and PowerShell 7 against a throwaway key and folder, and in both degraded modes with its self-test made to fail.
- [ ] Not verified: the click from a real browser tab (that its window comes to the front), the owner's other computers, and a PC where policy really blocks Windows Script Host.

---

## Amendment — 2026-12-12: a screenshot pasted into a comment is filed in the task's folder (#1022)

The story is unchanged (a task's folder is a real place); what it now also holds is the screenshots its comments carry. The leg rides the folders instance because that is the one whose `{onedrive}` placeholder points at a real temp tree.

**Test:** `tests/e2e/test_story_09_folders.py` → `tests/e2e/_screens_steps.py` (the same Chromium walk, a leg at its end; no new e2e test). Unit coverage: `tests/tasks/test_comment_screens.py` (the rules and the route), `tests/runtime/test_recycle.py` (the real Recycle Bin call, `windows_only`).

**Steps → expected**

1. A task with a folder; Ctrl+V of an image into the comment field → the image waits as a thumbnail above the field with a remove ×; nothing is written yet (no `screens` folder).
2. Type text, Ctrl+Enter → the comment shows its thumbnail; the file is `<folder>/screens/<timestamp>.png` and the comment's `screens` row names it relative to the folder. Boards and reloads on a list view request no `/screens/` URL; opening the task requests exactly its one image.
3. A task with no folder: the same paste raises *Set a folder on this task first*, stages nothing, and the same POST answers 422 `no_folder`; no `screens` folder appears anywhere and the task keeps no comment.
4. The file renamed outside the app → the comment still renders and its screenshot is a dashed *Screenshot missing* tile (light, then dark).
5. ··· → Delete → the confirm names the Recycle Bin → Delete: the comment, its row and its file are gone.
6. Phone (390 wide, touch): the **Attach a screenshot** icon sits inside the field at its right edge, a 44px target, with the field's left padding, the icon's right inset and the gap to Send equal; choosing a file stages it, Send files it, no horizontal overflow, light and dark.

| Step | Shot |
| --- | --- |
| 1 pasted screenshot staged above the field | [story-09-folders-15-desktop.png](../screenshots/story-09-folders-15-desktop.png) |
| 2 the sent comment with its thumbnail | [story-09-folders-16-desktop.png](../screenshots/story-09-folders-16-desktop.png) |
| 3 no folder: the paste is refused | [story-09-folders-17-desktop.png](../screenshots/story-09-folders-17-desktop.png) |
| 4 the file moved away: a missing tile (dark) | [story-09-folders-18-desktop.png](../screenshots/story-09-folders-18-desktop.png) |
| 5 deleting the comment: the Recycle Bin line | [story-09-folders-19-desktop.png](../screenshots/story-09-folders-19-desktop.png) |
| 6 phone: attach button and a staged screenshot | [story-09-folders-20-phone.png](../screenshots/story-09-folders-20-phone.png) |
| 6 phone: the sent comment (dark) | [story-09-folders-21-phone.png](../screenshots/story-09-folders-21-phone.png) |

The phone's composer gained the attach button, so the two earlier phone shots that frame it (`story-09-folders-7-phone.png`, `story-11-ai-links-4-phone.png`) were re-baselined; nothing else in them moved.

**Result — 2026-12-12:** walked by the automated Chromium leg against a disposable instance and read back on screen for every shot above (paste staged, filed on disk, thumbnail decoded, refusal, missing tile, delete). The real `SHFileOperationW` call is exercised by the `windows_only` unit test. **Not verified:** the Mac Trash path (written for the Mac nightly, run on no Mac here); a paste from a real clipboard on a real phone (the walk dispatches the paste event and drives the file input).

**2026-12-30 (#1184):** the attach icon moved inside the comment field. Full Chromium e2e run passed, with the equal-measure assertion in `tests/e2e/_drawer_key_steps.py`; phone shots read back in light and dark. **Not verified:** a real phone.

---

## Amendment — 2026-12-12: screenshots are added or removed while editing a comment (#1025)

A wrong screenshot is fixed in one edit: remove it, paste the right one, save.

**Test:** `tests/e2e/test_story_09_folders.py` → `tests/e2e/_screens_steps.py::edit_screenshots` (the same Chromium walk, a leg after the paste one; no new e2e test). Unit coverage: `tests/tasks/test_comment_screens.py` (the edit rule and the PATCH route).

**Steps → expected**

1. A comment with two screenshots; ··· → Edit → each is a thumbnail with its own ×. Remove one, paste another, press Escape → no request is sent, both files and both rows are as they were.
2. Edit again: remove the wrong one, paste the right one, change the text → nothing on disk moves yet (light, then dark). Ctrl+Enter → the wrong file has left `screens`, the new one is filed there, the other is byte for byte the same.
3. Edit, remove one, **Save** → its file and row are gone; the text and the other screenshot stay.
4. Phone (390 wide, touch): the editor's **Attach a screenshot** button ends the thumbnail row at a 44px target; attaching one and removing the old one, then Save, swaps them; no horizontal overflow (light and dark).

| Step | Shot |
| --- | --- |
| 2 one removed, one pasted, before Save | [story-09-folders-22-desktop.png](../screenshots/story-09-folders-22-desktop.png) |
| 2 the same editor, dark | [story-09-folders-23-desktop.png](../screenshots/story-09-folders-23-desktop.png) |
| 2 saved | [story-09-folders-24-desktop.png](../screenshots/story-09-folders-24-desktop.png) |
| 4 phone: the editor | [story-09-folders-25-phone.png](../screenshots/story-09-folders-25-phone.png) |
| 4 phone: the editor, dark | [story-09-folders-26-phone.png](../screenshots/story-09-folders-26-phone.png) |

**Result — 2026-12-12:** walked by the automated Chromium leg against a disposable instance, with the shots above read back. A second walk by hand-written script on another disposable instance used a real Ctrl+V from the browser's clipboard and real keys: Escape after a × cancels the edit and leaves the drawer open, a double Ctrl+Enter sends one PATCH, emptying a comment of text and screenshots is refused, a task with no folder refuses a paste into the editor, no page error. **Not verified:** a real phone's file picker (the walk drives the file input), the Mac Trash path.

**2026-12-30 (#1184):** the attach icon moved inside the comment field. Full Chromium e2e run passed, with the equal-measure assertion in `tests/e2e/_drawer_key_steps.py`; phone shots read back in light and dark. **Not verified:** a real phone.

## Amendment — 2026-12-12: stacked Links pills sit closer together

In the drawer's **Links** row the pill paints 34px tall instead of 24px, so wrapped lines sit 12px apart instead of 26px. The pill keeps its shape, padding and type. Each still has a 44px-tall target and neighbouring targets do not overlap. Other chips in the app are unchanged.

1. Phone (390 wide, touch): open a task whose two link pills wrap onto two lines. The visible gap is at most 13px, both targets are at least 44px and they do not overlap (asserted in the leg above that leaves comment links out).

**Result — 2026-12-12:** the automated Chromium leg passed, and the same assertion failed on the previous stylesheet (26px gap). A walk by hand-written script with five pills on a disposable instance measured a 12px gap on phone and desktop, with shots read back in light and dark. The gallery shots that show the Links row are re-baselined. **Not verified:** a real phone.

---

## Amendment — 2026-12-16: a link's URL is edited in place (#1066)

The pencil on a link row edits the URL (or folder ref) as well as the label, so a wrong address no longer costs the link its place.

**Test:** `tests/e2e/test_story_09_folders.py::_edit_a_link` (the same Chromium walk, a leg at its end; no new e2e test). Unit coverage: `tests/tasks/test_repo_records.py` (the edit rule), `tests/api/webapp/test_api.py::test_links_issue_and_people` (the PATCH route and the kind re-detection).

**Steps → expected**

1. **+** on the Links row, then a link's pencil → its URL and label, both pre-filled. Change the URL, Tab to the label, change it, Enter → the pill shows the new address and name without a reload; the link keeps its place.
2. Edit, type over both, Escape → both are as they were and the drawer stays open.
3. Empty the URL and press Enter → the toast *link url is required* (the add route's own message); URL and label are unchanged.
4. Paste an AI conversation URL and tap outside the two fields → saved, and the chip turns into the bot chip.
5. Phone (390 wide, touch): the label sits under the URL, so neither is cut to fit the other (desktop keeps them on one line); tapping from one to the other keeps the editor open, Enter saves; no horizontal overflow.

| Step | Shot |
| --- | --- |
| 1 the editor, both fields pre-filled | [story-09-folders-27-desktop.png](../screenshots/story-09-folders-27-desktop.png) |
| 2 the editor, dark | [story-09-folders-28-desktop.png](../screenshots/story-09-folders-28-desktop.png) |
| 5 phone (390×844) | [story-09-folders-29-phone.png](../screenshots/story-09-folders-29-phone.png) |
| 5 phone, dark | [story-09-folders-30-phone.png](../screenshots/story-09-folders-30-phone.png) |

**Result — 2026-12-16:** automated leg and a walk by hand-written script both pass.

- [x] The leg above, which fails with the previous editor restored (no URL field to focus) and passes with this one.
- [x] Walked by script in a headed Chromium on a disposable instance with real keys and the real clipboard: Enter on an untouched editor sends nothing; a paste then a double Enter sends one PATCH; Tab out of the second field saves; Escape sends nothing and the drawer stays; an email link moved to another `.msg` ref stays an email link; a folder ref replaced by a web address becomes a web link; no page error.
- [ ] Not verified: a real phone with its on-screen keyboard.

## An outdated opener is upgraded by setup

**Story:** a PC that registered an older opener gets the windowless one by running `setup.bat` again.

**Expected:** no console window, and the folder shows sooner.

**Measured** on one PC, click command to visible Explorer window, seven interleaved runs each: the older PowerShell registration 2.1 s median (2.7 s max, one terminal window seen); `opener.js` 0.5 s median (0.9 s max, none); the shell opening the folder with no opener 0.7 s. About four times faster, and at Explorer's own floor, so ten times is not reachable here.

**Test:** `tests/unit/runtime/test_installer.py::test_our_own_outdated_opener_is_brought_up_to_date`.

**Result:** **verified** on this PC. **Not verified:** the older machine. Date: 2027-01-01.

## The install command on a PC that does not trust the certificate

**Story:** on a PC where Windows PowerShell 5.1 cannot verify the app's self-signed certificate, the pasted command installs; when a download fails it says so and registers nothing.

**Expected:** `task-os opener installed (…)` on success; `NOT installed, nothing registered` on a failed or empty download or a wrong pin.

**Test:** `tests/test_opener.py::test_the_install_line_on_a_pc_that_does_not_trust_the_certificate` (four cases, all failing on the previous command).

**Result — 2027-01-02:** automated test and a scripted walk pass. Walked on a disposable HTTPS instance with a self-signed certificate: the command from `/api/status` installed in launcher mode under PowerShell 5.1 against a throwaway URL scheme; a 404 download and an unpinned download each exited with an error. A first version pinned only a self-signed certificate; re-run against the live app on `127.0.0.1`, whose certificate names another host, it still failed, so the pin now follows the address. **Not verified:** the owner's own second PC.
