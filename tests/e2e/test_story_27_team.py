"""Story 27 — A teammate comments (Step 12/13, issue #13).

    A second person opens the URL → team password → picks their name →
    comments on a task with a link → the owner's view names them (a person's
    own comments carry no name) → the folder chip hands the ref to their own
    opener.

Two browser contexts against one seeded disposable instance whose config has
team mode on (``team.enabled``, three synthetic people, a team password and a
token): **the teammate** signs in at ``/login`` with the team password, picks
"Sam Rivera", comments on *Get three quotes* with a web link and a folder
ref, and changes the priority; **the owner** (a second, fresh context — no
cookies) opens the same task and sees Sam's comment under Sam's name, then
answers under their own (``team.people[0]``); the thread then holds both, each
under its writer's name. Numbered after the story index's next
free slot (27), not the Step number — docs/operations/validation.md.

What a browser on this PC cannot prove, and the unit tests in
``tests/api/auth/test_auth.py`` do: the disposable instance binds loopback, so both
contexts are the owner as far as the *gate* goes. The teammate's sign-in is
still the real team-password → ``taskos_team`` cookie exchange, but the
non-loopback half — a page redirecting to the name step until one is picked,
the team cookie passing the gate without the token — is asserted there with a
spoofed tailnet address. A second person on a second PC is recorded **not
verified** in docs/validation/story-27-team.md.

Shots:
    docs/screenshots/story-27-team-1-desktop.png  pick your name (after the team password)
    docs/screenshots/story-27-team-2-desktop.png  the teammate's comment, named, with its chips
    docs/screenshots/story-27-team-3-desktop.png  the owner's view of the same thread (dark)
    docs/screenshots/story-27-team-4-phone.png    pick your name on the phone (dark)
    docs/screenshots/story-27-team-5-desktop.png  Settings -> Team members, a member added (dark)
    docs/screenshots/story-27-team-6-phone.png    Settings -> Team members on the phone (light)
    docs/screenshots/story-27-team-7-desktop.png  Settings -> Shared folder -> Conflicts, one to choose (light)
    docs/screenshots/story-27-team-8-phone.png    Settings -> Shared folder -> Folder and sync on the phone (dark)
    docs/screenshots/story-27-team-10-phone.png   the same sheet, How sync works, each other copy with Retire (dark)
    docs/screenshots/story-27-team-9-desktop.png  Settings -> Team members -> Reassign, the name typed (light)

The owner's browser also walks Settings -> Team members and You are: it adds a
member, picks them as who this install acts as, answers under that name, renames
them (the person row and You are follow without a reload) and answers again under
the new name, while the earlier comment keeps the name it was written with. Then Names
in the data hands that old name to the member, typed to confirm.
"""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import quote

import pytest
from playwright.sync_api import Browser, Page, expect

from src.password import hash_password
from tests.conftest import write_test_config
from tests.e2e._geometry import assert_min_target, assert_no_horizontal_overflow
from tests.e2e._surface import surface
from tests.e2e._ui import close_filter_sheet, leave_settings, open_filter_sheet, open_settings_sheet
from tests.e2e.conftest import (
    E2E_ANCHOR,
    INTERCEPT,
    _get,
    booted,
    dismiss_toasts,
    e2e_workdir,
    settle,
    shot,
)

if TYPE_CHECKING:
    from tests.team_sync._copies import Copy

DESKTOP = {"width": 1440, "height": 900}
PHONE = {"width": 390, "height": 844}
E2E_TOKEN = "e2e-story-27-token"
TEAM_PASSWORD = "e2e-story-27-team"
PEOPLE = ["Alex Chen", "Sam Rivera", "Jordan Lee"]
COMMENT = "Second quote is in: https://example.com/quotes/2 — plans updated in {onedrive}/house/kitchen/plans"
FOLDER_HREF = "taskos://open?ref=%7Bonedrive%7D%2Fhouse%2Fkitchen%2Fplans"


@pytest.fixture(scope="module")
def team_webapp() -> Iterator[str]:
    """A seeded disposable instance with team mode on (synthetic people and secrets only)."""
    from tests.fixtures.seed import seed_db

    work = e2e_workdir("team")
    seed_db(work / "tasks.db", E2E_ANCHOR)
    cfg = write_test_config(work / "config.json")           # sample, mirror / backup dirs blanked
    raw = json.loads(cfg.read_text(encoding="utf-8"))
    raw["auth"] = {"token": E2E_TOKEN, "password_hash": ""}
    raw["people"] = [{"id": name.split()[0].lower(), "name": name} for name in PEOPLE]
    raw["time"].pop("people", None)
    raw["team"] = {"enabled": True, "people": PEOPLE, "password_hash": hash_password(TEAM_PASSWORD)}
    cfg.write_text(json.dumps(raw), encoding="utf-8")
    with booted(work, work / "tasks.db", cfg) as base:
        yield base


