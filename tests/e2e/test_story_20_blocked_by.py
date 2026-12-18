"""Story 20 — Blocked-by dependencies (issue #100) and labels (#1020).

    Board hides "Release v0.2" — it's blocked on "Write sensor driver" — while
    Search still finds it, wearing a lock and "blocked by 1" → open its
    drawer: the "Blocked by" section lists the blocker as a removable row →
    the filter sheet's `blocked` pseudo-filter narrows the Board to exactly the
    locked task → a fresh pair of tasks demonstrates the cycle guard: blocking
    B on A then trying to block A back on B is refused with a toast, nothing
    applied → adding and removing a real blocker updates the lock live.

Walks the story against the **seeded** disposable instance (conftest
``seeded_webapp`` over ``tests/fixtures/seed.py`` — the seed's own "Release
v0.2" ↔ "Write sensor driver" pair, added for this issue) at 1440×900
desktop, saving the proof shots the validation record links to:

    docs/screenshots/story-20-blocked-by-1-desktop.png   Board: no "Release v0.2" row
    docs/screenshots/story-20-blocked-by-2-desktop.png   Search: locked hit, a neutral "Blocked" chip (#392)
    docs/screenshots/story-20-blocked-by-3-desktop.png   drawer: Blocked by section
    docs/screenshots/story-20-blocked-by-4-desktop.png   Board filtered to `blocked` — exactly one row
    docs/screenshots/story-20-blocked-by-5-desktop.png   drawer (dark): cycle rejected toast + the picker

Then the labels leg (#1020), a task's other metadata beside its blockers:
Settings → Labels makes two labels → the drawer's Labels row ticks both on a
task → its row and drawer carry the chips → Filters & sort narrows Today to
one label → the label's Clear from tasks… empties it and the sheet's Undo puts
it back → the phone row shows the first label and "+1".

    docs/screenshots/story-20-blocked-by-6-desktop.png   Settings → Labels, two made
    docs/screenshots/story-20-blocked-by-7-desktop.png   the label picker, both ticked
    docs/screenshots/story-20-blocked-by-8-desktop.png   Filters & sort: Labels ticked
    docs/screenshots/story-20-blocked-by-9-desktop.png   Clear from tasks… confirm
    docs/screenshots/story-20-blocked-by-10-phone.png    phone (dark): first label + "+1"
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from playwright.sync_api import Browser, expect

from tests.e2e._geometry import assert_no_horizontal_overflow
from tests.e2e._label_steps import (
    clear_label,
    cleared_and_undone,
    filter_by_label,
    label_a_task,
    label_menu,
    new_labels,
    phone_rows,
    picked_labels_show,
)
from tests.e2e._prep_steps import (
    bucket_menu,
    clear_prep,
    cleared,
    label_four_tasks,
    open_board,
    phone_run_sheet,
    place_and_pack,
    walk_through,
)
from tests.e2e._surface import surface
from tests.e2e._ui import close_filter_sheet, open_filter_sheet, open_more_fields, open_pick
from tests.e2e.conftest import _get, shot

DESKTOP = {"width": 1440, "height": 900}
#: The seeded task the labels leg labels: overdue, so it leads Today.
LABELLED = "Repair fence"
#: The prep leg's agenda beside it: three more open seeded tasks the review label goes on.
AGENDA = ["Fix leaking tap", "Call the plumber back", "Dentist check-up"]


def _trow(page, title: str, scope: str = ""):
    """The ONE shared task row (rows.js) by exact title, optionally inside ``scope``."""
    return page.locator(f"{scope} .trow".strip(), has=page.locator(".trow-title", has_text=re.compile(rf"^{re.escape(title)}$"))).first


def _hidden_on_board_found_in_search(page, base: str, shots: Path, release):
    """Steps 1-2: out of every Board column, still found by search with its lock."""
    # 1. Board: the blocked task is out of every column — hidden by default,
    #    exactly like a deferred (#87) one.
    page.goto(f"{base}/")
    page.click("nav.tabs .tab[data-tab='board']")   # Today is the landing tab (#319)
    expect(page.locator("#paneBoard")).to_be_visible()
    # The blocker itself first: "no Release v0.2 row" is only evidence once
    # the Board has actually rendered its rows. Without this the count-0
    # assertion passes against an empty pane — which is how a blank board
    # got committed as this story's proof shot (#134).
    expect(_trow(page, "Write sensor driver", "#paneBoard")).to_be_visible()
    release_id = release["id"]
    # Scoped to the Board: every pane is in the DOM from the first paint and
    # a Search hit legitimately carries this row (step 2 below). Unscoped,
    # the assertion only ever passed because nothing had rendered yet.
    expect(page.locator(f"#paneBoard .trow[data-id='{release_id}']")).to_have_count(0)
    assert_no_horizontal_overflow(page)
    shot(page, shots / "story-20-blocked-by-1-desktop.png")

    # 2. Search: still findable — search shows everything — wearing a lock
    #    and "blocked by 1" instead of any starts marker (blocked wins,
    #    #100's explicit precedence over #87's deferred clock).
    page.click("nav.tabs .tab[data-tab='search']")
    page.fill("#searchInput", "Release v0.2")
    expect(page.locator(".search-group[data-kind='tasks']")).to_have_attribute("open", "")   # hits → open (#395)
    locked = _trow(page, "Release v0.2", "#paneSearch")
    expect(locked).to_be_visible()
    expect(locked.locator(".trow-blocked")).to_have_text("Blocked")
    expect(locked.locator(".trow-blocked")).to_have_attribute("title", "blocked by 1")
    expect(locked.locator(".trow-starts")).to_have_count(0)
    shot(page, shots / "story-20-blocked-by-2-desktop.png")
    return locked


def _drawer_blocked_by_and_filter(page, base: str, shots: Path, locked):
    """Steps 3-4: the drawer's Blocked by section and the blocked pseudo-filter."""
    # 3. Drawer: the Blocked by section lists the blocker, click-to-navigate,
    #    removable.
    locked.locator(".trow-main").click()
    drawer = page.locator("#taskDrawer")
    expect(drawer).to_be_visible()
    # Blocked by is under More fields (#394), whose summary names the
    # blocker while it is still closed
    expect(drawer.locator(".drawer-more-hint")).to_have_text("1 blocker")
    open_more_fields(drawer)
    blockers = drawer.locator(".drawer-blocked .drawer-blockers .blocker-row")
    expect(blockers).to_have_count(1)
    expect(blockers.locator(".blocker-title")).to_have_text("Write sensor driver")
    # an open blocker's todo is its normal state: a quiet word, no chip —
    # the status chip is for exceptions only (#391)
    expect(blockers.locator(".status-mark")).to_have_text("todo")
    expect(blockers.locator(".status-mark")).not_to_have_class(re.compile(r"\bchip\b"))
    shot(page, shots / "story-20-blocked-by-3-desktop.png")
    page.keyboard.press("Escape")
    expect(drawer).to_be_hidden()

    # 4. The filter sheet's `blocked` pseudo-filter (a status tick, the
    #    same shape `deferred` uses) narrows the Board to exactly this task.
    page.click("nav.tabs .tab[data-tab='board']")
    open_pick(open_filter_sheet(page, "paneBoard"), "status").locator("input[value='blocked']").check()
    expect(page).to_have_url(f"{base}/?status=blocked")
    close_filter_sheet(page)
    rows = page.locator("#paneBoard .trow")
    expect(rows).to_have_count(1)
    expect(rows.first).to_be_visible()   # not just present — the column it's in must not be hidden
    expect(rows.locator(".trow-title")).to_have_text("Release v0.2")
    expect(rows.locator(".trow-blocked")).to_have_text("Blocked")
    assert_no_horizontal_overflow(page)
    shot(page, shots / "story-20-blocked-by-4-desktop.png")
    open_filter_sheet(page, "paneBoard").locator(".filter-clear").click()
    close_filter_sheet(page)
    expect(page).to_have_url(f"{base}/")
    return drawer


