"""Story 07 — Phone (Step 7/13, issue #8).

    Open the tailnet URL on the phone → Add to Home Screen → Today tab → add
    a task → Board carousel swipe → open a drawer full-screen → tap a folder
    chip → the copy-path fallback is shown.

WebKit device emulation (iOS-class) against the **seeded** disposable
instance (``tests/fixtures/seed.py`` — synthetic data, the only dataset
allowed on screen). What a browser can prove of the story:

- the install metadata a phone reads before "Add to Home Screen": the
  manifest is reachable and well-formed (``standalone``, 192/512 + maskable
  icons all 200), the iOS meta tags and touch icon are in the shell;
- 390×844: Today is the landing tab → the + opens the quick-add dialog and
  adds a task from Today (#80) → the
  Board is a one-column scroll-snap carousel and a swipe (scroll) moves the
  active column → a card opens the drawer full-screen → the folder chip
  carries the ref as a taskos:// opener link (a tap shows the path to copy —
  story 09) → the theme toggle persists across a reload;
- a 430-wide leg (the larger phones) of the same carousel;
- the vendored geometry contract at 320 / 390 / 430 / 772: no horizontal
  overflow, ≥ 44 px targets on the nav pill + the column strip;
- the slim row's tap targets (#311): the completion circle, the open target and
  the kebab — real 44px boxes that share no pixel, the kebab at the row's right
  edge, the whole row ≤ 61px — while its meta line, on #392's budget (no part but
  the project name cut at 390px; links in the menu), is passive; the date moves through the
  kebab's "Move…" sheet (``dialog#dateDialog`` on a coarse pointer, #107);
  rows inset in a rounded card at the page gutter;
- the drawer's parent tools (#468): Change parent opens the picker as a
  full-screen sheet (no sideways scroll, 44px controls), the filter narrows it
  to open tasks that are not the task or its children, a tap files the task
  under the pick, Remove parent takes it back out;
- the row's swipes, with synthetic touch pointers (#311): left opens the date
  sheet and writes nothing, a touch starting in the 20px edge zone is ignored,
  right completes with Undo. The feel of the gesture on a real iPhone is the
  owner's checklist (story 29);
- a long-press on a row, with synthetic touch pointers (#1133): it enters
  Select mode with the row ticked, a tap adds another; a scroll, a short press
  and the kebab do not;
- the /login page renders (phone + desktop shot) and signs in with the token
  against an instance booted with a temp config that carries one — the cookie
  comes back and the shell loads; a second member's own token (#474) signs in
  as them, and Settings reads "Signed in as" their name. The non-loopback gate itself is unit-level
  (``tests/api/auth/test_auth.py``: a spoofed client address gets 401 / a redirect).

Screenshots the validation record links to:

    docs/screenshots/story-07-phone-1-phone.png    Today, the landing tab (390)
    docs/screenshots/story-07-phone-2-phone.png    quick-added task in Today
    docs/screenshots/story-07-phone-3-phone.png    Board carousel after a swipe
    docs/screenshots/story-07-phone-4-phone.png    drawer full-screen, folder chip
    docs/screenshots/story-07-phone-5-phone.png    dark theme persisted (Today)
    docs/screenshots/story-07-phone-6-phone.png    Board carousel at 430 wide
    docs/screenshots/story-07-phone-7-phone.png    /login on the phone
    docs/screenshots/story-07-phone-8-desktop.png  /login on the desktop
    docs/screenshots/story-07-phone-9-phone.png    a slim row's tap targets (#311)
    docs/screenshots/story-07-phone-10-phone.png   the date sheet, a date beside each phrase (#391)
    docs/screenshots/story-07-phone-11-phone.png   the parent picker, full-screen (#468)
    docs/screenshots/story-07-phone-12-phone.png   Settings → Available features, every block on (light)
    docs/screenshots/story-07-phone-13-phone.png   the same group in dark with Time off
    docs/screenshots/story-07-phone-14-phone.png   the Filters sheet at 390×664, light
    docs/screenshots/story-07-phone-15-phone.png   the same sheet in dark
    docs/screenshots/story-07-phone-16-phone.png   Quick-add with its folder picker open at 390×664, light
    docs/screenshots/story-07-phone-17-phone.png   the same in dark
    docs/screenshots/story-07-phone-18-phone.png   Settings → Time categories at 390×664, Done pinned
    docs/screenshots/story-07-phone-19-phone.png   History, a run of two changes expanded (light)
    docs/screenshots/story-07-phone-20-phone.png   History filtered to Date moved (dark)
    docs/screenshots/story-07-phone-26-phone.png   two rows ticked after a long-press (#1133)

What no browser can prove — the real iPhone install over the tailnet HTTPS
URL — is recorded **not verified** in docs/validation/story-07-phone.md with
the owner's checklist.
"""

from __future__ import annotations

import json
import os
import re
import tomllib
from datetime import timedelta
from pathlib import Path

import pytest
from playwright.sync_api import Browser, Locator, Page, Playwright, expect

from tests.e2e._features_steps import (
    assert_default_feature_rows,
    assert_empty_groups_follow_switches,
    assert_group_labels_back,
    walk_opt_in_row,
)
from tests.e2e._geometry import (
    assert_min_target,
    assert_no_horizontal_overflow,
    assert_no_overlap,
    effective_rects,
)
from tests.e2e._history_steps import walk_history
from tests.e2e._login_steps import walk_login
from tests.e2e._sheet_fit import walk_other_sheets_fit, walk_sheets_fit
from tests.e2e._ui import (
    HOLD_JS,
    SWIPE_JS,
    assert_control_boundaries,
    assert_crumb_trail,
    assert_date_sheet,
    board_mode,
    close_filter_sheet,
    leave_settings,
    open_filter_sheet,
)
from tests.e2e.conftest import E2E_ANCHOR, dismiss_toasts, settle, shot

PHONE = {"width": 390, "height": 844}
PHONE_LG = {"width": 430, "height": 932}
COLUMNS = ["inbox", "todo", "standby", "done"]
# E2E_HEADED=1 shows the WebKit window — the headed walk of the same story.
HEADLESS = os.environ.get("E2E_HEADED", "") != "1"


def _col(page: Page, key: str):
    """A Status-mode column (#396)."""
    return page.locator(f"#paneBoard .board-status .board-col[data-col='{key}']")


