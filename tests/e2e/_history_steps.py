"""Story 07's History leg: my own changes on the phone, light and dark.

On the seeded instance the walk makes its own changes through the API, as the
loopback owner, so what History lists is exactly what this leg wrote: two
tasks created, one re-dated, re-prioritised and commented on, the other closed.
Newest first that reads as four rows (only *consecutive* changes to one task
fold together), the second of them the run of two that expands. The instance's
clock is pinned, so every change shares one second: inside it the activity rows
keep their write order and a comment, from the other table, follows them. The seed's
own activity is written by other names, so it never shows. The tasks are deleted
at the end, and their activity goes with them.

    docs/screenshots/story-07-phone-19-phone.png   History, a run of two expanded (light)
    docs/screenshots/story-07-phone-20-phone.png   History filtered to Date moved (dark)
    docs/screenshots/story-07-phone-21-phone.png   the period digest on a custom range (dark)
    docs/screenshots/story-37-digest-sections-1-phone.png   Settings → Period digest, Mail filed off (light)
    docs/screenshots/story-37-digest-sections-2-phone.png   the digest without it (light)

The period digest card above the chips counts the same changes and lists the
task commented on; Copy for AI puts the prompt and the Markdown on the
clipboard in one tap, and the leg reads what was copied through a stand-in
clipboard, the one every engine allows.
Settings → Period digest then switches a section off, and neither the line nor
the copy has a word of it; the leg switches it back on.
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

from playwright.sync_api import APIRequestContext, Browser, BrowserContext, Page, expect

from tests.e2e._geometry import assert_min_target, assert_no_horizontal_overflow
from tests.e2e._surface import surface
from tests.e2e._ui import leave_settings
from tests.e2e.conftest import E2E_ANCHOR, dismiss_toasts, shot

KIND_KEY = "task-os.history.kind"


def _make_changes(api: APIRequestContext, base: str) -> tuple[dict, dict]:
    """Two tasks of this leg's own, and four changes to them, newest last."""
    boiler = api.post(f"{base}/api/tasks", data={"title": "Book the boiler service"}).json()
    lamp = api.post(f"{base}/api/tasks", data={"title": "Return the desk lamp"}).json()
    assert api.patch(f"{base}/api/tasks/{boiler['id']}", data={"due": E2E_ANCHOR.isoformat()}).ok
    assert api.patch(f"{base}/api/tasks/{boiler['id']}", data={"priority": "high"}).ok
    assert api.post(f"{base}/api/tasks/{boiler['id']}/comments", data={"body": "Asked for a morning slot."}).ok
    assert api.patch(f"{base}/api/tasks/{lamp['id']}", data={"status": "done"}).ok
    return boiler, lamp


def _open_history(page: Page) -> None:
    page.locator("nav.tabs .tab[data-tab='history']").tap()
    expect(page.locator(".home-head h1.home-title")).to_have_text("History")
    expect(page.locator("#historyHost")).to_have_attribute("data-state", "ok")
    expect(page.locator("#historyDigest")).to_have_attribute("data-state", "ok")


# Stands in for the system clipboard, so what Copy for AI wrote can be read back.
_CAPTURE_CLIPBOARD = """() => {
  window.__copied = null;
  Object.defineProperty(navigator, 'clipboard', {
    configurable: true,
    value: { writeText: function (t) { window.__copied = t; return Promise.resolve(); } },
  });
}"""


