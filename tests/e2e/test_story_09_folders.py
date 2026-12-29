"""Story 09 — open a folder (Step 9/13, issue #10).

    A task carries {onedrive}/house/kitchen → the folder chip in its drawer is a
    taskos://open?ref=… link whose tooltip is the path this server resolves →
    click it: the browser hands the URL to the per-PC opener (Explorer opens
    on that PC — proven by hand, see the validation record) and, once, a hint
    appears under the chip: "Nothing opened? Install the opener" → the hint
    leads to Settings → Folder opener, the one-line install command with this
    address filled in → in the drawer the Folder field takes an absolute path
    and stores it as {onedrive}/… → "Find in folder index…" attaches a
    folder folder-explorer found → "From Explorer window" fills the field with the
    front File Explorer window's folder (a fake folder-explorer answers, no real
    window is read) and saves only on Set folder; no window open says so and
    leaves the field → on the phone the chip shows the resolved path to
    copy instead of navigating.

Walks the story against a **disposable seeded instance whose {onedrive} points
at a temp tree** (so the seed's refs resolve to folders that exist, and a fake
folder-explorer serves that tree's folders — never a real synced folder or the
real folder-explorer), 1440×900
Chromium then a 390-wide touch context, saving the proof shots the validation
record links to:

    docs/screenshots/story-09-folders-1-desktop.png   drawer: the folder chip (a taskos:// link)
    docs/screenshots/story-09-folders-2-desktop.png   the one-time hint under the chip
    docs/screenshots/story-09-folders-3-desktop.png   Settings: Folder opener card + install command
    docs/screenshots/story-09-folders-4-desktop.png   drawer: absolute path → {onedrive}/… ref
    docs/screenshots/story-09-folders-5-desktop.png   drawer: folder-index picker with hits
    docs/screenshots/story-09-folders-6-desktop.png   drawer after the pick (dark)
    docs/screenshots/story-09-folders-7-phone.png     phone: copy popover with the resolved path
    docs/screenshots/story-09-folders-10-desktop.png  drawer: the folder of the front Explorer window, in the field before saving
    docs/screenshots/story-09-folders-11-desktop.png  quick add: the same pick fills the Folder field
    docs/screenshots/story-09-folders-12-phone.png    quick add on the phone: the glyph button, light
    docs/screenshots/story-09-folders-13-phone.png    quick add on the phone, dark

Issue #833 rides it too: the Links row leaves out a stored link whose URL a comment already shows (display only; the editor still lists every link), proven on a task built like an import leaves it, light and dark, desktop and phone.

Issue #1022 rides it too (a task's folder is what a pasted screenshot is filed in): a
screenshot pasted into the comment field waits as a thumbnail, goes with the comment into
`<folder>/screens`, shows under it and is requested only when the task is open; a task with no folder
refuses the paste; a moved file reads as missing; deleting the comment recycles the file; the phone
attaches with a button:

    docs/screenshots/story-09-folders-15-desktop.png  a pasted screenshot staged above the field
    docs/screenshots/story-09-folders-16-desktop.png  the sent comment with its thumbnail
    docs/screenshots/story-09-folders-17-desktop.png  no folder on the task: the paste is refused
    docs/screenshots/story-09-folders-18-desktop.png  the file moved away: a missing tile, dark
    docs/screenshots/story-09-folders-19-desktop.png  deleting the comment: the Recycle Bin line
    docs/screenshots/story-09-folders-20-phone.png    phone: the attach button and a staged screenshot
    docs/screenshots/story-09-folders-21-phone.png    phone: the sent comment, dark
    docs/screenshots/story-09-folders-22-desktop.png  editing a comment: one screenshot removed, one pasted
    docs/screenshots/story-09-folders-23-desktop.png  the same editor, dark
    docs/screenshots/story-09-folders-24-desktop.png  saved: the right screenshot in place of the wrong one
    docs/screenshots/story-09-folders-25-phone.png    phone: the editor with its attach button
    docs/screenshots/story-09-folders-26-phone.png    phone: the same editor, dark

Issue #77 rides this walk (same surface: a chip that opens things through the
per-PC opener, kept inside the <15-test budget): the AI-conversation chip —
bot glyph on the row and its ⋯ menu's Open / Resume, the drawer chip's
conversation menu (#1106) with "Resume in CLI on this PC" (taskos://resume?session=…),
"Open conversation" and "Resume in App Launcher" — the Settings → Conversations
choice first, a wrong launcher port refused there, and the launcher open
as `<launcher>/#resume/<id>` in one named window — kind inferred when an
AI URL is pasted, the link row's unshaded icon buttons (#357), and the phone tap
that opens the conversation directly:

    docs/screenshots/story-11-ai-links-1-desktop.png  Board: the bot glyph on the row, its ⋯ menu
    docs/screenshots/story-11-ai-links-2-desktop.png  the conversation menu: CLI first
    docs/screenshots/story-11-ai-links-5-desktop.png  Settings → Conversations: App Launcher picked, Save to check it
    docs/screenshots/story-11-ai-links-3-desktop.png  drawer: ai link rows + inferred kind
    docs/screenshots/story-11-ai-links-4-phone.png    phone drawer: the tap opens the web page

The taskos:// navigation itself is intercepted here (a custom scheme cannot
be routed by Playwright); the real hand-off to Explorer is the headed walk.
"""

from __future__ import annotations

import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from playwright.sync_api import Browser, Locator, Page, expect

from tests.conftest import write_test_config
from tests.e2e._geometry import (
    assert_min_target,
    assert_no_horizontal_overflow,
    assert_no_overlap,
    effective_rects,
)
from tests.e2e._port_pool import post_json
from tests.e2e._screens_steps import edit_screenshots, paste_a_screenshot, phone_attach
from tests.e2e._surface import surface
from tests.e2e._ui import copy_without_clipboard, leave_settings, open_links_editor
from tests.e2e._uniform import (
    assert_code_off_canvas_subtle,
    assert_focus_ring,
    assert_icon_buttons_uniform,
    pill_style,
)
from tests.e2e.conftest import (
    E2E_ANCHOR,
    INTERCEPT,
    _get,
    booted,
    e2e_workdir,
    hold_toasts,
    shot,
)
from tests.fixtures.folder_explorer_fake import FakeFolderExplorer, folders_under

DESKTOP = {"width": 1440, "height": 900}
PHONE = {"width": 390, "height": 844}