def _task_id(base: str, title: str) -> int:
    items = _get(base, "/api/tasks?q=" + quote(title))["items"]
    return next(t["id"] for t in items if t["title"] == title)


def _newest_comment(page: Page):
    return page.locator("#taskDrawer .comment-list .comment").first


def _sheet(page: Page, key: str) -> None:
    """Settings with *key*'s sheet up, closing another sheet first (Done), as a user would."""
    sheet = page.locator("#settingsSheet")
    if sheet.is_visible() and sheet.get_attribute("data-sheet") != key:
        sheet.locator(".settings-sheet-done").click()
        expect(sheet).to_be_hidden()
    if not sheet.is_visible():
        open_settings_sheet(page, key)


def _members_settled(page: Page, base: str, *, tap: bool = False) -> None:
    """The Team members sheet with every read landed. The boot, the page's opening and the
    sheet's each read the members again, and a late answer redraws the rows being measured."""
    last = [time.monotonic()]
    for event in ("request", "requestfinished"):
        page.on(event, lambda _request: last.__setitem__(0, time.monotonic()))
    page.goto(f"{base}/")
    expect(page.locator("#buildReadout")).to_contain_text("Build:", timeout=20_000)   # a busy box boots slowly
    open_settings_sheet(page, "members", tap=tap)
    deadline = time.monotonic() + 20
    while time.monotonic() - last[0] < 1.0:
        assert time.monotonic() < deadline, "the page never stopped reading"
        page.wait_for_timeout(100)


def _behind(page: Page) -> None:
    """The page under a sheet at one place, whatever was on screen when its row was pressed."""
    page.locator("#settingsGroupInstall").evaluate("el => el.scrollIntoView({ block: 'center' })")


def _add_member(page: Page, name: str) -> None:
    """Settings -> Team members: Add member, as a user would."""
    _sheet(page, "members")
    page.locator("#membersHost [data-track='members.add']").click()
    dialog = page.locator("#timeDialog")
    dialog.locator("input").fill(name)
    dialog.get_by_role("button", name="Add").click()
    expect(page.locator("#membersHost .action-row-title").last).to_have_text(name)


def _rename_member(page: Page, member_id: str, old: str, new: str) -> None:
    """Settings -> Team members: the member's ⋮ -> Rename."""
    _sheet(page, "members")
    page.locator(f"#membersHost [data-member='{member_id}'] .action-row-kebab").click()
    surface(page, "settings.members-menu")
    page.get_by_role("menuitem", name="Rename").click()
    dialog = page.locator("#timeDialog")
    expect(dialog).to_contain_text("keep the name they were written with")
    expect(dialog.locator("input")).to_have_value(old)
    dialog.locator("input").fill(new)
    dialog.get_by_role("button", name="Save").click()
    expect(page.locator(f"#membersHost [data-member='{member_id}'] .action-row-title")).to_have_text(new)


def _pick_you(page: Page, member_id: str, name: str) -> None:
    """Settings -> You are: pick the member; the row and the line under it follow."""
    _sheet(page, "yourname")
    page.locator("#youSelect").select_option(member_id)
    expect(page.locator("#yourNameMeta")).to_have_text(name)
    expect(page.locator("#youStatus")).to_contain_text(f"recorded as {name}")


def _back_to_the_task(page: Page, base: str, task_id: int) -> None:
    """Leave Settings (its sheet, then the page's close) and open the task's drawer."""
    leave_settings(page)
    page.locator("nav.tabs .tab[data-tab='board']").click()
    page.goto(f"{base}/#task/{task_id}")
    expect(page.locator("#taskDrawer")).to_be_visible()


