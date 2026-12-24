"""Story 07's sign-in leg: the /login page and what Settings says afterwards.

Runs on the token-configured instance. The phone walk refuses a wrong secret,
signs in with the owner's token, reads Settings -> Phone access (no password is
stored there, so its Password row names the command that sets the owner's) and
signs a second member in with their own token. The desktop legs hold ``?next=``
to this origin.

    docs/screenshots/story-07-phone-7-phone.png    /login on the phone
    docs/screenshots/story-07-phone-8-desktop.png  /login on the desktop
"""

from __future__ import annotations

from pathlib import Path
from urllib.parse import quote

from playwright.sync_api import Browser, Page, expect

from tests.e2e._geometry import assert_min_target, assert_no_horizontal_overflow
from tests.e2e._surface import surface
from tests.e2e._ui import open_settings_sheet
from tests.e2e.conftest import E2E_P2_TOKEN, E2E_TOKEN, shot

DESKTOP = {"width": 1440, "height": 900}
SIGNED_IN_AS = "#accessRows dt:text-is('Signed in as') + dd"
PASSWORD_STATE = "#securityPasswordRow [data-security-password-state]"
NEW_PASSWORD = "e2e-story-07-password"


def _walk_set_password(page: Page, shots: Path) -> None:
    """Settings → Security → Password on the phone: not set, two entries that differ
    refused, then saved, and the row reads Set."""
    state = page.locator(PASSWORD_STATE)
    expect(state).to_have_text("Not set")
    row = page.locator("#securityPasswordRow")
    row.scroll_into_view_if_needed()
    assert_min_target(row)
    shot(page, shots / "story-07-phone-22-phone.png")
    row.tap()
    sheet = page.locator("dialog.security-password")
    expect(sheet).to_be_visible()
    save = sheet.locator(".security-password-save")
    expect(save).to_be_disabled()
    sheet.locator(".security-password-new").fill(NEW_PASSWORD)
    sheet.locator(".security-password-confirm").fill("something else")
    save.tap()
    expect(sheet.locator(".security-password-error")).to_have_text("The two passwords differ")
    assert_no_horizontal_overflow(page)
    shot(page, shots / "story-07-phone-23-phone.png")
    sheet.locator(".security-password-confirm").fill(NEW_PASSWORD)
    save.tap()
    expect(sheet.locator(".security-password-title")).to_have_text("Password saved")
    expect(sheet.locator(".security-password-hint")).to_have_text("Sign-ins use the new password from now on.")
    shot(page, shots / "story-07-phone-24-phone.png")
    sheet.locator(".security-password-done").tap()
    expect(sheet).to_be_hidden()
    expect(state).to_have_text("Set")


def _walk_next_destinations(base: str, browser: Browser) -> None:
    """Every shape of ``?next=`` signs in onto this origin."""
    # The destination carried in ?next= is caller-supplied, so signing in may
    # only ever land on a path of *this* origin. The page settles that with the
    # URL parser rather than a string pattern, because the parser is what the
    # navigation itself uses — these are the shapes the two readings disagreed
    # on, and each one must come out on `base`.
    for payload in ("/\\host.invalid", "/\t/host.invalid", "/\n/host.invalid",
                    "/\r/host.invalid", "//host.invalid", "https://host.invalid/x",
                    "/..//host.invalid", "/%2e//host.invalid", "/./\\host.invalid"):
        # browser-per-iteration-exempt: each payload signs in on its own, so it must start with no session cookie
        context = browser.new_context(viewport=DESKTOP, color_scheme="light")
        try:
            page = context.new_page()
            page.goto(f"{base}/login?next={quote(payload, safe='')}")
            expect(page.locator("#loginForm.card")).to_be_visible()
            page.fill("#loginSecret", E2E_TOKEN)
            page.locator("#loginSubmit").click()
            expect(page.locator("nav.tabs .tab.active")).to_be_visible()
            assert page.url.startswith(f"{base}/"), (payload, page.url)
        finally:
            context.close()