def _in_view(page: Page, width: int) -> list[str]:
    """The Status columns whose left edge is inside the viewport (an empty one
    is collapsed away on the phone, so it has no box)."""
    boxes = {k: _col(page, k).bounding_box() for k in COLUMNS}
    return [k for k, b in boxes.items() if b and 0 <= b["x"] < width - 1]


def _phone_context(pw: Playwright, viewport: dict, scheme: str = "light"):
    return pw.new_context(
        viewport=viewport, device_scale_factor=3, is_mobile=True, has_touch=True, color_scheme=scheme,
    )


def _row_meta_and_menu(page: Page, shots: Path, meta, project, row):
    """The passive meta line and the row's menu."""
    expect(meta.locator(".action-row-meta-text")).to_have_text(project["title"])
    expect(meta.locator(".trow-count")).to_have_text(["1", "1"])
    expect(meta.locator(".trow-folder, .trow-ai, .trow-issue, .trow-person")).to_have_count(0)
    # ... and at 390px nothing but the project name (the words) loses a pixel
    # to the ellipsis: the tail and every figure in it end inside the line,
    # their text whole.
    # Measured once the web font is in — the fallback is narrower and hid it.
    settle(page)
    cut = meta.evaluate("""m => { const edge = m.getBoundingClientRect().right;
      // a part is cut when it ends past the line, or when the line gave it
      // less than its own max-content width (an ellipsized chip label) —
      // compared in subpixels against an out-of-flow clone: a chip a
      // fraction of a pixel short already paints "Block…", and
      // scrollWidth rounds that away
      const narrow = el => {
        const twin = el.cloneNode(true);
        twin.style.cssText = 'position:absolute;visibility:hidden;width:max-content;flex:none';
        m.appendChild(twin);
        const want = twin.getBoundingClientRect().width;
        twin.remove();
        return el.getBoundingClientRect().width < want - 0.01; };
      const tail = m.querySelector('.action-row-meta-tail');
      return [tail, ...tail.children]
        // (the tail's own width is not measured against a clone: its leading dot
        // is drawn only beside the words, which the clone has no sibling to ask)
        .filter(p => p.getBoundingClientRect().right > edge + 0.5 || (p !== tail && narrow(p)))
        // the overshoot in px names how much room a wider system face (iOS's) would need
        .map(p => p.className + ' ' + p.textContent + ' +' + Math.round(p.getBoundingClientRect().right - edge) + 'px'); }""")
    assert cut == [], cut
    expect(row.locator(".trow-move")).to_be_hidden()       # the verb is a fine pointer's; a phone swipes
    row.locator(".trow-kebab").tap()
    expect(page.locator(".row-menu [data-action='folder']")).to_be_visible()
    expect(page.locator(".row-menu [data-action='ai']")).to_be_visible()
    expect(page.locator(".row-menu [data-action='change-date']")).to_contain_text("Move…")
    row.locator(".trow-kebab").tap()
    expect(page.locator(".row-menu")).to_have_count(0)
    # the real targets: 44px boxes that share no pixel, inside the card —
    # the open target and the kebab; a touch screen draws no completion
    # circle (#350: swipe right, or the drawer's status, closes a task)
    expect(row.locator(".trow-done")).to_be_hidden()
    targets = row.locator(".trow-main, .trow-kebab")
    expect(targets).to_have_count(2)
    assert_no_overlap(targets)
    assert_min_target(row.locator(".trow-kebab"))
    box = row.bounding_box()
    assert box
    for t in effective_rects(targets):
        assert t.effective.height >= 44, t
        assert t.effective.top >= box["y"] - 0.5, (t, box)
        assert t.effective.bottom <= box["y"] + box["height"] + 0.5, (t, box)
    # one title line + one meta line and a hairline (<= 61px), the kebab at the right edge
    assert box["height"] <= 61, box
    # inset on the phone: the row sits in a rounded card at the page gutter,
    # the same 12px the Time tab's cards keep, never touching the screen edge
    vw = page.viewport_size["width"]
    assert abs(box["x"] - 12) <= 1.5 and abs((vw - box["x"] - box["width"]) - 12) <= 1.5, (box, vw)
    assert row.evaluate("el => getComputedStyle(el.parentElement).borderTopLeftRadius") == "16px"
    kebab_box = row.locator(".trow-kebab").bounding_box()
    assert kebab_box and abs((box["x"] + box["width"]) - (kebab_box["x"] + kebab_box["width"])) <= 8, (kebab_box, box)
    shot(page, shots / "story-07-phone-9-phone.png")

    # the date is changed through the kebab -> "Move…": on a coarse
    # pointer that is the dialog sheet, and its "Pick a date..." is the
    # reveal-and-click fallback (#50), since showPicker() opens nothing on touch
    row.locator(".trow-kebab").tap()
    page.locator(".row-menu [data-action='change-date']").tap()
    sheet = page.locator("dialog#dateDialog")
    expect(sheet).to_be_visible()
    expect(sheet.locator("h2")).to_have_text("Move to a date")
    expect(page.locator(".snooze-pop")).to_have_count(0)
    assert not page.locator("#taskDrawer").is_visible(), "the date action opened the drawer"
    return box, sheet


