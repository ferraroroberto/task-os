"""The e2e stories' UI checks and gestures, shared by every story.

Contrast and field-boundary measurements (the design review's COLOR-03 and
LAYOUT-03, read from the computed style), the synthetic row swipe, and the
openers for the filter sheet, the Settings sheets and the drawer's More fields
— each the way a user reaches it. The capture rules (`shot`, `settle`) and the
disposable instances stay in `conftest.py`.
"""

from __future__ import annotations

import re
import urllib.parse
from datetime import date

from playwright.sync_api import Locator, Page, expect

from tests.e2e._geometry import assert_no_horizontal_overflow
from tests.e2e.conftest import _get

# WCAG 1.4.11's floor for a field boundary, and how /design-review's COLOR-03
# finds one: the field's own border, else its inset 1px edge, else the bordered
# wrapper hugging it (two levels up, at most twice its height), else its fill.
# Read from the computed style, so an engine that drops a declaration (WebKit
# paints no box-shadow on a native <select>, #339) fails here as it renders.
_BOUNDARY_MIN = 3.0
# The colour maths both contrast checks share: a CSS colour as RGBA (through a
# canvas, so any syntax the engine paints), compositing, WCAG luminance and
# ratio, and the background an element sits on, composited up its ancestors.
_COLOR_JS = """
  const cv = document.createElement('canvas').getContext('2d');
  const rgba = (c) => { cv.clearRect(0,0,1,1); cv.fillStyle = '#000'; cv.fillStyle = c; cv.fillRect(0,0,1,1);
    const d = cv.getImageData(0,0,1,1).data; return [d[0], d[1], d[2], d[3] / 255]; };
  const over = (f, b) => [0,1,2].map(i => f[i] * f[3] + b[i] * (1 - f[3])).concat([1]);
  const lum = (c) => { const f = v => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
    return 0.2126 * f(c[0]) + 0.7152 * f(c[1]) + 0.0722 * f(c[2]); };
  const ratio = (a, b) => { const x = lum(a), y = lum(b); return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05); };
  const bgOf = (el) => { const stack = []; for (let n = el; n && n.nodeType === 1; n = n.parentElement) {
      const c = rgba(getComputedStyle(n).backgroundColor); if (c[3] > 0) { stack.push(c); if (c[3] >= 0.999) break; } }
    let base = [255, 255, 255, 1]; for (let i = stack.length - 1; i >= 0; i--) base = over(stack[i], base); return base; };
"""
_CONTROL_BOUNDARIES_JS = """(root) => {""" + _COLOR_JS + """
  const border = (s) => (parseFloat(s.borderTopWidth) || 0) > 0 && rgba(s.borderTopColor)[3] > 0 ? rgba(s.borderTopColor) : null;
  const inset = (s) => { const m = /^(rgba?\\([^)]*\\)) 0px 0px 0px [1-9][\\d.]*px inset$/.exec(s.boxShadow); return m ? rgba(m[1]) : null; };
  const out = [];
  root.querySelectorAll('input:not([type=hidden]):not([type=checkbox]):not([type=radio]), select, textarea').forEach((el) => {
    const r = el.getBoundingClientRect(); if (!r.width || !r.height) return;
    let host = el, s = getComputedStyle(el);
    if (!border(s) && !inset(s) && rgba(s.backgroundColor)[3] === 0) {
      for (let a = el.parentElement, i = 0; a && i < 2; a = a.parentElement, i++) { const as = getComputedStyle(a);
        if (border(as) && a.getBoundingClientRect().height <= r.height * 2 + 2) { host = a; s = as; break; } } }
    const surface = bgOf(host.parentElement || host);
    const edge = border(s) || inset(s) || (rgba(s.backgroundColor)[3] > 0 ? rgba(s.backgroundColor) : null);
    out.push({field: el.id || el.className || el.tagName, ratio: edge ? Math.round(ratio(over(edge, surface), surface) * 100) / 100 : 1});
  });
  return out;
}"""


#: What counts as a row's control, as the design review's LAYOUT-03 counts it.
_ROW_CONTROLS = 'a[href], button, select, input:not([type="hidden"]), textarea, [role=button]'