def _park_on_comments(page: Page) -> None:
    """Scroll the drawer so its Comments section heads the panel — and prove it
    stayed there (the same settle → scroll → settle → check loop as
    ``scroll_to_bottom``, #166), so the shot is of the thread, deterministically."""
    read = """el => {
      const off = Math.round(el.querySelector('.drawer-comments').getBoundingClientRect().top - el.getBoundingClientRect().top);
      return [off, Math.abs(el.scrollHeight - el.clientHeight - el.scrollTop) <= 1];
    }"""
    park = "el => { el.scrollTop += Math.round(el.querySelector('.drawer-comments').getBoundingClientRect().top - el.getBoundingClientRect().top); }"
    drawer = page.locator("#taskDrawer")
    for _ in range(10):
        settle(page)
        drawer.evaluate(park)
        before = drawer.evaluate(read)
        settle(page)
        off, at_end = drawer.evaluate(read)
        # at the top, or as far as the panel scrolls (a short task's thread)
        if [off, at_end] == before and (abs(off) <= 1 or (at_end and off > 0)):
            return
    raise AssertionError("the drawer never settled with Comments at its top")


def test_teammate_signs_in_picks_a_name_and_comments(
    team_webapp: str, browser: Browser, shots: Path, tmp_path: Path,
) -> None:
    base = team_webapp
    quotes = _task_id(base, "Get three quotes")

    # ---- the teammate: team password → pick a name → the deep link
    mate = browser.new_context(viewport=DESKTOP, color_scheme="light")
    mate.add_init_script(INTERCEPT)
    try:
        page = mate.new_page()
        page.goto(f"{base}/login?next=%2F%23task%2F{quotes}")
        expect(page.locator("#loginForm.card")).to_be_visible()
        page.fill("#loginSecret", "not-the-team-password")
        page.locator("#loginSubmit").click()
        expect(page.locator("#loginError")).to_have_text("wrong token or password")
        page.fill("#loginSecret", TEAM_PASSWORD)
        page.locator("#loginSubmit").click()
        pick = page.locator("#pickCard")
        expect(pick).to_be_visible()
        expect(page.locator("#loginForm")).to_be_hidden()
        people = pick.locator("#pickList .team-person")
        expect(people).to_have_count(3)
        expect(people.locator(".team-name")).to_have_text(PEOPLE)
        expect(people.first.locator(".team-initials")).to_have_text("AC")      # no avatar file → initials
        expect(people.first).to_be_focused()
        cookies = {c["name"]: c for c in mate.cookies()}
        assert cookies["taskos_team"]["httpOnly"] is True
        assert "taskos_token" not in cookies                                   # never the owner's token
        shot(page, shots / "story-27-team-1-desktop.png")
        surface(page, "login.name-picker")

        pick.get_by_role("button", name="Sam Rivera").click()
        drawer = page.locator("#taskDrawer")
        expect(drawer).to_be_visible()
        assert page.url == f"{base}/#task/{quotes}"
        cookies = {c["name"]: c for c in mate.cookies()}
        assert cookies["taskos_name"]["value"] == "Sam%20Rivera" and cookies["taskos_name"]["httpOnly"] is True

        # ---- the comment, with a link and a folder ref, signed "Sam Rivera"
        drawer.locator(".comment-input").fill(COMMENT)
        drawer.locator(".comment-send").click()
        newest = _newest_comment(page)
        expect(newest.locator(".comment-body")).to_contain_text("Second quote is in")
        # their own comment carries no name on their own screen; the thread holds who wrote it
        expect(newest.locator(".comment-author")).to_have_count(0)
        assert _get(base, f"/api/tasks/{quotes}")["comments"][-1]["author"] == "Sam Rivera"
        expect(newest.locator("a.chip-web")).to_have_attribute("href", "https://example.com/quotes/2")
        folder = newest.locator("a.chip-folder")
        expect(folder).to_have_attribute("href", FOLDER_HREF)
        _park_on_comments(page)
        shot(page, shots / "story-27-team-2-desktop.png")
        # the chip goes to this PC's own opener (taskos://, story 09), not a web page
        folder.click()
        assert page.evaluate("window.__taskosClicks") == [FOLDER_HREF]
        page.keyboard.press("Escape")

        # a change they make is theirs in the activity log too
        assert page.request.patch(f"{base}/api/tasks/{quotes}", data={"priority": "high"}).ok
        top = page.request.get(f"{base}/api/tasks/{quotes}").json()["activity"][0]
        assert (top["field"], top["actor"]) == ("priority", "Sam Rivera")

        # Settings says who this browser is, with the way back to the name step
        page.goto(f"{base}/")
        open_settings_sheet(page, "access")
        expect(page.locator("#accessRows")).to_contain_text("you are Sam Rivera")
        expect(page.locator("#accessRows a")).to_have_attribute("href", "/login?step=name&next=%2F%23settings%2Faccess")
        surface(page, "settings.access")
    finally:
        mate.close()

    _owner_names_themselves(browser, base, quotes, shots)

    # ---- the name step on a phone
    phone = browser.new_context(viewport=PHONE, device_scale_factor=3, is_mobile=True, has_touch=True, color_scheme="dark")
    try:
        page = phone.new_page()
        page.goto(f"{base}/login?step=name")
        expect(page.locator("#pickCard")).to_be_visible()
        # the member the owner added in Settings is on the name step too: one list
        expect(page.locator("#pickList .team-person")).to_have_count(4)
        for i in range(4):
            assert_min_target(page.locator("#pickList .team-person").nth(i))
        assert_no_horizontal_overflow(page)
        shot(page, shots / "story-27-team-4-phone.png")
    finally:
        phone.close()

    _phone_names_themselves(browser, base, shots)
    _two_copies_share_a_folder(browser, base, shots, tmp_path)