class FolderInstance:
    def __init__(self, base: str, od: Path, fe: FakeFolderExplorer) -> None:
        self.base = base
        self.od = od
        self.fe = fe
        self.od_fwd = str(od).replace("\\", "/")


@pytest.fixture(scope="module")
def folder_webapp() -> Iterator[FolderInstance]:
    """Seeded instance; {onedrive} = a temp tree with the seed's folders + a few more."""
    from tests.fixtures.seed import seed_db

    work = e2e_workdir("folders")
    od = work / "od"
    for rel in ("house/kitchen/plans", "house/garden", "house/bathroom", "admin/car", "admin/school", "task-os"):
        (od / rel).mkdir(parents=True)
    seed_db(work / "tasks.db", E2E_ANCHOR)
    fe = FakeFolderExplorer(folders=folders_under(od))
    cfg = write_test_config(
        work / "config.json",
        folder_explorer_url=fe.url,
        placeholders={"onedrive": str(od).replace("\\", "/"), "user": "sam"},
    )
    try:
        with booted(work, work / "tasks.db", cfg) as base:
            yield FolderInstance(base, od, fe)
    finally:
        fe.stop()


def _centers_align(*locators, tol: float = 2.0) -> None:
    """Every element sits on ONE line: same vertical centre within `tol` px."""
    boxes = [loc.bounding_box() for loc in locators]
    assert all(boxes), boxes
    centres = [b["y"] + b["height"] / 2 for b in boxes]
    assert max(centres) - min(centres) <= tol, boxes


def _kitchen(base: str) -> dict:
    items = _get(base, "/api/tasks?q=Kitchen&include_closed=true")["items"]
    return next(t for t in items if t["title"] == "Kitchen")


def _chip_and_first_click(page: Page, base: str, shots: Path, inst, kitchen):
    """Steps 1-2: the drawer's folder chip, and its first click handed to the opener."""
    # 1. the chip (the drawer's — a row's meta glyph is passive since #311, and
    #    the Table grid that also carried one went in #350): taskos:// href +
    #    resolved-path tooltip. It leads the drawer's row of link pills (#394).
    page.goto(base + "/#task/" + str(kitchen["id"]))
    expect(page.locator("#taskDrawer")).to_be_visible()
    chip = page.locator("#taskDrawer .drawer-pill-row a.chip-folder").first
    expect(chip).to_be_visible()
    assert chip.get_attribute("href") == "taskos://open?ref=%7Bonedrive%7D%2Fhouse%2Fkitchen"
    assert chip.get_attribute("title") == inst.od_fwd + "/house/kitchen — the path this server resolves the ref to"
    assert chip.get_attribute("target") is None                             # same tab → the OS handler
    shot(page, shots / "story-09-folders-1-desktop.png")

    # 2. first click: the navigation is handed to the opener (intercepted here) + the one-time hint
    chip.click()
    assert page.evaluate("window.__taskosClicks") == ["taskos://open?ref=%7Bonedrive%7D%2Fhouse%2Fkitchen"]
    pop = page.locator("#folderPop")
    expect(pop).to_be_visible()
    expect(pop).to_have_attribute("data-mode", "hint")
    expect(pop).to_contain_text("Nothing opened? Install the opener")
    expect(pop.locator(".folder-pop-path")).to_have_text(inst.od_fwd + "/house/kitchen")
    assert page.evaluate("location.hash") == f"#task/{kitchen['id']}"       # the page stayed put
    shot(page, shots / "story-09-folders-2-desktop.png")
    surface(page, "chip.folder-popover")
    # Escape closes the popover and nothing under it: the drawer stays (#339)
    page.keyboard.press("Escape")
    expect(pop).to_be_hidden()
    expect(page.locator("#taskDrawer")).to_be_visible()
    assert page.evaluate("location.hash") == f"#task/{kitchen['id']}"
    page.evaluate("localStorage.removeItem('task-os.opener-hint')")         # the hint again, for the click below
    chip.click()
    expect(pop).to_be_visible()
    page.locator("#drawerTitle").click()                                    # an outside click closes it
    expect(pop).to_be_hidden()
    chip.click()                                                            # second click: no hint (one-time)
    page.clock.run_for(600)                                                 # past the hint's own 350 ms delay (format.js)
    expect(pop).to_be_hidden()
    assert len(page.evaluate("window.__taskosClicks")) == 3
    return chip, pop


def _opener_card_in_settings(page: Page, base: str, shots: Path, chip, pop) -> None:
    """Step 3: the hint's link to the Folder opener card in Settings."""
    # Which shape is registered is this machine's own registry, not the instance's:
    # frame the installed state, so the shot is the same on any PC.
    def registered(route) -> None:
        body = route.fetch().json()
        body["opener"].update(installed_here=True, mode="launcher")
        route.fulfill(json=body)

    page.route("**/api/status", registered)
    # 3. the hint's link → Settings → Folder opener card with the command for this address
    page.evaluate("localStorage.removeItem('task-os.opener-hint')")
    chip.click()
    expect(pop).to_be_visible()
    pop.locator("a.folder-pop-install").click()
    expect(page.locator("#paneSettings")).to_be_visible()
    card = page.locator("#folderCard")
    expect(card).to_be_visible()
    cmd = card.locator("#openerInstall")
    expect(cmd).to_contain_text("$d=")
    expect(cmd).to_contain_text(base + "/opener/opener.cmd")
    expect(cmd).to_contain_text("HKCU:\\Software\\Classes\\taskos")
    expect(card.locator("#statusIndex")).to_contain_text("answered by folder-explorer")
    # the disclosure says what it holds in words, no file name (#339)
    expect(card.locator("details.opener-more summary")).to_have_text("Uninstall · folder paths for each PC")
    card.locator("details.opener-more summary").click()
    expect(card.locator("#openerEnv")).to_contain_text("onedrive=")
    # the install, uninstall and env blocks are listings on the card frame in both
    # themes, never the black hole in dark (COMP-17, #426)
    theme = page.evaluate("document.documentElement.dataset.theme")
    for mode in ("dark", "light"):
        page.evaluate("t => { document.documentElement.dataset.theme = t; }", mode)
        assert_code_off_canvas_subtle(page, min_count=3)
    page.evaluate("t => { document.documentElement.dataset.theme = t; }", theme)
    command, env = (el.text_content() for el in (cmd, card.locator("#openerEnv")))
    # The command carries this instance's ephemeral port (asserted above against the real
    # `base`); the gallery frames it on the app's own port so two runs write the same bytes (#459).
    cmd.evaluate("(el, [real, shown]) => { el.textContent = el.textContent.replaceAll(real, shown); }",
                 [base.removeprefix("http://"), "127.0.0.1:8448"])
    # The Folder search row names the fake folder-explorer's ephemeral port; frame it on the real one's.
    card.locator("#statusIndex code").evaluate("el => { el.textContent = el.textContent.replace(/:\\d+$/, ':8453'); }")
    expect(card.locator("#statusOpener")).to_contain_text("launcher mode")
    shot(page, shots / "story-09-folders-3-desktop.png")   # the sheet scrolls itself, a modal over the page
    page.unroute("**/api/status", registered)
    # both Copy buttons work over plain HTTP, from inside the modal sheet
    for selector, text in (("#openerCopy", command), ("#openerEnvCopy", env)):
        button = card.locator(selector)
        assert copy_without_clipboard(page, button) == text.replace("\r\n", "\n"), selector
        expect(button).to_have_text("Copied")