#: The action-row budget besides the row itself: a leading toggle, one extra
#: action and a trailing accessory (design.md action-row).
ROW_CONTROLS_MAX = 3

_ROW_EXTRAS_JS = """(rows, sel) => rows.map(row => {
  // a closed swipe pane's button has a box but is visibility: hidden
  const vis = c => { const r = c.getBoundingClientRect(); return r.width > 0 && r.height > 0
    && getComputedStyle(c).visibility !== 'hidden'; };
  const ctl = [...row.querySelectorAll(sel)].filter(vis);
  const rw = row.getBoundingClientRect().width;
  const main = ctl.reduce((a, c) => (!a || c.getBoundingClientRect().width > a.getBoundingClientRect().width) ? c : a, null);
  return (main && main.getBoundingClientRect().width >= rw * 0.5) ? ctl.length - 1 : ctl.length;
})"""


def assert_action_row_budget(rows: Locator) -> list[int]:
    """Every row in *rows* carries at most the action-row budget of controls (#350).

    Counted the way the design review's LAYOUT-03 counts them: every visible
    interactive element in the row, minus a main one that spans half of it.
    Returns the per-row counts.
    """
    counts = rows.evaluate_all(_ROW_EXTRAS_JS, _ROW_CONTROLS)
    assert counts and max(counts) <= ROW_CONTROLS_MAX, f"rows over the action-row budget: {counts}"
    return counts


_TEXT_CONTRAST_JS = """(el) => {""" + _COLOR_JS + """
  const bg = bgOf(el);
  return Math.round(ratio(over(rgba(getComputedStyle(el).color), bg), bg) * 100) / 100;
}"""


def text_contrast(text: Locator) -> float:
    """WCAG contrast of *text*'s colour against the background it sits on (#339)."""
    return text.evaluate(_TEXT_CONTRAST_JS)


# A sideways touch on a row, as synthetic Pointer Events (the shared swipe.js, #311):
# `row.locator(".trow-main").evaluate(SWIPE_JS, [x0, x1])`. It proves the wiring
# — which action a side runs — not the feel of the gesture, which is the
# owner's iPhone walk.
SWIPE_JS = """(el, [x0, x1]) => {
  const r = el.getBoundingClientRect();
  const y = r.top + r.height / 2;
  const fire = (type, x) => el.dispatchEvent(new PointerEvent(type, {
    pointerId: 7, pointerType: 'touch', isPrimary: true, bubbles: true, clientX: x, clientY: y }));
  fire('pointerdown', x0);
  for (let i = 1; i <= 8; i++) fire('pointermove', x0 + (x1 - x0) * i / 8);
  fire('pointerup', x1);
}"""


# A touch held on an element: `evaluate(HOLD_JS, [dy, ms])` presses, travels
# `dy` down, stays `ms` and lifts, then sends the click WebKit may send after a
# release — to whatever is under the finger by then, as a browser would.
HOLD_JS = """async (el, [dy, ms]) => {
  const r = el.getBoundingClientRect();
  const x = r.left + r.width / 2, y = r.top + r.height / 2;
  const fire = (type, py) => el.dispatchEvent(new PointerEvent(type, {
    pointerId: 9, pointerType: 'touch', isPrimary: true, bubbles: true, clientX: x, clientY: py }));
  fire('pointerdown', y);
  if (dy) fire('pointermove', y + dy);
  await new Promise(done => setTimeout(done, ms));
  fire('pointerup', y + dy);
  if (ms >= 500 && !dy) document.elementFromPoint(x, y)?.click();
}"""


# A page served over plain HTTP has no clipboard API, so a copy goes through a
# selected textarea. What was taken is recorded on the copy event: nothing, when
# the textarea sits in the page a modal made inert.
_NO_CLIPBOARD_JS = """() => {
  Object.defineProperty(navigator, 'clipboard', { value: undefined, configurable: true });
  window.__copied = null;
  document.addEventListener('copy', () => {
    window.__copied = (document.activeElement && document.activeElement.value) || '';
  });
}"""


