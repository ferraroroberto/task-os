# UX round 13 — the first tab is List

**Story.** The first tab is a filtered task list, so it is named List and carries a checkbox-list icon, on the tab, the header and the command palette.

## The rules on this surface

- **Name.** The tab, the header, the palette's *Go to List* and every sentence naming the tab say List. "Today" in the app now means the date. Internal ids and the `/api/today` route stay `today`, so links keep working.
- **Icon.** `i-checkbox-list`: two rows of ticked boxes. Select keeps `list-checks` (ticks with no boxes). Planner keeps its name and icon.

## Proof

- `test_story_01_open.py` and `test_story_32_time.py` hold the five tab names, `test_story_10_search.py` the palette command and the tab by its accessible name.
- Shots: [first run, desktop](../screenshots/story-01-open-2-desktop.png) · [list, phone](../screenshots/story-07-phone-1-phone.png).
- Not verified: a real phone.