def _owner_names_themselves(browser: Browser, base: str, quotes: int, shots: Path) -> None:
    """The owner's fresh context sees Sam's comment, then names themselves in Settings."""
    owner = browser.new_context(viewport=DESKTOP, color_scheme="dark")
    try:
        page = owner.new_page()
        page.goto(f"{base}/#task/{quotes}")
        drawer = page.locator("#taskDrawer")
        expect(drawer).to_be_visible()
        expect(_newest_comment(page).locator(".comment-author")).to_have_text("Sam Rivera")

        # Settings -> Team members: add a member; You are: pick them
        _add_member(page, "Ada Example")
        expect(page.locator("#membersMeta")).to_have_text("4 members")
        surface(page, "settings.members")
        dismiss_toasts(page)
        shot(page, shots / "story-27-team-5-desktop.png")
        _pick_you(page, "ada-example", "Ada Example")
        surface(page, "settings.your-name")

        # the next comment is signed with the picked member's name
        _back_to_the_task(page, base, quotes)
        drawer.locator(".comment-input").fill("Thanks — booking the first one.")
        drawer.locator(".comment-send").click()
        expect(_newest_comment(page).locator(".comment-body")).to_have_text("Thanks — booking the first one.")
        expect(_newest_comment(page).locator(".comment-author")).to_have_count(0)   # their own, under the picked name
        dismiss_toasts(page)
        _park_on_comments(page)
        shot(page, shots / "story-27-team-3-desktop.png")

        # a rename shows at once: You are and the person row, no reload
        _rename_member(page, "ada-example", "Ada Example", "Ada Lovelace")
        expect(page.locator("#yourNameMeta")).to_have_text("Ada Lovelace")
        leave_settings(page)
        page.locator("nav.tabs .tab[data-tab='board']").click()
        whose = open_filter_sheet(page, "paneBoard").locator(".owner-switch [data-owner='ada-example']")
        # You are is who Mine is, so the picked member has no segment of their own name
        expect(whose).to_have_text("Mine")
        assert _get(base, "/api/me")["name"] == "Ada Lovelace"
        close_filter_sheet(page)
        _back_to_the_task(page, base, quotes)
        drawer.locator(".comment-input").fill("Noted.")
        drawer.locator(".comment-send").click()
        expect(_newest_comment(page).locator(".comment-body")).to_have_text("Noted.")
        expect(_newest_comment(page).locator(".comment-author")).to_have_count(0)   # their own, under the new name
    finally:
        owner.close()

    thread = [(c["author"], c["body"]) for c in _get(base, f"/api/tasks/{quotes}")["comments"]][-3:]
    assert thread == [
        ("Sam Rivera", COMMENT), ("Ada Example", "Thanks — booking the first one."), ("Ada Lovelace", "Noted."),
    ]
    _reassign_the_old_name(browser, base, quotes, shots)