def copy_without_clipboard(page: Page, control: Locator, *, tap: bool = False) -> str | None:
    """Press *control* on a page with no clipboard API; return what the copy took
    (None when nothing was copied). The API is put back afterwards."""
    page.evaluate(_NO_CLIPBOARD_JS)
    try:
        control.tap() if tap else control.click()
        return page.evaluate("window.__copied")
    finally:
        page.evaluate("delete navigator.clipboard")


def open_filter_sheet(page: Page, pane: str) -> Locator:
    """Open the one filter sheet from *pane*'s filter button, like a user would (#395).

    *pane* is the pane's id (``paneBoard``, ``paneToday``, ``paneJournal``,
    ``paneSearch``); the sheet is the shared ``#filterSheet`` dialog, drawn for
    the tab that opened it. Already open → returned as it is.
    """
    sheet = page.locator("#filterSheet")
    if not sheet.evaluate("el => el.open"):
        page.locator(f"#{pane} .filter-open").click()
    expect(sheet).to_be_visible()
    return sheet


def close_filter_sheet(page: Page) -> None:
    """Close the filter sheet with its Done button (it is modal: the page under
    it takes no clicks while it is up)."""
    sheet = page.locator("#filterSheet")
    if sheet.evaluate("el => el.open"):
        sheet.locator(".filter-done").click()
    expect(sheet).to_be_hidden()


def open_pick(sheet: Locator, name: str) -> Locator:
    """Open one multi-pick dropdown of the filter sheet (``status``, ``person``,
    ``labels``) by its closed control, as a person does. Already open → as it is."""
    pick = sheet.locator(f".filter-pick[data-name='{name}']")
    panel = pick.locator(".filter-pick-panel")
    if not panel.is_visible():
        pick.locator(".filter-pick-open").click()
    expect(panel).to_be_visible()
    return pick


def picked_chips(sheet: Locator, name: str) -> Locator:
    """The removable chips in *name*'s closed control: what is picked."""
    return sheet.locator(f".filter-pick[data-name='{name}'] .filter-pill")


def filter_button(page: Page, pane: str) -> Locator:
    """*pane*'s filter button: its count and its name say what is on (#395)."""
    return page.locator(f"#{pane} .filter-open")


def press_in_sheet(page: Page, pane: str, selector: str, *, tap: bool = False) -> None:
    """Open *pane*'s Filters & sort sheet, press one control in it, close it with Done.

    The view toggles (the Board's Week · Status, Tasks · Issues · All, the person
    row) are rows of the sheet, so a story reaches each of them the way a person
    does: the filter button, the control, Done. *selector* is looked up inside
    #filterSheet. *tap* presses with touch, for the phone legs.
    """
    sheet = open_filter_sheet(page, pane)
    control = sheet.locator(selector)
    if tap:
        control.tap()
    else:
        control.click()
    close_filter_sheet(page)


def enter_select_from_sheet(page: Page, pane: str, *, tap: bool = False) -> None:
    """Enter Select mode from *pane*'s Filters & sort sheet: the "Select tasks" row, like a user would.

    The row's button turns Select mode on and closes the sheet itself, so there is
    no Done to press; the strip's toggle then reads Done.
    """
    sheet = open_filter_sheet(page, pane)
    button = sheet.locator(".filter-sheet-row[data-name='select'] button")
    expect(button).to_have_text("Select")
    if tap:
        button.tap()
    else:
        button.click()
    expect(sheet).to_be_hidden()
    expect(page.locator(f"#{pane} [data-select-toggle]")).to_have_attribute("aria-pressed", "true")


def board_mode(page: Page, mode: str) -> None:
    """Press the Board's Week · Status segment (#396) in its sheet, like a user would.

    Week is the default; the pick is remembered on the device, so one press per
    browser context holds across reloads and tab presses. The Planner tab must be
    showing.
    """
    sheet = open_filter_sheet(page, "paneBoard")
    seg = sheet.locator(f".board-modes [data-mode='{mode}']")
    seg.click()
    expect(seg).to_have_attribute("aria-pressed", "true")
    close_filter_sheet(page)
    expect(page.locator(f"#paneBoard .board-{mode}")).to_be_visible()


