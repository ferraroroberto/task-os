# Story 01 — Open the app

**Issue:** #2 (Step 1/13). **Test:** `tests/e2e/test_story_01_open.py` (one test: API, desktop and phone legs, then the request budget).

**Steps → expected**

1. Run `tray.bat` → a tray icon appears; the webapp comes up on `http://127.0.0.1:8448` (`/healthz` 200).
2. Open the URL (left-click the tray icon) → the shell renders: top nav `Today · Planner · Archive · Search` plus the Settings gear (Today active on every pointer since #319; before that the desktop opened on Planner), the `task-os` header card, the empty state **"Add your first task"** in every task pane, and a footer `Build: <sha> · <time>` where `<sha>` equals `/api/version`'s `git_sha`.
3. Click the theme toggle → the page flips to dark; reload → still dark (persisted under `task-os.theme`); click again → light.
4. Switch to another tab and reload → the tab persists.
5. On a 390-wide phone (WebKit emulation) → the nav is the floating bottom pill, all targets ≥ 44 px, no horizontal overflow; the same toggle flips and persists.

**Screenshots (desktop 1440×900, phone 390×844)**

| | Light | Dark |
| --- | --- | --- |
| Desktop | [story-01-open-1-desktop.png](../screenshots/story-01-open-1-desktop.png) | [story-01-open-2-desktop.png](../screenshots/story-01-open-2-desktop.png) |
| Phone | [story-01-open-1-phone.png](../screenshots/story-01-open-1-phone.png) | [story-01-open-2-phone.png](../screenshots/story-01-open-2-phone.png) |

**Result — 2026-08-17: verified.**

- [x] Automated: `verify-before-ship.ps1` green (byte-compile, ruff, 11 unit tests, e2e full tier — smoke + the 3 story tests, Chromium desktop + WebKit phone).
- [x] On screen: walked headed on the live tray build at `:8448` (desktop 1440 wide, then phone 390 wide) — the four shots above are the proof; the same run showed the tray icon, `/api/version` `git_sha == HEAD`.
- Not verified in this step: PWA install on a real iPhone and HTTPS (Step 7); anything beyond the empty shell (no tasks exist yet — Step 2 brings the schema, Step 4 the first task).

**2026-10-05 (#350):** the Table view (grid and Tree) was removed. The nav holds four destinations; the walk now also loads a browser that stored the old `table` tab, with `?view=table#table`, and lands on Today with no page error and the Table-only `localStorage` keys gone.

**2026-11-24:** a fourth leg runs the runtime request check (`tests/e2e/budget/_request_budget.py`) on the main page, on a fake clock: a visible minute stays within `.fleet.toml [request_budget] visible_requests_per_minute` (measured 1: the usage log's one batch), a hidden minute sends only the usage log's one hide beacon (`session_end`, named in the test), and the return reads each path at most once (`/api/version`). A missing budget key reports NOT CONFIRMED, never a pass. Result: verified.

**2026-12-01 (#929):** the desktop and phone legs open **Settings → Data structure**: two rows, **Tasks** and **Usage log**, each with its table count; the Tasks sheet lists and draws the tables; **Copy Mermaid** with no clipboard API (a plain-HTTP page) takes the `erDiagram` text; Escape closes the sheet and leaves Settings; on the phone the sheet fits with Done in view. Shots: [desktop](../screenshots/story-01-open-3-desktop.png) · [phone](../screenshots/story-01-open-3-phone.png).

- [x] Automated: the story test, and `tests/runtime/test_data_structure.py` (no row value or path in the reply, no file created beside a database, behind the sign-in gate). The copy check was run against the textarea outside the sheet first and failed there with an empty copy.
- [x] Walked headless in Chromium against a disposable instance on the synthetic seed, opened under a host name that is not localhost (a real insecure page, no clipboard API), 1440 wide light and 390 wide dark: the copied text pasted back, for all tables and for one table.
- Not verified: a headed walk, Copy Mermaid on a real iPhone, and a browser other than Chromium over plain HTTP.

**2026-12-02:** the app checks for a new version once when it starts. The phone leg opens **Settings → This install → Update automatically**: the switch is off by default, its hint ("Pulls when the app starts") fits 390 wide, a tap turns it on at the server (`GET /api/restart/auto-update` answers `{"enabled": true}`) and a second tap puts it back; [story-01-open-4-phone.png](../screenshots/story-01-open-4-phone.png).

- [x] Automated: the story test; `tests/api/auth/test_restart_api.py` (the app's boot runs the startup check and `/api/restart/startup-check` answers something other than `not-started`, the test failing when the router's startup handler is removed; the setting is off until turned on and needs a sign-in from another device).
- [x] Walked headless in Chromium against a disposable instance with the startup check left on: it answered `wrong-branch` (this checkout was on a feature branch), never `not-started`, and the switch kept its state at the server.
- Not verified: the **Pull and restart** tap on a checkout that is really behind its remote (the toast and the pull are vendored from the scaffold and covered by its tests; the live app is at its remote's head after a merge, so there is nothing to pull), and auto-update followed by **Restart** on a real phone.
