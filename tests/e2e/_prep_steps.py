"""Story 20's prep leg (#1082): a label's prep board, walk-through and run sheet.

Each step leaves the surface it opened up, so the test body can tag it with
``surface()`` beside the proof shot the step took; the next step moves on.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from playwright.sync_api import Browser, Locator, Page, expect

from tests.e2e._geometry import assert_no_horizontal_overflow
from tests.e2e._surface import surface
from tests.e2e.conftest import _get, dismiss_toasts, shot

PHONE = {"width": 390, "height": 844}
BUCKETS = ["Decide", "Quick wins", "Blocked", "Park"]


def _put(page: Page, base: str, path: str, body: dict) -> dict:
    r = page.request.put(f"{base}{path}", data=json.dumps(body), headers={"content-type": "application/json"})
    assert r.ok, r.text()
    return r.json()


def _prep(base: str, label_id: int) -> dict:
    return _get(base, f"/api/labels/{label_id}/prep")


def _card(page: Page, bucket: str, title: str) -> Locator:
    return page.locator(f".prep-column[data-bucket='{bucket}'] .prep-card", has_text=title)


def label_four_tasks(page: Page, base: str, name: str, titles: list[str]) -> int:
    """Put *name* on three more open tasks over the API: the review's agenda."""
    label_id = next(lab["id"] for lab in _get(base, "/api/labels")["items"] if lab["name"] == name)
    for title in titles:
        task = _get(base, f"/api/tasks?q={title.replace(' ', '%20')}")["items"][0]
        _put(page, base, f"/api/tasks/{task['id']}/labels", {"ids": sorted(set(task["labels"]) | {label_id})})
    return label_id


def open_board(page: Page, base: str, label_id: int, total: int) -> Locator:
    """The label's view (Today filtered to it) offers Prep; it opens the board, all Not sorted."""
    page.goto(f"{base}/?labels={label_id}")
    prep = page.locator("#paneToday .filter-prep")
    expect(prep).to_be_visible()
    surface(page, "strip.prep")
    prep.click()
    expect(page).to_have_url(re.compile(rf"#prep/{label_id}$"))
    board = page.locator("#panePrep .prep-board")
    expect(board).to_be_visible()
    expect(page.locator(".prep-column[data-bucket='none'] .prep-card")).to_have_count(total)
    expect(board.locator(".prep-count")).to_have_text(f"0 of {total} placed")
    for name in BUCKETS:
        board.locator(".prep-add").click()
        dialog = page.locator("#timeDialog")
        expect(dialog).to_be_visible()
        dialog.locator("input.row-control-input").fill(name)
        dialog.locator(".detail-save-btn").click()
        expect(board.locator(".prep-column-name", has_text=name)).to_be_visible()
    return board


def place_and_pack(page: Page, base: str, shots: Path, label_id: int, browser: Browser, titles: list[str]) -> None:
    """A mouse drags one card, a tap picks one up and places it; five columns pack onto two rows."""
    ids = {b["name"]: b["id"] for b in _prep(base, label_id)["buckets"]}
    first, second = titles[0], titles[1]
    if browser.browser_type.name == "chromium":
        _card(page, "none", first).drag_to(page.locator(f".prep-column[data-bucket='{ids['Decide']}'] .prep-column-list"))
    else:   # WebKit's HTML drag-and-drop is not driven by Playwright: the tap path places it
        _card(page, "none", first).click()
        page.locator(f".prep-column[data-bucket='{ids['Decide']}'] .prep-place-here").click()
    expect(_card(page, str(ids["Decide"]), first)).to_be_visible()
    _card(page, "none", second).click()
    expect(_card(page, "none", second)).to_have_attribute("aria-pressed", "true")
    page.locator(f".prep-column[data-bucket='{ids['Quick wins']}'] .prep-place-here").click()
    expect(_card(page, str(ids["Quick wins"]), second)).to_be_visible()
    placed = {t["title"]: t["bucket_id"] for t in _prep(base, label_id)["tasks"]}
    assert placed[first] == ids["Decide"] and placed[second] == ids["Quick wins"], placed
    page.locator(f".prep-column[data-bucket='{ids['Decide']}'] textarea").fill("Each needs a yes or no.")
    page.locator(".prep-head textarea").fill("Thursday review: what moves to next month.")
    page.locator(".prep-head textarea").blur()
    expect(page.locator(".prep-count")).to_have_text(re.compile(r"^2 of \d+ placed$"))
    # Change 1: five columns, no sideways scroll — the fifth starts a second row
    cols = page.locator(".prep-column")
    expect(cols).to_have_count(5)
    assert cols.nth(4).bounding_box()["y"] > cols.nth(0).bounding_box()["y"] + 40
    assert_no_horizontal_overflow(page)
    prep = _prep(base, label_id)
    assert prep["note"].startswith("Thursday review") and prep["buckets"][0]["note"] == "Each needs a yes or no."
    shot(page, shots / "story-20-blocked-by-11-desktop.png")


def bucket_menu(page: Page) -> Locator:
    """A bucket's ⋮: Rename, Colour…, Move left / right, Remove."""
    page.locator(".prep-column[data-bucket]:not([data-bucket='none']) .action-row-kebab").first.click()
    menu = page.locator("[data-surface='prep.bucket-menu']:visible")
    expect(menu.get_by_role("menuitem", name="Move right")).to_be_visible()
    expect(menu.get_by_role("menuitem", name="Remove")).to_be_visible()
    return menu