def open_settings_sheet(page: Page, key: str, *, tap: bool = False) -> Locator:
    """Settings → one row's sheet, like a user would (#397).

    Presses the header gear when Settings is not up, then the row whose sheet
    is *key* (``issues``, ``mirror``, ``archive``, … — the row's
    ``data-settings-sheet``). Returns the sheet's body, which carries the id of
    the Settings card it replaced (``#issuesCard`` …), so a story reads the same
    ids it always did. *tap* presses with touch, for the phone legs.
    """
    press = (lambda loc: loc.tap()) if tap else (lambda loc: loc.click())
    if not page.locator("#paneSettings").is_visible():
        # The shell's markup ships a lit tab and the gear before app.js has run,
        # so a press on a page that has only just navigated (a sign-in) lands on
        # a button with no handler yet. The build line is empty until boot has
        # bound the gear and fetched /api/version: the first sign of a live app.
        expect(page.locator("#buildReadout")).to_contain_text("Build:")
        press(page.locator("#settingsBtn"))
        expect(page.locator("#paneSettings")).to_be_visible()
    press(page.locator(f"#paneSettings [data-settings-sheet='{key}']"))
    body = page.locator(f"#settingsSheet .settings-sheet-section[data-sheet='{key}']")
    expect(body).to_be_visible()
    return body


def close_settings_sheet(page: Page) -> None:
    """Close the open Settings sheet with its Done button (#397)."""
    sheet = page.locator("#settingsSheet")
    if sheet.is_visible():
        sheet.locator(".settings-sheet-done").click()
    expect(sheet).to_be_hidden()


def leave_settings(page: Page, *, tap: bool = False) -> None:
    """Close the Settings page (and its sheet first) back to the tab under it.

    The page is a modal dialog: while it is up the tab bar is inert, so a story
    leaves it the way a user does, Done then the page's close, before it
    presses a tab."""
    press = (lambda loc: loc.tap()) if tap else (lambda loc: loc.click())
    sheet = page.locator("#settingsSheet")
    if sheet.is_visible():
        press(sheet.locator(".settings-sheet-done"))
        expect(sheet).to_be_hidden()
    settings = page.locator("#paneSettings")
    if settings.is_visible():
        press(settings.locator(".settings-page-close"))
    expect(settings).to_be_hidden()


def assert_control_boundaries(scope: Locator) -> list[float]:
    """Every visible field under *scope* draws a boundary of at least 3:1 against its surface.

    Returns the measured ratios (so a story can name them); fails on the first
    field under the floor, or when *scope* holds no visible field at all.
    """
    found = scope.evaluate(_CONTROL_BOUNDARIES_JS)
    assert found, "no visible input, select or textarea to measure"
    low = [f for f in found if f["ratio"] < _BOUNDARY_MIN]
    assert not low, f"field boundary under {_BOUNDARY_MIN}:1 (WCAG 1.4.11): {low}"
    return [f["ratio"] for f in found]


#: The date chips, nearest first — snooze.js DUE_OPTIONS.
DUE_SHEET = [
    ("today", "Today"), ("tomorrow", "Tomorrow"), ("this friday", "This Fri"), ("this weekend", "Weekend"),
    ("next week", "Next week"), ("upcoming monday", "Next Mon"), ("end of month", "Month end"),
]


def assert_date_sheet(menu: Locator, base: str) -> None:
    """The date chips (the row's date sheet and the drawer's Due block are one
    grid): each phrase over the date the server resolves it to today — the date
    a pick writes — then Pick…, four across."""
    phrases = ",".join(p for p, _ in DUE_SHEET)
    resolved = _get(base, "/api/dates?phrases=" + urllib.parse.quote(phrases))["dates"]
    days = [date.fromisoformat(resolved[p]) for p, _ in DUE_SHEET]
    opts = menu.locator(".snooze-opt[data-phrase]")
    expect(opts.locator(".snooze-opt-label")).to_have_text([label for _, label in DUE_SHEET])
    expect(opts.locator(".snooze-opt-date")).to_have_text([f"{d:%a} {d.day} {d:%b}" for d in days])
    chips = menu.locator(".date-chips > .date-chip")
    expect(chips).to_have_count(len(DUE_SHEET) + 1)
    tops = [round(chips.nth(i).bounding_box()["y"]) for i in range(len(DUE_SHEET) + 1)]
    assert len(set(tops)) == 2 and tops[:4] == [tops[0]] * 4, f"the chips are not a 4 x 2 grid: {tops}"
    cut = opts.locator(".snooze-opt-label").evaluate_all(
        "els => els.filter(e => e.scrollWidth > e.clientWidth + 1).map(e => e.textContent)")
    assert not cut, f"chip labels cut short: {cut}"


