# Task workflow

## Start dates

A task can carry a **start date** (`starts`) — the day it starts mattering. Until then it is **deferred**: absent from the working views (Planner, Today, `tasks ls`), present everywhere that claims to show everything (the Planner under the `deferred` filter pill, search, `tasks show`, `tasks ls --status all`), and back on its own on the day it starts. "Renew car insurance, due 15 Oct, nothing to do before 1 Oct" is created asleep and simply appears on 1 Oct.

Deferred is a **visible state, never a silent absence**. Wherever a sleeping task still shows it wears a quiet `starts 5 Sep` marker on its meta line, and the filter sheet's status list carries a **`deferred`** entry that lists exactly those tasks. That entry is a *modifier*, not a status: it flips the list from awake to sleeping and intersects with any real statuses ticked beside it, so `?status=deferred` is the sleeping open tasks and `?status=deferred,todo` the sleeping ones that are `todo`. Like every filter, the state is the URL.

**A list never writes the start date.** Every date change reached from a row — the ⋯ menu's *Move…*, a swipe, the `D` / `T` / `W` keys, Select mode's Move and the desktop row's Move button — moves the **due** date, so the task stays on the Planner in its new place: *Today · Tomorrow · This Fri · Weekend · Next week · Next Mon · Month end · Pick… · No date*. One tap sets `due` (on a touch screen a date from *Pick…* in the sheet is set by **Set date**: the phone's picker reports a value while it is still open, so the value alone does not close the sheet), a toast names where it went (`Due Sat 5 Sep`) with an **Undo** that puts the old value back. There is no snooze action: a task that fell asleep from a list would vanish from the working views, which is the surprise this avoids. A swipe or menu entry saved on a device under the old snooze names follows to its due twin (*Move…*, *Due tomorrow*, *Due next week*). The start date is a deliberate edit: the drawer edits **Starts** under More fields, quick-add takes both off one line — `renew insurance due oct 15 starts oct 1` (a bare trailing date is still the *due* date; a start date says `starts`) — and `tasks starts` sets it from the CLI. **A start date never strands a task:** when the new start day is after the task's due date, the due date moves to the same day (Undo restores both) — so the task reappears on its due day instead of coming back overdue; a later due date, a task with no due date, and any request that names `due` itself are left exactly as sent. The rule lives in `update_task`, so the Planner, Today, the bulk bar, the CLI and the drawer all follow it.

Everywhere a date is typed it is the one vocabulary from `src/core/dates.py` — `tomorrow`, `fri`, `next friday`, `this weekend`, `end of month`, `in 2 weeks`, `oct 15`, `2026-10-01`, `none` to clear — resolved server-side, so the UI, the CLI, quick-add and the markdown mirror cannot disagree.

**Recurrence:** the drawer's **Repeat** field is a cadence — `daily · weekly · monthly · quarterly · yearly` — then an **Every** count for how many of that cadence to wait (empty or 1 is every one), and, for weekly and monthly, an **On** picker for the fixed day it lands on:

| Cadence | On | Stored as | Means |
|---|---|---|---|
| weekly | every Friday | `fri` | that weekday, every week |
| weekly | weekday (Mon–Fri) | `mon,tue,wed,thu,fri` | any of those days |
| monthly | the 15th | `day-15` | the 15th, clamped to the end of a shorter month |
| monthly | the first Sunday · the last Friday | `1-sun` · `last-fri` | the nth (1–4) or last such weekday |
| daily / quarterly / yearly | — | `null` | a plain offset from the due date |

**Every N** composes with any cadence, anchored or not — *every 3 days*, *every 2 quarters*, *every 2 months on the 15th*, *every 7 weeks on Saturday* — and is stored beside the cadence in `recurrence_interval` (`null` = every one). An anchored interval takes its rhythm from the **due date**: that due's week (Monday-first) or month counts, and so does every Nth one after it. The roll lands on the anchored day in the next qualifying week or month, so completing early, on the day or weeks late never shifts the rhythm, and editing the due by hand deliberately re-sets it. A due that is not on the anchored day settles onto it within its own week first (as without an interval), and steps whole intervals from there. Clearing Repeat clears the interval; switching cadence keeps it.

