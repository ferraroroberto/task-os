"""Story 20's labels leg (#1020): the steps behind its outline, one per surface.

Each step leaves the surface it opened up, so the test body can tag it with
``surface()`` beside the proof shot the step took; the next step closes it.
"""

from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import quote

from playwright.sync_api import Browser, Locator, Page, expect

from tests.e2e._geometry import assert_clearances, assert_no_horizontal_overflow
from tests.e2e._ui import (
    close_filter_sheet,
    leave_settings,
    open_filter_sheet,
    open_pick,
    open_settings_sheet,
)
from tests.e2e.conftest import _get, dismiss_toasts, shot

PHONE = {"width": 390, "height": 844}


def _row(page: Page, title: str, scope: str) -> Locator:
    return page.locator(f"{scope} .trow", has=page.locator(".trow-title", has_text=re.compile(rf"^{re.escape(title)}$"))).first


def _sheet_clears(page: Page) -> None:
    """The open sheet's body clears its title and Done's divider at phone width, light and dark."""
    viewport, theme = page.viewport_size, page.evaluate("() => document.documentElement.dataset.theme")
    page.set_viewport_size(PHONE)
    try:
        for leg in ("light", "dark"):
            page.evaluate("t => { document.documentElement.dataset.theme = t; }", leg)
            assert_clearances(
                page.locator("#settingsSheet .settings-sheet-body"),
                header=page.locator("#settingsSheet .detail-header"),
                footer=page.locator("#settingsSheet .detail-actions"),
            )
    finally:
        page.evaluate("t => { document.documentElement.dataset.theme = t; }", theme)
        if viewport:
            page.set_viewport_size(viewport)


def new_labels(page: Page, base: str, shots: Path, names: list[str]) -> Locator:
    """Settings → Labels: an empty list, then each name added through New label."""
    page.goto(f"{base}/")
    sheet = open_settings_sheet(page, "labels")
    expect(sheet.locator(".label-empty")).to_be_visible()
    _sheet_clears(page)
    for name in names:
        sheet.locator(".label-new").click()
        dialog = page.locator("#timeDialog")
        expect(dialog).to_be_visible()
        dialog.locator("input.row-control-input").fill(name)
        dialog.locator(".detail-save-btn").click()
        expect(sheet.locator(".label-rows .action-row-title", has_text=name)).to_be_visible()
    dismiss_toasts(page)
    assert [lab["name"] for lab in _get(base, "/api/labels")["items"]] == names
    _sheet_clears(page)
    # helper line, card and + New label stack one `--gap` apart (#1033)
    gaps = sheet.locator("#labelsHost").evaluate(
        "h => [...h.children].slice(1).map(c => "
        "Math.round(c.getBoundingClientRect().top - c.previousElementSibling.getBoundingClientRect().bottom))")
    assert gaps == [12, 12], gaps
    shot(page, shots / "story-20-blocked-by-6-desktop.png")
    return sheet


def label_menu(page: Page, sheet: Locator, name: str) -> Locator:
    """The label's ⋮: Rename, Colour…, Move, Clear from tasks…, Delete…."""
    row = sheet.locator(".label-rows li", has=page.locator(".action-row-title", has_text=name))
    row.locator(".action-row-kebab").click()
    menu = page.locator("[data-surface='settings.label-menu']:visible")
    expect(menu.get_by_role("menuitem", name="Clear from tasks…")).to_be_visible()
    expect(menu.get_by_role("menuitem", name="Delete…")).to_be_visible()
    return menu


def label_a_task(page: Page, base: str, shots: Path, title: str, names: list[str]) -> Locator:
    """Leave Settings, open *title* and tick *names* in the picker its Labels row opens."""
    page.keyboard.press("Escape")
    leave_settings(page)
    task = _get(base, f"/api/tasks?q={quote(title)}")["items"][0]
    page.goto(f"{base}/?_e2e=labels#task/{task['id']}")
    drawer = page.locator("#taskDrawer")
    expect(drawer).to_be_visible()
    row = drawer.locator("[data-field='labels']")
    expect(row.locator(".prop-val")).to_have_text("None")
    row.click()
    picker = page.locator("#labelDialog")
    expect(picker).to_be_visible()
    for name in names:
        picker.locator(".label-opt", has_text=name).locator("input").check()
    shot(page, shots / "story-20-blocked-by-7-desktop.png")
    return picker