def _reassign_the_old_name(browser: Browser, base: str, quotes: int, shots: Path) -> None:
    """Settings -> Team members -> Names in the data: a cancelled Reassign changes nothing, a typed one does."""
    light = browser.new_context(viewport=DESKTOP, color_scheme="light")
    try:
        page = light.new_page()
        _members_settled(page, base)
        old = page.locator("#namesHost [data-name='Ada Example']")
        expect(old.locator(".action-row-meta")).to_have_text("1 comment · not a member")
        reassign = old.get_by_role("button", name="Reassign Ada Example")
        dialog = page.locator("#timeDialog")
        confirm = dialog.get_by_role("button", name="Reassign")

        reassign.click()
        expect(dialog).to_contain_text("This changes 1 comment.")
        expect(confirm).to_be_disabled()
        page.keyboard.press("Escape")
        expect(dialog).to_be_hidden()
        expect(old).to_be_visible()

        reassign.click()
        dialog.locator("select").select_option("ada-example")
        typed = dialog.get_by_label("Type the name to confirm")
        typed.fill("ada lovelace")
        expect(confirm).to_be_disabled()
        typed.fill("Ada Lovelace")
        expect(confirm).to_be_enabled()
        dismiss_toasts(page)
        surface(page, "time.dialog")
        _behind(page)
        shot(page, shots / "story-27-team-9-desktop.png")
        confirm.click()
        expect(page.locator("#namesStatus")).to_contain_text("Reassigned Ada Example to Ada Lovelace: 1 comment.")
        expect(old).to_have_count(0)
    finally:
        light.close()
    authors = [c["author"] for c in _get(base, f"/api/tasks/{quotes}")["comments"]][-3:]
    assert authors == ["Sam Rivera", "Ada Lovelace", "Ada Lovelace"]


def _phone_names_themselves(browser: Browser, base: str, shots: Path) -> None:
    """Settings -> Team members on a phone, light."""
    light = browser.new_context(viewport=PHONE, device_scale_factor=3, is_mobile=True, has_touch=True, color_scheme="light")
    try:
        page = light.new_page()
        _members_settled(page, base, tap=True)
        rows = page.locator("#membersHost .action-row")
        expect(rows).to_have_count(4)
        expect(rows.first.locator(".action-row-meta")).to_have_text("Owner")
        assert_min_target(page.locator("#membersHost [data-track='members.add']"))
        assert_min_target(rows.last.locator(".action-row-kebab"))
        assert_min_target(page.locator("#namesHost [data-track='members.reassign']").first)
        assert_no_horizontal_overflow(page)
        dismiss_toasts(page)
        _behind(page)
        shot(page, shots / "story-27-team-6-phone.png")
    finally:
        light.close()


def _retire_and_come_back(page: Page, base: str, other: Copy) -> None:
    """Folder and sync: the other copy, as if gone for good, is retired; syncing again brings it back."""
    # Read it once more first: it synced above, and a retirement of an older reading is undone at once.
    _sheet(page, "sharedfolder")
    assert page.request.post(f"{base}/api/team-sync/run", data={}).ok
    page.wait_for_function(
        "() => fetch('/api/team-sync').then(r => r.json()).then(b => !b.running && b.state === 'connected')",
        timeout=20_000)
    robin = page.locator("#sharedFolderOthers .shared-other", has_text="Robin")
    robin.get_by_role("button", name="Retire Robin").click()
    confirm = page.locator("#confirmDialog")
    expect(confirm).to_contain_text("gone for good")
    confirm.get_by_role("button", name="Retire", exact=True).click()
    expect(robin.locator(".shared-other-seen")).to_contain_text("· retired", timeout=20_000)
    expect(robin.get_by_role("button", name="Retire Robin")).to_have_count(0)
    other.make("Back from the old computer")
    other.sync()
    page.locator("#sharedFolderSync").click()
    expect(robin.get_by_role("button", name="Retire Robin")).to_be_visible(timeout=20_000)
    expect(robin.locator(".shared-other-seen")).not_to_contain_text("retired")