def _drawer_folder_editor(page: Page, base: str, shots: Path, inst, kitchen):
    """Step 4: the drawer's Folder editor folds a path onto the placeholder."""
    # 4. drawer: the Folder editor folds an absolute path onto the placeholder.
    #    Leave Settings first (Done, then the page's close), as a user would
    #    before pressing a tab under the modal page.
    leave_settings(page)
    page.click("nav.tabs .tab[data-tab='board']")
    page.goto(base + "/#task/" + str(kitchen["id"]))
    drawer = page.locator("#taskDrawer")
    expect(drawer).to_be_visible()
    open_links_editor(drawer)         # the Folder editor unfolds under the Links row
    expect(drawer.locator(".drawer-folder a.chip-folder")).to_have_attribute("href", "taskos://open?ref=%7Bonedrive%7D%2Fhouse%2Fkitchen")
    # #74: the section is exactly TWO lines - [chip + delete] then
    # [ref + Change + Pick]. The resolved path is the chip's own tooltip, not a
    # third line, and the drawer's "Copy path" is gone (the phone still reaches
    # the path through the chip's popover, asserted in step 7).
    fchip = drawer.locator(".drawer-folder a.chip-folder")
    assert (fchip.get_attribute("title") or "").startswith(inst.od_fwd + "/house/kitchen")
    expect(drawer.locator(".folder-resolved")).to_have_count(0)
    expect(drawer.locator(".folder-copy")).to_have_count(0)
    expect(drawer.locator("div.drawer-folder > *:not([hidden])")).to_have_count(2)
    trash = drawer.locator(".folder-current .icon-button")
    expect(trash).to_be_visible()
    _centers_align(fchip, trash)                      # delete is ON the chip's line, centred on it
    _centers_align(
        drawer.locator("#drawerFolder"),
        drawer.locator(".folder-form .button-surface"),
        drawer.locator("button.folder-pick:not(.folder-explorer-pick)"),
        drawer.locator("button.folder-explorer-pick"),
    )
    # Line 1 starts on the input's left edge and ends on the last button's right
    # edge (the File Explorer pick, on the PC). The chip is the reference pill every other reference wears (#357,
    # the AI pill's look, compared in step 8), never a control-height box, and
    # a long ref still ellipsizes on one line rather than wrapping.
    align = drawer.locator("div.drawer-folder").evaluate(
        "el => { const q = s => { const r = el.querySelector(s).getBoundingClientRect();"
        " return [Math.round(r.left), Math.round(r.right), Math.round(r.height)]; };"
        " return { chip: q('a.chip-folder'), trash: q('.folder-current .icon-button'),"
        "  input: q('#drawerFolder'), pick: q('button.folder-explorer-pick') }; }")
    assert align["chip"][0] == align["input"][0], align
    assert align["trash"][1] == align["pick"][1], align
    assert align["chip"][2] < align["input"][2], align
    assert drawer.locator(".folder-current a.chip-folder .chip-label").evaluate(
        "el => el.scrollWidth > el.clientWidth || getComputedStyle(el).textOverflow === 'ellipsis'")
    folder_pill = pill_style(fchip)
    # #357: every icon button in the drawer (close, the date calendars, the
    # folder's trash) is unshaded at rest, one glyph size, 44px to the pointer,
    # and shows a focus ring.
    assert_icon_buttons_uniform(page, "#taskDrawer", min_count=4)
    assert_focus_ring(page, trash)
    assert_no_horizontal_overflow(page)
    field = drawer.locator("#drawerFolder")
    hold_toasts(page)                  # shot 5 frames this step's toast and the next one's
    field.fill(str(inst.od / "admin" / "car"))                              # backslashes, absolute
    field.press("Enter")
    expect(drawer.locator(".drawer-folder a.chip-folder")).to_have_attribute("href", "taskos://open?ref=%7Bonedrive%7D%2Fadmin%2Fcar")
    expect(page.locator("#toast")).to_contain_text("Stored as {onedrive}/admin/car")
    assert _get(base, f"/api/tasks/{kitchen['id']}")["folder_ref"] == "{onedrive}/admin/car"
    shot(page, shots / "story-09-folders-4-desktop.png")
    return drawer, field, folder_pill


