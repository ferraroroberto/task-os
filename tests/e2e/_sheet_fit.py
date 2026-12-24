"""The phone story's sheet-fit walk: every sheet a phone can open sits wholly inside the
viewport, with no sideways scroll and its primary and dismiss actions in view without
scrolling anything.

Two halves. `walk_sheets_fit` takes Filters, Quick-add (folder picker open too) and each
Settings sheet through 390x664 and 390x844, light and dark, on one page (viewport and
colour scheme change in place); the shots it saves are named in
`test_story_07_phone.py`'s docstring. `walk_other_sheets_fit` takes every other dialog,
one row of `SHEETS` each, at 390x664, and fails on a `<dialog>` neither half covers."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

from playwright.sync_api import BrowserContext, Page, expect

from tests.conftest import write_test_config
from tests.e2e._geometry import assert_no_horizontal_overflow
from tests.e2e._surface import surface
from tests.e2e.conftest import E2E_ANCHOR, booted, e2e_workdir, settle, shot
from tests.fixtures.seed import seed_db

SHORT_PHONE = {"width": 390, "height": 664}
TALL_PHONE = {"width": 390, "height": 844}
CELLS = (("light", SHORT_PHONE), ("dark", SHORT_PHONE), ("light", TALL_PHONE), ("dark", TALL_PHONE))


def assert_sheet_fits(page: Page, sheet: str, primary: str | None, cell: str,
                      dismiss: str | None = None, *, header: bool = True) -> None:
    """The sheet's box is wholly inside the viewport, neither it nor its body scrolls
    sideways, and its primary and dismiss actions (those it has) are inside it and fully
    in view, without scrolling anything. *dismiss* defaults to the header's close;
    ``header=False`` leaves it out, for a state reached by scrolling down an open sheet."""
    close = (dismiss or f"{sheet} .detail-close") if header else None
    actions = [a for a in (primary, close) if a]
    fit = page.evaluate("""([s, actions]) => {
      const sheet = document.querySelector(s);
      const box = el => { const r = el.getBoundingClientRect();
        return { top: r.top, bottom: r.bottom, left: r.left, right: r.right }; };
      const layers = [sheet, ...sheet.querySelectorAll(':scope > *, :scope > * > *')];
      return { sheet: box(sheet), actions: actions.map(a => box(document.querySelector(a))),
        sideways: layers.filter(el => ['auto', 'scroll'].includes(getComputedStyle(el).overflowX)
            && el.scrollWidth - el.clientWidth > 1).map(el => el.tagName + '.' + el.className),
        width: window.innerWidth, height: window.innerHeight };
    }""", [sheet, actions])
    cell = f"{cell}: {fit}"
    outer = fit["sheet"]
    assert outer["top"] >= -0.5 and outer["bottom"] <= fit["height"] + 0.5, cell
    assert outer["left"] >= -0.5 and outer["right"] <= fit["width"] + 0.5, cell
    assert fit["sideways"] == [], cell
    for selector, inner in zip(actions, fit["actions"], strict=True):
        assert inner["top"] >= outer["top"] - 0.5 and inner["bottom"] <= outer["bottom"] + 0.5, f"{selector} {cell}"
        expect(page.locator(selector), cell).to_be_in_viewport(ratio=1)
    assert_no_horizontal_overflow(page)


def _filters(page: Page, shots: Path, scheme: str, cell: str, short: bool) -> None:
    sheet = page.locator("#filterSheet")
    page.locator("#paneToday .filter-open").tap()
    expect(sheet).to_be_visible()
    settle(page)
    assert_sheet_fits(page, "#filterSheet", "#filterSheet .filter-done", f"filters {cell}")
    if short:
        assert page.evaluate("() => { const b = document.querySelector('#filterSheet .filter-body'); return b.scrollHeight > b.clientHeight + 1; }"), \
            f"the rows are what scrolls on a short phone — filters {cell}"
        shot(page, shots / ("story-07-phone-14-phone.png" if scheme == "light" else "story-07-phone-15-phone.png"))
    sheet.locator(".filter-done").tap()
    expect(sheet).to_be_hidden()


def _quick_add(page: Page, shots: Path, scheme: str, cell: str, short: bool) -> None:
    quick_add = page.locator("#quickAdd")
    page.locator("#paneToday .quick-add-btn").tap()
    expect(quick_add).to_be_visible()
    settle(page)
    assert_sheet_fits(page, "#quickAdd", "#quickAdd .quick-add-submit", f"quick-add {cell}")
    quick_add.locator(".quick-add-pick").tap()
    expect(quick_add.locator("#quickAddPicker")).to_be_visible()
    settle(page)
    assert_sheet_fits(page, "#quickAdd", "#quickAdd .quick-add-submit", f"quick-add picker {cell}", header=False)
    if short:
        quick_add.locator("#quickAddPicker").evaluate("el => el.scrollIntoView({ block: 'center' })")
        shot(page, shots / ("story-07-phone-16-phone.png" if scheme == "light" else "story-07-phone-17-phone.png"))
    quick_add.locator(".detail-close").tap()
    expect(quick_add).to_be_hidden()


def _settings_sheets(page: Page, base: str, shots: Path, scheme: str, cell: str, short: bool) -> None:
    page.goto(f"{base}/#settings")
    keys = page.evaluate("""() => [...document.querySelectorAll('#paneSettings [data-settings-sheet]')]
      .filter(r => r.getClientRects().length).map(r => r.dataset.settingsSheet)""")
    assert len(keys) >= 10, keys
    for key in keys:
        page.locator(f'#paneSettings [data-settings-sheet="{key}"]').tap()
        expect(page.locator("#settingsSheet")).to_be_visible()
        settle(page)
        assert_sheet_fits(page, "#settingsSheet", "#settingsSheet .settings-sheet-done", f"settings {key} {cell}")
        if short and key == "timecats" and scheme == "light":
            shot(page, shots / "story-07-phone-18-phone.png")
        page.locator("#settingsSheet .settings-sheet-done").tap()
        expect(page.locator("#settingsSheet")).to_be_hidden()


def walk_sheets_fit(context: BrowserContext, base: str, shots: Path) -> None:
    """Run the four cells on one page of *context*; any page error fails the walk."""
    page = context.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    for scheme, size in CELLS:
        short = size is SHORT_PHONE
        cell = f"{scheme} {size['height']}"
        page.set_viewport_size(size)
        page.emulate_media(color_scheme=scheme)
        page.goto(f"{base}/")
        expect(page.locator("html")).to_have_attribute("data-theme", scheme)
        _filters(page, shots, scheme, cell, short)
        _quick_add(page, shots, scheme, cell, short)
        _settings_sheets(page, base, shots, scheme, cell, short)
    assert errors == [], errors


# ------------------------------------------------------- every other sheet

def _drawer(page: Page) -> None:
    page.locator("#paneToday .trow .trow-main").first.tap()
    expect(page.locator("#taskDrawer")).to_be_visible()


def _from_drawer(selector: str) -> Callable[[Page], None]:
    def open_it(page: Page) -> None:
        _drawer(page)
        page.locator(f"#taskDrawer {selector}").tap()
    return open_it


def _delete_task(page: Page) -> None:
    _drawer(page)
    page.locator("#taskDrawer .drawer-task-more").tap()
    page.locator(".row-menu [data-action='delete']").tap()


def _row_date(page: Page) -> None:
    page.locator("#paneToday .trow .trow-kebab").first.tap()
    page.locator(".row-menu [data-action='change-date']").tap()


def _people(page: Page) -> None:
    page.locator("#paneToday .filter-open").tap()
    page.locator("#filterSheet .segmented-item[data-kind='more']").tap()


def _time_entry(page: Page) -> None:
    page.locator("nav.tabs .tab[data-tab='time']").tap()
    page.locator("#timeLog .time-add").tap()


def _settings(*presses: str) -> Callable[[Page], None]:
    def open_it(page: Page) -> None:
        page.locator("#settingsBtn").tap()
        for selector in presses:
            page.locator(selector).first.tap()
    return open_it


class Sheet(NamedTuple):
    surface: str                  # its id in docs/ux-surfaces.yaml
    dialog: str
    open: Callable[[Page], None]
    primary: str | None        # None: a pick in the list is the action
    dismiss: str = ".detail-close"


SHEETS = (
    Sheet("settings.pane", "#paneSettings", _settings(), None, ".settings-page-close"),
    Sheet("settings.data-structure-sheet", ".data-structure-sheet",
          _settings("#paneSettings #dataStructure .data-structure-row"), ".schema-done", ".schema-close"),
    Sheet("shared.set-password", "dialog.security-password",
          _settings("#securityPasswordRow"), ".security-password-save"),
    Sheet("app.restart-sheet", "dialog.restart-sheet",
          lambda page: page.locator(".page-foot-restart").tap(), ".detail-save-btn"),
    Sheet("search.palette", "#palette",
          _settings('#paneSettings [data-settings-sheet="palette"]', "#paletteOpen"), None),
    Sheet("keys.help", "#keysHelp", lambda page: page.keyboard.press("?"), None),
    Sheet("drawer.parent-picker", "#parentDialog", _from_drawer(".drawer-change-parent"), None),
    Sheet("drawer.label-picker", "#labelDialog", _from_drawer("[data-field='labels']"), ".detail-save-btn"),
    Sheet("confirm.dialog", "#confirmDialog", _delete_task, ".detail-save-btn"),
    Sheet("row.date", "#dateDialog", _row_date, None),
    Sheet("strip.people-sheet", "#ownerDialog", _people, ".filter-done"),
    Sheet("time.dialog", "#timeDialog", _time_entry, ".detail-save-btn"),
)
#: The dialogs `walk_sheets_fit` holds.
_WALKED_ABOVE = ("#filterSheet", "#quickAdd", "#settingsSheet")


def walk_other_sheets_fit(context: BrowserContext) -> None:
    """Every `SHEETS` row on its own instance: eight members, so the person row has its
    "+N more" sheet, and nothing the story wrote."""
    work = e2e_workdir("sheet-fit")
    seed_db(work / "tasks.db", E2E_ANCHOR)
    cfg = write_test_config(work / "config.json")
    raw = json.loads(cfg.read_text(encoding="utf-8"))
    raw["time"]["people"] = [{"id": f"p{i}", "name": f"Person with a longer name {i}"} for i in range(1, 9)]
    cfg.write_text(json.dumps(raw), encoding="utf-8")
    with booted(work, work / "tasks.db", cfg) as base:
        page = context.new_page()
        page.set_viewport_size(SHORT_PHONE)
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        for case in SHEETS:
            page.goto("about:blank")          # a hash-only goto would keep the last sheet's page
            page.goto(f"{base}/")
            expect(page.locator("#paneToday .trow").first).to_be_visible()
            case.open(page)
            dialog = page.locator(case.dialog)
            expect(dialog, case.surface).to_be_visible()
            settle(page)
            primary = f"{case.dialog} {case.primary}" if case.primary else None
            assert_sheet_fits(page, case.dialog, primary, case.surface, f"{case.dialog} {case.dismiss}")
            surface(page, case.surface)
            dialog.locator(case.dismiss).tap()
            expect(dialog, case.surface).to_be_hidden()
        covered = ", ".join([*_WALKED_ABOVE, *(case.dialog for case in SHEETS)])
        missed = page.evaluate("""c => [...document.querySelectorAll('dialog')]
          .filter(d => !d.matches(c)).map(d => d.id || d.className)""", covered)
        assert missed == [], f"a dialog with no sheet-fit row: {missed}"
        assert errors == [], errors