def assert_crumb_trail(drawer: Locator) -> None:
    """The breadcrumb is one button on the head's line, inside the drawer, and
    it is the parent picker's: its name says so."""
    crumbs = drawer.locator(".drawer-crumbs")
    expect(crumbs).to_have_attribute("aria-label", re.compile(r"^Change parent of "))
    b, box = crumbs.bounding_box(), drawer.bounding_box()
    close = drawer.locator(".drawer-close").bounding_box()
    assert b and box and close
    assert b["x"] >= box["x"] - 0.5 and b["x"] + b["width"] <= close["x"] + 0.5, (b, close)
    assert abs((b["y"] + b["height"] / 2) - (close["y"] + close["height"] / 2)) <= 4, (b, close)


def open_links_editor(drawer: Locator) -> Locator:
    """Unfold the folder and link editors under the drawer's Links row and
    return them; on a drawer that already shows them this only checks."""
    toggle = drawer.locator(".prop-links-edit")
    if toggle.get_attribute("aria-expanded") != "true":
        toggle.click()
    editor = drawer.locator(".drawer-links-editor")
    expect(editor).to_be_visible()
    return editor


_BOXED_FIELDS = """(root) => {
  // read in the field's own row: a filled row steps its muted colour
  const mutedOf = (e) => {
    const probe = document.createElement('i');
    probe.style.color = 'var(--muted)';
    e.closest('.settings-row').appendChild(probe);
    const muted = getComputedStyle(probe).color;
    probe.remove();
    return muted;
  };
  const fields = [...root.querySelectorAll('.settings-row :is(input:not([type=date]), select)')].filter((e) => e.offsetWidth);
  return { seen: fields.length, bad: fields.filter((e) => {
    const s = getComputedStyle(e);
    return parseFloat(s.borderTopWidth) > 0 || s.boxShadow !== 'none' || s.backgroundColor !== 'rgba(0, 0, 0, 0)' || s.color !== mutedOf(e);
  }).map((e) => e.getAttribute('aria-label')), outside: [...root.querySelectorAll('input:not([type=file]), select')]
    .filter((e) => e.offsetWidth && !e.closest('.settings-row, .folder-picker, .due-date, .drawer-due, .quick-add-row')).map((e) => e.outerHTML.slice(0, 90)) };
}"""


def assert_borderless_rows(drawer: Locator) -> None:
    """Every field the drawer shows sits in a row with no box, its value in the
    muted value colour (#1176)."""
    found = drawer.evaluate(_BOXED_FIELDS)
    assert found["seen"] and not found["bad"] and not found["outside"], found


def pick_prop(page: Page, drawer: Locator, field: str, label: str) -> None:
    """Set a property-list row (Owner, Person, Repeat, Priority) through its
    row menu: the row, then the value's item."""
    drawer.locator(f".prop-row[data-field='{field}']").click()
    page.locator(".prop-menu .row-menu-item", has_text=re.compile(rf"^{re.escape(label)}$")).click()


def open_activity(drawer: Locator) -> Locator:
    """Unfold the drawer's **Activity** and return the disclosure; it stays
    open for the page's life, so on a page that opened it this only checks."""
    activity = drawer.locator("details.drawer-activity")
    expect(activity).to_be_attached()
    if activity.get_attribute("open") is None:
        activity.locator("summary").first.click()
    expect(activity).to_have_attribute("open", "")
    return activity


def open_more_fields(drawer: Locator) -> Locator:
    """Open the drawer's **More fields** and return the disclosure.

    The rare fields and editors (starts, code, blockers, children, the issue
    panel) live there, closed by default. It stays open for the page's life
    once opened, so on a page that already opened it this only checks; a
    fresh load closes it again.
    """
    more = drawer.locator("details.drawer-more")
    expect(more).to_be_attached()
    if more.get_attribute("open") is None:
        more.locator("summary").first.click()
    expect(more).to_have_attribute("open", "")
    return more


