"""Story 04's row-control steps (#1176): the drawer's fields are borderless
rows, the whole row the target, and its links look like a comment's."""

from __future__ import annotations

from playwright.sync_api import Locator, Page, expect

from tests.e2e._geometry import assert_min_target
from tests.e2e._port_pool import post_json
from tests.e2e._ui import assert_borderless_rows, open_links_editor, open_more_fields
from tests.e2e.conftest import _get

_FILL = """(row) => {
  const probe = document.createElement('i');
  probe.style.background = 'var(--state-hover)';
  document.body.appendChild(probe);
  const fill = getComputedStyle(probe).backgroundColor;
  probe.remove();
  const ring = (e) => getComputedStyle(e).outlineStyle !== 'none' && parseFloat(getComputedStyle(e).outlineWidth) > 0;
  const focused = row.contains(document.activeElement) ? document.activeElement : null;
  return { filled: getComputedStyle(row).backgroundColor === fill, ring: ring(row) || (focused !== null && ring(focused)) };
}"""

_LINK = """(a) => { const s = getComputedStyle(a);
  return [s.color, s.fontSize, s.backgroundColor, s.borderTopWidth, s.paddingLeft, s.textDecorationLine]; }"""


def number_row_refuses_out_of_range(page: Page, base: str, drawer: Locator, task_id: int) -> None:
    """A number out of range stays put with its reason under the row, unsaved."""
    assert_borderless_rows(drawer)
    every = drawer.locator("input[data-field='recurrence_interval']")
    expect(drawer.locator(".settings-row-unit")).to_have_text("weeks")
    assert_min_target(every)
    every.fill("0")
    every.blur()
    error = drawer.locator(".row-control-error")
    expect(error).to_have_text("Enter a whole number from 1 to 999")
    expect(every).to_have_attribute("aria-invalid", "true")
    assert _get(base, f"/api/tasks/{task_id}")["recurrence_interval"] == 7
    every.fill("7")
    every.blur()
    expect(error).to_be_hidden()


def walk_row_controls(page: Page, base: str) -> None:
    """Hover and keyboard focus fill the whole row with no ring, a click on the
    date row opens the calendar, "+ Add child task" adds on Enter, and a link
    in the drawer is drawn as one in a comment."""
    tid = post_json(base, "/api/tasks", {"title": "Oil the shed door"})["id"]
    post_json(base, f"/api/tasks/{tid}/links", {"url": "https://example.com/oil"})
    post_json(base, f"/api/tasks/{tid}/comments", {"body": "Seen at https://example.com/shop"})
    page.goto(f"{base}/#task/{tid}")
    drawer = page.locator("#taskDrawer")
    expect(drawer.locator("#drawerTitle")).to_have_value("Oil the shed door")
    open_more_fields(drawer)
    open_links_editor(drawer)
    assert_borderless_rows(drawer)

    parent = drawer.locator(".prop-row[data-field='parent']")
    parent.hover()
    assert parent.evaluate(_FILL) == {"filled": True, "ring": False}
    page.mouse.move(0, 0)
    code = drawer.locator(".field-code")
    assert not code.evaluate(_FILL)["filled"]
    drawer.locator("input[data-field='starts']").focus()
    page.keyboard.press("Tab")
    if page.evaluate("document.activeElement.tagName") == "BUTTON":
        page.keyboard.press("Tab")                  # Chromium stops at the row's calendar button, WebKit skips buttons
    expect(drawer.locator("input[data-field='code']")).to_be_focused()
    assert code.evaluate(_FILL) == {"filled": True, "ring": False}

    page.evaluate("HTMLInputElement.prototype.showPicker = function () { window.__picked = this.className; }")
    drawer.locator(".field-starts .settings-row-label").click()
    assert "row-control-date" in page.evaluate("window.__picked")

    drawer.locator(".drawer-desc-view").click()
    notes = drawer.locator(".drawer-desc-edit")
    expect(notes).to_be_focused()
    assert notes.evaluate("e => [getComputedStyle(e).borderTopWidth, getComputedStyle(e).outlineStyle]") == ["0px", "none"]
    notes.press("Escape")

    row_link = drawer.locator(".prop-links a.chip").first
    ends = drawer.locator(".prop-list").evaluate(
        "l => [...l.querySelectorAll('.prop-links .chip, .prop-val, .row-control-input')].map(e => Math.round(e.getBoundingClientRect().right))")
    assert len(set(ends)) == 1, ends                # links end where every other value does
    assert row_link.evaluate(_LINK) == drawer.locator("a.comment-link").first.evaluate(_LINK)
    assert row_link.evaluate(_LINK)[2:] == ["rgba(0, 0, 0, 0)", "0px", "0px", "none"]

    child = drawer.get_by_label("Add child task")
    child.fill("Buy the oil")
    child.press("Enter")
    expect(drawer.locator(".child-row .child-title")).to_have_text("Buy the oil")
    assert page.request.delete(f"{base}/api/tasks/{tid}").ok
    page.goto(f"{base}/")
    page.reload()
