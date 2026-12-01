"""Story 01's Settings → Data structure leg: the app's two databases as rows, the
vendored sheet inside this app's own sheet styles, and Copy Mermaid.

The viewer's behaviour is proven where it is published; this proves the app's
wiring over its real files leaves it whole. The rows hold structure only."""

from __future__ import annotations

import re
from pathlib import Path

from playwright.sync_api import Locator, Page, expect

from tests.e2e._geometry import assert_no_horizontal_overflow
from tests.e2e._sheet_fit import assert_sheet_fits
from tests.e2e._surface import surface
from tests.e2e.conftest import shot

SHEET = ".data-structure-sheet"

# A plain-http page has no clipboard API, so the copy goes through a selected
# textarea. What was taken is recorded on the copy event: nothing, when the
# textarea sits in the page the modal sheet made inert.
_PLAIN_HTTP_JS = """() => {
  Object.defineProperty(navigator, 'clipboard', { value: undefined, configurable: true });
  window.__copied = null;
  document.addEventListener('copy', () => {
    window.__copied = (document.activeElement && document.activeElement.value) || '';
  });
}"""


def _open_settings(page: Page, *, tap: bool) -> Locator:
    """Settings, freshly opened: the databases are read as the page opens."""
    (page.tap if tap else page.click)("#settingsBtn")
    rows = page.locator("#paneSettings #dataStructure .data-structure-row")
    expect(rows).to_have_count(2)
    expect(rows.nth(0)).to_have_text(re.compile(r"^Tasks\s*\d+ tables$"))
    expect(rows.nth(1)).to_have_text(re.compile(r"^Usage log\s*1 table$"))
    return rows


def walk_data_structure(page: Page, shots: Path) -> None:
    """Desktop: rows → the Tasks sheet's list and diagram → Copy Mermaid over
    plain HTTP → one table. Leaves the page as it found it, Settings closed."""
    rows = _open_settings(page, tap=False)
    rows.nth(0).click()
    sheet = page.locator(SHEET)
    expect(sheet.locator('.schema-row[data-table="comments"]')).to_be_visible()
    sheet.locator('[data-view="diagram"]').click()
    expect(sheet.locator('.schema-box[data-table="comments"]')).to_be_visible()
    surface(page, "settings.data-structure-sheet")
    shot(page, shots / "story-01-open-3-desktop.png")

    page.evaluate(_PLAIN_HTTP_JS)
    sheet.locator(".schema-copy").click()
    expect(sheet.locator(".schema-status")).to_have_text("Mermaid copied")
    copied = page.evaluate("window.__copied")
    assert copied.startswith("erDiagram") and "comments" in copied, repr(copied)[:200]
    page.evaluate("delete navigator.clipboard")

    sheet.locator('.schema-box[data-table="comments"]').click()
    expect(sheet.locator(".schema-title")).to_have_text("comments")
    expect(sheet.locator('.schema-link[data-table="tasks"]').first).to_be_visible()
    page.keyboard.press("Escape")                      # the sheet alone, not Settings under it
    expect(sheet).to_be_hidden()
    expect(page.locator("#paneSettings")).to_be_visible()
    page.locator("#paneSettings .settings-page-close").click()
    expect(page.locator("#paneSettings")).to_be_hidden()


def walk_data_structure_phone(page: Page, shots: Path) -> None:
    """Phone: the sheet fits the screen with Done in view. Leaves Settings closed."""
    rows = _open_settings(page, tap=True)
    rows.nth(0).tap()
    sheet = page.locator(SHEET)
    expect(sheet.locator('.schema-row[data-table="comments"]')).to_be_visible()
    assert_sheet_fits(page, SHEET, f"{SHEET} .schema-done", "data structure")
    assert_no_horizontal_overflow(page)
    surface(page, "settings.data-structure-sheet")
    shot(page, shots / "story-01-open-3-phone.png")
    sheet.locator(".schema-done").tap()
    expect(sheet).to_be_hidden()
    page.locator("#paneSettings .settings-page-close").tap()
    expect(page.locator("#paneSettings")).to_be_hidden()