def _unknown_placeholder_and_picker(page: Page, base: str, shots: Path, drawer, field, inst, kitchen) -> None:
    """An unknown placeholder warns on the chip; step 5: the folder-index picker."""
    # #74 removed the resolved-path line, so a placeholder this server does not
    # know has to warn ON the chip instead - deficit tint (which has to beat
    # `a.chip`'s accent) plus the reason in the tooltip. Never a silent chip.
    good_color = drawer.locator(".drawer-folder a.chip-folder").evaluate("el => getComputedStyle(el).color")
    field.fill("{nowhere}/lost")
    field.press("Enter")
    bad = drawer.locator(".drawer-folder a.chip-folder")
    expect(bad).to_have_attribute("data-ref", "{nowhere}/lost")      # the re-render landed
    assert "chip-missing" in (bad.get_attribute("class") or "")
    assert "placeholder not configured" in (bad.get_attribute("title") or "")
    assert bad.evaluate("el => getComputedStyle(el).color") != good_color
    field.fill(str(inst.od / "admin" / "car"))
    field.press("Enter")
    back = drawer.locator(".drawer-folder a.chip-folder")
    expect(back).to_have_attribute("data-ref", "{onedrive}/admin/car")
    assert "chip-missing" not in (back.get_attribute("class") or "")

    # 5. the folder-index picker: search-as-you-type, Enter attaches the first hit
    pick = drawer.locator("button.folder-pick:not(.folder-explorer-pick)")
    expect(pick).to_have_attribute("aria-label", "Find in folder index")   # #424: Find is the mapped verb
    expect(pick).to_have_attribute("title", "Find in folder index")
    pick.click()
    q = drawer.locator(".folder-picker-q")
    expect(q).to_be_visible()
    hit = drawer.locator(".folder-picker-item")
    # nothing matches: the closest folders are labelled and none is pre-selected,
    # so Enter attaches nothing until one is picked with ↓
    inst.fe.closest = True
    before = _get(base, f"/api/tasks/{kitchen['id']}")["folder_ref"]
    q.fill("zzqxj")
    expect(drawer.locator(".folder-picker-list .search-tier[data-tier='closest']")).to_have_text("Closest matches")
    expect(drawer.locator(".folder-picker-item.is-active")).to_have_count(0)
    expect(drawer.locator(".folder-picker-note")).to_have_text(
        "Nothing matched. Press the down arrow, then Enter, to attach a closest folder.")
    q.press("Enter")
    expect(q).to_be_visible()
    q.press("ArrowDown")
    expect(drawer.locator(".folder-picker-item.is-active")).to_have_count(1)
    assert _get(base, f"/api/tasks/{kitchen['id']}")["folder_ref"] == before
    inst.fe.closest = False
    q.fill("kitchen plans")
    expect(hit).to_have_count(1)
    expect(hit.first.locator(".folder-picker-ref")).to_have_text("{onedrive}/house/kitchen/plans")
    shot(page, shots / "story-09-folders-5-desktop.png")
    q.press("Enter")
    expect(drawer.locator(".drawer-folder a.chip-folder")).to_have_attribute("href", "taskos://open?ref=%7Bonedrive%7D%2Fhouse%2Fkitchen%2Fplans")
    assert _get(base, f"/api/tasks/{kitchen['id']}")["folder_ref"] == "{onedrive}/house/kitchen/plans"
    activity = _get(base, f"/api/tasks/{kitchen['id']}")["activity"]
    assert activity[0]["field"] == "folder_ref" and activity[0]["new_value"] == "{onedrive}/house/kitchen/plans"
    _explorer_window_pick(page, base, shots, drawer, inst, kitchen)


def _explorer_window_pick(page: Page, base: str, shots: Path, drawer, inst, kitchen) -> None:
    """The Folder field's From Explorer window: fills the field in full, saves only on Set folder, says why when it can't."""
    plans = "{onedrive}/house/kitchen/plans"
    win = drawer.locator("button.folder-explorer-pick")
    expect(win).to_have_attribute("aria-label", "From Explorer window")
    field = drawer.locator("#drawerFolder")
    # a window in front: its folder fills the field, shown in full, and nothing is saved yet
    garden = str(inst.od / "house" / "garden")
    inst.fe.explorer = ("ok", garden)
    win.click()
    expect(field).to_have_value(garden)
    expect(drawer.locator(".folder-explorer-note")).to_contain_text(garden)          # shown in full, not saved yet
    assert _get(base, f"/api/tasks/{kitchen['id']}")["folder_ref"] == plans
    shot(page, shots / "story-09-folders-10-desktop.png")
    field.press("Enter")
    expect(drawer.locator(".drawer-folder a.chip-folder")).to_have_attribute("data-ref", "{onedrive}/house/garden")
    assert _get(base, f"/api/tasks/{kitchen['id']}")["folder_ref"] == "{onedrive}/house/garden"
    # no window open: a message that says so, the field and the task untouched
    inst.fe.explorer = ("none", None)
    field = drawer.locator("#drawerFolder")
    typed = field.input_value()
    win.click()
    expect(page.locator("#toast")).to_contain_text("No Explorer folder is open")
    assert field.input_value() == typed
    assert _get(base, f"/api/tasks/{kitchen['id']}")["folder_ref"] == "{onedrive}/house/garden"
    # back to the folder the later steps expect, through the same pick
    back = str(inst.od / "house" / "kitchen" / "plans")
    inst.fe.explorer = ("ok", back)
    drawer.locator("button.folder-explorer-pick").click()
    expect(drawer.locator("#drawerFolder")).to_have_value(back)
    drawer.locator("#drawerFolder").press("Enter")
    expect(drawer.locator(".drawer-folder a.chip-folder")).to_have_attribute("data-ref", plans)


def _quick_add_explorer_pick(page: Page, base: str, shots: Path, browser: Browser, inst) -> None:
    """Quick add's From Explorer window: the drawer's pick on the new-task form, three states, light and dark, desktop and phone."""
    garden = str(inst.od / "house" / "garden")
    page.goto(base + "/")
    page.locator("[data-quick-add]:visible").first.click()
    dialog = page.locator("#quickAdd")
    expect(dialog).to_be_visible()
    # both ghost buttons share the label line; the new one reads like the drawer's
    expect(dialog.locator("button.folder-pick")).to_have_count(2)
    win = dialog.locator("button.quick-add-explorer")
    expect(win).to_have_attribute("aria-label", "From Explorer window")
    field = dialog.locator("#quickAddFolder")
    inst.fe.explorer = ("ok", garden)
    win.click()
    expect(field).to_have_value(garden)                 # filled in full, and nothing is created by it
    shot(page, shots / "story-09-folders-11-desktop.png")
    # no window open / Windows could not say: the server's own message, the field as it was
    for state, message in (("none", "No Explorer folder is open"), ("unavailable", "Windows did not say")):
        inst.fe.explorer = (state, None)
        field.fill("{onedrive}/house")
        win.click()
        expect(page.locator("#toast")).to_contain_text(message)
        assert field.input_value() == "{onedrive}/house"
    page.keyboard.press("Escape")
    expect(dialog).to_be_hidden()
    # the phone keeps the button as a glyph (the drawer's rule), light then dark
    inst.fe.explorer = ("ok", garden)
    phone = browser.new_context(viewport=PHONE, device_scale_factor=3, is_mobile=True, has_touch=True)
    p = phone.new_page()
    p.goto(base + "/")
    p.locator("[data-quick-add]:visible").first.click()
    pd = p.locator("#quickAdd")
    expect(pd).to_be_visible()
    expect(pd.locator("button.quick-add-explorer")).to_be_visible()
    for label in pd.locator("button.folder-pick .folder-pick-label").all():
        expect(label).to_be_hidden()
    pd.locator("button.quick-add-explorer").tap()
    expect(pd.locator("#quickAddFolder")).to_have_value(garden)
    assert_no_horizontal_overflow(p)
    shot(p, shots / "story-09-folders-12-phone.png")
    p.emulate_media(color_scheme="dark")
    p.evaluate("document.documentElement.dataset.theme = 'dark'")
    shot(p, shots / "story-09-folders-13-phone.png")
    phone.close()


