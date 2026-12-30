"""Story 01 — Open the app.

    Tray icon appears → the browser opens http://127.0.0.1:8448 → an empty
    state says "Add your first task" → the theme toggle flips light/dark (and
    persists) → the footer shows the git SHA from /api/version → Settings →
    Data structure shows the app's two databases and copies a diagram.

Walks the story against a disposable instance (see conftest) at 1440×900
desktop (the pytest-playwright browser — Chromium by default) and at 390×844
phone (WebKit, iPhone-class emulation: touch → the floating bottom pill), light
and dark, saving the numbered proof shots the validation record links to:

    docs/screenshots/story-01-open-{1,2}-desktop.png   (light, dark)
    docs/screenshots/story-01-open-{1,2}-phone.png     (light, dark)
    docs/screenshots/story-01-open-3-desktop.png       (Tasks diagram, light)
    docs/screenshots/story-01-open-3-phone.png         (Tasks tables, dark)
    docs/screenshots/story-01-open-4-phone.png         (Settings, Update automatically row)
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

import pytest
from playwright.sync_api import Browser, Page, Playwright, expect

from src.core.schema import SCHEMA_VERSION
from tests.e2e._data_structure_steps import walk_data_structure, walk_data_structure_phone
from tests.e2e._geometry import (
    assert_min_target,
    assert_no_horizontal_overflow,
    assert_no_overlap,
)
from tests.e2e._port_pool import get_json
from tests.e2e._surface import surface
from tests.e2e._ui import (
    BootSettledPage,
    assert_control_boundaries,
    close_settings_sheet,
    open_settings_sheet,
    wait_for_boot,
)
from tests.e2e._uniform import assert_code_off_canvas_subtle
from tests.e2e.budget._request_budget import (
    assert_request_budget,
    measure_request_budget,
    visible_budget,
)
from tests.e2e.conftest import REPO_ROOT, shot

# Five destinations, the pill's ceiling: the Table tab (grid and Tree) went in
# #350, the Archive tab into Settings → Email archiving in #397, Time arrived
# third in #457 and History fourth in #858. Today leads, and is where a first
# visit opens (#319).
TABS = ["Today", "Planner", "Time", "History", "Search"]   # Settings is the header gear (#281)
VIEWS = ["today", "board", "time", "history", "search"]  # the tabs' data-tab ids, in TABS order
HEADINGS = dict(zip(VIEWS, TABS, strict=True))             # what the header names each view (#339)
DESKTOP = {"width": 1440, "height": 900}
PHONE = {"width": 390, "height": 844}
MEASURE = 772
WIDE_VIEWS = ["board", "today"]
MEASURED_VIEWS = ["time", "history", "search", "settings"]


def _version(base: str) -> dict:
    return get_json(base, "/api/version")


def _assert_shell(page: Page, sha: str, landing: str = "today") -> None:
    """The parts of the story every surface must show. ``landing`` is the tab
    a first visit opens on: Today on every pointer (#319) — an empty pane
    carries the first-task prompt."""
    tabs = page.locator("nav.tabs .tab")
    expect(tabs).to_have_count(len(TABS))
    assert tabs.all_inner_texts() == TABS
    expect(page.locator("nav.tabs .tab.active")).to_have_attribute("data-tab", landing)
    # the header is the page's heading and names the view on screen (#339)
    expect(page.locator(".home-head h1.home-title")).to_have_text(HEADINGS[landing])
    pane = "#paneToday" if landing == "today" else "#paneBoard"
    expect(page.locator(f"{pane} .empty-state-message")).to_have_text("Add your first task")
    expect(page.locator("#buildReadout")).to_contain_text(f"Build: {sha}")


def _theme(page: Page) -> str:
    return page.evaluate("document.documentElement.dataset.theme")


def _stored_theme(page: Page) -> str | None:
    return page.evaluate("localStorage.getItem('task-os.theme')")


def test_story_01_open(
    webapp: str, browser: Browser, playwright: Playwright, shots: Path,
) -> None:
    """The whole story in one test — the suite is capped at 15 (CLAUDE.md), so
    a step gets one test and walks its legs in order: the API answers, the
    desktop opens, the phone opens."""
    _api_leg(webapp)
    sha = _version(webapp)["git_sha"]
    # The design-inventory hook finds a test by `surface(` in its own body, not in
    # a leg it delegates to, so the fresh install's Today is tagged here.
    context = browser.new_context(viewport=DESKTOP, color_scheme="light")
    try:
        page = context.new_page()
        page.goto(webapp)
        _assert_shell(page, sha)
        surface(page, "today.list")
        # A fresh install has no password, and Settings says so beside the sheet that sets one.
        page.locator("#settingsBtn").click()
        expect(page.locator("#securityPasswordRow [data-security-password-state]")).to_have_text("Not set")
        surface(page, "settings.pane")
        page.locator("#securityPasswordRow").click()
        expect(page.locator("dialog.security-password")).to_be_visible()
        surface(page, "shared.set-password")
    finally:
        context.close()
    _desktop_leg(webapp, browser, shots, sha)
    _phone_leg(webapp, playwright, shots, sha)
    _request_budget_leg(webapp, browser)
    _update_notices_leg(webapp, browser)


# -------------------------------------------------------- update notices leg

def _update_notices_leg(webapp: str, browser: Browser) -> None:
    """The two "newer build" notices, on answers only a real deploy would give."""
    context = browser.new_context(viewport=DESKTOP, color_scheme="light")
    try:
        page = context.new_page()
        page.route("**/api/restart/startup-check", lambda route: route.fulfill(json={"state": "behind"}))
        page.goto(webapp)
        expect(page.locator("#startupUpdatePrompt")).to_be_visible()
        surface(page, "app.startup-update")
        page.locator("#startupUpdatePrompt .build-prompt-dismiss").click()

        def newer(route) -> None:
            response = route.fetch()
            route.fulfill(response=response, json={**response.json(), "asset_hash": "newer-build"})

        page.route("**/api/version", newer)
        # The watch reads on the return to the foreground: say the tab came back.
        page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        expect(page.locator("#buildPrompt")).to_be_visible()
        surface(page, "app.update-banner")
    finally:
        context.close()


# --------------------------------------------------------- request budget leg

# The one request a hidden tab still makes: the usage log's `session_end` beacon, sent
# once at the moment the tab hides so the last view is not lost. Nothing repeats after it.
HIDE_BEACON = "/api/usage/events"

# The one re-read a return to the tab makes (#1117): the list is read as shown,
# with today's done tasks, and counted.
RETURN_READS = {"/api/tasks/tree": 1, "/api/projects": 1, "/api/tasks": 3, "/api/today": 1, "/api/labels": 1}


def _request_budget_leg(webapp: str, browser: Browser) -> None:
    """The main page in a fake-clock minute visible and a minute hidden: within the
    `.fleet.toml` budget, silent once hidden bar the hide beacon, one catch-up read per path."""
    context = browser.new_context(viewport=DESKTOP, color_scheme="light")
    try:
        reading = measure_request_budget(BootSettledPage(context.new_page()), f"{webapp}/")
    finally:
        context.close()
    assert reading.hidden[HIDE_BEACON] == 1, reading.summary()
    del reading.hidden[HIDE_BEACON]
    returned = {path: reading.catch_up.pop(path, 0) for path in RETURN_READS}
    assert returned == RETURN_READS, reading.summary()
    assert_request_budget(reading, visible_budget(REPO_ROOT))


# --------------------------------------------------------------- API leg

def _api_leg(webapp: str) -> None:
    assert get_json(webapp, "/healthz") == {"ok": True, "service": "task-os"}
    body = _version(webapp)
    assert body["git_sha"] and body["git_sha"] != "unknown"
    assert body["asset_hash"] and body["asset_hash"] != "missing"
    assert body["schema_version"] == SCHEMA_VERSION


# ----------------------------------------------------------- desktop leg

def _desktop_leg(webapp: str, browser: Browser, shots: Path, sha: str) -> None:
    context = browser.new_context(viewport=DESKTOP, color_scheme="light")
    try:
        page = context.new_page()
        page.goto(webapp)
        _assert_shell(page, sha)
        assert _theme(page) == "light"
        # PC-first: the app column uses the full width beside the nav (no 772px
        # cap). At this width the nav is the vendored left rail, so the column
        # runs from the rail's edge to the viewport's, never under it.
        rail = page.locator("nav.tabs").evaluate("el => el.getBoundingClientRect().right")
        app = page.locator("main.app").evaluate(
            "el => { const r = el.getBoundingClientRect(); return {left: r.left, width: r.width}; }")
        assert app["left"] >= rail, f"main.app starts at {app['left']}px, under the {rail}px rail"
        assert app["width"] >= DESKTOP["width"] - rail - 40, f"main.app is {app['width']}px wide — not full width"
        assert_no_horizontal_overflow(page)
        shot(page, shots / "story-01-open-1-desktop.png")

        # Toggle → dark, persisted, survives a reload.
        page.click("#themeToggle")
        expect(page.locator("html")).to_have_attribute("data-theme", "dark")
        assert _stored_theme(page) == "dark"
        shot(page, shots / "story-01-open-2-desktop.png")
        page.reload()
        _assert_shell(page, sha)
        assert _theme(page) == "dark", "theme did not persist across reload"

        # Tab switch persists too (nav-tabs storageKey), then back to light.
        page.click("nav.tabs .tab[data-tab='board']")
        expect(page.locator("#paneBoard")).to_be_visible()
        expect(page.locator("#paneBoard .empty-state-message")).to_have_text("Add your first task")
        page.keyboard.press("Control+K")
        page.fill("#paletteInput", ">go to")
        assert_control_boundaries(page.locator(".palette-input-row"))   # a field box, not a divider (#339)
        page.keyboard.press("Escape")
        page.reload()
        expect(page.locator("nav.tabs .tab.active")).to_have_attribute("data-tab", "board")
        wait_for_boot(page)   # the next navigation must not abort the reload's second wave of reads
        # The Table tab is gone (#350): a browser that stored it, or an old
        # `?view=` / `#table` link, lands on Today with no error, and the keys
        # only that tab read are dropped.
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.evaluate("() => { localStorage.setItem('task-os.tab', 'table');"
                      " localStorage.setItem('task-os.tableView', 'tree');"
                      " localStorage.setItem('task-os.tree.collapsed', '[1]'); }")
        page.goto(f"{webapp}/?view=table#table")
        expect(page.locator("nav.tabs .tab.active")).to_have_attribute("data-tab", "today")
        expect(page.locator("#paneToday")).to_be_visible()
        assert page.evaluate("() => [localStorage.getItem('task-os.tableView'),"
                             " localStorage.getItem('task-os.tree.collapsed')]") == [None, None]
        assert errors == [], errors
        page.click("nav.tabs .tab[data-tab='board']")

        # Width follows the shape of the view (fleet-config#1113, design.md Layout):
        # the two-dimensional tabs span the window, the one-dimensional ones keep the
        # 772px measure. The wide views are declared in `.fleet.toml` (`[design]
        # wide_views`), which fleet-config's design review reads, so this pins the
        # declaration to the rendered widths. Last, because it moves the stored tab.
        _assert_widths(page)
        gear = page.locator("#settingsBtn")
        _walk_settings_over_tab(page, gear)
        _open_palette_from_settings(page, tap=False)
        _walk_text_size(page, tap=False)
        _walk_tab_during_boot(page, webapp)
        expect(page.locator("#paneSettings")).to_be_hidden()
        expect(page.locator("nav.tabs .tab.active")).to_have_attribute("data-tab", "board")
        expect(gear).not_to_have_attribute("aria-current", "page")
        # The header's trailing icon buttons on a task tab: the theme toggle, New
        # task and the gear (#1182). Issue sync lives on the Settings card (story 08)
        # and the command palette is Ctrl+K alone (stories 05 / 10 press it).
        expect(page.locator(".home-head .home-toggle:visible")).to_have_count(3)
        expect(page.locator(".home-head #quickAddBtn")).to_be_visible()
        expect(page.locator("#paletteBtn, #issuesSync")).to_have_count(0)

        page.click("#themeToggle")
        expect(page.locator("html")).to_have_attribute("data-theme", "light")
        assert _stored_theme(page) == "light"
        walk_data_structure(page, shots)

        # Today leads the nav at 1280 as at 1440 and 390, and a deep link still
        # beats the landing tab (#319).
        page.set_viewport_size({"width": 1280, "height": 800})
        _assert_today_leads(page)
        page.goto(f"{webapp}/#search")
        expect(page.locator("nav.tabs")).to_have_attribute("data-active-tab", "search")
        _assert_search_open(page)
    finally:
        context.close()


def _walk_settings_over_tab(page: Page, gear) -> None:
    """The gear opens the Settings page over the tab it covers: a modal dialog,
    so the tab under it stays lit, and its close returns to that tab."""
    expect(gear).to_have_attribute("aria-current", "page")
    expect(page.locator("nav.tabs .tab.active")).to_have_attribute("data-tab", "search")
    page.locator("#paneSettings .settings-page-close").click()
    expect(page.locator("#paneSettings")).to_be_hidden()
    expect(page.locator("#paneSearch")).to_be_visible()
    expect(gear).not_to_have_attribute("aria-current", "page")
    gear.click()
    expect(page.locator("#paneSettings")).to_be_visible()


def _assert_today_leads(page: Page) -> None:
    """Today is the first nav item whichever shape the nav takes — the left rail
    (top-most) or the bottom pill (left-most)."""
    spots = page.locator("nav.tabs .tab").evaluate_all(
        "els => els.map(e => { const r = e.getBoundingClientRect(); return [e.dataset.tab, r.top, r.left]; })")
    assert min(spots, key=lambda s: (round(s[1]), s[2]))[0] == "today", spots


def _pane_width(page: Page, tab: str) -> float:
    if tab == "settings":                 # no tab since #281: the header gear opens it
        if not page.locator("#paneSettings").is_visible():
            page.locator("#settingsBtn").click()
        pane = page.locator("#paneSettings")
        pane.wait_for()
        # the page names itself in its own header, over the tab's
        expect(page.locator("#settingsTitle")).to_have_text("Settings")
        # the Database row's value says what it is in words, not "schema v17" (#339)
        expect(page.locator("#settingsSite")).to_have_text(re.compile(r"^version \d+$"))
        # The page is a full-window dialog; its column is the measure, the
        # cards sitting 20px inside it on each side (settings-group.pageInset).
        return pane.locator(".card.settings-group").first.evaluate("el => el.getBoundingClientRect().width") + 40
    page.locator(f"nav.tabs .tab[data-tab='{tab}']").click()
    pane = page.locator("[role=tabpanel]:not([hidden])")
    pane.wait_for()
    # every view opens with its heading: the header names it (#339)
    expect(page.locator(".home-head h1.home-title")).to_have_text(HEADINGS[tab])
    return pane.evaluate("el => el.getBoundingClientRect().width")


def _assert_widths(page: Page) -> None:
    fleet_toml = Path(__file__).resolve().parents[2] / ".fleet.toml"
    declared = tomllib.loads(fleet_toml.read_text(encoding="utf-8"))["design"]["wide_views"]
    assert declared == WIDE_VIEWS, f".fleet.toml [design] wide_views is {declared}"
    for tab in WIDE_VIEWS:
        width = _pane_width(page, tab)
        if tab == "today":
            # Today is a split view (#336): the list takes the left half and the
            # detail pane the right, so the view spans the window as the two
            # of them, from the list's left edge to the pane's right edge.
            width = page.evaluate(
                "() => document.querySelector('#todayDetailEmpty').getBoundingClientRect().right"
                " - document.querySelector('#paneToday').getBoundingClientRect().left")
        assert width >= DESKTOP["width"] * 0.6, f"{tab} is a declared wide view but is {width}px wide"
    for tab in MEASURED_VIEWS:
        width = _pane_width(page, tab)
        assert MEASURE - 1 <= width <= MEASURE + 1, f"{tab} is one-dimensional and must hold the {MEASURE}px measure, got {width}px"
    # A Settings sheet is the vendored modal over the page (settings-group's
    # detail sheet): centred, narrower than the page's column, never beside it…
    open_settings_sheet(page, "issues")
    sheet_box = page.locator("#settingsSheet").bounding_box()
    assert sheet_box
    assert sheet_box["width"] < MEASURE, sheet_box
    assert abs(sheet_box["x"] + sheet_box["width"] / 2 - DESKTOP["width"] / 2) <= 10, sheet_box
    surface(page, "settings.issues")
    close_settings_sheet(page)
    open_settings_sheet(page, "search")
    surface(page, "settings.search")
    close_settings_sheet(page)
    assert MEASURE - 1 <= _pane_width(page, "settings") <= MEASURE + 1
    # …but the Email archiving report (the Archive tab until then) is a
    # nine-column table: two-dimensional, so its sheet spans the content width.
    open_settings_sheet(page, "archive")
    sheet_box = page.locator("#settingsSheet").bounding_box()
    nav_box = page.locator("nav.tabs").bounding_box()
    assert sheet_box and nav_box
    assert sheet_box["width"] >= (DESKTOP["width"] - nav_box["width"]) * 0.9, (sheet_box, nav_box)
    close_settings_sheet(page)


def _assert_search_open(page: Page) -> None:
    """Search is up, and the empty install's *No tasks yet* is not its header line."""
    expect(page.locator("#paneSearch")).to_be_visible()
    expect(page.locator("#homeHeadStatus")).not_to_have_text("No tasks yet")


def _open_palette_from_settings(page: Page, *, tap: bool) -> None:
    """Settings → Command palette opens the palette (#316): Ctrl+K has no phone
    equivalent since the header lost its palette button (#301). Escape closes
    the palette and leaves the sheet under it (#397); Done closes the sheet, as
    it found them."""
    press = page.tap if tap else page.click
    expect(page.locator("#paneSettings")).to_be_visible()
    # An empty install's *No tasks yet* belongs to the task views: the
    # Settings page keeps its own line about the services.
    expect(page.locator("#settingsHeadStatus")).to_have_text(re.compile(r"\d+ of \d+ services on"))
    open_settings_sheet(page, "palette", tap=tap)
    expect(page.locator("#paletteOpen")).to_be_visible()
    if tap:
        assert_min_target(page.locator("#paletteOpen"))
    press("#paletteOpen")
    expect(page.locator("#palette")).to_be_visible()
    expect(page.locator("#paletteInput")).to_be_focused()
    # the palette foot and the sheet's keys are chips, never the black hole (COMP-17, #426)
    assert_code_off_canvas_subtle(page, min_count=4)
    page.keyboard.press("Escape")
    expect(page.locator("#palette")).not_to_be_visible()
    expect(page.locator("#paletteOpen")).to_be_visible()
    press("#settingsSheet .settings-sheet-done")
    expect(page.locator("#settingsSheet")).to_be_hidden()
    expect(page.locator("#paneSettings")).to_be_visible()


#: The root font-size each Text size step computes to (text-size.css: 93.75% /
#: 100% / 112.5% of the 16px default).
TEXT_STEPS = {"small": 15.0, "default": 16.0, "large": 18.0}


def _walk_tab_during_boot(page: Page, webapp: str) -> None:
    """A tab pressed while boot still loads on `#settings` stays the tab (#328).

    Boot opens Settings only at its very end, after the first reads. The
    `/api/today` read is held here until the Planner tab has been pressed, so the
    press always lands in that window; before the fix the hash it left behind
    made boot cover the Board with Settings again a moment later."""
    held: list = []
    page.route("**/api/today", lambda route: held.append(route))
    try:
        page.goto("about:blank")              # a real boot, not a same-document hash change
        page.goto(f"{webapp}/#settings", wait_until="domcontentloaded")
        page.wait_for_function("() => !!document.querySelector(\"nav.tabs .tab[data-tab='board']\")")
        for _ in range(200):                 # boot asks for it within a second or two
            if held:
                break
            page.wait_for_timeout(50)
        assert held, "boot never asked for /api/today"
        page.click("nav.tabs .tab[data-tab='board']")
        expect(page.locator("nav.tabs .tab.active")).to_have_attribute("data-tab", "board")
        for route in held:
            route.continue_()
    finally:
        page.unroute("**/api/today")
    # boot has finished once the home head says what it loaded
    expect(page.locator("#homeHeadStatus")).to_have_text("No tasks yet")
    page.wait_for_load_state("networkidle")


def _walk_text_size(page: Page, *, tap: bool) -> None:
    """Settings' Text size row (#314), changed in place since #397: the escape
    from the viewport zoom lock.

    Each step changes the root font-size, the choice is stored and stamped before
    first paint on reload, an unreadable value falls back to default, and Large
    does not push any pane past the viewport. Leaves the store clean."""
    press = page.tap if tap else page.click
    root_px = lambda: page.evaluate("parseFloat(getComputedStyle(document.documentElement).fontSize)")  # noqa: E731
    html = page.locator("html")
    expect(page.locator("#paneSettings")).to_be_visible()
    assert root_px() == TEXT_STEPS["default"]
    expect(html).to_have_attribute("data-textsize", "default")
    expect(page.locator("#textSizeControl")).to_be_visible()
    if tap:
        assert_min_target(page.locator("#textSizeControl .segmented-item"))
    for step, px in TEXT_STEPS.items():
        press(f"#textSizeControl [data-textsize='{step}']")
        expect(html).to_have_attribute("data-textsize", step)
        assert root_px() == px, (step, root_px())
        expect(page.locator(f"#textSizeControl [data-textsize='{step}']")).to_have_attribute("aria-pressed", "true")
        expect(page.locator("#textSizeControl .segmented-item[aria-pressed='true']")).to_have_count(1)
        assert_no_horizontal_overflow(page)
    # Large is the last step taken: it is stored, and the next load already wears it.
    assert page.evaluate("localStorage.getItem('task-os.textsize')") == "large"
    page.reload()
    expect(html).to_have_attribute("data-textsize", "large")
    assert root_px() == TEXT_STEPS["large"]
    assert_no_horizontal_overflow(page)       # the landing pane at Large
    # …and anything that is not a step falls back to default instead of sticking.
    page.evaluate("localStorage.setItem('task-os.textsize', 'enormous')")
    page.reload()
    expect(html).to_have_attribute("data-textsize", "default")
    assert root_px() == TEXT_STEPS["default"]
    page.evaluate("localStorage.removeItem('task-os.textsize')")


# ------------------------------------------------------------- phone leg

def _walk_auto_update(page: Page, shots: Path) -> None:
    """Settings > This install > Update automatically: off by default, its hint fits
    the phone width, a tap keeps it on at the server and a second tap puts it back."""
    row = page.locator("#autoUpdateRow")
    toggle = page.locator("[data-auto-update-toggle]")
    row.scroll_into_view_if_needed()
    expect(row).to_be_visible()
    expect(toggle).to_have_attribute("aria-checked", "false")
    hint = page.locator("[data-auto-update-hint]")
    assert not hint.evaluate("el => el.scrollWidth > el.clientWidth"), "the hint is clipped"
    assert_min_target(toggle)
    shot(page, shots / "story-01-open-4-phone.png")
    toggle.tap()
    expect(toggle).to_have_attribute("aria-checked", "true")
    assert page.evaluate("() => fetch('/api/restart/auto-update').then(r => r.json())") == {"enabled": True}
    toggle.tap()
    expect(toggle).to_have_attribute("aria-checked", "false")


def _phone_leg(webapp: str, playwright: Playwright, shots: Path, sha: str) -> None:
    """390-wide WebKit (iOS-class): bottom pill, 44px targets, light + dark."""
    try:
        wk = playwright.webkit.launch(headless=True)
    except Exception as exc:  # noqa: BLE001 — a missing browser is a hard failure, named
        pytest.fail(f"WebKit is required for the phone leg: {exc}")
    try:
        context = wk.new_context(
            viewport=PHONE, device_scale_factor=3, is_mobile=True, has_touch=True,
            color_scheme="light",
        )
        page = context.new_page()
        page.goto(webapp)
        _assert_shell(page, sha)
        _assert_today_leads(page)

        # The nav is the floating bottom pill: fixed, anchored near the bottom.
        nav = page.locator("nav.tabs")
        assert nav.evaluate("el => getComputedStyle(el).position") == "fixed"
        box = nav.bounding_box()
        assert box is not None
        assert box["y"] + box["height"] > PHONE["height"] - 60, f"pill not at the bottom: {box}"
        assert_min_target(page.locator("nav.tabs .tab"))
        assert_no_overlap(page.locator("nav.tabs .tab"))
        assert_min_target(page.locator("#themeToggle"))
        assert_no_horizontal_overflow(page)
        shot(page, shots / "story-01-open-1-phone.png")

        page.tap("#themeToggle")
        expect(page.locator("html")).to_have_attribute("data-theme", "dark")
        assert _stored_theme(page) == "dark"
        shot(page, shots / "story-01-open-2-phone.png")
        page.reload()
        assert _theme(page) == "dark"
        # The palette has a way in without a hardware keyboard (#316).
        page.tap("#settingsBtn")
        assert_min_target(page.locator("#paneSettings [data-settings-sheet]"))
        _open_palette_from_settings(page, tap=True)
        _walk_text_size(page, tap=True)
        _walk_auto_update(page, shots)
        page.locator("#paneSettings .settings-page-close").tap()
        walk_data_structure_phone(page, shots)
        context.close()
    finally:
        wk.close()
