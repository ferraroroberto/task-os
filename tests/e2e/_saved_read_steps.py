"""Story 05's saved-read walk: a relaunch paints the last good lists before the network answers.

``walk_saved_read`` is the driver the story file calls. The boot's reads are held
inside the page (never a Playwright route: a handler still waiting when the context
closes fails the teardown) while the page is reloaded, so what is on screen then can
only have come from the device's saved read; releasing them proves the live answer
replaces it.
"""

from __future__ import annotations

from playwright.sync_api import Page, expect

from tests.e2e._ui import wait_for_boot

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