def _assert_one_menu_weight(page: Page, menu) -> None:
    """Every item of an open row menu is drawn at one weight, light and dark."""
    theme = page.evaluate("document.documentElement.dataset.theme")
    for mode in ("light", "dark"):
        page.evaluate("t => { document.documentElement.dataset.theme = t; }", mode)
        weights = menu.locator(".row-menu-label").evaluate_all(
            "els => els.map(e => getComputedStyle(e).fontWeight)")
        assert len(weights) > 1 and len(set(weights)) == 1, (mode, weights)
    page.evaluate("t => { document.documentElement.dataset.theme = t; }", theme)


def _ai_chip_from_the_board(page: Page, base: str, shots: Path, drawer, pop):
    """Step 8: the AI-conversation chip, from the Board's row menu to the drawer."""
    # 8. (issue #77) the AI-conversation chip — one kind for every provider,
    #    bot glyph, open-on-web by default, resume through the opener.
    ai_url = "https://claude.ai/code/session_01SeedExampleDriftFix000"
    watering = next(
        t for t in _get(base, "/api/tasks?q=watering")["items"]
        if t["title"] == "Fix watering schedule drift"
    )
    assert watering["ai_url"] == ai_url                       # the summary carries it
    assert watering["ai_label"] == "drift-fix session"
    # a synced issue's task: on the Board in the All scope (#391, the Board's since #396)
    page.goto(base + "/?status=todo&scope=all")
    page.click("nav.tabs .tab[data-tab='board']")
    wrow = page.locator(f"#paneBoard .trow[data-id='{watering['id']}']")
    # Rendered first: a count of zero is also what a Board that has not drawn
    # its rows yet reads, and the icon-button census below needs them on screen.
    expect(wrow.locator(".trow-kebab")).to_be_visible()
    expect(wrow.locator(".trow-ai")).to_have_count(0)      # #392: the link is the menu's, below
    # #357: the same icon-button rule across the Board (header, strip +, rows' ⋮)
    assert_icon_buttons_uniform(page, "body", min_count=5)
    # the row's ⋯ menu opens it — and, for a Claude Code session, resumes it
    wrow.locator(".trow-kebab").click()
    menu = page.locator(".row-menu")
    expect(menu.locator("[data-action='ai']")).to_be_visible()
    expect(menu.locator("[data-action='resume']")).to_be_visible()
    _assert_one_menu_weight(page, menu)
    shot(page, shots / "story-11-ai-links-1-desktop.png")
    page.keyboard.press("Escape")
    expect(menu).to_have_count(0)
    # the drawer's link pills carry the bot chip itself (#394)
    page.goto(base + "/#task/" + str(watering["id"]))
    ai_chip = page.locator("#taskDrawer .drawer-pill-row a.chip-ai")
    expect(ai_chip).to_be_visible()
    assert ai_chip.get_attribute("href") == ai_url
    assert ai_chip.locator("svg use").first.get_attribute("href") == "#i-bot"
    clicks_before = len(page.evaluate("window.__taskosClicks || []"))
    ai_chip.click()                                            # fine pointer → the conversation menu, no navigation
    menu = page.locator(".row-menu.ai-menu")
    expect(menu).to_be_visible()
    # #1106: the three actions, Settings → Conversations' choice first (CLI on a fresh install)
    expect(menu.locator(".row-menu-item")).to_have_text(
        ["Resume in CLI on this PC", "Open conversation", "Resume in App Launcher"])
    expect(menu.locator(".row-menu-item").first).to_have_attribute("data-default", "true")
    _assert_one_menu_weight(page, menu)
    shot(page, shots / "story-11-ai-links-2-desktop.png")
    surface(page, "conversation.menu")
    menu.locator("[data-action='resume']").click()             # handed to the opener (intercepted here)
    assert page.evaluate("window.__taskosClicks")[-1] == "taskos://resume?session=session_01SeedExampleDriftFix000"
    assert len(page.evaluate("window.__taskosClicks")) == clicks_before + 1
    expect(menu).to_have_count(0)
    _resume_in_app_launcher(page, base, shots, watering["id"])
    # the drawer: the ai link row wears the bot chip, and its edit and delete
    # are the one icon button the folder's trash is too (#357).
    page.goto(base + "/#task/" + str(watering["id"]))
    drawer = page.locator("#taskDrawer")
    expect(drawer).to_be_visible()
    open_links_editor(drawer)         # the link editor unfolds under the Links row
    ai_row = drawer.locator(".link-row", has=page.locator("a.chip-ai"))
    expect(ai_row).to_have_count(1)
    expect(ai_row.locator("button.icon-button")).to_have_count(2)
    found = assert_icon_buttons_uniform(page, "#taskDrawer", min_count=6)
    trash_glyph = next(b["glyph"] for b in found if b["cls"].startswith("icon-button") and "Remove link" in b["name"])
    assert trash_glyph == 16, found                         # the Links row's glyph is the one size
    return ai_row, ai_url, drawer, pop, watering


class _LauncherVersion(BaseHTTPRequestHandler):
    """A stand-in launcher: only its `/api/version`, which Settings checks before it saves."""

    def do_GET(self) -> None:  # noqa: N802 - http.server's name
        self.send_response(200 if self.path == "/api/version" else 404)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"git_sha": "e2e0001"}')

    def log_message(self, *args: object) -> None:
        pass