def _walk_desktop(base: str, browser: Browser, shots: Path) -> None:
    """The desktop shots: the sign-in card, and the Set password sheet."""
    # desktop shot of the same page
    context = browser.new_context(viewport=DESKTOP, color_scheme="light")
    try:
        page = context.new_page()
        page.goto(f"{base}/login")
        expect(page.locator("#loginForm.card")).to_be_visible()
        shot(page, shots / "story-07-phone-8-desktop.png")
        surface(page, "login.card")
    finally:
        context.close()

    # the same sheet on the desktop, dark: this PC is the owner with no sign-in
    context = browser.new_context(viewport=DESKTOP, color_scheme="dark")
    try:
        page = context.new_page()
        page.goto(f"{base}/")
        expect(page.locator("#buildReadout")).to_contain_text("Build:")
        page.locator("#settingsBtn").click()
        expect(page.locator(PASSWORD_STATE)).to_have_text("Set")
        page.locator("#securityPasswordRow").click()
        expect(page.locator("dialog.security-password")).to_be_visible()
        shot(page, shots / "story-07-phone-25-desktop.png")
        page.keyboard.press("Escape")
        expect(page.locator("dialog.security-password")).to_be_hidden()
        expect(page.locator("#paneSettings")).to_be_visible()
    finally:
        context.close()


def walk_login(wk: Browser, new_context, base: str, browser: Browser, shots: Path) -> None:
    """The sign-in walk: the phone on ``wk``, a WebKit browser this walk closes,
    where ``new_context(browser)`` opens a phone context; the desktop legs on
    ``browser``."""
    # phone: the page renders (vendored card, one field) and a wrong secret is refused
    try:
        context = new_context(wk)
        page = context.new_page()
        page.goto(f"{base}/login?next=%2F%23task%2F1")
        expect(page.locator("#loginForm.card")).to_be_visible()
        expect(page.locator("#loginSecret")).to_be_focused()
        assert_min_target(page.locator("#loginSubmit"))
        assert_no_horizontal_overflow(page)
        shot(page, shots / "story-07-phone-7-phone.png")
        page.fill("#loginSecret", "not-the-token")
        page.locator("#loginSubmit").tap()
        expect(page.locator("#loginError")).to_have_text("wrong token or password")
        # the token → cookie → the shell, deep link preserved
        page.fill("#loginSecret", E2E_TOKEN)
        page.locator("#loginSubmit").tap()
        expect(page.locator("nav.tabs .tab.active")).to_be_visible()
        assert page.url == f"{base}/#task/1"
        names = {c["name"]: c for c in context.cookies()}
        assert "taskos_token" in names and names["taskos_token"]["httpOnly"] is True
        expect(page.locator("#taskDrawer")).to_be_visible()
        # Settings → Phone access: the token is configured; this browser is on
        # loopback, so it reads as the owner ("this PC") — a phone reads "signed in".
        page.locator("#taskDrawer .drawer-close").tap()
        open_settings_sheet(page, "access", tap=True)
        expect(page.locator("#accessClient")).to_have_text("this PC")
        expect(page.locator("#accessRows")).to_contain_text("configured")
        expect(page.locator(SIGNED_IN_AS)).to_have_text("Person 1")   # the owner's token (#474)
        st = page.request.get(f"{base}/api/status").json()
        assert st["auth"]["enabled"] is True and st["https"] is False
        page.locator("#settingsSheet .detail-close").tap()
        _walk_set_password(page, shots)
        context.close()
        # The saved password signs a fresh phone in as the owner.
        context = new_context(wk)
        page = context.new_page()
        page.goto(f"{base}/login")
        page.fill("#loginSecret", NEW_PASSWORD)
        page.locator("#loginSubmit").tap()
        expect(page.locator("nav.tabs .tab.active")).to_be_visible()
        assert page.request.get(f"{base}/api/me").json()["id"] == "p1"
        context.close()
        # A second member signs in with their own token (#474): the cookie
        # carries them, and Settings names them.
        context = new_context(wk)
        page = context.new_page()
        page.goto(f"{base}/login")
        page.fill("#loginSecret", E2E_P2_TOKEN)
        page.locator("#loginSubmit").tap()
        expect(page.locator("nav.tabs .tab.active")).to_be_visible()
        open_settings_sheet(page, "access", tap=True)
        expect(page.locator(SIGNED_IN_AS)).to_have_text("Person 2")
        # Another member has no business with the owner's password: no row.
        expect(page.locator("#securityPasswordRow")).to_be_hidden()
        assert page.request.get(f"{base}/api/me").json()["id"] == "p2"
        context.close()
    finally:
        wk.close()
    _walk_next_destinations(base, browser)
    _walk_desktop(base, browser, shots)