def _cycle_guard_in_the_ui(page, base: str, shots: Path, drawer) -> None:
    """Step 5: the cycle guard through the real UI."""
    # 5. Cycle guard through the real UI: two fresh tasks, B blocks A, then
    #    A blocking B back is refused with a toast — nothing applied — and
    #    a real add/remove updates the lock live. Dark, for the paired shot
    #    — through localStorage, not a DOM mutation: the steps below do full
    #    page navigations (fresh `boot()`, so the blocker picker's
    #    state.taskIndex sees the two new tasks), which wipe an in-memory
    #    `dataset.theme` flip but read the persisted key on every load.
    page.evaluate("localStorage.setItem('task-os.theme', 'dark')")
    made_a = page.request.post(f"{base}/api/tasks", data=json.dumps({"title": "Cycle A"}),
                                headers={"content-type": "application/json"})
    made_b = page.request.post(f"{base}/api/tasks", data=json.dumps({"title": "Cycle B"}),
                                headers={"content-type": "application/json"})
    assert made_a.ok and made_b.ok, (made_a.text(), made_b.text())
    a_id, b_id = made_a.json()["id"], made_b.json()["id"]
    # A forced full navigation (the query bust), not a hash-only goto: the
    # blocker picker reads state.taskIndex, built from the tree fetch
    # `boot()` awaits before it opens a #task/<id> deep link — a plain API
    # POST made outside the page never refreshes it on its own, and a
    # hash-only goto on an already-loaded page never re-runs boot() at all.
    page.goto(f"{base}/?_e2e=1#task/{a_id}")
    expect(page.locator("html")).to_have_attribute("data-theme", "dark")
    expect(drawer).to_be_visible()
    open_more_fields(drawer)
    blocked_sec = drawer.locator(".drawer-blocked")
    expect(blocked_sec.locator(".drawer-none")).to_have_text("Not blocked by anything.")
    sel_a = blocked_sec.locator(".blocker-form select")
    # The picker offers open tasks only (#309): a done blocker gates nothing,
    # so the boot no longer ships the closed tasks to offer.
    offered = [o.strip() for o in sel_a.locator("option").all_inner_texts()]
    assert "Cycle B" in offered and "Release v0.2" in offered, offered
    assert offered[0] == "pick a task…", offered
    assert not {"Order sensor", "Collect photos", "Buy a birthday gift"} & set(offered), offered
    sel_a.select_option(label="Cycle B")
    expect(sel_a).to_have_value(str(b_id))
    blocked_sec.locator(".blocker-form button").click()
    expect(blocked_sec.locator(".blocker-row .blocker-title")).to_have_text("Cycle B")
    assert _get(base, f"/api/tasks/{a_id}")["blocked"] is True

    page.goto(f"{base}/?_e2e=2#task/{b_id}")
    expect(drawer).to_be_visible()
    open_more_fields(drawer)
    blocked_sec = drawer.locator(".drawer-blocked")
    sel_b = blocked_sec.locator(".blocker-form select")
    sel_b.select_option(label="Cycle A")
    expect(sel_b).to_have_value(str(a_id))
    shot(page, shots / "story-20-blocked-by-5-desktop.png")
    blocked_sec.locator(".blocker-form button").click()
    expect(page.locator("#toast.error")).to_contain_text("cycle")
    assert _get(base, f"/api/tasks/{b_id}")["blocked"] is False
    assert _get(base, f"/api/tasks/{b_id}")["blocked_by"] == []

    # remove the real edge: Cycle A unblocks
    page.goto(f"{base}/#task/{a_id}")
    expect(drawer).to_be_visible()
    open_more_fields(drawer)
    drawer.locator(".drawer-blocked .blocker-row .icon-button").click()
    expect(drawer.locator(".drawer-blocked .drawer-none")).to_have_text("Not blocked by anything.")
    assert _get(base, f"/api/tasks/{a_id}")["blocked"] is False