def _resume_in_app_launcher(page: Page, base: str, shots: Path, task_id: int) -> None:
    """#1106: Settings → Conversations refuses a port with no launcher, saves one that
    answers, and the conversation menu then leads with Resume in App Launcher, which
    opens `<launcher>/#resume/<conversation id>` in the one named launcher window."""
    launcher = ThreadingHTTPServer(("127.0.0.1", 0), _LauncherVersion)
    threading.Thread(target=launcher.serve_forever, daemon=True).start()
    dead = ThreadingHTTPServer(("127.0.0.1", 0), _LauncherVersion)
    dead_port = dead.server_address[1]
    dead.server_close()                                        # a port where nothing answers
    try:
        page.goto(base + "/#settings/conversations")
        sheet = page.locator("#settingsSheet")
        expect(sheet.locator("#conversationsCard")).to_be_visible()
        expect(page.locator("#conversationsMeta")).to_have_text("CLI on this PC")
        expect(sheet.locator("#conversationsAddressField")).to_be_hidden()
        surface(page, "settings.conversations")
        sheet.locator("#conversationsResumeIn").select_option("app-launcher")   # a launcher waits for Save
        status = sheet.locator("#conversationsStatus")
        expect(status).to_have_text("Save to check App Launcher and use it.")
        expect(sheet.locator("#conversationsAddress")).to_have_attribute("placeholder", "https://127.0.0.1:8445")
        chevron_of = "el => getComputedStyle(el).backgroundImage"
        select = sheet.locator("#conversationsResumeIn")
        chevron = select.evaluate(chevron_of)
        assert chevron != "none", "the sheet select lost the vendored chevron to a background shorthand"
        page.evaluate("document.documentElement.dataset.theme = 'dark'")
        dark_chevron = select.evaluate(chevron_of)
        page.evaluate("document.documentElement.dataset.theme = 'light'")
        assert dark_chevron not in ("none", chevron), "the chevron follows the theme's ink in dark"
        shot(page, shots / "story-11-ai-links-5-desktop.png")   # before any port of this run is typed
        sheet.locator("#conversationsAddress").fill(str(dead_port))
        sheet.locator("#conversationsSave").click()
        expect(status).to_contain_text(f"nothing answers as a launcher on port {dead_port}")
        expect(status).to_have_attribute("data-tone", "danger")
        assert _get(base, "/api/conversations/settings")["resume_in"] == "cli"   # nothing changed
        port = launcher.server_address[1]
        sheet.locator("#conversationsResumeIn").select_option("app-launcher")
        sheet.locator("#conversationsAddress").fill(f"http://127.0.0.1:{port}")
        sheet.locator("#conversationsSave").click()
        expect(status).to_contain_text("App Launcher answers")
        expect(status).not_to_have_attribute("data-tone", "danger")
        expect(page.locator("#conversationsMeta")).to_have_text("App Launcher")
        saved = _get(base, "/api/conversations/settings")
        assert (saved["resume_in"], saved["launcher_url"]) == ("app-launcher", f"http://127.0.0.1:{port}")
    finally:
        launcher.shutdown()
        launcher.server_close()
    leave_settings(page)
    page.goto(base + "/#task/" + str(task_id))
    ai_chip = page.locator("#taskDrawer .drawer-pill-row a.chip-ai")
    # the server maps the link to this PC's conversation (unit-tested); here it answers a fixed id
    page.route("**/api/conversations/resolve?*", lambda route: route.fulfill(
        json={"conversation_id": "0f3c1a2b-0000-4000-8000-00000000a001"}))
    page.evaluate("() => { window.__opened = []; window.open = function (u, n) { window.__opened.push([u, n]); return {}; }; }")
    ai_chip.click()
    menu = page.locator(".row-menu.ai-menu")
    expect(menu.locator(".row-menu-item")).to_have_text(
        ["Resume in App Launcher", "Open conversation", "Resume in CLI on this PC"])
    expect(menu.locator("[data-action='resume-launcher']")).to_have_attribute("data-default", "true")
    menu.locator("[data-action='resume-launcher']").click()
    page.wait_for_function("window.__opened.length === 1")
    assert page.evaluate("window.__opened") == [
        [f"http://127.0.0.1:{port}/#resume/0f3c1a2b-0000-4000-8000-00000000a001", "task-os-launcher"]]
    page.unroute("**/api/conversations/resolve?*")
    # back to the CLI, so the phone leg below still opens the web page on a tap
    assert page.evaluate("""() => fetch('/api/conversations/settings', {method: 'PUT',
        headers: {'Content-Type': 'application/json'}, body: JSON.stringify({resume_in: 'cli'})}).then(r => r.status)""") == 200


def _ai_pill_dark_and_phone(page: Page, ctx, browser: Browser, base: str, shots: Path, ai_row, ai_url, drawer, folder_pill, inst, kitchen, pop, watering) -> None:
    """The shared reference pill, then steps 6-7: dark, and the phone's chips."""
    # one reference pill: the folder chip IS the AI pill's look (#357)
    assert pill_style(ai_row.locator("a.chip-ai")) == folder_pill
    # pasting an AI conversation URL infers kind=ai — no manual kind anywhere
    drawer.locator(".link-form .input-native").first.fill("https://chatgpt.com/c/synthetic-e2e")
    drawer.locator(".link-form .button-surface").click()
    expect(drawer.locator(".link-row a.chip-ai")).to_have_count(2)
    links = _get(base, f"/api/tasks/{watering['id']}/links")["items"]
    assert next(x for x in links if x["url"].startswith("https://chatgpt.com/"))["kind"] == "ai"
    shot(page, shots / "story-11-ai-links-3-desktop.png")
    # back on the kitchen drawer so the dark shot below still shows the pick
    page.goto(base + "/#task/" + str(kitchen["id"]))
    expect(page.locator("#taskDrawer")).to_be_visible()

    # 6. dark, for the record
    page.emulate_media(color_scheme="dark")
    page.evaluate("document.documentElement.dataset.theme = 'dark'")
    shot(page, shots / "story-09-folders-6-desktop.png")
    ctx.close()

    # 7. phone (coarse pointer): the chip shows the path to copy instead of navigating
    phone = browser.new_context(viewport=PHONE, device_scale_factor=3, is_mobile=True, has_touch=True)
    phone.add_init_script(INTERCEPT)
    p = phone.new_page()
    p.goto(base + "/#task/" + str(kitchen["id"]))
    d = p.locator("#taskDrawer")
    expect(d).to_be_visible()
    open_links_editor(d)
    # #357 on the phone: the glyph-only picker and every other icon button are
    # unshaded too, and the folder pill keeps the desktop's look
    assert_icon_buttons_uniform(p, "#taskDrawer", min_count=5)
    assert pill_style(d.locator(".drawer-folder a.chip-folder")) == folder_pill
    d.locator(".drawer-folder a.chip-folder").click()
    pop = p.locator("#folderPop")
    expect(pop).to_be_visible()
    expect(pop).to_have_attribute("data-mode", "copy")
    expect(pop.locator(".folder-pop-path")).to_have_text(inst.od_fwd + "/house/kitchen/plans")
    expect(pop.locator("button.folder-pop-copy")).to_be_visible()
    # #74: still exactly two lines at 390 - the picker button drops to its
    # glyph so [ref + Change + Pick] stays on one line without side-scroll.
    expect(d.locator("div.drawer-folder > *:not([hidden])")).to_have_count(2)
    for label in d.locator(".folder-pick-label").all():
        expect(label).to_be_hidden()
    expect(d.locator("button.folder-explorer-pick")).to_be_visible()        # the glyph stays reachable at 390
    assert_no_horizontal_overflow(p)
    assert p.evaluate("document.querySelector('#taskDrawer a.chip-folder').getAttribute('href')").startswith("taskos://open?ref=")
    shot(p, shots / "story-09-folders-7-phone.png")
    # Copy path over plain HTTP: the popover stays up to say so
    copy = pop.locator("button.folder-pop-copy")
    assert copy_without_clipboard(p, copy, tap=True) == inst.od_fwd + "/house/kitchen/plans"
    expect(copy).to_have_text("Copied")
    expect(pop).to_be_visible()

    # (issue #77) coarse pointer: the AI chip opens the conversation directly —
    # no popover, there is no CLI to resume into on a phone. Target stubbed.
    p.keyboard.press("Escape")
    p.goto(base + "/#task/" + str(watering["id"]))
    expect(d).to_be_visible()
    phone.route(ai_url, lambda route: route.fulfill(status=200, content_type="text/html", body="<title>stub</title>ok"))
    with phone.expect_page() as popup_info:
        d.locator("a.chip-ai").first.tap()
    popup = popup_info.value
    popup.wait_for_load_state()
    assert popup.url == ai_url, popup.url
    popup.close()
    expect(p.locator("#folderPop")).to_be_hidden()              # tap = open, never a popover
    # The tap leaves the chip hovered (its underline) and focused. A pointer move
    # to the corner clears the hover, but a loaded box can process it late, so
    # park the pointer until the chip reports it is no longer hovered rather
    # than trusting one move, and assert the underline is gone before the shot.
    chip = d.locator("a.chip-ai").first
    p.bring_to_front()
    p.evaluate("document.activeElement && document.activeElement.blur()")
    for _ in range(100):
        p.mouse.move(0, 0)
        if not chip.evaluate("el => el.matches(':hover')"):
            break
        p.wait_for_timeout(100)
    expect(chip).not_to_have_css("text-decoration-line", "underline")
    shot(p, shots / "story-11-ai-links-4-phone.png")
    phone.close()


