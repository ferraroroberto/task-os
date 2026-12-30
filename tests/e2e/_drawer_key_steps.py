"""Story 04's drawer steps: the keys on the open task (the row keys and the
drawer's own) on the desktop, the full-screen drawer's targets on the phone, and
where the comment field sits at each window width.

Kept beside the story rather than in it: the story file is at its size cap.
"""

from __future__ import annotations

import re

from playwright.sync_api import Browser, Page, expect

from tests.e2e._geometry import assert_min_target, assert_no_horizontal_overflow, assert_no_overlap
from tests.e2e._ui import assert_borderless_rows, assert_date_sheet, open_more_fields
from tests.e2e.conftest import _get

#: The phone the story's phone leg runs on.
_PHONE_H = 844

# A click on the folder chip is observed and cancelled before the browser follows
# its `taskos://` link, so no File Explorer window opens during the test.
_RECORD_FOLDER_OPENS = """
window.__folderOpens = [];
document.addEventListener('click', function (ev) {
  const a = ev.target.closest && ev.target.closest('a.chip-folder');
  if (!a) return;
  window.__folderOpens.push(a.getAttribute('href'));
  ev.preventDefault();
}, true);
"""


# Renames the folder pill and measures it in one script turn: the resize can
# redraw the drawer, which would put the short name back between two calls.
_MEASURE_LONG_FOLDER = """() => {
  const row = document.querySelector('#taskDrawer .prop-links');
  const chip = row.querySelector('a.drawer-folder-chip');
  const label = chip.querySelector('.chip-label');
  label.textContent = 'a-folder-name-long-enough-to-truncate-in-a-narrow-window';
  const c = chip.getBoundingClientRect();
  const h = chip.previousElementSibling.getBoundingClientRect();
  return {
    truncated: label.scrollWidth > label.clientWidth, hintWidth: h.width,
    gap: c.left - h.right, centreOff: (h.top + h.height / 2) - (c.top + c.height / 2),
    rights: Array.from(document.querySelectorAll('#taskDrawer .prop-links .chip, #taskDrawer .prop-list .prop-val'),
      (e) => Math.round(e.getBoundingClientRect().right)),
  };
}"""


def _assert_folder_key_beside_chip(page: Page) -> None:
    """A folder name long enough to truncate, in a narrow window: the `E` hint
    stays on the link's line, left of it, and every link ends on the value line."""
    size = page.viewport_size
    page.set_viewport_size({"width": 390, "height": _PHONE_H})
    m = page.evaluate(_MEASURE_LONG_FOLDER)
    assert m["truncated"] and m["hintWidth"] > 0, m
    assert m["gap"] >= 0 and abs(m["centreOff"]) <= 2, m
    assert len(set(m["rights"])) == 1, m
    page.set_viewport_size(size)