def _row_date_sheet_and_undo(page: Page, base: str, shots: Path, row, sheet, task):
    """The date sheet from the row, and its undo."""
    # the date sheet (#391): push-outs first, each phrase beside its date,
    # every option a full-width 44px row that holds both on one line
    assert_date_sheet(sheet.locator(".snooze-menu.date-sheet"), base)
    assert_min_target(sheet.locator(".snooze-opt"))
    assert_no_horizontal_overflow(page)
    shot(page, shots / "story-07-phone-10-phone.png")
    sheet.locator(".snooze-pick").tap()
    expect(sheet.locator(".due-date")).to_have_class(re.compile(r"\bis-visible\b"))
    # "Set date" commits the picked day - the row re-renders on the new date
    # (today, so it stays on Today)
    new_due = E2E_ANCHOR.isoformat()
    sheet.locator(".due-date").evaluate(
        "(el, v) => { el.value = v; el.dispatchEvent(new Event('change', {bubbles: true})); }", new_due)
    # The sheet closes the moment the pick lands, which is *before* the
    # write and the refresh: `to_be_hidden` alone passes with the row still
    # on the old date, and a single 5 s `expect` on the row then reads one
    # slow write as "no effect". Wait in the order they happen: the bulk
    # POST (bounded by the context's 15 s, and a pick that never sends one
    # fails here by name), then the sheet, then the redrawn row.
    with page.expect_response(
        lambda r: r.request.method == "POST" and r.url.endswith("/api/tasks/bulk")
    ) as written:
        sheet.locator(".date-set").tap()
    assert written.value.ok, f"the date pick's write answered {written.value.status}"
    expect(sheet).to_be_hidden()
    expect(page.locator(f"#paneToday .trow[data-id='{task['id']}'] .trow-due")).to_have_attribute(
        "title", new_due)
    assert page.request.get(f"{base}/api/tasks/{task['id']}").json()["due"] == new_due
    page.wait_for_load_state("networkidle")

    # Swipe (#311): a sideways touch on the row runs its two actions. These
    # are synthetic touch pointers, so they prove the wiring, not the feel
    # (that is the owner's iPhone walk): left opens the date sheet and
    # writes nothing, a touch starting in the 20px edge zone is ignored,
    # right completes with Undo.
    row = page.locator(f"#paneToday .trow[data-id='{task['id']}']")
    expect(row).to_have_class(re.compile(r"\bis-swipeable\b"))
    row.locator(".trow-main").evaluate(SWIPE_JS, [300, 100])
    expect(sheet).to_be_visible()
    expect(sheet.locator("h2")).to_have_text("Move to a date")
    sheet.locator(".detail-close").tap()
    expect(sheet).to_be_hidden()
    assert page.request.get(f"{base}/api/tasks/{task['id']}").json()["due"] == new_due
    row.locator(".trow-main").evaluate(SWIPE_JS, [5, 250])
    expect(row.locator(".trow-reveal")).to_have_count(0)
    expect(row).not_to_have_class(re.compile(r"\bis-(swiping|leaving)\b"))
    assert page.request.get(f"{base}/api/tasks/{task['id']}").json()["status"] == "standby"
    row.locator(".trow-main").evaluate(SWIPE_JS, [100, 300])
    toast = page.locator("#toast")
    expect(toast).to_contain_text("Completed")
    expect(toast.locator(".toast-action")).to_have_text("Undo (Z)")
    expect(page.locator(f"#paneToday .trow[data-id='{task['id']}']")).to_have_count(0)
    assert page.request.get(f"{base}/api/tasks/{task['id']}").json()["status"] == "done"
    toast.locator(".toast-action").tap()
    expect(page.locator(f"#paneToday .trow[data-id='{task['id']}']")).to_be_visible()
    assert page.request.get(f"{base}/api/tasks/{task['id']}").json()["status"] == "standby"   # Undo puts the status back
    # Let the re-renders the writes kicked off finish before the row's task is
    # deleted below: pulling it out from under the in-flight GETs aborts
    # them, and WebKit reports an aborted request as a page error.
    page.wait_for_load_state("networkidle")
    # A swipe can be set to a one-tap due push (Settings → Row actions): left
    # then moves the due date with no sheet, the same toast and Undo, and the
    # start date is never written. A device that saved the old snooze entry
    # keeps working: the stored id follows to its due twin.
    due_before = page.request.get(f"{base}/api/tasks/{task['id']}").json()["due"]
    page.evaluate("localStorage.setItem('task-os.rowactions', JSON.stringify({left: 'snooze-tomorrow'}))")
    page.reload()
    row = page.locator(f"#paneToday .trow[data-id='{task['id']}']")
    expect(row).to_have_class(re.compile(r"\bis-swipeable\b"))
    row.locator(".trow-main").evaluate(SWIPE_JS, [300, 100])
    toast = page.locator("#toast")
    expect(toast).to_contain_text("Due tomorrow")
    expect(sheet).to_be_hidden()
    moved = page.request.get(f"{base}/api/tasks/{task['id']}").json()
    assert moved["starts"] is None and moved["due"] != due_before
    toast.locator(".toast-action").tap()
    expect(toast).to_contain_text("Undone")
    undone = page.request.get(f"{base}/api/tasks/{task['id']}").json()
    assert (undone["starts"], undone["due"]) == (None, due_before)
    page.evaluate("localStorage.removeItem('task-os.rowactions')")
    page.reload()
    page.wait_for_load_state("networkidle")
    return row


def _drawer_parent_tools_on_phone(page: Page, base: str, shots: Path, blocker, box, project, row, task) -> None:
    """The drawer's parent picker as a full-screen sheet."""
    # The breadcrumb is the parent picker's button on the phone too: one tap
    # opens it as a full-screen sheet over the full-screen drawer.
    row.locator(".trow-main").tap()
    drawer = page.locator("#taskDrawer")
    expect(drawer.locator("#drawerTitle")).to_have_value("Wire the moisture sensor")
    expect(drawer.locator(".drawer-crumbs .crumb")).to_have_text([project["title"]])
    assert_min_target(drawer.locator(".drawer-crumbs"))
    assert_crumb_trail(drawer)
    drawer.locator(".drawer-change-parent").tap()
    picker = page.locator("dialog#parentDialog")
    expect(picker).to_be_visible()
    expect(picker.locator("h2")).to_have_text("Parent")
    vp = page.viewport_size
    box = picker.bounding_box()
    assert box and box["width"] >= vp["width"] - 0.5 and box["height"] >= vp["height"] - 0.5, (box, vp)
    filt = picker.locator(".parent-filter")
    assert filt.bounding_box()["height"] >= 44
    assert_min_target(picker.locator(".parent-opt:visible"))
    assert_no_horizontal_overflow(page)
    # the list scrolls, not the sheet, so the title, Close and the filter stay on screen (#1134)
    assert picker.evaluate("d => d.scrollHeight - d.clientHeight") <= 1
    # with a parent, No parent heads the picker, one tap away
    expect(picker.locator(".parent-recent .parent-none")).to_be_visible()
    # the task itself and its child are not offered; the placeholder counts the tree
    offered = picker.locator(".parent-card > .parent-list .parent-opt-title").all_inner_texts()
    assert "Wire the moisture sensor" not in offered and "Solder the header pins" not in offered, offered
    assert "Order the sensor cable" in offered and project["title"] in offered, offered
    expect(filt).to_have_attribute("placeholder", f"Filter {len(offered)} open tasks")
    shot(page, shots / "story-07-phone-11-phone.png")
    filt.fill("sensor cable")
    expect(picker.locator(".parent-opt:visible")).to_have_count(1)
    picker.locator(".parent-opt:visible").tap()
    expect(picker).to_be_hidden()
    expect(drawer.locator(".drawer-crumbs .crumb")).to_have_text(["Order the sensor cable"])
    assert page.request.get(f"{base}/api/tasks/{task['id']}").json()["parent_id"] == blocker["id"]
    # the name column is as wide as its longest name, and every value starts on
    # one line, at most --space-md after that name (#1033)
    column = drawer.locator(".prop-list").evaluate(
        "list => { const q = s => [...list.querySelectorAll(s)].map(e => { const r = document.createRange();"
        " r.selectNodeContents(e); return [e.getBoundingClientRect().left, r.getBoundingClientRect().right]; });"
        " const lefts = q('.prop-val, .prop-input').map(b => Math.round(b[0]));"
        " return {lefts: [...new Set(lefts)], gap: Math.min(...lefts) - Math.max(...q('.prop-key').map(b => b[1]))}; }")
    assert len(column["lefts"]) == 1 and 0 < column["gap"] <= 17, column
    # No parent, from the Parent row: two taps, no confirmation
    drawer.locator(".prop-row[data-field='parent']").tap()
    picker.locator(".parent-none").tap()
    expect(drawer.locator(".drawer-crumbs .crumb-root")).to_have_text("Top level")
    assert page.request.get(f"{base}/api/tasks/{task['id']}").json()["parent_id"] is None
    drawer.locator(".drawer-close").tap()
    expect(drawer).to_be_hidden()
    page.wait_for_load_state("networkidle")


