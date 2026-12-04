# Story 37 — Where did my energy go (#971)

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