def walk_drawer_e_opens_folder(page: Page, base: str) -> None:
    """With a task open the keys act on it: `e` opens its folder (typed in a
    field it is a letter), `2` `3` set its status, `t` its due date, `p` its
    priority, `c` puts the cursor in the comment field, `l` unfolds the
    folder and link editors and `x` closes it as done, with Undo."""
    kitchen_id = next(int(t["id"]) for t in _get(base, "/api/tasks?q=Kitchen")["items"] if t["title"] == "Kitchen")
    page.goto(f"{base}/#task/{kitchen_id}")
    drawer = page.locator("#taskDrawer")
    expect(drawer.locator("#drawerTitle")).to_have_value("Kitchen")
    expect(drawer.locator(".prop-links a.drawer-folder-chip")).to_be_visible()
    _assert_folder_key_beside_chip(page)
    page.evaluate(_RECORD_FOLDER_OPENS)

    # typing in a field types the letter and opens nothing
    comment = drawer.locator(".comment-input")
    comment.click()
    page.keyboard.press("e")
    expect(comment).to_have_value("e")
    assert page.evaluate("window.__folderOpens") == []
    comment.fill("")

    # focus on the drawer itself (not a field): `e` follows the folder chip's opener link
    drawer.locator(".drawer-close").focus()
    page.keyboard.press("e")
    page.wait_for_function("window.__folderOpens.length === 1")
    assert page.evaluate("window.__folderOpens")[0].startswith("taskos://open?ref=")

    # the row keys act on the open task, each with the row's Undo
    before = _get(base, f"/api/tasks/{kitchen_id}")
    status = drawer.locator(".drawer-status")
    page.keyboard.press("3")
    expect(status.locator("[data-status='standby']")).to_have_attribute("aria-pressed", "true")
    page.keyboard.press("2")
    expect(status.locator("[data-status='todo']")).to_have_attribute("aria-pressed", "true")
    page.keyboard.press("t")
    expect(page.locator("#toast")).to_contain_text("Due tomorrow")
    page.keyboard.press("z")
    expect(page.locator("#toast")).to_contain_text("Undone")
    assert _get(base, f"/api/tasks/{kitchen_id}")["due"] == before["due"]
    page.keyboard.press("p")
    expect(drawer.locator(".prop-row[data-field='priority']")).not_to_have_attribute("data-value", before["priority"] or "none")
    page.request.patch(f"{base}/api/tasks/{kitchen_id}", data={"priority": before["priority"], "status": before["status"]})
    page.reload()
    expect(drawer.locator("#drawerTitle")).to_have_value("Kitchen")

    # the drawer's own keys: c the comment field, l the editors
    drawer.locator(".drawer-close").focus()
    page.keyboard.press("c")
    expect(comment).to_be_focused()
    drawer.locator(".drawer-close").focus()
    page.keyboard.press("l")
    expect(drawer.locator(".drawer-links-editor")).to_be_visible()
    expect(drawer.locator(".prop-links-edit")).to_have_attribute("aria-expanded", "true")

    # the keys are discoverable: the palette's command carries `e`, the sheet
    # and the line under the property list list the rest
    expect(drawer.locator(".drawer-key-legend")).to_contain_text("Keys act on this task")
    drawer.locator(".drawer-close").focus()
    page.keyboard.press("Control+k")
    palette = page.locator("#palette")
    palette.locator("input").fill("open folder")
    expect(palette.locator("li", has_text="Open folder of current task").locator("kbd")).to_have_text("E")
    page.keyboard.press("Escape")

    # x closes it as done, with Undo, which puts it back open
    drawer.locator(".drawer-close").focus()
    page.keyboard.press("x")
    expect(drawer).to_be_hidden()
    expect(page.locator("#toast")).to_contain_text("Completed")
    assert _get(base, f"/api/tasks/{kitchen_id}")["status"] == "done"
    page.locator("#toast").get_by_role("button", name="Undo (Z)").click()
    expect(page.locator("#toast")).to_contain_text("Undone")
    assert _get(base, f"/api/tasks/{kitchen_id}")["status"] == before["status"]

    page.locator("body").press("?")
    expect(page.locator("#keysHelp")).to_contain_text("With a task open")
    expect(page.locator("#keysHelp")).to_contain_text("Open the folder")
    page.keyboard.press("Escape")
    expect(page.locator("#keysHelp")).to_be_hidden()


def walk_phone_drawer_top(page: Page, base: str, drawer) -> None:
    """The full-screen drawer's first screen on the phone: the head, Status
    and the Due chips are whole targets, and the comment field is pinned to
    the sheet's foot with Send, the one primary, at its own height."""
    assert_min_target(drawer.locator(".drawer-crumbs"))
    assert_min_target(drawer.locator(".drawer-status .segmented-item"))
    assert_no_overlap(drawer.locator(".drawer-status .segmented-item"))
    assert_date_sheet(drawer.locator(".drawer-due"), base)
    assert_min_target(drawer.locator(".drawer-due .date-chip"))
    assert_no_overlap(drawer.locator(".drawer-due .date-chip"))
    composer = drawer.locator(".comment-composer-pinned")
    expect(composer).to_be_visible()
    foot = composer.bounding_box()
    assert foot and _PHONE_H - 120 <= foot["y"] and foot["y"] + foot["height"] <= _PHONE_H + 1, foot
    expect(drawer.locator(".comment-input")).to_have_attribute("placeholder", "Comment or paste a link…")
    send_box = drawer.locator(".comment-send").bounding_box()
    field_box = drawer.locator(".comment-input").bounding_box()
    assert send_box and field_box and abs(send_box["height"] - 44) <= 1, send_box
    expect(drawer.locator(".comment-send")).to_have_text(re.compile(r"Send"))
    assert abs((send_box["y"] + send_box["height"]) - (field_box["y"] + field_box["height"])) <= 1, (send_box, field_box)
    assert_min_target(drawer.locator(".comment-send"))
    # the attach icon sits in the field: left padding, the glyph's right inset and the gap to Send are one measure
    attach = drawer.locator(".comment-attach")
    assert_min_target(attach)
    glyph_box, attach_box = attach.locator(".icon").bounding_box(), attach.bounding_box()
    left, text_right = drawer.locator(".comment-input").evaluate(
        "el => [parseFloat(getComputedStyle(el).paddingLeft), el.getBoundingClientRect().right - parseFloat(getComputedStyle(el).paddingRight)]")
    inset = field_box["x"] + field_box["width"] - 1 - (glyph_box["x"] + glyph_box["width"])
    gap = send_box["x"] - (field_box["x"] + field_box["width"])
    assert abs(inset - left) <= 0.5 and abs(gap - left) <= 0.5, (left, inset, gap)
    assert text_right <= attach_box["x"] + 1.5, (text_right, attach_box)
    expect(drawer.locator(".button-primary")).to_have_count(1)
    assert_no_horizontal_overflow(page)