def test_open_a_folder(folder_webapp: FolderInstance, browser: Browser, shots: Path) -> None:
    inst = folder_webapp
    base = inst.base
    kitchen = _kitchen(base)
    assert kitchen["folder_ref"] == "{onedrive}/house/kitchen"
    assert kitchen["folder_resolved"] == inst.od_fwd + "/house/kitchen"     # the server resolves, never the page

    ctx = browser.new_context(viewport=DESKTOP, color_scheme="light")
    ctx.add_init_script(INTERCEPT)
    page: Page = ctx.new_page()
    chip, pop = _chip_and_first_click(page, base, shots, inst, kitchen)
    _opener_card_in_settings(page, base, shots, chip, pop)
    drawer, field, folder_pill = _drawer_folder_editor(page, base, shots, inst, kitchen)
    _unknown_placeholder_and_picker(page, base, shots, drawer, field, inst, kitchen)
    _quick_add_explorer_pick(page, base, shots, browser, inst)
    ai_row, ai_url, drawer, pop, watering = _ai_chip_from_the_board(page, base, shots, drawer, pop)
    _ai_pill_dark_and_phone(page, ctx, browser, base, shots, ai_row, ai_url, drawer, folder_pill, inst, kitchen, pop, watering)
    _links_leave_out_comment_urls(browser, base)
    paste_a_screenshot(browser, base, inst.od, shots)
    phone_attach(browser, base, inst.od, shots)
    edit_screenshots(browser, base, inst.od, shots)
    _edit_a_link(browser, base, shots)


def _edit_a_link(browser: Browser, base: str, shots: Path) -> None:
    """A link row's pencil edits its URL as well as its label, in place."""
    tid = post_json(base, "/api/tasks", {"title": "Boiler replacement"})["id"]
    old = "https://example.com/boiler/old-quote"
    post_json(base, f"/api/tasks/{tid}/links", {"url": old, "label": "Installer quote"})
    post_json(base, f"/api/tasks/{tid}/links", {"url": "https://example.com/boiler/brochure", "label": "Brochure"})

    def stored() -> list[tuple[str, str | None, str]]:
        return [(x["url"], x["label"], x["kind"]) for x in _get(base, f"/api/tasks/{tid}/links")["items"]]

    def open_editor(page: Page, theme: str) -> tuple[Locator, Locator, Locator]:
        page.goto(base + "/#task/" + str(tid))
        page.evaluate(f"document.documentElement.dataset.theme = '{theme}'")
        editor = open_links_editor(page.locator("#taskDrawer"))
        editor.locator(".link-row").first.locator("[data-track='drawer.link-edit']").click()
        url, label = editor.get_by_label("Link URL or folder").first, editor.locator(".link-edit .link-label-input")
        expect(url).to_be_focused()
        editor.locator("section.drawer-links").evaluate("el => el.scrollIntoView({block: 'center'})")
        return editor, url, label

    ctx = browser.new_context(viewport=DESKTOP, color_scheme="light")
    page = ctx.new_page()
    editor, url, label = open_editor(page, "light")
    expect(url).to_have_value(old)
    expect(label).to_have_value("Installer quote")
    shot(page, shots / "story-09-folders-27-desktop.png")
    # moving between the two fields is not leaving the editor
    url.fill("https://example.com/boiler/new-quote")
    url.press("Tab")
    expect(label).to_be_focused()
    label.fill("Revised quote")
    assert stored()[0][0] == old
    label.press("Enter")
    pill = page.locator("#taskDrawer .prop-links .drawer-pill-row a.chip").first
    expect(pill).to_have_attribute("href", "https://example.com/boiler/new-quote")   # no reload
    expect(pill).to_have_text("Revised quote")
    saved = [("https://example.com/boiler/new-quote", "Revised quote", "web"),
             ("https://example.com/boiler/brochure", "Brochure", "web")]
    assert stored() == saved                                    # both changed, same place
    # Escape drops both and leaves the drawer open
    editor, url, label = open_editor(page, "dark")
    shot(page, shots / "story-09-folders-28-desktop.png")
    url.fill("https://example.com/boiler/typo")
    label.fill("Typo")
    label.press("Escape")
    expect(editor.locator(".link-edit")).to_have_count(0)
    expect(page.locator("#taskDrawer")).to_be_visible()
    assert stored() == saved
    # an empty URL is refused with the add route's message, label and all
    editor, url, label = open_editor(page, "light")
    url.fill("")
    label.fill("Not applied")
    label.press("Enter")
    expect(page.get_by_text("link url is required")).to_be_visible()
    expect(editor.locator(".link-edit")).to_have_count(0)
    assert stored() == saved
    # a new URL is classified again, and leaving the editor saves it
    editor, url, label = open_editor(page, "light")
    url.fill("https://chatgpt.com/c/synthetic-e2e")
    page.locator("#taskDrawer .drawer-links-editor h3").first.click()
    expect(editor.locator(".link-row a.chip-ai")).to_have_count(1)
    assert stored()[0] == ("https://chatgpt.com/c/synthetic-e2e", "Revised quote", "ai")
    ctx.close()

    phone = browser.new_context(viewport=PHONE, device_scale_factor=3, is_mobile=True, has_touch=True, color_scheme="light")
    p = phone.new_page()
    editor, url, label = open_editor(p, "light")
    assert_no_horizontal_overflow(p)
    # too narrow for both on one line: the label sits under the URL, read whole
    assert label.bounding_box()["y"] > url.bounding_box()["y"] + url.bounding_box()["height"] - 1
    assert label.evaluate("el => el.scrollWidth <= el.clientWidth")
    shot(p, shots / "story-09-folders-29-phone.png")
    url.fill("https://example.com/boiler/phone-quote")
    label.tap()
    expect(label).to_be_focused()
    label.press("Enter")
    expect(editor.locator(".link-edit")).to_have_count(0)
    assert stored()[0] == ("https://example.com/boiler/phone-quote", "Revised quote", "web")
    editor, url, label = open_editor(p, "dark")
    shot(p, shots / "story-09-folders-30-phone.png")
    phone.close()