def _walk_row_tap_targets(page: Page, base: str, shots: Path) -> None:
    """The slim row's tap targets on a phone: done circle · open · kebab (#311, #107).

    The row is `[circle] [title + one passive meta line] [kebab]`. Nothing on
    the meta line is a button or a link, so a tap anywhere in the middle opens
    the drawer and the real targets (the open button, the kebab) can never
    share a pixel with a meta chip. Re-dating is one gesture away: a swipe left,
    or the kebab's "Move…", opens the shared date sheet, which on a coarse
    pointer is the `dialog#dateDialog` sheet (the phone's own surface, not the
    desktop popover).

    The row it measures is built here rather than borrowed from the seed, with
    every part #392's meta budget allows — so the 390px line is as full as a
    real row's can get — and a folder and an AI link the budget keeps in the
    menu. Deleted again at the end.
    """
    # Build the row *before* the only navigation: `page.request` talks to the
    # instance directly and needs no loaded document, and loading the app twice
    # in a row let WebKit abort the first load's fetches mid-flight — which the
    # `pageerror` assertion below then (intermittently) caught as a page error.
    def post(path: str, body: dict) -> dict:
        res = page.request.post(f"{base}{path}", data=json.dumps(body), headers={"content-type": "application/json"})
        assert res.ok, res.text()
        return res.json()

    # The row with every part #392's meta budget allows: a due date, a blocker,
    # an exception status, High, a project with a long name (the one part that
    # may ellipsize), a child task and a comment — plus a folder and an AI link,
    # which the budget moves off the row and into its menu.
    project = post("/api/tasks", {"title": "Garden irrigation controller and moisture sensor network rebuild"})
    blocker = post("/api/tasks", {"title": "Order the sensor cable"})
    task = post("/api/tasks", {
        "title": "Wire the moisture sensor",
        # overdue, so Today lists it: the phone's own list, and the one whose
        # rows swipe (the phone Board's columns swipe sideways already)
        "due": (E2E_ANCHOR - timedelta(days=1)).isoformat(),
        "folder_ref": "{user}/code/garden-bot",
        "parent_id": project["id"], "status": "standby", "priority": "high",
    })
    post(f"/api/tasks/{task['id']}/links", {
        "url": "https://claude.ai/code/session_01SeedExampleTapTargets0", "label": "sensor session", "kind": "ai",
    })
    post("/api/tasks", {"title": "Solder the header pins", "parent_id": task["id"]})
    post(f"/api/tasks/{task['id']}/comments", {"body": "Cable arrives Thursday."})
    post(f"/api/tasks/{task['id']}/blockers", {"blocker_id": blocker["id"]})
    try:
        # a blocked task is on Today only while its pill is pressed (#100)
        page.goto(f"{base}/?status=standby,blocked")
        page.locator("nav.tabs .tab[data-tab='today']").tap()
        row = page.locator(f"#paneToday .trow[data-id='{task['id']}']")
        expect(row).to_be_visible()
        # the meta line is passive: text and chips, nothing to tap
        meta = row.locator(".trow-meta")
        expect(meta.locator(".trow-due")).to_have_count(1)
        expect(meta.locator("button, a")).to_have_count(0)
        assert row.locator(".trow-due").evaluate("el => el.tagName") != "BUTTON", "the date is a control again"
        # #392's budget: exception chips only, in the one neutral tone (no red
        # mark, no medium/low mark); the link glyphs left the row for its menu
        flags = meta.locator(".trow-flag")
        expect(flags).to_have_text(["Blocked", "Standby", "High"])
        assert set(flags.evaluate_all("els => els.map(e => e.dataset.tone)")) == {"neutral"}
        box, sheet = _row_meta_and_menu(page, shots, meta, project, row)
        row = _row_date_sheet_and_undo(page, base, shots, row, sheet, task)
        _drawer_parent_tools_on_phone(page, base, shots, blocker, box, project, row, task)
    finally:
        # the project takes the task and its child with it — unless the parent
        # tools' leg took the task out of it, so the task goes on its own too
        page.request.delete(f"{base}/api/tasks/{project['id']}")
        page.request.delete(f"{base}/api/tasks/{task['id']}")
        page.request.delete(f"{base}/api/tasks/{blocker['id']}")


def _bulk_status_reads_whole(page: Page) -> None:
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