def _two_copies_share_a_folder(browser: Browser, base: str, shots: Path, tmp_path: Path) -> None:
    """Settings -> Shared folder: switched on, pointed at a folder a second copy uses too. Each
    sees the other's task; an edit that met another is listed and the other value taken."""
    from tests.team_sync._copies import Copy

    other = Copy(tmp_path, tmp_path / "shared", "Robin")
    window = browser.new_context(viewport=DESKTOP, color_scheme="light")
    try:
        page = window.new_page()
        page.goto(f"{base}/#settings")
        expect(page.locator("#settingsGroupShared")).to_be_hidden()
        page.locator("[data-feature-key='team_sync'] .toggle").click()
        expect(page.locator("#settingsGroupShared")).to_be_visible()
        expect(page.locator("#sharedFolderMeta")).to_have_text("not set up")
        _sheet(page, "sharedfolder")
        page.locator("#sharedFolderName").fill("Alex Chen")
        page.locator("#sharedFolderName").blur()
        # the name is who You are: the row and the mine view's own answer follow it
        expect(page.locator("#yourNameMeta")).to_have_text("Alex Chen")
        assert _get(base, "/api/me")["name"] == "Alex Chen"
        page.locator("#sharedFolderPath").fill(str(tmp_path / "shared"))
        page.locator("#sharedFolderPath").blur()
        expect(page.locator("#sharedFolderState")).to_have_text("connected", timeout=20_000)
        expect(page.locator("#sharedFolderPending")).to_have_text("0 changes")

        other.make("Borrow the ladder")
        other.sync()
        assert "Get three quotes" in other.titles()
        page.locator("#sharedFolderSync").click()
        page.wait_for_function(
            "() => fetch('/api/tasks?q=Borrow').then(r => r.json()).then(b => b.count === 1)", timeout=20_000)

        # both set the priority before either read the other; the other copy's edit is the later one
        ladder = _task_id(base, "Borrow the ladder")
        assert page.request.patch(f"{base}/api/tasks/{ladder}", data={"priority": "low"}).ok
        other.edit("Borrow the ladder", priority="high")
        other.sync()
        page.locator("#sharedFolderSync").click()
        expect(page.locator("#sharedConflictsMeta")).to_have_text("1", timeout=20_000)
        _sheet(page, "sharedconflicts")
        entry = page.locator("[data-sheet='sharedconflicts'] .shared-conflict")
        expect(entry).to_contain_text("priority: you set low, robin set high.")
        surface(page, "settings.shared-conflicts")
        dismiss_toasts(page)
        # the folder's path is this run's own, so no shot holds it
        page.locator("#sharedFolderPath").evaluate("el => { el.value = ''; }")
        # where the page stood behind the sheet depends on which row was clicked first
        page.locator("#settingsGroupShared").evaluate("el => el.scrollIntoView({ block: 'center' })")
        shot(page, shots / "story-27-team-7-desktop.png")
        entry.get_by_role("button", name="Keep my value on Borrow the ladder").click()
        expect(page.locator("#sharedConflictsMeta")).to_have_text("none")
        for _ in range(40):
            other.sync()
            if other.get("Borrow the ladder")["priority"] == "low":
                break
            page.wait_for_timeout(250)
        assert other.get("Borrow the ladder")["priority"] == "low"

        _retire_and_come_back(page, base, other)
    finally:
        window.close()
        other.conn.close()

    _folder_on_the_phone(browser, base, shots)


def _folder_on_the_phone(browser: Browser, base: str, shots: Path) -> None:
    """Folder and sync on the phone, dark: How sync works and each other copy, with fixed values in the shots."""
    phone = browser.new_context(viewport=PHONE, device_scale_factor=3, is_mobile=True, has_touch=True, color_scheme="dark")
    try:
        page = phone.new_page()
        page.goto(f"{base}/#settings")
        expect(page.locator("#settingsGroupShared")).to_be_visible()
        open_settings_sheet(page, "sharedfolder", tap=True)
        expect(page.locator("#sharedFolderState")).to_have_text("connected", timeout=20_000)
        assert_min_target(page.locator("#sharedFolderSync"))
        assert_no_horizontal_overflow(page)
        page.locator("#sharedFolderPath").evaluate("el => { el.value = ''; }")
        expect(page.locator("#sharedFolderSize")).to_contain_text("batch", timeout=20_000)
        expect(page.locator("#sharedFolderOldest")).to_contain_text("from ")
        expect(page.locator("#sharedFolderKeep")).to_have_text("30")
        expect(page.locator("#sharedFolderOthers dt")).to_have_text("Robin")
        # what was counted, and when the other copy synced, are this run's own: the shots hold fixed ones
        page.evaluate('''() => {
            document.getElementById('sharedFolderSize').textContent = '5 batches, 64 KB in all (counted 7/9/26, 9:00)';
            document.getElementById('sharedFolderOldest').textContent = 'from 7/9/26, 9:00';
            document.querySelector('#sharedFolderOthers .shared-other-seen').textContent = '7/9/26, 9:00';
        }''')
        surface(page, "settings.shared-folder")
        dismiss_toasts(page)
        shot(page, shots / "story-27-team-8-phone.png")
        page.locator("#sharedFolderOthers").scroll_into_view_if_needed()
        shot(page, shots / "story-27-team-10-phone.png")
        leave_settings(page, tap=True)
    finally:
        phone.close()
