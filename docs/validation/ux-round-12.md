# UX round 12 — borderless rows in the task drawer

**Story.** Every field in the task drawer is one kind of row: the label left, the value right in the muted colour, no box. The whole row is the target. This is the dense edit surface of the fleet's row control; voice-transcriber's Settings is its settings surface.

## The rules on this surface

- **Where they live.** `styles/row-control.css`, tokens only and nothing named after this app, extends the vendored `settings-row`. The drawer declares itself with `data-row-surface="edit"` (`data-surface` already holds each surface's id in `docs/ux-surfaces.yaml`), which gives 44 px rows and no pencil.
- **Kinds of row.** Picker (chevron), number (*Every N weeks*), text (Due, Code, a link's two fields, the folder path, the issue references), date (Starts: a click or tap anywhere opens the calendar, the keyboard still types a date) and add (*+ Add child task* typed in place, *+ Add blocker* opening the task picker).
- **States.** Hover, press and keyboard focus fill the row with `--card-2`, with no ring. The group sits on the drawer's own surface inside a hairline, because the fill would not show on a `--card-2` ground. In dark the muted text steps toward the ink while its row is filled, to stay over 4.5:1.
- **Values end on one line**, whether a chevron, a clear button or nothing follows them. Each stacked link ends there too (the owner's change on the mock); the folder's `E` hint stands before its link.
- **A refused number** stays in place with its reason under the row, and nothing is saved.
- **Links** (folder, AI conversation, issue, web) are drawn as a link inside a comment: accent text, the glyph kept, no pill, underlined on hover. All of them, the comments' included, take `--accent-text`: the base accent passes on the drawer at rest and drops under 4.5:1 in dark on a filled row.
- **Exceptions.** The comment composer and the folder search keep their capsule, the title its underline, Status its segmented control, Send its fill.
- **Facts.** No read-only fact sits among the rows, so there is no Info group; the Activity log stays last.

## Proof

- `tests/e2e/test_story_04_triage.py` (`_row_control_steps.py`): no boxed field anywhere in the drawer, every value in the muted colour, hover and Tab focus fill the row with no ring, the date row opens the calendar, a child added with Enter, a drawer link equal to a comment link by computed style, a refused number.
- `test_story_07_phone.py` holds the one value line, `test_story_20_blocked_by.py` the blocker picker, `test_story_09_folders.py` the folder and link rows.
- Shots: [drawer, desktop](../screenshots/story-04-triage-3-desktop.png) · [drawer, phone](../screenshots/story-07-phone-4-phone.png) · [link editor, dark phone](../screenshots/story-09-folders-30-phone.png) · [blocker picker, dark](../screenshots/story-20-blocked-by-5-desktop.png).
- Not verified: a real phone (the native calendar over the Starts row on iOS).