def _walk_long_press(page: Page, base: str, shots: Path) -> None:
    """A long-press on a row enters Select mode with it ticked (#1133), in Today
    (a swipeable row) and on the Board (a row with no swipe)."""
    page.goto(f"{base}/")
    page.locator("nav.tabs .tab[data-tab='today']").tap()
    rows = page.locator("#paneToday section.today .trow")
    expect(rows.nth(1)).to_be_visible()
    # a scroll that starts on a row, a short press and a press on the kebab
    # are not a long-press
    rows.first.locator(".trow-main").evaluate(HOLD_JS, [30, 700])
    rows.first.locator(".trow-main").evaluate(HOLD_JS, [0, 200])
    rows.first.locator(".trow-kebab").evaluate(HOLD_JS, [0, 700])
    expect(page.locator("#paneToday .trow.has-select")).to_have_count(0)
    page.keyboard.press("Escape")                          # the kebab's click opened its menu
    expect(page.locator(".row-menu")).to_have_count(0)
    first, second = (rows.nth(i).get_attribute("data-id") for i in (0, 1))
    row = page.locator(f"#paneToday section.today .trow[data-id='{first}']")
    assert row.locator(".trow-main").evaluate("el => getComputedStyle(el).webkitUserSelect") == "none"
    row.locator(".trow-main").evaluate(HOLD_JS, [0, 700])
    # ticked, and the release's click neither unticked it nor opened it
    expect(row).to_have_class(re.compile(r"\bis-selected\b"))
    count = page.locator("#todayBulk .bulk-count")
    expect(count).to_have_attribute("aria-label", "1 selected")
    expect(page.locator("#taskDrawer")).to_be_hidden()
    page.locator(f"#paneToday section.today .trow[data-id='{second}'] .trow-main").tap()
    expect(count).to_have_attribute("aria-label", "2 selected")
    _bulk_status_reads_whole(page)
    shot(page, shots / "story-07-phone-26-phone.png")
    page.keyboard.press("Escape")
    expect(page.locator("#paneToday .trow.has-select")).to_have_count(0)
    page.locator("nav.tabs .tab[data-tab='board']").tap()
    board_mode(page, "status")
    card = page.locator("#paneBoard .board-status .trow").first
    expect(card).to_be_visible()
    card.scroll_into_view_if_needed()
    expect(card).not_to_have_attribute("draggable", "true")   # a lift would take the press
    card.locator(".trow-main").evaluate(HOLD_JS, [0, 700])
    expect(page.locator("#boardBulk .bulk-count")).to_have_attribute("aria-label", "1 selected")
    page.keyboard.press("Escape")
    page.wait_for_load_state("networkidle")


# ---------------------------------------------------------- phone story

def test_phone_install_metadata_and_story(
    seeded_webapp: str, authed_webapp: str, playwright: Playwright, browser: Browser, shots: Path
) -> None:
    # History first, while the seeded instance holds no change of the owner's
    # own: it lists exactly what its leg writes (folded in, #858).
    walk_history(playwright.webkit.launch(headless=HEADLESS), lambda b, s: _phone_context(b, PHONE, s), seeded_webapp, shots)
    _phone_story(seeded_webapp, playwright, shots)
    # Settings → Available features rides the same function, on the same
    # instance and after the phone story: folded in so the e2e suite does not grow.
    _available_features(seeded_webapp, playwright, shots)
    # Every sheet on a short phone rides the same function too.
    _sheets_fit_short_phone(seeded_webapp, playwright, shots)
    # The /login walk rides the same test function on its own token-configured
    # instance: folded in so the e2e suite stays within its node budget (#457,
    # the #96 / #279 precedent) — same steps, same shots.
    walk_login(playwright.webkit.launch(headless=HEADLESS), lambda b: _phone_context(b, PHONE),
               authed_webapp, browser, shots)


def _assert_features_note_clear_of_card(page: Page) -> None:
    """The status line under the features group sits below the card, on the
    heading's left edge: a negative top margin pulls it into the card."""
    note = page.locator("#paneSettings .settings-features-note")
    expect(note).not_to_be_empty()
    rects = page.evaluate(
        "() => {"
        " const r = s => document.querySelector(s).getBoundingClientRect();"
        " const card = r(\"#paneSettings .settings-group[aria-labelledby='settingsGroupFeatures']\");"
        " const note = r('#paneSettings .settings-features-note');"
        " return {gap: note.top - card.bottom, noteLeft: note.left, headingLeft: r('#settingsGroupFeatures').left};"
        "}"
    )
    assert rects["gap"] >= 6, rects
    assert abs(rects["noteLeft"] - rects["headingLeft"]) <= 1, rects


def _assert_rows_survive_reopen(page: Page, group: Locator) -> None:
    """Opening Settings re-reads the feature list; the rows are updated in place, so a row
    held before the re-read is the same connected element after it."""
    page.evaluate("() => { window.__heldRow = document.querySelector('[data-feature-key=\"time\"]'); }")
    leave_settings(page, tap=True)
    with page.expect_response(lambda r: r.url.endswith("/api/features") and r.request.method == "GET"):
        page.locator("#settingsBtn").tap()
    expect(group.locator(".settings-feature")).to_have_count(8)
    assert page.evaluate("() => window.__heldRow && window.__heldRow.isConnected"), (
        "a feature row was rebuilt by the re-read on open"
    )


