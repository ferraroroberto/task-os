# Story 13 — push a task to when it matters (issue #87)

> I have to renew the car insurance by 15 October, but there is nothing to do before 1 October. I add it with both dates and it goes straight to sleep — out of Today, off the Planner, out of the Table — and simply turns up on 1 October. Meanwhile, three things on Today are not for today: I tap the clock on each and pick *tomorrow* / *this weekend* / *next week*, and they leave the list. One of them I pushed by mistake, so I hit **Undo** in the toast and it comes straight back.

Not a numbered build step — a feature issue validated story-style. The automated walk lives **inside `tests/e2e/test_story_04_triage.py`** (`_walk_starts_and_snooze` at the end of the desktop leg, plus the phone assertions in the phone leg): the e2e suite is capped at 15 tests and already held 14, and this story walks the same surface — the filter card, the quick-add dialog, a Today row, the drawer.

## Steps and expected

| # | Step | Expected | Shot |
| --- | --- | --- | --- |
| 1 | Today → `+` → `renew insurance due in 60 days starts in 30 days` | One line, parsed server-side by `POST /api/parse`: **both** the Due and the Starts field fill with correctable dates, not one date and a mystery. `starts` needs its keyword — a bare trailing date is still the due date | [1-desktop](../screenshots/story-13-starts-snooze-1-desktop.png) |
| 2 | Create it, then look at Today and the Planner | Absent from both. The task exists and is `todo`; it is simply not yet actionable | — |
| 3 | Planner → filter card → status multi-select → **deferred** | Lists exactly the sleeping tasks (the seed's `Book boiler service` + the new one), each wearing a quiet `starts 1 Oct` marker on its meta line — deferred is a visible state, never a silent absence; the URL becomes `?status=deferred`, shareable like every other filter. It is a *modifier*, not a status: ticking `todo` beside it narrows to sleeping `todo` tasks | [2-desktop](../screenshots/story-13-starts-snooze-2-desktop.png) |
| 4 | Today row → the clock button | A four-option popover: *Tomorrow · This weekend · Next week · Pick a date…*. Same `<details>` idiom as the filter card's multi-select — Escape and an outside click close it | [4-desktop](../screenshots/story-13-starts-snooze-4-desktop.png) |
| 5 | Pick *Next week* | The task leaves Today; `starts` is set from the **phrase** (the server owns the date vocabulary, so the CLI, quick-add and the mirror agree); an `activity` row records `starts ∅ → …`; the toast names the day — `Snoozed to Mon 31 Aug` | — |
| 6 | **Undo** in the toast | The previous value goes back (`null` here) and the row returns to Today. The undo is the inverse `PATCH`, not a command stack — the old value is the only state it needs | — |
| 7 | Drawer on a task | **Starts** sits beside **Due**, same control, same phrases; editing either writes its own activity row | — |
| 8 | Dark + light | The popover, the trigger and the `starts` marker are defined in both themes; the marker takes no status colour (a fact, not a warning) | [5-desktop](../screenshots/story-13-starts-snooze-5-desktop.png) |
| 9 | Phone (390×844, WebKit, touch) | The snooze trigger clears the 44px floor and never overlaps the status select; the popover's options do too, and it opens without pushing the page sideways | [6-phone](../screenshots/story-13-starts-snooze-6-phone.png) · [7-phone](../screenshots/story-13-starts-snooze-7-phone.png) |

**Recurrence rule, decided and documented here:** completing a recurring task rolls its `due` one cadence forward and **leaves `starts` untouched**. A start date is an absolute one-time gate, not a cadence — it always eventually arrives, so a snoozed recurring task wakes on its start day and rolls normally from then on. Advancing it with the due would make the gate chase the task forever. Pinned by `tests/tasks/test_repo_dates.py::test_recurrence_roll_leaves_starts_alone`.

**`include_closed` lifts the gate too.** `?include_closed=true` means "hide nothing", so it shows sleeping tasks as well — otherwise a total taken with it (the app's "any tasks at all?", the mirror's file count) would quietly omit them and report a number nobody could reconcile. Found by the story-06 mirror e2e, which timed out waiting for a file count that could never match; pinned in `test_deferred_hidden_from_lists_but_never_from_tree_or_search`.

Unit legs: `tests/tasks/` (field + activity + clearing; the three `deferred` modes; the status intersection; the recurrence rule; `include_closed`), `tests/api/webapp/test_api.py` (phrases over HTTP, the `status=deferred` pseudo-value and its intersection, the 422 on an unknown phrase, `POST /api/parse` returning both dates), `tests/test_cli.py::test_starts_and_deferred_over_both_backends` (identical `--json` on the HTTP and local backends), `tests/test_mirror.py::test_starts_round_trips_and_conflicts_like_any_field` (export → hand edit → import → conflict → convergence), `tests/unit/tasks/test_quick_add.py::test_parse_starts` and `tests/unit/tasks/test_dates.py` (`this weekend`, the month-name dates, and the rejections).

## Real walk (this PC, 2026-08-30)

Real Chrome against a **disposable seeded instance** on a free port (never the live `:8448`; mirror and backup blanked via `tests.conftest.write_test_config`, synthetic seed only), dark and light:

- Planner and Today confirmed clear of the seed's `Book boiler service`; the Tree kept it with `starts 19 Sep`.
- Snooze walked three times through the real control — *This weekend* on `School enrolment forms` (→ Sat 5 Sep, the coming Saturday from a Sunday, as the rule says), *Tomorrow* on `Practice scales`, *Next week* on `Vocabulary review`. Each left Today, each confirmed against `/api/tasks/{id}` rather than only on screen.
- **Undo walked**: `Vocabulary review` snoozed to 2026-09-06, Undo clicked, `starts` back to `null` and the row back on Today.
- `?status=deferred` walked on Today and the Table — the filter summary reads `deferred · sorted by due date · 3 tasks` and every row carries its marker.
- Quick-add `renew insurance due oct 15 starts oct 1` typed into the real dialog: both fields filled (10/15/2026 and 10/01/2026), created, and confirmed absent from `/api/tasks` and `/api/board` while present under `?status=deferred`.
- Drawer opened on the deferred task: **Starts · in 3w** beside **Due · in 6w**, both editable.
- CLI walked over **both** backends against the same DB — `ls` (sleeping absent), `ls --deferred`, `ls --status all`, `show` (`starts` on the detail line), `add --starts`, `starts N <phrase>`, `starts N none` — with byte-identical `--json`.
- **Mirror round-trip walked by hand**: exported `0044-book-boiler-service.md` carries `starts: 2026-09-19`; the line was edited to the natural phrase `next friday` in the file, the watcher imported it (`applied {'starts': '2026-09-11'}`), the activity row landed with actor `md`, and the file converged to the ISO value.

Three defects found on the walk, all invisible to the tests, all fixed:

- **The Undo could not be reached.** The toast's 4.5 s TTL is enough to *read* a result but not to notice an action, move the pointer and click it — the snooze toast was gone before it could be used. A toast carrying an action now stays up 10 s (`ACTION_TTL_MS` in `toast.js`); a plain toast is unchanged.
- **"Pick a date…" read as disabled.** It was drawn in the muted text colour, which in both themes looks like a dead option. The divider above it is what sets it apart from the three phrases, so the label is now normal text and only its glyph is muted.
- **The desktop Table listed sleeping tasks without saying when they wake.** That grid has its own cells rather than the shared row, so the `starts` marker the shared row puts on its meta line was simply missing — in the one view the Deferred filter sends you to. It now carries the same marker in its title cell (`.t-starts`, the shared row's `.trow-starts` twin), pinned by an assertion in the story walk.

**Incident during this validation (recorded, not hidden):** the first attempt at the disposable instance was booted with a straight copy of `config/config.sample.json`, whose `mirror.dir` points at the **real** synced folder. That instance imported the live mirror and re-exported 44 files with a synthetic DB behind them; the live app then imported those files and cleared `person_id` on **18 real tasks**. Caught within two minutes from `/api/status` showing the real mirror path, the instance was stopped, the live DB backed up, and all 18 assignments restored from the activity log through the repo layer (`actor='repair'`) — verified: 474 tasks, 143 person assignments, no other field touched by `md` that day. The lesson is written into this record because the safe recipe already existed and was not used: **a disposable instance must build its config with `tests.conftest.write_test_config`** (which blanks `mirror.dir`, `backup_dir`, `folder_roots` and `email_db`), never a raw copy of the sample.

Result: **verified** (e2e desktop + phone legs · unit across repo, API, CLI, mirror, parser · headed desktop walk in both themes, including undo, the CLI on both backends and a hand-edited mirror round-trip) · real phone = owner's checklist. Date: 2026-08-30.

**2026-10-05 (#350):** the Table view (grid and Tree) was removed. The Tree that kept sleeping tasks on screen is gone; the Planner under the `deferred` pill is where they show, with their marker. Shot 3 (the Table under that pill) is retired with the Table.

## Today's snooze chips (2026-11-14)

**Story:** snoozing is the most repeated triage act, so a Today row on a mouse or trackpad carries it as one click, and a swipe can be set to it on a phone.

**Steps:** hover a Today row on the desktop → *Tomorrow* and *Next week* appear over the end of the title, left of Move and the kebab → click *Tomorrow* → the toast reads `Snoozed to …` with Undo, the task leaves the list and `starts` is tomorrow → Undo restores it → the same with *Next week* (`starts` a week out) → move the pointer off the row and the chips are gone, the row back at the action-row budget. On the phone the chips are not drawn (the meta line has no width to spare); Settings → Row actions can set a swipe to *Snooze until tomorrow* / *Snooze until next week*, which snoozes with no sheet and the same toast and Undo.

**Expected:** the chips commit through the shared action runner (`snooze-tomorrow`, `snooze-next-week` in `actions.js`), so the write, the due-moves-with-start rule, the toast and Undo are the sheet's. Every open Today row has them; the Planner's rows, closed rows and Select mode do not. Both chips carry a `data-track` id.

**Screenshots:** the chips on the hovered row (retired below, shot removed); the Today shots that were taken with the pointer over a row now show them (`story-05-board-6`, `story-05-board-13`, `story-13-starts-snooze-4`, `story-29-row-actions-1`, `story-30-today-split-2`, `story-31-today-horizons-1`), and Settings → Row actions lists the two new actions (`story-29-row-actions-2`).

**Test:** `tests/e2e/test_story_04_triage.py::test_desktop_triage` — `_snooze_from_the_chips` (desktop hover, both chips, Undo, hidden at rest) and the phone assertion that no chip is drawn; `tests/e2e/test_story_07_phone.py` — a swipe left set to `snooze-tomorrow` snoozes and Undo restores; `tests/unit/webapp/test_row_actions.py::test_the_one_tap_snoozes_plan_undo_and_say_what_snooze_says`.

**Result:** the unit legs and both e2e legs pass in Chromium and WebKit with synthetic touch pointers on the disposable seeded instance, and the full gate is green. The chips were also looked at in dark mode on the seeded instance (a headless Chromium hover at 1440×900): accent text on the hover tint, the fade matching the row. **Not verified:** a headed walk by hand, and the swipe's feel on a real phone. Date: 2026-11-14.

## Snooze chips retired (2026-11-15)

**Why:** with the pointer over a Today row, the two chips made five controls beside the row's own button, past the action-row budget of a toggle, one extra and the kebab, and their boxes lay over the row's main button, so the design review failed the row for control count and for overlapping tap areas. The hover-only design kept a resting row inside the budget but not the row under the pointer or the keyboard's target.

**Now:** a row carries the circle, the Move verb and the ⋯ menu. One-tap snooze stays available where it costs no row width: Settings → Row actions can set a swipe or a ⋯ menu entry to *Snooze until tomorrow* / *Snooze until next week* (the same actions, toast and Undo), and the ⋯ menu's *Snooze…* and the `S` key are unchanged. The chip walk and `story-13-starts-snooze-3-desktop.png` are gone; the unit test of the two actions and the phone swipe leg remain.

## Date menu: This Friday, Next Monday, End of month (2026-11-18)

**Story:** the date menu offers three more shortcuts beside the four it had, so the common "by Friday", "Monday" and "this month" moves are one tap.

**Steps:** Today → a row's ⋯ → *Move…* (or the drawer's Due quick moves) → the menu lists *Tomorrow · This Friday · This weekend · Next week · Next Monday · End of month · Today*, each with the date it resolves to, then *Pick a date…* and *No date*.

**Expected:** each phrase resolves server-side through `src/core/dates.py` (`this friday` = the coming Friday, today if Friday; `upcoming monday` = the first Monday strictly after today; `end of month` / `eom` = the last day of this month); `next monday` keeps its +7 meaning in quick-add and the CLI. On a 390×664 phone the sheet, *No date* included, stays inside the screen.

**Screenshots:** the date sheet and the drawer's quick moves in the re-baselined gallery (`story-13-starts-snooze-6-phone`, `story-04-triage-10-phone`, `story-04-triage-3-desktop` and the drawer shots that share the panel).

**Test:** `tests/unit/tasks/test_dates.py::test_menu_shortcuts_on_edge_days` (Monday, Friday, Saturday, Sunday, month end, leap and common February, year end; red against the old parser) and the label and date assertion in `tests/e2e/_ui.py::assert_date_sheet`, walked by `test_desktop_triage`.

**Result:** verified — unit tests, the full e2e suite on the disposable instance, and a WebKit walk of the sheet at 390×844 and 390×664 in light and dark (last row's bottom edge 528 px of 664). Not verified: a real phone, which stays the owner's check.

## Phone date sheet: Pick… waits for Set date (2026-12-22, #1116)

**Story:** on a phone, several ticked tasks are moved to a day chosen on the calendar.

**Steps:** Today → Select → tick two tasks → **Move** → **Pick…** → choose a day → **Set date**. The same from one row's ⋯ → *Move…*.

**Expected:** the sheet stays up while the phone's picker reports values; **Set date** moves every ticked task and closes it. The chips and *No date* still apply on one tap; the drawer's Due block and the desktop popover are unchanged.

**Repro:** at 390×844 with a touch context, *Pick…* leaves the sheet up, and then a single value on the empty date input fired `change`, which closed the sheet (Chromium: `input → change → close` on `#dateDialog`). Bulk Move always opens that input empty. The new leg fails on the code before the fix at "sheet stays visible".

**Test:** `tests/e2e/test_story_04_triage.py::test_desktop_triage` — `_phone_date_sheet_waits_for_set` (row Move… and bulk Move, WebKit phone projection; `change` sent by hand, since no desktop engine opens the native picker).

**Result:** verified in emulation (e2e leg; the sheet looked at in light and dark). **Not verified:** the native picker on a real phone, which stays the owner's check. Date: 2026-12-22.
