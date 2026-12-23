"""Story 05's Today walks: the saved read, and a day with nothing due.

``walk_saved_read``: a relaunch paints the last good lists before the network
answers. The boot's reads are held inside the page (never a Playwright route: a
handler still waiting when the context closes fails the teardown) while the page is
reloaded, so what is on screen then can only have come from the device's saved read;
releasing them proves the live answer replaces it.

``walk_empty_due``: with nothing due, Today draws no block where the due rows go.
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

from playwright.sync_api import Browser, Page, Playwright, expect

from tests.conftest import write_test_config
from tests.e2e._board_steps import DESKTOP, PHONE
from tests.e2e._surface import surface
from tests.e2e._ui import wait_for_boot
from tests.e2e.conftest import E2E_ANCHOR, booted, dismiss_toasts, e2e_workdir, shot

SNAPSHOT_KEY = "task-os.snapshot"
HOLD_KEY = "e2e.hold-boot-reads"

# Holds the boot's GET reads while `localStorage[HOLD_KEY]` is set; `__releaseReads()`
# lets them through. Inert on every page that does not set the key.
_HOLD_BOOT_READS = """() => {
  const real = window.fetch.bind(window);
  const boot = /\\/api\\/(tasks|projects|today|me|people)([?/]|$)/;
  let release;
  const released = new Promise(function (resolve) { release = resolve; });
  window.__releaseReads = release;
  window.fetch = function (input, init) {
    const url = typeof input === 'string' ? input : input.url;
    const method = (init && init.method) || 'GET';
    let hold = false;
    try { hold = localStorage.getItem('__HOLD_KEY__') === '1'; } catch (_) { /* private mode */ }
    if (!hold || method !== 'GET' || !boot.test(url)) return real(input, init);
    return released.then(function () { return real(input, init); });
  };
}""".replace("__HOLD_KEY__", HOLD_KEY)

ROWS = "#todayHost .trow[data-id]"


def walk_saved_read(page: Page, base: str) -> None:
    """A reload paints Today from the device's saved read while every boot read is held."""
    page.add_init_script(f"({_HOLD_BOOT_READS})()")
    page.evaluate(f"() => {{ localStorage.removeItem('{SNAPSHOT_KEY}'); localStorage.setItem('task-os.tab', 'today'); }}")
    page.goto(f"{base}/")
    wait_for_boot(page)
    # the read is kept a moment after the lists are drawn
    page.wait_for_function(f"() => localStorage.getItem('{SNAPSHOT_KEY}') !== null")
    drawn = page.locator(ROWS).count()
    assert drawn > 0, "the seed has open tasks on Today"
    titles = page.locator(f"{ROWS} .trow-title").all_inner_texts()

    page.evaluate(f"() => localStorage.setItem('{HOLD_KEY}', '1')")
    page.goto("about:blank")          # a real boot, not a same-document reload
    page.goto(f"{base}/", wait_until="domcontentloaded")
    try:
        expect(page.locator("#todayHost section.today")).to_be_visible()
        # every read is still held, so these rows are the saved ones
        expect(page.locator(ROWS)).to_have_count(drawn)
        assert page.locator(f"{ROWS} .trow-title").all_inner_texts() == titles
    finally:
        page.evaluate(f"() => {{ localStorage.removeItem('{HOLD_KEY}'); window.__releaseReads(); }}")
    wait_for_boot(page)
    expect(page.locator(ROWS)).to_have_count(drawn)   # the live answer replaced them with the same list

    # a read saved for another build is never drawn: the stamp is the gate
    page.evaluate(
        f"() => {{ const s = JSON.parse(localStorage.getItem('{SNAPSHOT_KEY}')); s.stamp = 'another-build';"
        f" localStorage.setItem('{SNAPSHOT_KEY}', JSON.stringify(s)); localStorage.setItem('{HOLD_KEY}', '1'); }}")
    page.goto("about:blank")
    page.goto(f"{base}/", wait_until="domcontentloaded")
    try:
        page.wait_for_timeout(300)    # the page has booted far enough to have drawn a saved read
        expect(page.locator(ROWS)).to_have_count(0)
    finally:
        page.evaluate(f"() => {{ localStorage.removeItem('{HOLD_KEY}'); window.__releaseReads(); }}")
    wait_for_boot(page)
    expect(page.locator(ROWS)).to_have_count(drawn)


def walk_empty_due(browser: Browser, playwright: Playwright, shots: Path) -> None:
    """§ #1118 (story 31) — a throwaway instance with nothing due today.

    Soon follows the strip with no all-clear block and no add button, the plus
    still opens quick-add, and a text filter still says it hid the day.
    The desktop leg runs on *browser*, the run's own engine: the Mac nightly
    installs WebKit only.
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
        webkit = playwright.webkit.launch(headless=True)
        try:
            for scheme in ("light", "dark"):
                _empty_due_desktop(browser, base, shots, scheme)
                _empty_due_phone(webkit, base, shots, scheme)
        finally:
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


def _empty_due_desktop(browser: Browser, base: str, shots: Path, scheme: str) -> None:
    context, page, pane = _open_empty_due(browser, base, viewport=DESKTOP, color_scheme=scheme)
    try:
        dismiss_toasts(page)
        surface(page, "today.empty-due")
        shot(page, shots / ("story-31-today-horizons-5-desktop.png" if scheme == "light"
                            else "story-31-today-horizons-6-desktop.png"))
        _plus_opens_quick_add(page)
        page.locator("#todayFilterText .filter-q").fill("ferns")
        expect(pane.locator("section.today .empty-state")).to_contain_text("No task due today matches “ferns”")
    finally:
        context.close()


def _empty_due_phone(browser: Browser, base: str, shots: Path, scheme: str) -> None:
    context, page, _ = _open_empty_due(
        browser, base, viewport=PHONE, device_scale_factor=3, is_mobile=True, has_touch=True,
        color_scheme=scheme,
    )
    try:
        dismiss_toasts(page)
        shot(page, shots / ("story-31-today-horizons-5-phone.png" if scheme == "light"
                            else "story-31-today-horizons-6-phone.png"))
        _plus_opens_quick_add(page)
    finally:
        context.close()