def walk_through(page: Page, base: str, shots: Path, label_id: int, title: str) -> None:
    """Dark: one bucket at a time, a covered tick, the task in the app's own drawer beside the bucket bar."""
    page.keyboard.press("Escape")
    page.evaluate("() => { document.documentElement.dataset.theme = 'dark'; }")
    page.locator(".prep-walk-start").click()
    walk = page.locator("#panePrep .prep-walk")
    expect(walk).to_be_visible()
    expect(walk.locator(".prep-rail-step[aria-current='step']")).to_contain_text("Decide")
    item = walk.locator(".prep-walk-task", has_text=title)
    item.locator(".prep-tick").click()
    expect(item).to_have_attribute("data-covered", "true")
    expect(walk.locator(".prep-rail-step[aria-current='step'] .prep-rail-count")).to_have_text("1/1")
    title_link = item.locator("[data-track='prep.open-task']")
    expect(title_link).to_have_css("text-decoration-line", "line-through")
    assert title_link.evaluate("el => parseFloat(getComputedStyle(el, '::before').height)") >= 44
    title_link.click()
    drawer = page.locator("#taskDrawer")
    expect(drawer).to_be_visible()
    expect(drawer.locator(".drawer-title")).to_have_value(title)
    expect(page).to_have_url(re.compile(rf"#prep/{label_id}/walk/task/\d+$"))
    # Change 2: the bucket bar stays on screen, left of the docked drawer
    rail, panel = page.locator(".prep-rail").bounding_box(), drawer.bounding_box()
    assert rail["x"] + rail["width"] <= panel["x"], (rail, panel)
    assert next(t for t in _prep(base, label_id)["tasks"] if t["title"] == title)["covered"] is True
    shot(page, shots / "story-20-blocked-by-12-desktop.png")


def clear_prep(page: Page, base: str, label_id: int) -> Locator:
    """The last bucket ends in *Clear this prep*, behind a confirm."""
    page.keyboard.press("Escape")
    expect(page.locator("#taskDrawer")).to_be_hidden()
    expect(page).to_have_url(re.compile(rf"#prep/{label_id}/walk$"))
    page.locator(".prep-rail-step").last.click()
    page.locator(".prep-walk-foot .danger").click()
    confirm = page.locator("#confirmDialog")
    expect(confirm).to_be_visible()
    expect(confirm.locator(".detail-save-btn")).to_have_text("Clear prep")
    return confirm


def cleared(page: Page, base: str, label_id: int, total: int) -> None:
    """Clearing leaves the tasks and the label as they were; the board starts over."""
    page.locator("#confirmDialog .detail-save-btn").click()
    expect(page).to_have_url(re.compile(rf"#prep/{label_id}$"))
    expect(page.locator(".prep-column")).to_have_count(1)
    dismiss_toasts(page)
    prep = _prep(base, label_id)
    assert prep["exists"] is False and prep["total"] == total and prep["buckets"] == [], prep
    labelled = _get(base, f"/api/tasks?labels={label_id}")["items"]
    assert len(labelled) == total
    page.evaluate("() => { document.documentElement.dataset.theme = 'light'; }")
    page.click("nav.tabs .tab[data-tab='today']")
    expect(page.locator("#panePrep")).to_be_hidden()


def phone_run_sheet(browser: Browser, base: str, shots: Path, label_id: int) -> None:
    """The phone's run sheet: section headers, a row opened in place, an arrow past a header changes its bucket."""
    context = browser.new_context(viewport=PHONE, is_mobile=True, has_touch=True)
    try:
        page = context.new_page()
        for name in ("Now", "Later"):
            r = page.request.post(f"{base}/api/labels/{label_id}/prep/buckets", data=json.dumps({"name": name}),
                                  headers={"content-type": "application/json"})
            assert r.ok, r.text()
        prep = _prep(base, label_id)
        now, later = (b["id"] for b in prep["buckets"])
        for t in prep["tasks"][:2]:
            _put(page, base, f"/api/labels/{label_id}/prep/place", {"task_id": t["id"], "bucket_id": now})
        moving = prep["tasks"][1]
        page.goto(f"{base}/#prep/{label_id}")
        sheet = page.locator("#panePrep .prep-sheet")
        expect(sheet).to_be_visible()
        expect(sheet.locator(".prep-sheet-section .prep-column-name")).to_have_text(["Not sorted", "Now", "Later"])
        surface(page, "prep.sheet")
        sheet.locator(".prep-sheet-task-head", has_text=moving["title"]).click()
        sheet.locator(".prep-sheet-panel button[aria-label='Move down']").click()
        expect(sheet.locator(".prep-sheet-section").last.locator("~ .prep-sheet-task").first).to_contain_text(moving["title"])
        assert next(t for t in _prep(base, label_id)["tasks"] if t["id"] == moving["id"])["bucket_id"] == later
        assert_no_horizontal_overflow(page)
        shot(page, shots / "story-20-blocked-by-13-phone.png")
    finally:
        context.close()