def test_blocked_by_dependencies(seeded_webapp: str, browser: Browser, shots: Path) -> None:
    base = seeded_webapp
    release = _get(base, "/api/tasks?q=Release%20v0.2&include_closed=true")["items"][0]
    driver = _get(base, "/api/tasks?q=Write%20sensor%20driver&include_closed=true")["items"][0]
    assert release["blocked"] is True and release["blocker_count"] == 1
    assert [b["id"] for b in release["blocked_by"]] == [driver["id"]]

    context = browser.new_context(viewport=DESKTOP, color_scheme="light")
    try:
        page = context.new_page()
        locked = _hidden_on_board_found_in_search(page, base, shots, release)
        drawer = _drawer_blocked_by_and_filter(page, base, shots, locked)
        _cycle_guard_in_the_ui(page, base, shots, drawer)
        page.evaluate("localStorage.setItem('task-os.theme', 'light')")

        # Labels (#1020): made in Settings, put on a task from its drawer,
        # filtered by, cleared after a review and brought back by Undo.
        names = ["Weekly review", "Errands"]
        sheet = new_labels(page, base, shots, names)
        surface(page, "settings.labels")
        label_menu(page, sheet, "Weekly review")
        surface(page, "settings.label-menu")
        label_a_task(page, base, shots, LABELLED, names)
        surface(page, "drawer.label-picker")
        picked_labels_show(page, base, LABELLED, names)
        filter_by_label(page, base, shots, "Weekly review", LABELLED)
        clear_label(page, base, shots, "Weekly review")
        surface(page, "confirm.dialog")
        cleared_and_undone(page, base, "Weekly review")

        # A label's prep (#1082): its view offers the board; tasks are placed
        # by drag and by tap, five columns pack onto two rows, the walk-through
        # opens a task in the drawer beside the bucket bar, and Clear leaves
        # the tasks and their label as they were.
        label_id = label_four_tasks(page, base, "Weekly review", AGENDA)
        open_board(page, base, label_id, 1 + len(AGENDA))
        place_and_pack(page, base, shots, label_id, browser, [LABELLED, AGENDA[0]])
        surface(page, "prep.board")
        bucket_menu(page)
        surface(page, "prep.bucket-menu")
        walk_through(page, base, shots, label_id, LABELLED)
        surface(page, "prep.walk")
        clear_prep(page, base, label_id)
        cleared(page, base, label_id, 1 + len(AGENDA))
    finally:
        context.close()
    phone_rows(browser, base, shots, LABELLED)
    phone_run_sheet(browser, base, shots, label_id)
