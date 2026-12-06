# Story 37 — Where did my energy go (#971, #972)

**Issue:** #971. **Tests:** `tests/tasks/test_digest.py` (each section on a seeded database: closed, added, comments and slips; changes per folder; tracked time; mail filed; plan vs reality with its tangents; an unreadable source reported as unknown; the empty window; the window cap; the endpoint) and the digest steps of the `walk_history` leg inside `tests/e2e/test_story_07_phone.py`, walked by `tests/e2e/_history_steps.py` (WebKit device emulation, 390×844, light then dark).

**User story:** On History I pick a period and press **Copy for AI**: a ready prompt and the period's data land on my clipboard in one tap, so any AI chat can tell me where my energy went, what came of it and whether I followed my plan.

**Steps → expected**

1. On the seeded instance, as the loopback owner, make two tasks, re-date and re-prioritise one, comment on it, close the other (the History leg's own writes).
2. Open **History** → above the kind chips, the **Period digest** card: **Last 7 days** pressed, **Last 30 days**, **Custom**; its line reads *1 closed · 2 added · … planned done · … tracked · … mails filed*, and **Copy for AI** is at least 44px tall.
3. Tap **Copy for AI** → the button flashes *Copied*; the clipboard holds the prompt (*Where did my energy go?*), then the Markdown with *## Plan vs reality*, *## Mail filed* and *### Closed (1)* listing the closed task.
4. In dark, tap **Custom** → a **From** and a **To** date, prefilled with the last seven days, and *Up to 92 days*; the digest is read again for that window.
5. A source that cannot be read is *unknown* in the line and the data, never 0 (unit: the archive table dropped; no time-tracker member behind the request).

**Screenshots (phone 390×844)**

| Step | Phone |
| --- | --- |
| 2 the digest card above the chips (light) | [story-07-phone-19-phone.png](../screenshots/story-07-phone-19-phone.png) |
| 4 a custom range (dark) | [story-07-phone-21-phone.png](../screenshots/story-07-phone-21-phone.png) |

**Agent walk:** a desktop Chromium walk (1440×900) on a disposable instance over the synthetic seed, with the clipboard permission granted: History shows the card above the chips, **Copy for AI** puts the prompt and the Markdown on the real system clipboard (read back through `navigator.clipboard.readText`), and **Last 30 days** re-reads a wider window.

**Result:** verified in the browser (e2e phone, light and dark, scripted walk; desktop Chromium walk with the real clipboard) and by unit tests. **Not verified:** a real phone's clipboard; pasting the result into an AI chat. **Date:** 2026-12-04.

## Summarize in the app (#972)

**Tests:** `tests/tasks/test_digest_summary.py` against a fake hub (the model is handed exactly the prompt and Markdown Copy for AI copies; unreachable; too slow; empty answer; cut off; AI off; feature switched off; bad window) and the History leg of `tests/e2e/test_story_23_ai_triage.py` (the AI-enabled instance; desktop 1440×900 and phone 390×844, light and dark). The AI-off instance of the `walk_history` leg shows no button.

**User story:** With the local AI set up, I press **Summarize** next to **Copy for AI** and read the period's summary in the app.

**Steps → expected**

1. Open **History** → the digest card shows **Summarize** beside **Copy for AI**.
2. Press **Summarize** → *Summarizing…*, then the answer below, under *Summary · <from> – <to>*.
3. Pick **Last 30 days** → the answer is gone; back to **Last 7 days** → it is there again.
4. AI off or not set up → no **Summarize**.
5. Hub unreachable → *Could not summarize: local AI hub unavailable*; too slow → *Could not summarize: local AI hub did not finish in time*.

**Screenshots (fake model)**

| Theme | Desktop 1440×900 | Phone 390×844 |
| --- | --- | --- |
| light | [story-37-digest-summary-1-desktop.png](../screenshots/story-37-digest-summary-1-desktop.png) | [story-37-digest-summary-3-phone.png](../screenshots/story-37-digest-summary-3-phone.png) |
| dark | [story-37-digest-summary-2-desktop.png](../screenshots/story-37-digest-summary-2-desktop.png) | [story-37-digest-summary-4-phone.png](../screenshots/story-37-digest-summary-4-phone.png) |

**Agent walk:** headless desktop Chromium on a disposable instance over the synthetic seed, against the real local hub with `claude_haiku`: the summary arrived in about 17 s, answered the prompt's four questions from the seeded data, and rendered with no page error. Pointed at a closed port, and then given a 0.3 s bound, the card named *unavailable* and *did not finish in time*.

**Result:** verified in the browser (e2e desktop + phone, light and dark; scripted walk against the real hub) and by unit tests. **Not verified:** a real phone; a headed walk. **Date:** 2026-12-04.

## Summarize on a local model (#975)

**Tests:** `tests/tasks/test_digest_summary.py` (with `ai.model` = `claude_haiku` the fake hub is asked for `gemma4_e4b` only and triage keeps `ai.model`; a configured `ai.summary_model` is the one asked; an empty one is warned about, refused by name and never sent anywhere) and the History leg of `tests/e2e/test_story_23_ai_triage.py` (the card names the summary's model). The four screenshots above carry that line.

**User story:** I press **Summarize** and the period is read by a model on my own machine, which the card names.

**Steps → expected**

1. Leave `ai.model` on its default, press **Summarize** → the hub is asked for `ai.summary_model`; under the answer, *Written by Gemma4 E4b*.
2. Set `ai.summary_model` to `""` → a startup warning; **Summarize** reads *Could not summarize: no ai.summary_model in config*.

**Agent walk:** headless desktop Chromium (1440×900) on a disposable instance over the synthetic seed plus three synthetic tasks, `ai.model` = `claude_haiku`, against the real local hub with `gemma4_e4b` loaded cold: the answer showed 20.3 s after the press (18.6 s in the hub call), named *Written by Gemma4 E4b*, with no page error. It answered the four questions with the right totals, but called all 11 planned tasks high priority, which they are not.

**Model choice, synthetic periods:** `gemma4_e4b` 9–24 s, and it accepted a digest with every list full (8.4k tokens). `agentic_heavy` 20–42 s with the GPU free and 121–274 s with its memory full, and its 8k context refused the full digest. The 4B `agentic_light` models misread the data or returned nothing.

**Result:** verified in the browser (e2e desktop + phone, light and dark; walk against the real hub) and by unit tests. **Not verified:** a real phone; a headed walk; a real, non-synthetic period. **Date:** 2026-12-04.

## Switching sections on and off (#978)

**Tests:** `tests/tasks/test_digest.py` (each section switched off in turn is absent from the data, the Markdown and the prompt while the others keep their own; tangents alone; no section; a section off by default needs an explicit `true`), `tests/tasks/test_digest_summary.py` (a section switched off through the endpoint never reaches the copied text or the summary prompt a fake hub receives; the choice is saved in the config; every section off asks the model nothing), the `walk_history` leg of `tests/e2e/test_story_07_phone.py` (phone: the Settings switch, the line and the copy) and the History leg of `tests/e2e/test_story_23_ai_triage.py` (desktop: two sections off, the held answer dropped, a new summary).

**User story:** I switch parts of the period digest off in Settings, and nothing of them is shown, copied or handed to a model.

**Steps → expected**

1. Open **Settings → Period digest** → **Tasks**, **Energy and time**, **Mail filed**, **Plan vs reality**, **Tangents**, all on.
2. Switch **Mail filed** off → *Mail filed is left out of the digest.* History's line has no mails; **Copy for AI** holds no mail data and no mention of mail.
3. With a summary on screen, switch **Energy and time** and **Mail filed** off → the old summary is gone; the line has neither; **Summarize** answers over what is left.
4. Switch every section off → *Every section is off. Turn one on in Settings → Period digest.*, both buttons disabled.
5. Switch them back on → the copy is identical to the one from before.

**Screenshots (synthetic seed, fake model)**

| Step | Screenshot |
| --- | --- |
| 2 the switches (phone, light) | [story-37-digest-sections-1-phone.png](../screenshots/story-37-digest-sections-1-phone.png) |
| 2 the digest without mail (phone, light) | [story-37-digest-sections-2-phone.png](../screenshots/story-37-digest-sections-2-phone.png) |
| 3 the switches (desktop, dark) | [story-37-digest-sections-3-desktop.png](../screenshots/story-37-digest-sections-3-desktop.png) |
| 3 the summary without them (desktop, dark) | [story-37-digest-sections-4-desktop.png](../screenshots/story-37-digest-sections-4-desktop.png) |

**Agent walk:** headless Chromium on a disposable instance over the synthetic seed plus synthetic changes and filed mail, desktop 1440×900 light and phone emulation 390×844 dark, against the real local hub with `gemma4_e4b`, reading the real clipboard: steps 1 to 5 as above, then tangents alone (*3 tangents*, one heading), with no page error. With every section on, the Markdown, prompt and data built from the same database are identical to those of the build without switches.

**WebKit:** a switch row is built once and updated in place, so Settings re-reading the list on open never swaps a row out under a tap (probed on WebKit: the row survives the re-read).

**Result:** verified in the browser (e2e desktop + phone; scripted walk with the real clipboard and the real hub) and by unit tests. **Not verified:** a real phone; a headed walk. **Date:** 2026-12-04.

## Summary reads priorities and answers only what is asked (#983)

**Tests:** `tests/tasks/test_digest_summary_input.py` (on a synthetic week of mixed priorities every task line carries that task's own priority and status; a planned task keeps the priority it was planned with; each plan heading states its high-priority count; the prompt forbids an introduction, coaching note or closing remark whichever sections are on; `***` and `---` render as a divider) and the History leg of `tests/e2e/test_story_23_ai_triage.py` (the fake model's `***` shows as a divider on the card).

**User story:** The summary says only what my data says about priorities, starts with its first answer, and shows no stray asterisks.

**Steps → expected**

1. Press **Summarize** over a period holding tasks of every priority → the answer starts with answer 1, with no note before it.
2. A divider in the answer → a line across the card, never literal asterisks.

**Agent walk:** against the real local hub with `gemma4_e4b`. A synthetic week of 11 planned tasks, 2 of them high: the previous prompt called four tasks high priority that were not, and one of two runs opened with a note; the new prompt did neither in five runs. Three real periods, previous against new, judged by counts and by sentence outlines that keep no task or folder names (nothing of them is committed): an unrequested note on two of three before, on none after; the divider on one before, none after; fewer priority claims that contradict the data (on one period, the stated number of high-priority untouched tasks matched its plan heading).

**Result:** the data and the rendering verified by tests and in the browser. **The model's own wording is not guaranteed:** on the real periods it still names a task as high priority that is not, now and then. **Not verified:** a real phone; a headed walk.

## Priority claims are checked against the data (#987)

**Tests:** `tests/tasks/test_digest_priority_claims.py` (each wording that ties a level to a title is reworded when the data disagrees; a true claim, a task planned as high and lowered since, a claim about another task in the same sentence, a negation and advice stay byte for byte; a claim naming no known task is kept and logged as unchecked) and `tests/tasks/test_digest_summary.py` (through the endpoint, a normal-priority task called high priority comes back as medium, logged by task id with no title). The endpoint test failed on the code before the check.

**User story:** The summary never calls a task I named normal priority "high priority".

**Steps → expected**

1. Press **Summarize** where the model calls a medium-priority task *high priority* → the card reads *medium priority*.
2. Where it calls two tasks high and only one is → the claim stays and the wrong one is named in brackets beside it.
3. Advice (*Make <task> a top priority*) and true claims → as the model wrote them.

**Agent walk:** headless Chromium (desktop 1440×900 and a 390×844 viewport) on a disposable instance with three made-up tasks, a fake model giving the wrong claims: steps 1 to 3 on the card, no page error. The same walk against the real local hub with `gemma4_e4b` made no priority claim, so nothing was changed. Eight runs of that model over a synthetic week of 11 planned tasks, 2 of them high, passed through the check unchanged: no claim it tied to a title was wrong.

**Result:** verified by tests and in the browser. **Limit:** only a claim tied to an exact title is checked. A shortened title, or a general sentence (*keep high-priority tasks from moving, as <task> was left untouched*), stays as written and is logged as unchecked. **Not verified:** a real phone; a headed walk; a real, non-synthetic period. **Date:** 2026-12-05.

## Mail filed outside task-os (#980)

**Tests:** `tests/tasks/test_digest_mail.py` (against a fake folder-explorer over loopback HTTP: its filed mail counted by folder across two pages; a mail task-os filed too counted once, by Message-ID and by path; folder-explorer down, in error, without the route, without `since`, or a window starting before `since` read *unknown*; the endpoint with no address and with the block switched off asks nothing and says `scope: own`) and the `walk_history` leg of `tests/e2e/test_story_07_phone.py` (an instance with no folder-explorer reads *0 mails filed through task-os*). The endpoint answered 0 for three filed mails, and 0 again with folder-explorer down, on the code before the fix.

**User story:** The digest counts the mail I filed, wherever on this PC I filed it from, and never calls a period it cannot see empty.

**Steps → expected**

1. File mail in folder-explorer, and one through task-os, then open **History** → the line reads the real total (*3 mails filed*), and **Copy for AI** lists it per folder.
2. Stop folder-explorer → *mail unknown*; the copied data says it did not answer.
3. Pick a period starting before folder-explorer's record → *mail unknown*, with the first recorded day in the data.
4. No folder-explorer set up → *N mails filed through task-os*.

**Agent walk:** headless Chromium on a disposable instance over the synthetic seed with a fake folder-explorer (desktop 1440×900 light, 390×844 viewport), reading the real clipboard: steps 1 to 3 as above (three mails, one of them also in task-os's own rows), with no page error.

**Result:** verified by tests and in the browser. Step 4 on screen is the e2e leg. **Not verified:** mail filed from a real Outlook into the real folder-explorer; a real phone; a headed walk. **Date:** 2026-12-06.

## Comments written in the period (#979)

**Tests:** `tests/tasks/test_digest.py` (comments seeded before, inside, on both edge days of and after the window, and by someone else: the count holds mine inside it only; each commented task with its count and the latest comment cut to 120 characters on one line; switched off, none of it is in the data, the Markdown or the prompt), `tests/tasks/test_digest_summary.py` (switched off through the endpoint, a comment's words reach neither the copied text nor the summary prompt a fake hub receives), the `walk_history` leg of `tests/e2e/test_story_07_phone.py` (phone: the count, the list and the copy) and the History leg of `tests/e2e/test_story_23_ai_triage.py` (desktop: the list under a summary).

**User story:** The comments I wrote in a period show in its digest, and go with the copy and the summary.

**Steps → expected**

1. Comment on a few tasks, then open **History** → the line reads *N comments*; under **Comments**, each commented task with its count and the start of its latest comment, the most commented first, five at most and then *and N more tasks*.
2. **Copy for AI** → the Markdown holds *## Comments written*, its total and one line per task.
3. Switch **Settings → Period digest → Comments** off → no count, no list, and the copy holds no comment words; the comments that were listed under **Tasks** before are gone with it. Back on, the copy is the same as before.
4. A period with no comment → *0 comments* and no list.

**Screenshots (synthetic seed)**

| Step | Screenshot |
| --- | --- |
| 1 the count and the list (phone, light) | [story-37-digest-sections-2-phone.png](../screenshots/story-37-digest-sections-2-phone.png) |
| 1 the same, a custom range (phone, dark) | [story-07-phone-21-phone.png](../screenshots/story-07-phone-21-phone.png) |
| 1 the list under a summary (desktop, dark) | [story-37-digest-summary-2-desktop.png](../screenshots/story-37-digest-summary-2-desktop.png) |
| 3 the switch (desktop, dark) | [story-37-digest-sections-3-desktop.png](../screenshots/story-37-digest-sections-3-desktop.png) |

**Agent walk:** headless Chromium on a disposable instance over the synthetic seed with ten synthetic comments on seven tasks, 1440×900 and a 390×844 viewport, light and dark, reading the real clipboard: steps 1 to 4 as above. A long title and an unbroken 200-character comment wrap without horizontal overflow, markup in a comment draws as text, no page error.

**Result:** verified by tests and in the browser. **Not verified:** a real phone; a headed walk; a summary of a period's comments by the real local model. **Date:** 2026-12-06.