Completing a recurring task rolls its `due` to the **first occurrence after both the completed due and today**. So a weekly review anchored on Friday, ticked on a Monday, lands on the coming Friday rather than the next Monday — and a task three weeks overdue catches up into the future instead of rolling onto another overdue date. An anchor never retroactively moves the due you already have; the next roll settles onto it. Changing the cadence to one that cannot carry the anchor clears it (with its own activity row).

The roll **leaves `starts` untouched**. A start date is an absolute one-time gate, not a cadence: it always eventually arrives, so a snoozed recurring task wakes on its start day and rolls normally from then on. (Advancing it with the due would make the gate chase the task forever.)

From the terminal:

```powershell
tasks add "Book boiler service" --due "in 40 days" --starts "in 20 days"
tasks ls --deferred        # exactly the sleeping tasks
tasks starts 7 "next week" # snooze; `none` clears it
tasks add "Treat clothes against moths" --due sat --recurrence weekly --recurrence-anchor sat --recurrence-interval 7
```

## Blocked-by dependencies

A task can name another task as its **blocker** — "Order tiles" can't happen until "Confirm measurements" is done. While any blocker is still open, the dependent is **blocked**: absent from the working views (Planner, Today, `tasks ls`) exactly like a deferred task, present everywhere that claims to show everything (the Planner under the `blocked` filter pill, search, `tasks show`, `tasks ls --status all`) wearing a lock glyph and a **blocked by N** count, and back on its own the moment the last open blocker closes — a pure query, no event machinery. A closed blocker (done or cancelled) doesn't count: only an *open* one gates.

Blocked is its own edge graph (`task_blocks`), separate from the parent tree, so a blocker may sit anywhere — a sibling, a cousin project, unrelated entirely. Adding one is refused with a `cycle` (409) on a self-block or on anything that would make the two tasks wait on each other, the same guard shape as `move`'s parent-tree cycle check but walked over its own graph. Deleting a blocker task frees whatever it blocked and logs a `blocked_by` old→None row on the survivor, so the log says why it woke up.

**Blocked wins over deferred.** A task that is both asleep (`starts` in the future) and blocked shows the lock, not the clock — it's the harder gate, and there's only one marker's worth of room on the row.

The drawer's **Blocked by** section lists the open and closed blockers (click to navigate, a trash icon to remove) and a picker to add one that searches every open task. The filter sheet's status list carries a **`blocked`** entry (a modifier, not a status, exactly like `deferred`): `?status=blocked` is the locked tasks, `?status=blocked,todo` the locked ones that are `todo`.

```powershell
tasks block 12 --on 7      # 12 is now blocked by 7 — refused on a cycle
tasks ls --blocked         # exactly the blocked tasks
tasks unblock 12 7         # 7 is no longer a blocker of 12
```

The markdown mirror carries it as `blocked_by: [7, 9]` in the frontmatter — an inline list of task ids, diffed against the stored edges on import and applied add/remove through the same cycle-guard rejection path `parent` gets (a rejected edit becomes a `mirror_events` row, never a comment).

## Labels

A **label** is the owner's own tag for grouping tasks however they like: *weekly review*, *new project*, *waiting on others*. A task can carry several. Labels are independent of dates and status, which is the point: a due date stays a real follow-up date instead of doubling as "bring this up at the next review". A label never sets or clears a due date, and closing a task keeps its labels.

**Managing them** is Settings → **Labels** (`#settings/labels`): every label in the owner's order, with its colour dot and its open and closed task counts. Drag a label by its grip to reorder it (or use *Move up* / *Move down* in its ⋮); that order is the one every chip, the picker and the filter use. The ⋮ also holds:

- **Rename.** Renaming onto another label's name (ignoring case) asks to **merge** the two: the renamed label goes and its tasks get the other one.
- **Colour…** One of eight hues (blue, green, amber, red, purple, teal, pink, grey), drawn as a small dot before the name on a neutral chip. Each hue is a non-text mark held to at least 3:1 against the chip in its theme, and the dark theme has lighter twins. A new label takes the next hue in turn.
- **Clear from tasks…** Takes the label off its tasks and **keeps the label**, ready for the next round. This is the reset after a recurring review. The confirm names the count; when the label is on both open and closed tasks it offers **All · N** (the default) or **Closed only · N**, so the open ones can stay queued for next time.
- **Delete…** Removes the label from every task (the tasks stay as they are) and from the list.

Clear and Delete each end in a toast with **Undo**, which puts the label back on exactly the tasks it left (a deleted label is recreated with its name, colour and place).

**On a task**, the labels close the row's meta line as neutral chips, in label order, flush with the project pill: two then *+N* on a desktop row, one then *+N* on the phone. The drawer's **Labels** row lists them all and opens the **label picker**: a checklist with a filter field, each label's open-task count, and **Create “…”** for a typed name that matches none. It saves when it closes. The same picker is the row menu's **Labels…**, the key **`g`** (on a focused row, a selection or the open task) and the bulk bar's **Labels…**; over several tasks, a label only some of them carry starts *mixed* and is left alone unless pressed. Those three go through the row actions, so the change toasts with Undo. In quick-add, **`@name`** tags the new task (the longest label name after the `@` wins, ignoring case; `@weekly-review` works too). An `@` word that names no label shows as a red chip and nothing is created, the same as a parent that matches nothing.

**Filtering:** the Filters & sort sheet has a **Labels** row (once the install has a label): a dropdown that picks several labels, or **No label**. With two or more labels picked, **Match labels** chooses *Any of them* (the default) or *All of them*. Nothing picked means no label filter. The filter combines with every other one, counts on the filter button and rides the URL (`?labels=3,5&labelmatch=all`), so a labelled view is shareable.

Labels live on this install: they are not part of the [shared folder](../integrations/team-sync.md)'s sync.

### Preparing a review

Before a review of one label, its **prep** sorts the label's open tasks into a few temporary, named groups (**buckets**), orders them by hand and notes them, then walks through them one bucket at a time. The prep is notes *about* the tasks: it never changes a task, its label or its activity, and clearing it removes the prep only. A label has one prep; it lives on this install, like the label.

**Getting there.** A list filtered to exactly one label is that label's view, and its top strip shows **Prep** beside the filter button (from 521px up; on the phone the strip keeps its room for the filter field). Settings → Labels → ⋮ → **Prep board** opens it too. The address is `#prep/<label id>`; any tab press leaves.

**The board** (from 521px up) starts with a **session note** and *N of M placed*, then **Not sorted**: every open task carrying the label (deferred and blocked ones included) that is not placed yet. **Add bucket** adds a column with a name and the next colour in the label palette; each bucket has a **notes** box and a ⋮ with Rename, Colour…, Move left / Move right and Remove (its tasks go back to Not sorted). The columns pack onto further rows, four to a row at most, so every bucket is on one screen and nothing scrolls sideways. The note boxes are one line at rest and grow as you type. A mouse drags a card to its place; a tap (or Enter) picks a card up, and a tap on another card puts it before that one, or **Place here** at a column's foot puts it at the end.

**The run sheet** is the phone's rendering of the same prep: one ordered list under section headers. Tapping a task opens its prep note, **↑ / ↓** arrows (moving past a header changes the task's bucket) and **Move to…**. **Add section** adds a bucket.

**The walk-through** (**Walk through**, `#prep/<label id>/walk`) shows one bucket at a time: the bar of buckets with each one's covered count stays on screen, then the bucket's note and its tasks in order, each with a **covered** tick and its prep note. A task's title opens it in the task drawer, docked on the right on a wide screen. **Previous** and **Next** step through; the last step ends with **Clear this prep**, which confirms first.

A task that closes or loses the label drops out of the prep; if it comes back it lands where it was. A newly labelled task shows in Not sorted.

## Calendar beside Today

