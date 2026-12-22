# Story 20 — Blocked-by dependencies (#100)

**Story.** "Order tiles" can't happen until "Confirm measurements" is done. Set a **Blocked by** dependency in the drawer and the blocked task drops out of Planner / Today / plan candidates wearing a lock — the same working-view rule `starts` (#87) already had, applied to a second graph. The Tree, search and the drawer keep showing it, with the lock and "blocked by N" in place of any sleeping marker (blocked is the harder gate, so it wins when a task is both). The status multi-select's `blocked` pseudo-filter is the one visible way to list exactly the locked tasks, same shape as `deferred`. A cycle or a self-block is refused everywhere it could be attempted — the drawer's picker, the API, the CLI, a mirror file edit — recorded as a rejected `mirror_events` row when it comes from a file, never a comment. Deleting a blocker frees its dependents automatically, with an activity row on the survivor explaining why.

## Steps and expected

| # | Step | Expected |
| --- | --- | --- |
| 1 | Seed: "Release v0.2" blocked by "Write sensor driver" → Planner | The row is absent from every column (hidden by default, like a deferred task) |
| 2 | Search `Release v0.2` | The hit is there, wearing a lock glyph + "blocked by 1" instead of any starts marker |
| 3 | Open its drawer | The "Blocked by" section lists "Write sensor driver" as a removable row with its status pill |
| 4 | Filter card → status multi-select → `blocked` | The Planner narrows to exactly "Release v0.2" |
| 5 | Two fresh tasks, block B on A via the drawer picker, then try to block A back on B | The first add succeeds; the second is refused — a toast naming the cycle, nothing applied, `blocked_by` stays empty on B |
| 6 | Remove the real edge (the trash icon on the blocker row) | The section reads "Not blocked by anything." again, `blocked` flips back to `false` |
| 7 | CLI: `tasks block N --on M`, `tasks unblock N M`, `tasks ls --blocked` | Same cycle/self-block guard (exit 1, `code: "cycle"` under `--json`); `ls --blocked` lists exactly the locked tasks; `show` names the blocker |
| 8 | API: `POST/GET/DELETE /api/tasks/{id}/blockers`, `?status=blocked` | 201/200/404 as expected; a self-block or cycle is 409 `cycle`; the pseudo-filter matches the CLI/UI |
| 9 | Mirror | `blocked_by: [ids]` exports as an inline list, imports edge-by-edge through the same repo calls, a cyclic file edit is rejected and recorded as a `mirror_events` row, never a comment |
| 10 | Delete a blocker task | Its edges cascade; a still-alive dependent gets a `blocked_by` old→None activity row explaining the unblock |

## Proof

- Screenshots: [1](../screenshots/story-20-blocked-by-1-desktop.png) (Planner without the locked task) · [2](../screenshots/story-20-blocked-by-2-desktop.png) (Search hit, lock + count) · [3](../screenshots/story-20-blocked-by-3-desktop.png) (drawer's Blocked by section) · [4](../screenshots/story-20-blocked-by-4-desktop.png) (the `blocked` filter, one row) · [5](../screenshots/story-20-blocked-by-5-desktop.png) (drawer, dark, the picker mid-cycle-attempt).
- E2e: `tests/e2e/test_story_20_blocked_by.py` — desktop only (Chromium, light + one dark shot); no separate phone leg, since the feature rides the already phone-verified shared row (`rows.js`) and filter-card multi-select (both proven on the phone in story 04).
- Unit: `tests/tasks/` (`test_seeded_blocked_pair`, `test_add_blocker_refuses_self_and_cycle`, `test_add_and_remove_blocker_logs_both_sides_and_is_idempotent`, `test_a_closed_blocker_does_not_block`, `test_delete_a_blocker_logs_unblock_on_the_survivor`) · `tests/test_mirror.py::test_blocked_by_round_trips_and_rejects_a_cycle` · `tests/api/webapp/test_api.py::test_blockers_add_remove_cycle_and_the_blocked_filter` · `tests/test_cli.py::test_block_unblock_and_ls_blocked_over_both_backends` · `tests/test_schema.py` (the v11 migration, `task_blocks` in `EXPECTED_TABLES`).

## Result

verified (e2e walk on the seeded instance, screenshots read back, both themes represented · full unit suite green · gate — byte-compile, ruff, 410 unit tests, 15 e2e tests — green twice in a row). **Not separately walked**: a live headed browser session against a running instance outside the automated Playwright suite, and the real phone (no phone-specific e2e leg — see the proof note above for why). Date: 2026-09-04.

**2026-09-06 (#134):** shot 1 as first committed was a **blank Planner** — the walk asserted "no Release v0.2 row" before the pane had rendered anything, so the absence proved nothing and the capture caught the empty frame. The step now waits for the blocker's own row to be visible first and scopes the absence to `#paneBoard` (the Tree legitimately carries that row, step 2), and the shot has been recaptured against a populated Planner.

**2026-09-13 (#234):** shot 5 was bistable. Its layout was identical in every run, yet Chromium's partial raster left the drawer's rounded control corners in one of three renderings (44 isolated runs: 34 / 2 / 8), about 100 px apart at delta 3, one level outside the gallery's raster band. The suite now launches Chromium with `--disable-partial-raster`, which collapses it to one rendering; that rendering is 154 px at delta 3 from the old file, so shot 5 was re-baselined once, deliberately. No other shot was re-baselined.

**Deliberate limits (from the issue):** edges only, no ordering/critical-path view, no auto-surfaced "next action" beyond the hide itself, no cross-project rollups, no unblock notification.

**2026-10-05 (#350):** the Table view (grid and Tree) was removed. Step 2 finds the locked task through Search; the Planner under the `blocked` pill (step 4) is unchanged.

**2026-10-10 (#394):** Blocked by moved under the drawer's More fields. Step 3 asserts the closed disclosure already names *1 blocker* in its summary, then opens it; the cycle walk opens it after each full load. Result: **verified** (e2e desktop).

**2026-12-11 (#1020):** the drawer gained a Labels row, so shots 3 and 5 were re-baselined; nothing else in them moved. The test now carries the labels leg too (shots 6 to 10), recorded as [story 38](story-38-labels.md).

**2026-12-18 (#1087):** the prep board's note fields (the session note, a bucket's notes and a task's prep note, on the board, the run sheet and the walk-through) now wear the vendored note field: one line at rest with the text centred, growing while typed. Shots 11, 12 and 13 were re-baselined. Walked on a disposable seeded instance at 1440 and 390 wide, light and dark: every field measured 44px at rest, grew when a long note was typed, and a saved value came back sized on reload. Result: **verified** (e2e desktop and phone leg); the real phone is not separately verified.
