# Story 38 — Labels (#1020)

**Story.** Before a recurring review I want to mark the tasks to bring up, without bending their due dates into a grouping device. I make a *Weekly review* label in Settings → Labels, put it on the tasks from their drawer, filter Today down to it during the review, and afterwards clear it off every task in one go, keeping the label for next time. If I clear the wrong one, Undo puts it back.

## Steps and expected

| # | Step | Expected |
| --- | --- | --- |
| 1 | Settings → Labels on an install with no labels | An empty list with a line saying what a label is for, and **New label** |
| 2 | New label → *Weekly review*, then *Errands* | Both listed in that order with a colour dot each and *0 open · 0 closed*; the Settings row reads *2 labels* |
| 3 | The ⋮ on *Weekly review* | Rename, Colour…, Move down, Clear from tasks…, Delete… |
| 4 | Open "Repair fence" → the drawer's Labels row (*None*) → tick both → Done | The picker lists both with their dots; after Done the drawer row shows both chips, and the Today row shows them on its meta line, flush with the project pill |
| 5 | Filters & sort → Labels → tick *Weekly review* | The URL carries `labels=<id>`; Match labels stays hidden with one label ticked; Today narrows to exactly "Repair fence" |
| 6 | Settings → Labels → ⋮ → Clear from tasks… | The confirm reads *Clear “Weekly review”?* and its button *Clear from 1 task* |
| 7 | Clear, then the toast's Undo | The label stays with *0 open*, the sheet's own toast says *Removed “Weekly review” from 1 task*, and Undo brings back *1 open · 0 closed* |
| 8 | The phone, dark | The row shows the first label and *+1* on one meta line, with no sideways scroll |

## Proof

- Screenshots: [6](../screenshots/story-20-blocked-by-6-desktop.png) (Settings → Labels, two made) · [7](../screenshots/story-20-blocked-by-7-desktop.png) (the picker, both ticked) · [8](../screenshots/story-20-blocked-by-8-desktop.png) (Filters & sort, Labels ticked) · [9](../screenshots/story-20-blocked-by-9-desktop.png) (the Clear confirm) · [10](../screenshots/story-20-blocked-by-10-phone.png) (phone, dark, first label + *+1*).
- E2e: the labels leg of `tests/e2e/test_story_20_blocked_by.py` (`tests/e2e/_label_steps.py`), folded into story 20 because the suite is at its test budget. It tags `settings.labels`, `settings.label-menu`, `drawer.label-picker` and `confirm.dialog`.
- Unit: `tests/tasks/test_labels.py` (create and palette cycle, one activity row per change, independence from due and status, any / all / no-label filters and the tree, rename-merge, delete and clear with their Undo, reorder, cascade on task delete, quick-add `@name`, every route over HTTP) · `tests/unit/webapp/test_row_actions.py::test_labels_add_and_remove_per_task_and_undo_puts_each_set_back` · `tests/test_schema.py` (v23).

## Result

verified (e2e desktop light + phone dark, shots read back). A scripted browser walk on a disposable synthetic instance also covered paths the e2e leg does not: `g` on a focused row and its `z` Undo; the bulk bar's Labels… over two tasks, with its Undo toast; quick-add `@weekly review friday`, which landed both the label and the date, and an unknown `@nolabel` refused with nothing created; rename onto an existing name, which asked to merge and merged; Colour…; drag to reorder; and Delete with Undo restoring the label on its task. No console errors. **Not verified:** the real phone. Date: 2026-12-11.

**Deliberate limits (from the issue's decision log):** no review view yet (parked, to be designed with a calendar-style view); labels are not synced through the shared folder; no select-all in Select mode.

**2026-12-12 (#1033):** Settings → Labels stacks its helper line, card and **New label** one `--gap` (12px) apart, where the card touched the line above and sat 28px over the button. Each label row is now the shared action row: grip and dot lead it from outside the open target, which carries no per-app layout any more, so it measures 60px with equal space above and below the text. Asserted in the labels leg (`tests/e2e/_label_steps.py`, red before the fix at `[0, 28]`); walked on a disposable synthetic instance at 390×844 and 1440×900, light and dark, Chromium and WebKit, with drag to reorder and the row menu. Result: **verified**. **Not verified:** a real iPhone. The row already measured evenly padded in both engines before the change, so the uneven padding seen on the phone was not reproduced.