def _available_features(base: str, playwright: Playwright, shots: Path) -> None:
    """Settings → Available features at 390 wide: a block switched off leaves the
    app (its tab, its rows, its routes) and the choice survives a reload; switched
    on it is back. Light first, then dark."""
    wk = playwright.webkit.launch(headless=HEADLESS)
    try:
        context = _phone_context(wk, PHONE)
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(f"{base}/")
        time_tab = page.locator("nav.tabs .tab[data-tab='time']")
        expect(time_tab).to_be_visible()
        page.locator("#settingsBtn").tap()
        group = page.locator("#paneSettings .settings-group[aria-labelledby='settingsGroupFeatures']")
        assert_default_feature_rows(group)
        _assert_rows_survive_reopen(page, group)
        assert_min_target(group.locator(".toggle"))
        assert_no_horizontal_overflow(page)
        page.locator("#settingsGroupFeatures").scroll_into_view_if_needed()
        shot(page, shots / "story-07-phone-12-phone.png")

        walk_opt_in_row(page, group)

        # Off: the tab, the Time Settings row and the routes go; nothing else does.
        switch = group.locator("[data-feature-key='time'] .toggle")
        switch.tap()
        expect(switch).to_have_attribute("aria-checked", "false")
        expect(page.locator("html")).to_have_attribute("data-features-off", "time")
        _assert_features_note_clear_of_card(page)
        expect(page.locator("#paneSettings [data-settings-sheet='timecats']")).to_be_hidden()
        assert page.request.get(f"{base}/api/time/meta").status == 409
        assert page.request.get(f"{base}/api/board").status == 200
        # The modal page hides the phone's pill: the tabs are read once it closes.
        leave_settings(page, tap=True)
        expect(time_tab).to_be_hidden()
        expect(page.locator("nav.tabs .tab:visible")).to_have_count(4)
        # Off is the machine's, kept across a reload and served on the page itself.
        page.reload()
        expect(page.locator("html")).to_have_attribute("data-features-off", "time")
        expect(time_tab).to_be_hidden()
        assert_no_horizontal_overflow(page)
        context.close()

        # Dark, with Time still off: the same group, the off row read as off.
        context = _phone_context(wk, PHONE, "dark")
        page = context.new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(f"{base}/")
        expect(page.locator("html")).to_have_attribute("data-theme", "dark")
        page.locator("#settingsBtn").tap()
        group = page.locator("#paneSettings .settings-group[aria-labelledby='settingsGroupFeatures']")
        expect(group.locator("[data-feature-key='time'] .settings-feature-state")).to_have_text("Off on this machine")
        page.locator("#settingsGroupFeatures").scroll_into_view_if_needed()
        shot(page, shots / "story-07-phone-13-phone.png")

        # Every block off at once: each key owns something tagged on the page, and
        # all of it leaves the layout (the one CSS rule, read from the computed style).
        for key in ("calendar", "issues", "email", "ai", "mirror"):
            assert page.request.put(f"{base}/api/features/{key}", data={"enabled": False}).status == 200
        page.reload()
        expect(page.locator("html")).to_have_attribute("data-features-off", "time calendar issues email ai mirror")
        tagged = page.evaluate(
            "() => [...document.querySelectorAll('[data-feature]')].map(e => "
            "[e.dataset.feature, getComputedStyle(e).display])"
        )
        assert {k for k, _ in tagged} == {"time", "calendar", "issues", "email", "ai", "mirror"}, tagged
        assert all(display == "none" for _, display in tagged), tagged
        assert_empty_groups_follow_switches(page)

        # On again: the tab and its routes are back, with no restart.
        for key in ("calendar", "issues", "email", "ai", "mirror"):
            assert page.request.put(f"{base}/api/features/{key}", data={"enabled": True}).status == 200
        page.reload()
        expect(page.locator("#paneSettings")).to_be_visible()      # `#settings` reopens it on a reload
        assert_group_labels_back(page)
        group = page.locator("#paneSettings .settings-group[aria-labelledby='settingsGroupFeatures']")
        group.locator("[data-feature-key='time'] .toggle").tap()
        expect(page.locator("html")).not_to_have_attribute("data-features-off", re.compile("."))
        _assert_features_note_clear_of_card(page)
        leave_settings(page, tap=True)
        expect(page.locator("nav.tabs .tab[data-tab='time']")).to_be_visible()
        assert page.request.get(f"{base}/api/time/meta").status == 200
        # A reload aborts the fetch that was in flight; webkit reports that as a page error.
        errors = [e for e in errors if "access control checks" not in e]
        assert errors == [], errors
        context.close()
    finally:
        wk.close()


def _sheets_fit_short_phone(base: str, playwright: Playwright, shots: Path) -> None:
    """Every sheet a phone can open fits a short screen (walks in `_sheet_fit.py`)."""
    wk = playwright.webkit.launch(headless=HEADLESS)
    try:
        context = _phone_context(wk, PHONE)
        walk_sheets_fit(context, base, shots)
        context.close()
        context = _phone_context(wk, PHONE)
        walk_other_sheets_fit(context)
        context.close()
    finally:
        wk.close()


def _home_screen_metadata(page: Page, base: str, shots: Path):
    """Step 0: the Add to Home Screen metadata."""
    # 0. "Add to Home Screen" metadata: manifest + icons reachable, iOS tags present.
    manifest_href = page.locator("link[rel='manifest']").get_attribute("href")
    assert manifest_href, "no <link rel=manifest>"
    res = page.request.get(f"{base}{manifest_href}")
    assert res.status == 200, res.status
    manifest = res.json()
    assert manifest["name"] == "task-os" and manifest["display"] == "standalone"
    assert manifest["start_url"] == "/" and manifest["scope"] == "/"
    sizes = {(i["sizes"], i.get("purpose", "any")) for i in manifest["icons"]}
    assert {("192x192", "any"), ("512x512", "any"), ("512x512", "maskable")} <= sizes, sizes
    for icon in manifest["icons"]:
        r = page.request.get(f"{base}{icon['src']}")
        assert r.status == 200 and r.headers.get("content-type", "").startswith("image/png"), icon
    expect(page.locator("meta[name='apple-mobile-web-app-capable']")).to_have_attribute("content", "yes")
    expect(page.locator("meta[name='apple-mobile-web-app-title']")).to_have_attribute("content", "task-os")
    touch = page.locator("link[rel='apple-touch-icon']").get_attribute("href")
    assert touch and page.request.get(f"{base}{touch}").status == 200
    viewport = page.locator("meta[name='viewport']").get_attribute("content") or ""
    assert "viewport-fit=auto" in viewport and "width=device-width" in viewport
    expect(page.locator("meta[name='apple-mobile-web-app-status-bar-style']")).to_have_attribute(
        "content", "black-translucent"
    )
    assert page.locator("meta[name='theme-color']").count() >= 1

    # 1. Fresh phone → Today is the landing tab.
    expect(page.locator("nav.tabs .tab.active")).to_have_attribute("data-tab", "today")
    expect(page.locator("#paneToday section.today .trow").first).to_be_visible()
    # /perf-review waits on the selector `.fleet.toml` declares as "ready"; it has to match
    # the landing view, or the load check reports it unmeasured.
    fleet = tomllib.loads((Path(__file__).resolve().parents[2] / ".fleet.toml").read_text(encoding="utf-8"))
    expect(page.locator(fleet["perf"]["review"]["ready_selector"]).first).to_be_visible()
    assert_no_horizontal_overflow(page)
    shot(page, shots / "story-07-phone-1-phone.png")
    return sizes