def walk_phone_drawer_rows(page: Page, drawer) -> None:
    """The property rows are whole targets, still clear of the pinned field
    once scrolled to, and every field under More fields is one too."""
    composer = drawer.locator(".comment-composer-pinned")
    rows = drawer.locator(".prop-list > .prop-row")
    rows.last.scroll_into_view_if_needed()
    assert_min_target(rows)
    assert_no_overlap(drawer.locator(".prop-pick"))
    last = rows.last.bounding_box()
    assert last and last["y"] + last["height"] <= composer.bounding_box()["y"] + 0.5, (last, composer.bounding_box())
    open_more_fields(drawer)
    assert_min_target(drawer.locator(".drawer-more .row-control"))
    assert_borderless_rows(drawer)
    assert_no_horizontal_overflow(page)


#: The windows the composer is checked in, as (width, height): the phone, a
#: third of a wide screen (past 720px the sheet lays out in two columns), the
#: same third too short for the task, so it scrolls, half of a screen, and a
#: window wide enough for the side panel, where the field heads the comments.
_COMPOSER_WINDOWS = ((390, _PHONE_H), (853, _PHONE_H), (853, 500), (960, _PHONE_H), (1280, _PHONE_H))

_COMPOSER_BOXES = """
(drawer) => {
  const box = (el) => { const r = el.getBoundingClientRect(); return { left: r.left, width: r.width, top: r.top, bottom: r.bottom }; };
  const composer = drawer.querySelector('.drawer-body .comment-composer:not(.comment-edit-wrap)');
  const sheet = box(drawer);
  sheet.width = drawer.clientWidth;
  sheet.overflows = drawer.scrollHeight > drawer.clientHeight;
  const others = [...drawer.querySelector('.drawer-body').children].filter((el) => el !== composer);
  return { composer: box(composer), sheet: sheet, comments: box(drawer.querySelector('.drawer-comments')),
           contentBottom: Math.max(...others.map((el) => el.getBoundingClientRect().bottom)) };
}
"""


def walk_drawer_composer_widths(browser: Browser, base: str) -> None:
    """At every width the comment field belongs to the task detail: on the
    sheet it spans the sheet edge to edge, held to its foot when the task
    scrolls and following the last block when it does not; in the side panel
    it sits under the Comments heading."""
    kitchen_id = next(int(t["id"]) for t in _get(base, "/api/tasks?q=Kitchen")["items"] if t["title"] == "Kitchen")
    width, height = _COMPOSER_WINDOWS[0]
    context = browser.new_context(viewport={"width": width, "height": height}, color_scheme="light")
    try:
        page = context.new_page()
        page.goto(f"{base}/#task/{kitchen_id}")
        drawer = page.locator("#taskDrawer")
        expect(drawer.locator("#drawerTitle")).to_have_value("Kitchen")
        for width, height in _COMPOSER_WINDOWS:
            page.set_viewport_size({"width": width, "height": height})
            sheet = width < 1024
            # the drawer redraws as the window crosses the sheet breakpoint
            expect(drawer.locator(".comment-composer-pinned")).to_have_count(1 if sheet else 0)
            boxes = drawer.evaluate(_COMPOSER_BOXES)
            composer = boxes["composer"]
            frame = boxes["sheet"] if sheet else boxes["comments"]
            at = (width, height, boxes)
            assert abs(composer["left"] - frame["left"]) <= 1, at
            assert abs(composer["width"] - frame["width"]) <= 1, at
            if sheet and frame["overflows"]:
                assert abs(composer["bottom"] - frame["bottom"]) <= 1, at
            elif sheet:
                assert 0 <= composer["top"] - boxes["contentBottom"] <= 32, at
            if height < _PHONE_H:
                assert frame["overflows"], at
            assert_no_horizontal_overflow(page)
    finally:
        context.close()