def picked_labels_show(page: Page, base: str, title: str, names: list[str]) -> None:
    """Done writes the set: the drawer row and the task row carry the chips."""
    page.locator("#labelDialog .detail-save-btn").click()
    expect(page.locator("#labelDialog")).to_be_hidden()
    drawer = page.locator("#taskDrawer")
    expect(drawer.locator("[data-field='labels'] .label-chip")).to_have_text(names)
    expect(_row(page, title, "#paneToday").locator(".label-chip").first).to_have_text(names[0])
    task = _get(base, f"/api/tasks?q={quote(title)}")["items"][0]
    ids = {lab["name"]: lab["id"] for lab in _get(base, "/api/labels")["items"]}
    assert task["labels"] == [ids[n] for n in names], task["labels"]


def filter_by_label(page: Page, base: str, shots: Path, name: str, title: str) -> Locator:
    """Filters & sort → Labels: one tick narrows Today to the tasks carrying it."""
    page.keyboard.press("Escape")
    label_id = next(lab["id"] for lab in _get(base, "/api/labels")["items"] if lab["name"] == name)
    sheet = open_filter_sheet(page, "paneToday")
    open_pick(sheet, "labels").locator(f"input[value='{label_id}']").check()
    expect(sheet.locator(".filter-pick[data-name='labels'] .filter-pill")).to_have_text([name])
    expect(sheet.locator(".filter-sheet-row[data-name='labelmatch']")).to_be_hidden()
    expect(page).to_have_url(re.compile(rf"[?&]labels={label_id}\b"))
    shot(page, shots / "story-20-blocked-by-8-desktop.png")
    close_filter_sheet(page)
    rows = page.locator("#paneToday .trow")
    expect(rows).to_have_count(1)
    expect(rows.locator(".trow-title")).to_have_text(title)
    assert_no_horizontal_overflow(page)
    open_filter_sheet(page, "paneToday").locator(".filter-clear").click()
    close_filter_sheet(page)
    return rows


def clear_label(page: Page, base: str, shots: Path, name: str) -> Locator:
    """Settings → Labels → ⋮ → Clear from tasks…: the confirm names the count."""
    sheet = open_settings_sheet(page, "labels")
    label_menu(page, sheet, name).get_by_role("menuitem", name="Clear from tasks…").click()
    confirm = page.locator("#confirmDialog")
    expect(confirm).to_be_visible()
    expect(confirm.locator(".detail-save-btn")).to_have_text("Clear from 1 task")
    shot(page, shots / "story-20-blocked-by-9-desktop.png")
    return confirm


def cleared_and_undone(page: Page, base: str, name: str) -> None:
    """The clear keeps the label and empties it; the sheet's own toast undoes it."""
    page.locator("#confirmDialog .detail-save-btn").click()
    toast = page.locator("#settingsSheetToast")
    expect(toast).to_contain_text(f"Removed “{name}” from 1 task")
    label = next(lab for lab in _get(base, "/api/labels")["items"] if lab["name"] == name)
    assert (label["open"], label["closed"]) == (0, 0), label
    toast.locator("button").click()
    expect(page.locator("#labelsHost .label-rows li", has_text=name).locator(".action-row-meta")).to_have_text("1 open · 0 closed")
    leave_settings(page)


def phone_rows(browser: Browser, base: str, shots: Path, title: str) -> None:
    """The phone row in dark: the first label, then "+N" for the rest."""
    context = browser.new_context(viewport=PHONE, color_scheme="dark", is_mobile=True, has_touch=True)
    try:
        page = context.new_page()
        page.add_init_script("localStorage.setItem('task-os.theme', 'dark')")
        page.goto(f"{base}/")
        row = _row(page, title, "#paneToday")
        expect(row.locator(".label-chip[data-rank='1']")).to_be_visible()
        expect(row.locator(".label-chip[data-rank='2']")).to_be_hidden()
        expect(row.locator(".label-more[data-for='phone']")).to_have_text("+1")
        assert_no_horizontal_overflow(page)
        shot(page, shots / "story-20-blocked-by-10-phone.png")
    finally:
        context.close()