def wait_for_boot(page: Page) -> None:
    """Wait until the page's boot has made all of its reads, not just its first wave.

    The app reads in two waves, the second (tasks, today, projects) starting only
    once the first (who is asking) has answered, so a page that has fired `load`
    and has nothing in flight can still be between waves, and WebKit announces the
    wave's requests to the driver after the first one finishes. Real-time network
    quiet (the driver's 500 ms, far longer than that gap, and independent of a fake
    clock) is the one signal that the second wave is over: a test that navigates away
    sooner gets WebKit's "access control checks" page errors for the aborted reads, and
    the request-budget probe counts the wave as part of its visible minute.
    """
    page.wait_for_load_state("networkidle")


class BootSettledPage:
    """A page whose `load` wait also waits out the boot's request waves.

    `measure_request_budget` starts its minute once `load` has settled and nothing is
    in flight; handing it this wrapper makes that point the end of the boot (see
    `wait_for_boot`). Every other call goes to the page itself.
    """

    def __init__(self, page: Page) -> None:
        self._page = page

    def __getattr__(self, name: str):
        return getattr(self._page, name)

    def wait_for_load_state(self, state: str = "load", **kwargs) -> None:
        self._page.wait_for_load_state(state, **kwargs)
        if state == "load":
            wait_for_boot(self._page)


#: What `var(--state-selected)`, the open row's fill, computes to under the page's theme.
_OPEN_FILL_JS = """() => { const p = document.createElement('i'); p.style.background = 'var(--state-selected)';
  document.body.append(p); const c = getComputedStyle(p).backgroundColor; p.remove(); return c; }"""


def assert_open_row(page: Page, row: Locator) -> None:
    """``row`` is the open task's (#1051): with the pointer over the drawer it
    wears the open row's accent tint, it says ``aria-current``, and every marked
    row on the page is a row of that one task."""
    page.locator("#taskDrawer").hover()
    expect(row).to_have_class(re.compile(r"\bis-open\b"))
    expect(row).to_have_attribute("aria-current", "true")
    want = page.evaluate(_OPEN_FILL_JS)
    expect(row).to_have_css("background-color", want)
    # the sliding surface adds no second, translucent tint over the row's own
    assert row.locator(".action-row-swipe-surface").evaluate_all(
        "els => els.every(e => getComputedStyle(e).boxShadow === 'none')"), "the open tint is painted twice"
    assert want != "rgba(0, 0, 0, 0)", want
    marked = page.locator(".is-open").evaluate_all("els => [...new Set(els.map(e => e.dataset.opens))]")
    assert marked == [row.get_attribute("data-opens")], marked


def assert_bulk_status_reads_whole(page: Page) -> None:
    """With every button on the bar, the status select's label fits (#1137),
    on one row of 44px targets, at both common phone widths."""
    before = page.viewport_size
    for width in (390, 430):
        page.set_viewport_size({"width": width, "height": before["height"]})
        bar = page.locator("#todayBulk").evaluate("""bar => {
          const s = bar.querySelector('.bulk-status'), cs = getComputedStyle(s);
          const ctx = document.createElement('canvas').getContext('2d');
          ctx.font = `${cs.fontWeight} ${cs.fontSize} ${cs.fontFamily}`;
          return {
            room: s.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight),
            label: ctx.measureText(s.options[0].text).width,
            boxes: [...bar.querySelectorAll('button, select:not(.bulk-owner-select), .bulk-owner')]
              .map(e => { const r = e.getBoundingClientRect(); return [r.y, r.width, r.height]; }),
          };
        }""")
        assert bar["room"] >= bar["label"], (width, bar)
        assert len(bar["boxes"]) == 6, (width, bar)
        assert len({round(y) for y, _, _ in bar["boxes"]}) == 1, (width, bar)
        assert all(w >= 44 and h >= 44 for _, w, h in bar["boxes"]), (width, bar)
        assert_no_horizontal_overflow(page)
    page.set_viewport_size(before)
