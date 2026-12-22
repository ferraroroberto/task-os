"""§ #1118 (story 31) — a day with nothing due draws no block where the due rows go."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

from playwright.sync_api import Browser, Playwright, expect

from tests.conftest import write_test_config
from tests.e2e._surface import surface
from tests.e2e._board_steps import DESKTOP, PHONE
from tests.e2e.conftest import E2E_ANCHOR, booted, dismiss_toasts, e2e_workdir, shot


def walk_empty_due(playwright: Playwright, shots: Path) -> None:
    """A throwaway instance holding two open tasks, neither due today.

    Soon follows the strip with no all-clear block and no add button, the plus
    still opens quick-add, and a text filter still says it hid the day.
    """
    work = e2e_workdir("empty-due")
    with booted(work, work / "tasks.db", write_test_config(work / "config.json")) as base:
        api = playwright.request.new_context(base_url=base)
        try:
            soon = (E2E_ANCHOR + timedelta(days=3)).isoformat()
            for body in ({"title": "Water the ferns", "due": soon}, {"title": "Sort the attic boxes"}):
                res = api.post("/api/tasks", data={**body, "status": "todo"})
                assert res.ok, res.status
        finally:
            api.dispose()
        chromium = playwright.chromium.launch(headless=True)
        webkit = playwright.webkit.launch(headless=True)
        try:
            for number, scheme in ((5, "light"), (6, "dark")):
                _desktop(chromium, base, shots / f"story-31-today-horizons-{number}-desktop.png", scheme)
                _phone(webkit, base, shots / f"story-31-today-horizons-{number}-phone.png", scheme)
        finally:
            chromium.close()
            webkit.close()


def _open_empty_due(browser: Browser, base: str, **context_args):
    context = browser.new_context(**context_args)
    page = context.new_page()
    page.goto(f"{base}/")
    page.locator("nav.tabs .tab[data-tab='today']").click()
    pane = page.locator("#paneToday")
    expect(pane.locator(".today-soon .trow[data-id]")).to_have_count(1)
    expect(pane.locator("section.today")).to_have_count(0)
    expect(pane.locator(".empty-state:visible")).to_have_count(0)
    expect(pane.get_by_role("button", name="Add a task for today")).to_have_count(0)
    expect(pane.locator(".today-main > :first-child")).to_have_class("today-horizon today-soon")
    return context, page, pane


def _plus_opens_quick_add(page) -> None:
    page.locator("#paneToday .quick-add-btn").click()
    expect(page.locator("#quickAdd")).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.locator("#quickAdd")).to_be_hidden()


def _desktop(browser: Browser, base: str, path: Path, scheme: str) -> None:
    context, page, pane = _open_empty_due(browser, base, viewport=DESKTOP, color_scheme=scheme)
    try:
        dismiss_toasts(page)
        surface(page, "today.empty-due")
        shot(page, path)
        _plus_opens_quick_add(page)
        page.locator("#todayFilterText .filter-q").fill("ferns")
        expect(pane.locator("section.today .empty-state")).to_contain_text("No task due today matches “ferns”")
    finally:
        context.close()


def _phone(browser: Browser, base: str, path: Path, scheme: str) -> None:
    context, page, _ = _open_empty_due(
        browser, base, viewport=PHONE, device_scale_factor=3, is_mobile=True, has_touch=True,
        color_scheme=scheme,
    )
    try:
        dismiss_toasts(page)
        shot(page, path)
        _plus_opens_quick_add(page)
    finally:
        context.close()
