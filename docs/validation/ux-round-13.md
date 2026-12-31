# UX round 13 — every field in a row is borderless (#1200)

**Story.** Outside the drawer too, a field in a row has no box: the label is on the left, the value muted on the right, and hover, press and keyboard focus fill the whole row.

**Steps and expected.**

1. Quick add: Project, Owner, Due, Starts, Status, Link, Link label and Folder are rows of one group; the description, free text outside any row, keeps its box.
2. Filters & sort: each dropdown is a row ending in a chevron, and a tap on its name opens a multi-pick.
3. Time: the entry editor and the other Time dialogs are groups of rows; a number out of range shows its reason under the row.
4. Settings: Row actions, Conversations, You are, Folder and sync, Email archiving and Set password show borderless rows.
5. Email archiving report: "file it elsewhere" holds a Folder row and a Why row.

**Walk.** The existing e2e stories (quick add, filters, archive, shared folder, Time) with their screenshots re-baselined, plus an agent walk on a disposable seeded instance at 390×844 dark and 1440×900 light that opened the time entry dialog, the filter sheet and the settings sheets and measured every field in a row: no border or shadow, none under 44px, no page error.

**Result.** Verified on 2026-12-31 in Chromium. **Not verified:** a real phone (the native date picker a tap on a date row opens), and the restart sheet's picker row, which this app never draws (one restart target).