def _quick_add_from_today(page: Page, base: str, shots: Path) -> None:
    """Step 2: quick-add from Today on the phone."""
    # 2. Quick-add from Today: the + opens the one dialog (#80) and a task
    #    due today lands in the due list.
    page.locator("#paneToday .quick-add-btn").tap()
    quick_add = page.locator("#quickAdd")
    expect(quick_add).to_be_visible()
    # WebKit paints no box-shadow on a native <select>: every field here
    # draws a real 3:1 boundary instead (#339, WCAG 1.4.11)
    assert_control_boundaries(quick_add)
    qa = quick_add.locator(".quick-add-input")
    qa.fill("Water the balcony plants today")
    # the parse lands in the Due field, where it can still be corrected (#80)
    expect(quick_add.locator(".quick-add-due")).to_have_value(E2E_ANCHOR.isoformat())
    qa.press("Enter")
    expect(quick_add).to_be_hidden()
    expect(page.locator("#toast")).to_contain_text("Water the balcony plants")
    added = page.locator("#paneToday section.today .trow", has=page.locator(".trow-title", has_text=re.compile(r"^Water the balcony plants$")))
    expect(added).to_be_visible()
    # todo: the hand-made default (#148); the row carries it as data-status.
    expect(added).to_have_attribute("data-status", "todo")
    new_id = int(added.get_attribute("data-id"))
    detail = page.request.get(f"{base}/api/tasks/{new_id}").json()
    assert detail["title"] == "Water the balcony plants" and detail["due"] is not None
    shot(page, shots / "story-07-phone-2-phone.png")


def _board_status_carousel(page: Page, shots: Path, sizes):
    """Step 3: the Board's one-column Status carousel."""
    # 3. Board, Status mode (#396): one-column carousel; a swipe (scroll)
    #    moves the active column. The empty Done column is collapsed away.
    page.locator("nav.tabs .tab[data-tab='board']").tap()
    expect(page.locator("#paneBoard")).to_be_visible()
    board_mode(page, "status")
    columns = page.locator("#paneBoard .board-status")
    assert columns.evaluate("el => getComputedStyle(el).scrollSnapType").startswith("x")
    strip = page.locator("#paneBoard .board-strip-btn:not(.is-empty)")
    expect(strip).to_have_count(3)
    assert_min_target(strip)
    assert_no_overlap(strip)
    # the Board opens on Todo (the working column); exactly one column in view
    visible = _in_view(page, PHONE["width"])
    assert visible == ["todo"], visible
    # swipe left (a scroll of one column width) → Standby becomes the active column
    columns.evaluate("el => el.scrollBy({left: el.clientWidth, behavior: 'auto'})")
    expect(page.locator(".board-strip-btn[data-col='standby']")).to_have_class(re.compile(r"\bactive\b"))
    visible = _in_view(page, PHONE["width"])
    assert visible == ["standby"], visible
    assert_no_horizontal_overflow(page)
    dismiss_toasts(page)   # the quick-add toast outlives the swipe by a load-dependent margin; the shot must not carry it by chance
    shot(page, shots / "story-07-phone-3-phone.png")

    # 4. Row → drawer full-screen; the folder chip carries the ref (Step 9 made it an opener link).
    columns.evaluate("el => el.scrollBy({left: -el.clientWidth, behavior: 'auto'})")   # swipe back → todo
    expect(page.locator(".board-strip-btn[data-col='todo']")).to_have_class(re.compile(r"\bactive\b"))
    kitchen = page.locator("#paneBoard .trow", has=page.locator(".trow-title", has_text=re.compile(r"^Kitchen$"))).first
    kitchen_col = kitchen.evaluate("el => el.closest('.board-col').dataset.col")
    page.locator(f".board-strip-btn[data-col='{kitchen_col}']").tap()          # the strip is the column switcher
    expect(page.locator(f".board-strip-btn[data-col='{kitchen_col}']")).to_have_class(re.compile(r"\bactive\b"))
    # #392: the row's folder is off the meta line (its budget) — the folder
    # opens from the row's menu, and the drawer shows it; the row's targets
    # are the open button and the kebab.
    expect(kitchen.locator(".trow-meta .trow-folder")).to_have_count(0)
    expect(kitchen.locator(".trow-meta button, .trow-meta a")).to_have_count(0)
    # One glyph size on the meta line: a count's glyph reads no heavier than
    # the repeat arrows (round 2 of #74).
    sizes = kitchen.locator(".trow-meta .icon").evaluate_all(
        "els => els.map(e => { const r = e.getBoundingClientRect();"
        " return [Math.round(r.width), Math.round(r.height)]; })")
    assert sizes and all(sz == [16, 16] for sz in sizes), sizes
    # ONE locator, so every rect is measured in a single evaluate_all:
    # the Board is a scroll-snapping carousel and two separate
    # measurements can land at different scroll offsets.
    expect(kitchen.locator(".trow-done")).to_be_hidden()      # no circle on touch (#350)
    row_targets = kitchen.locator(".trow-main, .trow-kebab")
    expect(row_targets).to_have_count(2)
    assert_no_overlap(row_targets)
    assert_min_target(kitchen.locator(".trow-kebab"))
    row_box = kitchen.bounding_box()
    assert row_box
    for t in effective_rects(row_targets):
        assert t.effective.top >= row_box["y"] - 0.5, (t, row_box)
        assert t.effective.bottom <= row_box["y"] + row_box["height"] + 0.5, (t, row_box)
    main_box = kitchen.locator(".trow-main").bounding_box()
    kebab_box = kitchen.locator(".trow-kebab").bounding_box()
    assert main_box and kebab_box
    assert main_box["height"] >= 44, main_box
    # one title line + one meta line and a hairline (<= 61px); the kebab at the right edge
    assert row_box["height"] <= 61, row_box
    assert abs((row_box["x"] + row_box["width"]) - (kebab_box["x"] + kebab_box["width"])) <= 8, (kebab_box, row_box)
    kitchen.locator(".trow-main").tap()
    drawer = page.locator("#taskDrawer")
    expect(drawer).to_be_visible()
    expect(drawer.locator("#drawerTitle")).to_have_value("Kitchen")
    return drawer, visible