def _assert_stacked_links(page: Page) -> None:
    """Two link pills on two lines: a small visible gap, 44px targets that never overlap."""
    chips = page.locator("#taskDrawer .prop-links .drawer-pill-row a.chip")
    first, second = (rect.visual for rect in effective_rects(chips))
    assert second.top >= first.bottom, (first, second)   # they did wrap
    assert second.top - first.bottom <= 13, (first, second)
    assert_min_target(chips)
    assert_no_overlap(chips)


def _links_leave_out_comment_urls(browser: Browser, base: str) -> None:
    """The Links row leaves out a link a comment already shows: an import writes a
    web link for every URL in a thread it also keeps as comments, which buried the
    links added on purpose. Display only: the Edit-links editor still lists all."""
    # the proof shots stay local to the run (not the committed gallery): a leg of this story, not a new gallery entry
    local = e2e_workdir("links-proof")
    # the shape an import leaves: three URLs in comments, each also stored as a link
    # (one under another spelling), plus two links added on purpose that no comment carries
    task = post_json(base, "/api/tasks", {"title": "Garage quote"})
    tid = task["id"]
    pasted = ["https://example.com/garage/visit", "https://example.com/garage/quote", "https://example.com/garage/compare"]
    for text in (
        "Booked a site visit: https://example.com/garage/visit",
        "Quote from the installer https://example.com/garage/quote, see page 2.",
        "Brochure comparison at https://example.com/garage/compare/",
    ):
        post_json(base, f"/api/tasks/{tid}/comments", {"body": text})
    for url in pasted:
        post_json(base, f"/api/tasks/{tid}/links", {"url": url})
    post_json(base, f"/api/tasks/{tid}/links", {"url": "https://example.com/garage/brochure", "label": "Brochure from the installer"})
    post_json(base, f"/api/tasks/{tid}/links", {"url": "https://github.com/example/garden-bot/issues/12", "label": "garden-bot#12"})
    assert len(_get(base, f"/api/tasks/{tid}/links")["items"]) == 5          # nothing stored is dropped
    # a task whose every link a comment shows has nothing to list
    only = post_json(base, "/api/tasks", {"title": "Thread only"})["id"]
    post_json(base, f"/api/tasks/{only}/comments", {"body": "Notes at https://example.com/thread/a"})
    post_json(base, f"/api/tasks/{only}/links", {"url": "https://example.com/thread/a"})

    def check(page: Page) -> None:
        page.goto(base + "/#task/" + str(tid))
        drawer = page.locator("#taskDrawer")
        expect(drawer).to_be_visible()
        pills = drawer.locator(".prop-links .drawer-pill-row a.chip")
        expect(pills).to_have_count(2)
        hrefs = [pills.nth(i).get_attribute("href") for i in range(2)]
        assert hrefs == ["https://example.com/garage/brochure", "https://github.com/example/garden-bot/issues/12"], hrefs
        expect(drawer.locator(".comment")).to_have_count(3)                      # the thread carries the others
        assert page.evaluate(f"fetch('/api/tasks/{tid}/links').then(r => r.json()).then(j => j.items.length)") == 5

    def editor_lists_all(page: Page) -> None:
        editor = open_links_editor(page.locator("#taskDrawer"))
        expect(editor.locator(".link-row")).to_have_count(5)

    ctx = browser.new_context(viewport=DESKTOP, color_scheme="light")
    page = ctx.new_page()
    check(page)
    shot(page, local / "story-09-folders-11-desktop.png")
    page.emulate_media(color_scheme="dark")
    page.evaluate("document.documentElement.dataset.theme = 'dark'")
    shot(page, local / "story-09-folders-12-desktop.png")
    editor_lists_all(page)
    page.goto(base + "/#task/" + str(only))
    expect(page.locator("#taskDrawer .prop-links .prop-none")).to_have_text("None")
    ctx.close()

    phone = browser.new_context(viewport=PHONE, device_scale_factor=3, is_mobile=True, has_touch=True, color_scheme="light")
    p = phone.new_page()
    check(p)
    assert_no_horizontal_overflow(p)
    _assert_stacked_links(p)
    shot(p, local / "story-09-folders-13-phone.png")
    p.emulate_media(color_scheme="dark")
    p.evaluate("document.documentElement.dataset.theme = 'dark'")
    shot(p, local / "story-09-folders-14-phone.png")
    phone.close()
