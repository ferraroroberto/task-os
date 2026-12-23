# Story 28 — Read the day against the real calendar

**Issue:** #96. Numbered 28 as the index's next free slot (see `docs/operations/validation.md`).

**Tests:** `tests/e2e/test_story_28_calendar.py::test_today_calendar_lane` (two seeded disposable instances: the usual blank-config one, and one whose `calendar.ics_url` is `tests/fixtures/calendar_fake.FakeCalendar` — a loopback server in the pytest process serving the synthetic `tests/fixtures/calendar/day.ics`, never a real calendar) · `tests/api/integrations/test_calendar.py` (31): the reader over the fixture files — the story day, the day after (a meeting across midnight, a daily rule with that day's `EXDATE`), a Windows-named `TZID` resolved from the feed's own `VTIMEZONE` on both sides of the DST change, a UTC event landing on the local day it falls on, folding and text escapes, `COUNT` / `UNTIL` / `INTERVAL` / `BYDAY` rules, `RDATE`, only a still-applicable unexpandable rule counted, one unreadable event counted while the rest show, an HTML page and a truncated feed as parse errors · the service — blank config never fetches, **the failures are distinct states** (`off` · `bad_url` for a 404 and a non-http scheme · `timeout` · `parse_error` · `unreachable`), none of them an empty list with `stale: false`, a good fetch, **a slow server never holds a request past the timeout** (nothing cached: answers `timeout` within the bound; a copy cached: answers at once with `stale` + `refreshing`), a failure after a good fetch keeps the copy with `failing_since`, a failure retried after a minute and not on every request, **the address never reaching a status, an error or the log** (every mode, the secret path asserted absent), status as the group without its rows · the API — `/api/today` carries the group, `/api/status` and `POST /api/calendar/refresh` agree, `/api/today` answers within the bound while the calendar hangs, both routes behind the gate · `tests/test_views.py::test_routes_shape` · `tests/test_cli.py` status keys on both backends.

The e2e budget: adding this file would have taken the suite to 17 collected tests, so story 04's phone leg was folded into its desktop test (`test_desktop_triage` now runs both walks — same steps, same order, same shots), as story 05's was for story 27. The count stays at 16.

**Steps → expected (the acceptance story)**

1. With no `calendar.ics_url`, Today on the desktop shows the **Calendar** lane beside the task list saying *No calendar connected* with how to connect one; Settings → *Calendar* reads *off — not configured*, *Refresh now* disabled; `/api/status` → `calendar.configured: false` with the reason.
2. The owner puts a private ICS address in `config/config.json` → `calendar.ics_url` and restarts. If the address is refused (a 404 — mistyped or revoked), the lane is a red callout *Calendar address refused since 09:00* with the server's answer, and no event list — never an empty lane.
3. An answer that is not a calendar (a sign-in page): *Calendar feed unreadable*; Settings reads *not a calendar* after *Refresh now*.
4. A server that hangs: *Refresh now* answers within the 2 s bound with *Calendar did not answer in time*; Today itself answers at once meanwhile.
5. A dropped connection: *Calendar unreachable since 09:00*.
6. The real feed: *Refresh now* → Settings reads *reading · 6 event(s) today · 1 recurring not checked*, source `127.0.0.1` (the host, never the address). Today shows *School holiday* and *Team offsite* on the all-day strip; *09:30–09:45 Standup*, *14:00–14:30 1:1 with Sam Rivera (moved)* (the moved occurrence once, where it moved to), *16:30–17:15 Dentist, check-up*, *23:00–06:00 Night train · ends tomorrow*; no *Gym* (excluded that day) and no cancelled lunch; *1 recurring event could not be checked* for the monthly rule it does not expand.
7. The address starts failing again after a good fetch: the lane keeps the events, with *Calendar address refused since 09:00* and *Showing the copy from 09:00.* above them; the head reads *stale*.
8. At phone width the lane is not drawn (out of scope this pass).

**Screenshots** (synthetic seed and synthetic feed only)

| # | Shot | What it shows |
| --- | --- | --- |
| 1 | [story-28-calendar-1-desktop](../screenshots/story-28-calendar-1-desktop.png) | Today with the lane off — *No calendar connected* and the config key that connects one |
| 2 | [story-28-calendar-2-desktop](../screenshots/story-28-calendar-2-desktop.png) | the address refused before any copy exists: the red callout with *HTTP 404* and *since 09:00*, no list |
| 3 | [story-28-calendar-3-desktop](../screenshots/story-28-calendar-3-desktop.png) | Settings → *Calendar* after *Refresh now*: *reading · 6 event(s) today · 1 recurring not checked*, source host, last fetched |
| 4 | [story-28-calendar-4-desktop](../screenshots/story-28-calendar-4-desktop.png) | today's events beside the due groups: the all-day strip, four timed events, the skipped-rule note |
| 5 | [story-28-calendar-5-desktop](../screenshots/story-28-calendar-5-desktop.png) | dark: a failure after a good fetch — the kept copy under *Calendar address refused since 09:00 · Showing the copy from 09:00.* |

**Result**

| Leg | Result |
| --- | --- |
| Unit — `tests/api/integrations/test_calendar.py` (31) + the shape assertions in `test_views.py` / `test_cli.py` | verified 2026-09-13 — 31 passed; full unit suite 739 passed in the gate run |
| E2e — `test_story_28_calendar.py`, steps 1–9 against two loopback disposable instances and the fake feed | verified 2026-09-13 — passed in the full gate run (16 e2e) and again on its own; its six shots byte-identical across runs (`shot_determinism --check-tree` after a story-28-only run: 0 drifted). The lane on desktop Today and the new Settings card moved 20 existing gallery shots (stories 05, 08, 09, 10, 13, 15, 17, 22, 24, 25); each was reviewed and re-baselined with the owner's approval, and the full gate is green on the re-baselined gallery |
| Headed walk on this PC — a disposable instance (synthetic seed) reading the fake feed, flipped through three of its modes in a visible browser | verified 2026-09-13 — headed Chrome against a disposable seeded instance on a loopback port: 404 → *Calendar address refused since 09:00* with the server's answer and no list · feed good, Settings opened after the one-minute retry → *on*, 6 events (a first *Refresh now* click landed on the collapsed card and did nothing) · card opened, feed switched to a sign-in page, *Refresh now* → Settings *not a calendar · stale*, Today re-rendered by the refresh to *Calendar feed unreadable since 09:00 · Showing the copy from 09:00.* over the kept all-day strip, four events and the skipped-rule note. Read from the page text; the extension's screenshot capture timed out on that window, so no image was inspected for this leg (the e2e shots above were) |
| **Today against the owner's own calendar** (a real Google or Outlook private ICS address, a real week with recurring meetings, moved and cancelled ones) | **not verified** — the owner's walk; nothing in this repo may read a real calendar |

## Calendar time in the period digest (#981)

**Tests:** `tests/tasks/test_digest_calendar.py` over the synthetic `tests/fixtures/calendar/week.ics` (floating times, so no machine zone moves a number) and a loopback `FakeCalendar`: the hours per category with first-match-wins rules and the feed's own categories, an event with no length and a cancelled one left out, overlapping events summed, a night shift cut at the period's first midnight, the period stopping at the moment it is read, a custom working day, a recurring rule that is not expanded and a period before the feed's first event each stated, a kept copy marked stale, the section absent and never fetched while off, unknown with the lane's reason in every failure state, and the config block read leniently; plus step 8 of `test_today_calendar_lane` (`_calendar_time_in_the_digest`, desktop 1440×900, light), the same instance as steps 1–7.

**User story:** Looking back on a week, I switch **Calendar time** on in Settings → Period digest and see how many scheduled hours went to each category (health, meetings, home …) and what share of the working day each took, so I can tell why the critical tasks of that week were put off; the same numbers ride along in **Copy for AI** and the summary.

**Steps → expected**

1. History's digest with the section off (the default): no *Calendar time* block, `/api/digest` has no `calendar` key, and the calendar is not fetched for it.
2. Settings → Period digest → switch **Calendar time** on → back on History the digest line ends *at least 7h 30m scheduled* and a **Calendar time** block lists *Health 6h · 0% of the working day*, *Home 1h · 0% of the working day*, *Meetings 30m · 1% of the working day* (the rules are in the instance's `config.json`: `gym` → Health, `standup` and `1:1` → Meetings, the feed's own *Errands* category → Home).
3. Under the rows: *Outside the working day (Mon–Fri 09:00–17:30): 7h*, *2 all-day events, with no hours counted.*, *Counted up to Mon 7 Sep 09:00.* (the pinned clock: the Monday meetings are still to come) and *Not counted: 1 recurring event could not be expanded. These hours are a minimum.*
4. No event title appears on the card or in the copied Markdown, only the rules' category names.
5. A calendar that cannot be read reads *calendar unknown* with the reason (unit and API: refused address, blank address); never 0 hours.

**Screenshots (desktop 1440×900, synthetic seed and feed)**

| Step | Shot |
| --- | --- |
| 2–3 the digest with Calendar time on (light) | [story-28-calendar-6-desktop](../screenshots/story-28-calendar-6-desktop.png) |

**Agent walk:** a scripted Chromium walk over a disposable instance on the synthetic seed and the fake feed, with the section already on in its config: desktop 1440×900 light and phone 390×844 dark both showed the block with the same rows and notes, no page error and no horizontal overflow at 390 px; read back from the page text and the phone screenshot.

**Result:** verified in the browser (e2e desktop light; agent walk on phone dark) and by unit and API tests, 2026-12-06. **Not verified:** a real calendar with the owner's own recurring meetings (nothing in this repo reads one); a real phone.
