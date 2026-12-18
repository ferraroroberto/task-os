# Story 39 — A label's prep board (#1082)

**Story.** Before a review session on one label I sort that label's tasks into a few temporary, named buckets, order them by hand and write prep notes, then walk through them one bucket at a time, opening a task in the usual drawer when I need its detail. When the session is over I clear the prep; the tasks and their label are untouched.

## Steps and expected

| # | Step | Expected |
| --- | --- | --- |
| 1 | Today filtered to one label (`?labels=<id>`) | **Prep** beside the filter button; it opens `#prep/<id>` with every open task carrying the label in **Not sorted** and *0 of N placed* |
| 2 | **Add bucket** four times | Four columns, each with a colour dot, a notes box and a ⋮; five columns in all pack onto two rows, nothing scrolls sideways |
| 3 | Drag a card into a bucket (mouse); tap another card, then **Place here** under another bucket | Both land where dropped; *2 of N placed*; the placement is stored |
| 4 | Type a session note and a bucket note, then leave the field | Both saved |
| 5 | A bucket's ⋮ | Rename, Colour…, Move left / Move right, Remove |
| 6 | **Walk through** (dark) | The bucket bar with *covered / total* per bucket, the first bucket's note and tasks; ticking *covered* moves its count to *1/1* |
| 7 | A task's title | The task drawer opens on the right, `#prep/<id>/walk/task/<task>`, the bucket bar still on screen to its left |
| 8 | Escape, the last bucket, **Clear this prep** → confirm | The board starts over with one column; the tasks still carry the label and none of them changed |
| 9 | The phone (`#prep/<id>`) with two sections | The run sheet: section headers, a tap opens a task's note, ↑ / ↓ and Move to…; ↓ on the last task of a section moves it into the next section |

## Proof

- Screenshots: [11](../screenshots/story-20-blocked-by-11-desktop.png) (the board, five columns packed onto two rows) · [12](../screenshots/story-20-blocked-by-12-desktop.png) (the walk-through, dark, with the drawer docked beside the bucket bar) · [13](../screenshots/story-20-blocked-by-13-phone.png) (the phone's run sheet, a task moved down into the next section).
- E2e: the prep leg of `tests/e2e/test_story_20_blocked_by.py` (`tests/e2e/_prep_steps.py`), folded into story 20 after its labels leg because the suite is at its test budget. It tags `prep.board`, `prep.bucket-menu` and `prep.walk`.
- Unit: `tests/tasks/test_prep.py` (an untouched prep, placement order and the placed count, removing a bucket, bucket edits and order, a task that closes or loses the label dropping out and coming back where it was, Clear leaving every task, label and activity row as it was, the label's delete taking its prep, every route over HTTP) · `tests/test_schema.py` (v25).

## Result

verified (e2e desktop light + dark and phone, shots read back; a scripted walk on a disposable synthetic instance at 1440×900 and 390×844 covered the same paths with no console errors). **Not verified:** a real phone, and a touch drag on a tablet (the tap-to-pick path is what a touch screen uses and is the one driven). Date: 2026-12-18.

**Deliberate limits (from the issue):** one prep per label, not shared, no change to any task field.