def _copy_for_ai(page: Page, lamp: dict) -> None:
    """The digest line counts this leg's writes; one tap copies prompt + data."""
    digest = page.locator("#historyDigest")
    expect(digest.locator(".history-digest-period [aria-pressed='true']")).to_have_text("Last 7 days")
    expect(digest.locator(".history-digest-line")).to_contain_text("1 closed · 2 added · 1 comment")
    # the commented task, under the line, with the words of its latest comment
    commented = digest.locator(".history-digest-comment")
    expect(commented).to_have_count(1)
    expect(commented.locator(".history-digest-comment-count")).to_have_text("1 comment")
    expect(commented.locator(".history-digest-comment-latest")).to_have_text("Asked for a morning slot.")
    # this instance names no folder-explorer: the count says it is task-os's own
    expect(digest.locator(".history-digest-line")).to_contain_text("0 mails filed through task\u2011os")
    # AI is off on this instance: nothing offers a summary
    expect(digest.locator(".history-digest-summarize")).to_have_count(0)
    page.evaluate(_CAPTURE_CLIPBOARD)
    copy = digest.locator(".history-digest-copy")
    assert_min_target(copy)
    copy.tap()
    expect(copy).to_contain_text("Copied")
    copied = page.evaluate("() => window.__copied")
    assert "Where did my energy go?" in copied
    assert "## Plan vs reality" in copied and "## Mail filed" in copied
    assert "## Comments written" in copied and "latest: “Asked for a morning slot.”" in copied
    assert f"### Closed (1)\n- {lamp['title']}" in copied


def _switch_mail_off(page: Page, shots: Path) -> None:
    """Settings → Period digest: a section off leaves the line and the copy at once."""
    digest = page.locator("#historyDigest")
    line = digest.locator(".history-digest-line")
    expect(line).to_contain_text("filed")
    page.locator("#settingsBtn").tap()
    row = page.locator("#paneSettings [data-section-key='mail']")
    toggle = row.locator(".toggle")
    expect(page.locator("#paneSettings .settings-digest-section .toggle[aria-checked='true']")).to_have_count(6)
    assert_min_target(row)
    toggle.tap()
    expect(toggle).to_have_attribute("aria-checked", "false")
    expect(page.locator("#paneSettings .settings-digest-note")).to_have_text("Mail filed is left out of the digest.")
    page.locator("[data-surface='settings.digest']").evaluate("el => el.scrollIntoView({ block: 'center' })")
    assert_no_horizontal_overflow(page)
    dismiss_toasts(page)
    shot(page, shots / "story-37-digest-sections-1-phone.png")
    surface(page, "settings.digest")
    leave_settings(page, tap=True)
    expect(digest).to_have_attribute("data-state", "ok")
    expect(line).to_contain_text("1 closed · 2 added")
    expect(line).not_to_contain_text("filed")
    digest.scroll_into_view_if_needed()
    dismiss_toasts(page)
    shot(page, shots / "story-37-digest-sections-2-phone.png")
    page.evaluate("() => { window.__copied = null; }")
    digest.locator(".history-digest-copy").tap()
    expect(digest.locator(".history-digest-copy")).to_contain_text("Copied")
    copied = page.evaluate("() => window.__copied")
    assert "mail" not in copied.lower() and "## Plan vs reality" in copied
    # back on: the instance is shared with the legs after this one
    page.locator("#settingsBtn").tap()
    toggle.tap()
    expect(toggle).to_have_attribute("aria-checked", "true")
    leave_settings(page, tap=True)
    expect(line).to_contain_text("filed")


def _custom_range(page: Page, shots: Path) -> None:
    """A custom range: two dates, prefilled with the window it replaces."""
    page.locator("#historyDigest [data-value='custom']").tap()
    dates = page.locator("#historyDigest input[type='date']")
    expect(dates).to_have_count(2)
    expect(dates.nth(0)).to_have_value((E2E_ANCHOR - timedelta(days=6)).isoformat())
    expect(dates.nth(1)).to_have_value(E2E_ANCHOR.isoformat())
    expect(page.locator("#historyDigest")).to_have_attribute("data-state", "ok")
    assert_no_horizontal_overflow(page)
    page.locator("#historyDigest").scroll_into_view_if_needed()
    shot(page, shots / "story-07-phone-21-phone.png")
    surface(page, "history.digest")


def walk_history(browser: Browser, new_context, base: str, shots: Path) -> None:
    """History at 390 wide, light then dark, on a browser this walk closes.
    ``new_context(browser, scheme)`` opens a phone context in that colour scheme."""
    try:
        _walk(browser, new_context, base, shots)
    finally:
        browser.close()