def _code_line_and_drawer(page: Page, shots: Path, drawer) -> None:
    """The title under the head, and the full-screen drawer."""
    # On the phone the head (the breadcrumb, ⋯ and close) sits ABOVE the
    # title, which spans the sheet, and a long title wraps to more lines
    # instead of clipping sideways (textarea + fit, no ellipsis).
    title_el = drawer.locator("#drawerTitle")
    head_box = drawer.locator(".drawer-head").bounding_box()
    t_box = title_el.bounding_box()
    assert head_box and t_box and head_box["y"] + head_box["height"] <= t_box["y"] + 1, (head_box, t_box)
    one_line_h = title_el.evaluate("el => el.clientHeight")
    wrapped = title_el.evaluate(
        "el => { const v = el.value;"
        " el.value = 'a very long task title that would have clipped off the right edge before round two';"
        " el.dispatchEvent(new Event('input'));"
        " const grown = {h: el.clientHeight, fits: el.scrollWidth <= el.clientWidth + 1};"
        " el.value = v; el.dispatchEvent(new Event('input')); return grown; }")
    assert wrapped["h"] > one_line_h and wrapped["fits"], (one_line_h, wrapped)
    box = drawer.bounding_box()
    assert box and box["x"] <= 1 and box["width"] >= PHONE["width"] - 2 and box["height"] >= PHONE["height"] - 2, box
    # Step 9: the chip is a taskos:// link (the per-PC opener); on a phone a
    # tap shows the path to copy instead of navigating (story 09 walks that).
    # The folder leads the drawer's row of link pills, the links after it (#394).
    chip = drawer.locator(".drawer-pill-row .chip-folder").first
    expect(chip).to_be_visible()
    expect(chip).to_have_text("kitchen")  # last segment; full ref lives in the title
    assert chip.evaluate("el => el.tagName") == "A"
    assert (chip.get_attribute("href") or "").startswith("taskos://open?ref=%7Bonedrive%7D")
    link_chip = drawer.locator(".drawer-pill-row .chip-folder", has_text="Kitchen folder")
    expect(link_chip).to_have_text(re.compile("Kitchen folder"))
    assert "{onedrive}/house/kitchen" in (link_chip.get_attribute("title") or "")   # the unresolved ref, per PC
    assert_min_target(drawer.locator(".drawer-close"))
    dismiss_toasts(page)                                     # clear the quick-add toast
    shot(page, shots / "story-07-phone-4-phone.png")
    drawer.locator(".drawer-close").tap()
    expect(drawer).to_be_hidden()


def _dark_theme_persists(page: Page, context, base: str, shots: Path, errors, visible, wk):
    """Step 5: dark theme, kept across a reload."""
    # 5. Theme toggle → dark; a reload keeps it (localStorage) and the tab.
    page.locator("nav.tabs .tab[data-tab='today']").tap()
    page.locator("#themeToggle").tap()
    expect(page.locator("html")).to_have_attribute("data-theme", "dark")
    page.reload()
    expect(page.locator("html")).to_have_attribute("data-theme", "dark")
    expect(page.locator("nav.tabs .tab.active")).to_have_attribute("data-tab", "today")
    expect(page.locator("#paneToday section.today .trow").first).to_be_visible()
    shot(page, shots / "story-07-phone-5-phone.png")
    assert errors == [], errors
    context.close()

    # 5b. The slim row's tap targets (#311) and the date changed through
    # the kebab's sheet (#107) — the meta line itself is passive.
    context = _phone_context(wk, PHONE)
    page = context.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    _walk_row_tap_targets(page, base, shots)
    _walk_long_press(page, base, shots)
    assert errors == [], errors
    context.close()

    # 6. The 430-wide leg: same carousel, one column at a time.
    context = _phone_context(wk, PHONE_LG)
    page = context.new_page()
    page.goto(f"{base}/")
    page.locator("nav.tabs .tab[data-tab='board']").tap()
    board_mode(page, "status")
    wrap = page.locator("#paneBoard .board-status").bounding_box()
    first = _col(page, "inbox").bounding_box()
    pad = page.locator("#paneBoard .board-status").evaluate("el => parseFloat(getComputedStyle(el).paddingLeft)")
    assert wrap and first and abs(first["width"] - (wrap["width"] - 2 * pad)) < 2, (wrap, first, pad)
    visible = _in_view(page, PHONE_LG["width"])
    assert len(visible) == 1, visible
    assert_no_horizontal_overflow(page)
    shot(page, shots / "story-07-phone-6-phone.png")
    context.close()
    return context, page


def _geometry_across_widths(page: Page, context, base: str, wk) -> None:
    """Step 7: the geometry contract across the phone widths and the tablet edge."""
    # 7. Geometry contract across the phone widths + the tablet edge.
    for width in (320, 390, 430, 772):
        context = _phone_context(wk, {"width": width, "height": 844})
        page = context.new_page()
        page.goto(f"{base}/")
        expect(page.locator("#paneToday section.today .trow").first).to_be_visible()
        assert_no_horizontal_overflow(page)
        tabs = page.locator("nav.tabs .tab")
        # The vendored nav is the floating pill on the phone widths (fixed)
        # and the desktop segmented control at 772 (its own, smaller
        # geometry). Four tabs (#350) leave every pill tab past the 44px
        # floor even at 320 wide.
        pill = page.locator("nav.tabs").evaluate("el => getComputedStyle(el).position") == "fixed"
        assert pill == (width < 772), (width, pill)
        if pill:
            assert_min_target(tabs)
        assert_no_overlap(tabs)
        page.locator("nav.tabs .tab[data-tab='board']").tap()
        layout = open_filter_sheet(page, "paneBoard").locator(".board-modes .segmented-item, .scope-switch .segmented-item")
        assert_min_target(layout)
        close_filter_sheet(page)
        assert_no_horizontal_overflow(page)
        board_mode(page, "status")
        expect(page.locator(".board-strip-btn").first).to_be_visible()
        assert_min_target(page.locator(".board-strip-btn:not(.is-empty)"))
        assert_no_horizontal_overflow(page)
        context.close()


def _phone_story(base: str, playwright: Playwright, shots: Path) -> None:
    try:
        wk = playwright.webkit.launch(headless=HEADLESS)
    except Exception as exc:  # noqa: BLE001 — a missing browser is a hard failure, named
        pytest.fail(f"WebKit is required for the phone story: {exc}")
    try:
        context = _phone_context(wk, PHONE)
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(f"{base}/")
        sizes = _home_screen_metadata(page, base, shots)
        _quick_add_from_today(page, base, shots)
        drawer, visible = _board_status_carousel(page, shots, sizes)
        _code_line_and_drawer(page, shots, drawer)
        context, page = _dark_theme_persists(page, context, base, shots, errors, visible, wk)
        _geometry_across_widths(page, context, base, wk)
    finally:
        wk.close()
