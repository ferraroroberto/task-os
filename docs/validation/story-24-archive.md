# Story 24 — the Archive tab: run the batch, read the report, fix what is wrong (#159)

**Story.** "I finished my mails, I press **Archive**, I read what went where, I fix the one or two that are wrong, and I never file a mail by hand again." The mail that needs *me* is already an Inbox task (capture, #98); everything else is filed in one run through email-archiver (#157) with the local model picking the folder (#158), and this screen is where that run is read and corrected.

This record also carries the on-screen half of **story 21** (capture into the Inbox). The e2e suite is capped at one story test per step, so when the Archive tab landed the capture walk was folded in here rather than kept as a file of its own — the two halves read the same archiver index and now share one disposable instance. Story 21's own record stays as the 2026-09-07 evidence; everything it proved that is not on screen stayed at unit level.

## Steps and expected

| # | Step | Expected |
| --- | --- | --- |
| 1 | Settings → *Capture into Inbox*, press **Check now** | the card reads `checked` and *2 flagged · 2 new*; nothing was written to the archiver's file |
| 2 | Planner → open a captured task | it is an Inbox task created by `email-archiver`, carrying the `.msg` chip whose href is the per-PC `taskos://open?ref=…` link |
| 3 | Open the **Archive** tab before any run | `ready`, the ranking model named, the *first N mails* bound empty (= the whole Inbox), *Last run: never*, and an empty state saying so — never a blank pane |
| 4 | Press **Archive Inbox now** | the button disables and reads *Archiving…*; a second run is refused with 409 `archive_in_flight` — one Outlook, one run at a time |
| 5 | The run finishes | the head counts `7 mail(s) · 3 filed · 3 need you · 1 failed`, a toast says the same, and the report draws one row per mail with destination (last three path components, full path on hover), the `.msg` as an opener chip, confidence, the reason and the state |
| 6 | Look at what each row offers | `archived` → *Move to…* + *Revert*, **no Accept** (a filed mail is finished, not reviewed — the API answers 409); `needs_review` → *Accept* + *File it…*; `failed` with files → all of those plus **Retry** (#174), the only row that offers it; `reverted` → nothing, and the row says *back in the Inbox* |
| 7 | Open the `needs_review` row's **File it…** | the candidates the run already ranked are listed with their scores (no re-plan — they are stored on the row), *Other folder…* offers the same index picker the drawer uses, and there is one optional hint field |
| 8 | Type a hint and press a candidate | the vendored confirm names the mail and the folder; on confirm the row becomes *moved by you*, its reason reads *filed here by hand from the Inbox*, and the archiver was asked to **file** it — no undo leg, because nothing was on disk |
| 9 | **Accept** the failed row | `decided_at` is stamped, no file moves, and the *Accept all N that need you* bar disappears once nothing is left. Seeing it is not finishing it: the mail is still in the Inbox, so *Retry* stays offered and the error text stays on screen (#174) |
| 10 | **Revert** the filed row | the confirm warns the file is deleted, not binned; on confirm the archiver is sent exactly that mail's files, the row becomes `reverted` and its files empty |
| 11 | Planner | the Inbox header carries *N mail(s) need you* pointing at the tab — the count the **run** recorded, never a guess about what is still in Outlook |
| 12 | Command palette → *Go to Archive* | lands on the tab, like every other destination |
| 13 | Phone (390×844) | six entries in the bottom pill; the report degrades to one card per mail with the actions behind each row's *Review* |
| 14 | An install without the archiver | the head says *not configured* with the reason, the button and the bound are disabled, and the report area says the same — never a dead press |
| 15 | Settings → *Batch email archiving* (#167) | one card among the others: header word `on`, then *Archiver* `ready` + the checkout, *Model* + batch size + remembered corrections, *Threshold* + the candidate count, *Last run* with the same counts the tab's head shows, and *Report* → **Open the Archive tab**, which lands on it |
| 16b | The `failed` row's **Retry**, on the phone (#174) | its review menu offers *Review* · *Move to…* · *Retry* · *Revert* in the one `.archive-action` shape (no *Accept*: it was seen on the desktop leg); one tap re-sends the same decision — same message, same folder, same naming form — the row becomes `filed`, the error text goes, the file and the sequence it already had are kept and no new file is written |
| 16 | Press **Run now** on that card | a run starts over the whole Inbox, the header word becomes `running` and the button goes out; a press that arrives while one is going gets the API's own *one Outlook, one run at a time* as a toast, not a console error; the card polls itself back out of `running` when the run lands |

## Proof

- **Screenshots:** [1](../screenshots/story-24-archive-1-desktop.png) (Capture card after *Check now*) · [2](../screenshots/story-24-archive-2-desktop.png) (the captured task's `.msg` chip in the drawer) · [3](../screenshots/story-24-archive-3-desktop.png) (Archive tab, nothing run yet) · [4](../screenshots/story-24-archive-4-desktop.png) (the report: filed · needs you · failed) · [5](../screenshots/story-24-archive-5-desktop.png) (filing a needs-you mail — candidates, other folder, hint typed) · [6](../screenshots/story-24-archive-6-desktop.png) (dark, after the review round: reverted · moved by you · failed-and-seen) · [7](../screenshots/story-24-archive-7-phone.png) (the report as cards) · [8](../screenshots/story-24-archive-8-phone.png) (one card's review menu, dark) · [9 desktop](../screenshots/story-24-archive-9-desktop.png) (Settings' *Batch email archiving* card after the run) · [9 phone](../screenshots/story-24-archive-9-phone.png) (the same card at 390, dark, full page) · [10 phone](../screenshots/story-24-archive-10-phone.png) (**Retry** in the failed row's review menu, dark, #174).
- **E2e:** `tests/e2e/test_story_24_archive.py` — one disposable instance over the synthetic archiver index (`tests/fixtures/emails_fixture.py`) **and** the fake archive service (`tests/fixtures/archiver_fake.build_fake_archiver`: a real loopback HTTP server answering folder-explorer's v1 archive routes from canned documents, so the request bodies, the envelope parse, the outcomes and the client timeout all run for real, with no Outlook anywhere). `archive.enabled` is true only in that instance's temp config; `tests/archive/test_archive_api.py::test_the_sample_config_never_arms_the_real_archiver` keeps the committed sample off, so a fresh clone, a worktree and the gate itself can never drive this machine's Outlook.
- **Unit/API:** `tests/archive/` — the run state machine, the two-layer folder decision, the correction memory, the four classified failures, and (new for #159) `test_move_files_a_needs_review_mail_that_was_never_archived` and `test_move_refuses_a_reverted_mail_and_names_why`. `tests/test_capture.py` + `tests/api/webapp/test_api.py` keep story 21's off-screen half: the re-run that creates nothing, the un-flagged mail whose task stays, the folded `.msg` ref as `external_id`, the WhatsApp replay, and the *not configured* reason a pre-flag archiver produces.

## One backend rule this step had to add

`POST /api/archive/items/{id}/move` refused a `needs_review` mail before this step: it always reverted first, and `_require_revertible` rejects a row with nothing on disk. But *filing the mail the ranking would not decide* is the commonest thing anyone does on this screen, so the acceptance criterion could not be met from the UI alone. `move` now skips the undo leg for a row that was never filed (`_require_movable`), the "already filed in that folder" guard applies only to a row that really is filed there — otherwise accepting the model's own low-confidence pick would have been refused — and the recorded reason distinguishes *filed here by hand from the Inbox* from *moved here by hand from ‹folder›*, so the log never claims a filing that did not happen.

## Live walk — the real archiver, a real Outlook (2026-09-09)

Walked in visible Chrome on the live `:8448` instance (build `1d0e1fd`) against the real email-archiver checkout and a real Outlook, bounded to **one mail**.

- **Before.** The tab opened on the previous run (`reverted`, *back in the Inbox* in place of any action), the head reading *ready · model `claude_haiku` · batches of 8 · 20 corrections remembered*.
- **Run.** *first `1` mails* → *Archive Inbox now*. The button disabled and read *Archiving…*, the progress line showed the counters at zero and the report area said *The run has started — mails appear as they are decided*. It finished on its own in about 25 s, one mail `filed` at **95%** confidence with the model's own one-line reason, and the run recorded *model agreed with the suggester on 0%* — the model picked candidate #2, not the archiver's top one.
- **A second run while that one was going** answered `409 archive_in_flight` with its own sentence.
- **Accept was deliberately not offered** on that row, and the API agrees: `POST …/accept` on it answers `409 archive_bad_state` — *"archive item 6 is archived, which needs no review"*. A filed mail is finished, not reviewed; the screen draws no control the API would refuse.
- **Move with a hint.** *Move to…* opened a full-width panel under the row listing the candidates the run had ranked and discarded, each with its score, the folder the mail was actually filed in correctly absent. A hint was typed and the discarded top candidate pressed; the confirm named the mail, the destination and the hint, and after it the row read *moved by you*, with the new `.msg` chip, a blank confidence (a human pick has none) and the reason *moved here by hand from ‹the previous folder›*. An `archive_corrections` row was written carrying the hint.
- **Revert.** *Revert* on the same row, with its warning that the file is deleted rather than binned. The row became `reverted`, its files empty, the actions cell read *back in the Inbox*, and **both** `.msg` files — the one the run wrote and the one the move wrote — were gone from disk.
- **Not walked, deliberately:** archiving a whole Inbox in one press, and any run touching more than one real mail. The Planner's *N mail(s) need you* link could not be seen live either, because this run left nothing undecided; it is covered by the e2e story. See the owner's checklist in `docs/operations/validation.md`.

The exact counts, folder names and subjects of the live walk are **not** recorded here: this repo is public and every folder and subject in a real run is personal. What is on screen above is the synthetic fixture only.

## Result

Verified: e2e on the disposable instance (desktop light + dark and phone light + dark), unit and API, plus the live headed walk above.

## Deliberate limits

- No scheduling, no tray entry, no Stream Deck button — the run is a press, on purpose, until the manual flow is trusted (out of scope in #159).
- The tab never edits a file name or the archive tree: the archiver owns both.
- *N mail(s) need you* on the Planner reports what the **last run** recorded. How many mails are sitting in Outlook right now is not knowable without running a plan, and the screen does not pretend otherwise.
- A run's counters are frozen when it closes, so reviewing rows afterwards does not rewrite them — the run is a record of what happened, not a live tally.

## Capture fix — 2026-09-09 (#166): the report shots no longer photograph the toast clock

`scripts/shot_determinism.py` caught `story-24-archive-6-desktop.png` moving by **74974 px, worst channel delta 225** between two runs of one commit. The diff is the toast stack: the run's own *Archive run done · 3 mail(s) · 1 filed · 1 need you · 1 failed* toast is the longest line in it, and whether it is still there when the shutter opens depends on how long the run took to reach the shot — its 4.5 s `setTimeout` is wall clock, which `TASKOS_CLOCK` does not pin. When it survives, the stack is wider and every toast under it sits lower; when it has gone, the whole panel reflows. Shots 4, 5 and 6 all sit inside that window, so all three now call `dismiss_toasts(page)` first — the toasts were never the proof here, the report table is. The gallery images for those three no longer carry a toast stack.

## Settings card — 2026-09-09 (#167): the archiver joins the other services

Every service this install drives had a Settings card except the one that moves mail. `#archiveCard` now sits between *Capture into Inbox* and *Voice quick-add* — the order the flow runs in — reading the very `archive` block the tab's head reads, so there is no second source of truth and no new endpoint. Steps 15 and 16 above are walked inside this same story test, on the same instance: a second story test would have needed a second fake archiver, and the suite is capped at one per step (16 tests across 13 files, unchanged).

Two things are worth writing down. **The header word reports `agreement`, not an accept rate.** The status block carries no accepted/decided ratio and the card does not invent one: `NN% agreed` is the share of the run's picks that matched the archiver's own top candidate, which is what `archive_runs.agreement` actually measures. **The card polls itself while a run is in flight** (2 s, and the chain exists only while `running` is true, so it ends with the run) — the alternative was a card that says `running` until someone changes tab, which is a stale reading presented as a current one. The 409 leg is proven by re-enabling the button from the page and pressing it: the disabled button is the UI's answer, but the card's reading is up to one poll old, so a run started on another device makes that press genuinely reachable — and it comes back as the API's own sentence in a toast.

The desktop shot is the card after the story's run; the phone shot is full page, as story 09's Settings shot is, because the pane is taller than 844 px and the floating pill sits over its last rows.

## Phone UX pass — 2026-09-09 (#168): the tab is drawn for 390 px

First real use on a phone; the owner's point-by-point list and everything it changed are in [UX round 9](ux-round-9.md). What matters for this story record is what its **walk** now covers, because the tab's phone rendering stopped being "the desktop report as cards" and became a drawing of its own.

The run this story drives grows two more `needs_review` mails — one accepted on the desktop leg, one left open — so both new states are on screen and the count can be checked against the rows on either side of a review. That is what the phone leg now asserts, in geometry rather than by eye: the head on one line (the run button and the bound sharing a `y`), the three status readings at one line each, the picker's right edge on the bar's right edge, a full-width *Accept all (N)* whose N equals the rows still offering *Accept*, one tag / height / font size across every action in an open review menu, and the *File it…* panel's two-line candidates, equal-height full-width controls and 44 px targets. Shot 8 is captured with the panel deliberately scrolled to the middle of the viewport and **checked it got there**, clear of the floating pill (rule 3).

One thing the state change is worth spelling out: a `needs_review` row that has been accepted keeps that status in the database — the mail really is still sitting in the Inbox — but the screen stops offering *Accept* and *File it…* on it and reads **reviewed**. Nothing is lost: the mail is still in the Inbox and the next run owns it. What is gained is that the bulk button's count and the rows can no longer disagree, which is the bug the owner reported.

**2026-09-10 (#173):** a `.msg` chip longer than the card widened the row and the pane scrolled sideways on the phone's first whole-Inbox run — `min-width: 0` on the chip row lets each chip ellipsize at the card's own edge instead, and the phone label drops the archiver's `NNN - ` / `YYYY-MM-DD - NNN - ` prefix (full name stays in the chip's title; the desktop table is unchanged). A 92-character fixture `.msg` name with three attachments reproduces the overflow and stays clean after the fix. Live walk on the real install's run #4 (13 real mails, several with long names) at 390 px confirmed no horizontal scroll on any card, read-only.

## Finishing a refused move — 2026-09-10 (#174): the loop closes

The first whole-Inbox run (#4, 13 real mails) produced the two states this story
had never had to answer for. A mail whose `.msg` `apply` wrote **before** Outlook
refused the move stayed `failed` with its files on disk, offering only *Revert* —
and because its file is in the archiver's index, every later `plan` reports it
`already_archived`, so no run would ever pick it up again. It could not leave the
Inbox at all except by hand.

email-archiver#59 made `apply` safe to repeat, and this story now walks both
halves of the answer on the same instance:

- **The run finishes what is already on disk.** A `plan` mail carrying
  `already_archived` **and** `in_inbox: true` goes through `apply` with the folder
  its file lives in, instead of being recorded as done. The fake archiver answers
  it exactly as the real one does — `reused: true`, the existing file handed back,
  an **empty** `sequence_number`, because nothing was written — and the row reads
  *finished a mail already on disk*, with no rank, no confidence and no new file.
  `in_inbox` is additive, so a plan that does not state it (an older archiver) or
  states it false keeps the old no-op; both are unit-tested.
- **A refused move is one tap from done.** *Retry* re-sends the **same** decision
  — same message, same folder, same naming form, nothing re-ranked — and the row
  becomes `archived` keeping the files and the sequence number the first attempt
  allocated. There is deliberately no confirmation: it deletes nothing and it only
  ever completes the filing the run already decided on, which is what the row's
  own error text asks for. A second refusal keeps the row `failed` with the
  archiver's **newer** message, which is the one that says whether restarting
  Outlook is what is left to try.

*Retry* is drawn on exactly one shape — `failed`, with files, with a folder —
because anywhere else re-sending a decision would file a mail twice; the service
refuses every other row with `409 archive_bad_state` before a child is spawned at
all, and the screen draws no control the API would refuse. It is **not** gated on
`decided_at`: accepting a `failed` row says "I have seen this", which does not take
the mail out of the Inbox.

The desktop leg shoots the *Retry* button in the run's own report (shot 4) and the
phone leg opens the failed card's review menu, checks the four buttons share one
tag, height, font size and padding, shoots it (shot 10) and taps it — so the
gesture is proven on the rendering it was reported from. The suite did not grow:
16 tests across 13 files, one story test per step.

**2026-09-10 (#176):** the archiver now re-sequences a folder after the two verbs that leave it ragged, and task-os heals every path it stores from the map it returns — `archive_items.files_json` (including the same document's own `files`, which name the mail as it was *written*, before the renumber), the `links(kind=email)` ref and the captured task's `external_id`; unit-proven end to end against the fake archiver (heal on apply, on revert and on the per-mail-failure paths, the flag off, an absent map, a refused folder, and the saved-map script with its dry run). Walked live on the real install: the archiver's out-of-band heal map for the two folders run #4 disturbed was dry-run first (70 renamed files → 7 archive items, 0 links, 0 captured tasks — the same counts the real run then wrote), and afterwards every archive item's files exist on disk (0 missing across all 19, items 14/15/17 among them) and all 8 email refs still resolve to a real file. No mail was archived, moved, reverted or retried in this walk — a database repair only.

**2026-09-10 (#178):** a row whose file-chip stack wrapped onto a second line used to read as every other cell having drifted to the top of the row — `.archive-table td` and `.archive-row-actions` now centre instead of top-aligning, so a tall chip cell is flanked by centred text and buttons. The chip stack caps at four on the desktop table with a *+N more* chip that expands the rest in place (the phone card is unaffected — it already wraps each chip to its own line, #173). The fixture's long-name mail gained a fourth attachment — five files — and the story now asserts the cap, the expand, and the centring itself. Walked live on run #4 (13 real mails, several with attachment chips): light theme matched the story's own screenshots; dark theme was confirmed by computed style after the browser tool's screenshot capture repeatedly returned a stale frame for this table in dark mode on this walk — a capture-tooling artifact, not an app defect.

**2026-10-05 (#350, #339 J-10):** on the desktop the review levels moved behind each row's **⋮** (the vendored row menu: *Accept* · *Move to… / File it…* · *Retry* · *Revert*, Revert last behind its divider), and the table is no longer an ARIA grid (#341's cell walk, `gridnav.js`, is gone with it). A row shows one file chip and folds the rest behind *+N more* (the cap was four, #178), so at rest it carries its chip, *+N more* and the ⋮: the action-row budget, asserted in the e2e as the design review counts it. The phone cards are unchanged. Re-walked by the e2e suite; shots re-baselined.

**2026-10-11 (#397):** the tab and the Settings card merged into one Settings → *Email archiving* sheet (the report spans the window on desktop), the row carries the run's word and the Settings header the mails that need you.

**2026-10-11 (#396):** the Planner's Inbox column no longer carries the *N mail(s) need you* pointer (the mail tools left the task columns). Step 9 reads the same count where the tab is reached: the palette's *Go to Archive* hint says *3 mail(s) from the last run need you*.

**2026-10-14 (#422, fleet-config#1420):** every visible row verb is a plain, unpainted icon-button. On the phone card *Review* / *Details*, *Accept*, *Move to… / File it…* and *Retry* are glyph-only `.icon-button action-row-verb archive-action` controls in a track-less `.icon-button-group`, each keeping its word as `aria-label` and tooltip; *Revert* (it deletes the file) is never visible on the card: it is the one item of the card's ⋮, behind the same confirm. The e2e phone leg now asserts the labels and tooltips, that nothing is filled or outlined at rest (computed background and border of every verb, the open *Review* included), the 44px targets, and that Revert is only reachable through the kebab as its last item. Task rows: the *Move* verb is the vendored `.action-row-verb` with the local un-painting override gone; story 05 asserts it stays transparent and borderless and the Today and Planner shots did not move. Shots 7, 8 and 10 re-baselined. Gate green.

**2026-10-15 (#427):** at 390 px the sheet's five status readings were `nowrap` with an ellipsis, so the *Last run* line cut its tail and the failure count (design review LAYOUT-09: the archive screens measured 1 before, 0 after); they now wrap like every other Settings sheet's readings. Step 10a asserts it in geometry (no reading's `scrollWidth` exceeds its box, none computes `text-overflow: ellipsis`); seen red against the old CSS before it went green. 3 phone shots re-baselined (7, 8, 10), the rest of the gallery unmoved. Live headed walk of the real install: **not verified** (the disposable instance is the only place this was seen).

## The archiver as a service, not a subprocess (2026-11-10)

Archiving calls folder-explorer's v1 archive API (`/api/v1/archive/{plan,apply,revert,index}` at `search.folder_explorer_url`) instead of spawning its CLI in a checkout. **Walked against the fake archive service only** (`tests/fixtures/archiver_fake.py`, a loopback HTTP server); never against a real mailbox or a real Outlook, so the live path is **not verified**.

- **Steps.** Story 24 as above, unchanged: run, report, move, retry, revert, accept, on the desktop and the phone. The Email archiving sheet's former *Location* row (a checkout path) is now *Service* (the folder-explorer address).
- **Expected.** The same rows and states as before; folder-explorer down, slow, busy, not on this PC, answering a page that is not JSON or another schema version each fail the run or the row action under their own code (`tests/archive/test_archive_service.py`), and an `apply` with no readable answer leaves its rows `failed`, never filed.
- **Result.** `tests/archive` (unit/API) and `tests/e2e/test_story_24_archive.py` pass; screenshots 1, 3, 6, 7, 8, 9 and 10 re-baselined (the Service row, the card text, and Search reading *indexed* now that the instance names a folder-explorer address).