def _walk(browser: Browser, new_context, base: str, shots: Path) -> None:
    # The writes go through a context of their own, open until the clean-up has run.
    api_context = browser.new_context()
    api = api_context.request
    boiler, lamp = _make_changes(api, base)
    try:
        context: BrowserContext = new_context(browser, "light")
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(f"{base}/")
        _open_history(page)
        kinds = page.locator("#historyKinds .history-kind")
        expect(kinds).to_have_text([
            "All6", "Date moved1", "Closed/reopened1", "Status0", "Priority1", "Moved0", "Comments1",
        ])
        assert_min_target(kinds)
        rows = page.locator("#historyHost .history-row")
        # newest first, grouped per run of one task's changes
        expect(rows.locator(".action-row-title")).to_have_text([
            lamp["title"], boiler["title"], lamp["title"], boiler["title"],
        ])
        run = rows.nth(1)
        expect(run.locator(".action-row-meta")).to_have_text("Priority none to high · 09:00 · 2 changes")
        expect(rows.nth(3).locator(".action-row-meta")).to_have_text("Created · 09:00 · 2 changes")
        run.locator(".history-expand").tap()
        entries = page.locator("#historyHost .history-entry .history-entry-text")
        expect(entries).to_have_text(["Priority none to high", "Due none to Mon 7 Sep"])
        expect(entries.first.locator("svg.icon use")).to_have_attribute("href", "#i-arrow-right")
        assert_no_horizontal_overflow(page)
        dismiss_toasts(page)
        shot(page, shots / "story-07-phone-19-phone.png")
        surface(page, "history.pane")
        _copy_for_ai(page, lamp)
        _switch_mail_off(page, shots)

        # The row opens its task; leaving the drawer comes back to History.
        run.locator(".action-row-main").tap()
        expect(page.locator("#taskDrawer")).to_be_visible()
        expect(page.locator("#taskDrawer")).to_contain_text(boiler["title"])
        page.go_back()

        # A filter narrows and is remembered on this device.
        page.locator("#historyKinds [data-kind='dates']").tap()
        expect(rows).to_have_count(1)
        expect(rows.locator(".action-row-title")).to_have_text([boiler["title"]])
        assert page.evaluate(f"() => localStorage.getItem('{KIND_KEY}')") == "dates"
        surface(page, "history.kinds")
        # …one with nothing in it says so, and offers the way back to All.
        page.locator("#historyKinds [data-kind='moved']").tap()
        expect(page.locator("#historyHost")).to_have_attribute("data-state", "empty")
        expect(page.locator("#historyHost .empty-state-message")).to_have_text("No moved changes today")
        page.locator("#historyHost .empty-state-action").tap()
        expect(rows).to_have_count(4)
        page.locator("#historyKinds [data-kind='dates']").tap()
        expect(rows).to_have_count(1)
        context.close()

        # Dark, a fresh page on the same device profile: the kind is not, so set it again.
        context = new_context(browser, "dark")
        page = context.new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.add_init_script(f"localStorage.setItem('{KIND_KEY}', 'dates')")
        page.goto(f"{base}/")
        _open_history(page)
        expect(page.locator("html")).to_have_attribute("data-theme", "dark")
        expect(page.locator("#historyKinds [data-kind='dates']")).to_have_attribute("aria-pressed", "true")
        expect(page.locator("#historyHost .history-row")).to_have_count(1)
        dismiss_toasts(page)
        shot(page, shots / "story-07-phone-20-phone.png")
        _custom_range(page, shots)

        # A feed that cannot be read is its own state, never an empty day.
        page.route("**/api/history*", lambda route: route.fulfill(status=500, body="{}"))
        page.locator("#historyKinds [data-kind='all']").tap()
        expect(page.locator("#historyHost")).to_have_attribute("data-state", "error")
        expect(page.locator("#historyHost .empty-state-message")).to_contain_text("Could not read your history")
        page.unroute("**/api/history*")
        page.locator("#historyHost .empty-state-action").tap()
        expect(page.locator("#historyHost")).to_have_attribute("data-state", "ok")
        context.close()
        assert not errors, errors
    finally:
        api.delete(f"{base}/api/tasks/{boiler['id']}")
        api.delete(f"{base}/api/tasks/{lamp['id']}")
        api_context.close()