On the desktop, once `calendar.ics_url` is set, Today carries a slim **Calendar** lane beside the task list — today's events from your real calendar, read-only, so the day is read against the free time that actually exists. All-day events sit on a strip at the top; timed ones are listed with their local times, a meeting that runs past midnight says *ends tomorrow*. Nothing is ever written to the calendar. The phone skips the lane for now. Because Today is split in half on the desktop, the lane sits above the task stack instead of beside it. With no calendar configured there is no lane at all: the task column takes the full width and the setup hint lives in **Settings → Calendar**; a configured calendar that fails keeps the lane and says why.

Point `calendar.ics_url` at a private ICS address and restart. The feed is fetched through the vendored `safe_outbound` (public addresses only, every redirect hop re-checked; loopback only when the configured address itself is this PC) and read with the standard library: all-day and timed events, UTC / floating / `TZID` times (the feed's own `VTIMEZONE` first, so Outlook's Windows zone names work), cancelled events, `EXDATE`, `RDATE`, and a moved occurrence of a recurring meeting (it shows once, where it moved to). Recurring rules are expanded when they are daily or weekly (`INTERVAL`, `UNTIL`, `COUNT`, `BYDAY`); anything else — monthly, yearly, *the first Monday* — is **counted, never dropped**: the lane says *1 recurring event could not be checked* rather than implying a free afternoon.

**An empty lane never means a free day by accident.** *No events today* is drawn only after a good fetch; every failure is its own sentence with the reason and since when — *Calendar address refused* (not an http(s) address, an address — or a redirect from it — that names this PC, the LAN or a cloud metadata address, or a 4xx — revoked or mistyped), *Calendar unreachable* (no connection, a dropped one, a 5xx), *Calendar did not answer in time* (nothing complete within `timeout_seconds`) and *Calendar feed unreadable* (an answer that is not a calendar, like a sign-in page). A failure after a good fetch keeps that copy on screen, marked with the failure and *Showing the copy from 09:00*. The same state is in Settings → **Calendar** (with *Refresh now*) and `GET /api/status` → `calendar`.

**Today never waits on it.** A good copy is served for `refresh_minutes`; once it expires, Today answers at once with the copy marked *refreshing* while one background fetch replaces it. Only with nothing to show yet does a request wait for the fetch, and never longer than `timeout_seconds`.

## Keyboard triage

Every row action is one key, so a triage pass is keys instead of mouse trips. `Tab` moves between rows on the Planner, Today and the Search tab's task hits; the focused row is tinted, and after a change focus stays on it — or on whatever takes its place when the task leaves the view — so `e e e` walks a column.

| Key | On the focused row (or the whole ticked selection) |
| --- | --- |
| `E` | complete — a recurring task rolls to its next date, exactly as its row select's `complete` does |
| `1` `2` `3` | status inbox · todo · standby |
| `T` / `W` | due tomorrow / next week |
| `D` | the date menu — *tomorrow · this Friday · this weekend · next week · next Monday · end of month · today · pick a date · no date* |
| `P` | cycle priority none → low → medium → high; over a selection each task moves from **its own** value |
| `Z` | undo the last change |
| `?` | the shortcuts sheet |

With tasks ticked ([Select several tasks at once](views.md#views)) the same key applies to the set, and the ticks stay — keys come in runs (a status, then a due date, then a priority) over one picked set. The keys are inert wherever text is being typed and while the drawer, the palette or the quick-add dialog is open. The one exception is `E` with a task open in the drawer: there it opens that task's folder, the key folder-explorer uses for the same thing (a task with no folder says so in a toast).

**Undo** is a real write, not a client-side rollback: the inverse goes back through the API, so the reversal gets its own `new → old` activity row and survives a reload. It is single-level and lives exactly as long as its toast — over a selection it puts each task's own prior value back, one call per group of tasks that shared one. Completing a recurring task undoes to the *pre-roll* due date.

The same actions are listed in the command palette (`Ctrl+K` / `⌘K`), each showing its key — that is where a shortcut is discovered; `?` is the reference card.
