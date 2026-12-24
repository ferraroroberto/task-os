"""Story 23 — AI suggestions are staged, then explicitly accepted (#95).

The same AI-enabled instance then walks story 37's other half: History's
**Summarize** answers the period digest with the local AI (#972), and once more
with sections switched off in Settings (#978).

    docs/screenshots/story-37-digest-summary-1-desktop.png   the summary under the digest (light)
    docs/screenshots/story-37-digest-summary-2-desktop.png   the same, dark
    docs/screenshots/story-37-digest-summary-3-phone.png     the summary on a phone (light)
    docs/screenshots/story-37-digest-summary-4-phone.png     the same, dark
    docs/screenshots/story-37-digest-sections-3-desktop.png  Settings → Period digest, two off (dark)
    docs/screenshots/story-37-digest-sections-4-desktop.png  the summary written without them (dark)
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from playwright.sync_api import Browser, Page, expect

from tests.conftest import write_test_config
from tests.e2e._surface import surface
from tests.e2e._ui import (
    board_mode,
    close_filter_sheet,
    leave_settings,
    open_filter_sheet,
    open_settings_sheet,
)
from tests.e2e.conftest import E2E_ANCHOR, _get, booted, e2e_workdir, hold_toasts, shot
from tests.fixtures.anthropic_fake import FakeAnthropic
from tests.fixtures.seed import seed_db

DESKTOP = {"width": 1440, "height": 900}
PHONE = {"width": 390, "height": 844}

SUMMARY = """## Where your energy went

- **Home** took most of it: the planning and the follow-ups.
- Errands came second, mostly small closes.

***

## What to change next

1. Give the two untouched planned tasks a fixed slot.
2. Batch the errands into one afternoon.
"""


class AIInstance:
    def __init__(self, base: str) -> None:
        self.base = base


SHORT_SUMMARY = """## What came of it

- The plan stayed open: nothing planned was closed in this period.
"""


def _answer(body: dict) -> str:
    """The fake model: the summary for the digest prompt, else triage suggestions."""
    if body["system"].startswith("Below is a digest"):
        # the answer follows what was asked: no energy question when that section is off
        return SUMMARY if "Where did my energy go?" in body["system"] else SHORT_SUMMARY
    context = json.loads(body["messages"][0]["content"])
    project = context["projects"][0]
    return json.dumps({
        "suggestions": [{
            "task_id": task["id"],
            "parent_id": project["id"],
            "priority": "medium",
            "due": None,
            "person_id": None,
            "reason": "This belongs with the active home project.",
        } for task in context["inbox_tasks"]]
    })


@pytest.fixture(scope="module")
def ai_webapp() -> Iterator[AIInstance]:
    work = e2e_workdir("ai-triage")
    db = work / "tasks.db"
    seed_db(db, anchor=E2E_ANCHOR)
    with FakeAnthropic(_answer) as hub:
        config = write_test_config(
            work / "config.json", ai_enabled=True, ai_base_url=hub.url, ai_model="fake",
        )
        with booted(work, db, config) as base:
            yield AIInstance(base)


def _summarize(page: Page) -> None:
    """Open History and press Summarize; the answer lands under the digest with its period."""
    page.locator("nav.tabs .tab[data-tab='history']").click()
    digest = page.locator("#historyDigest")
    expect(digest).to_have_attribute("data-state", "ok")
    digest.locator(".history-digest-summarize").click()
    answer = digest.locator(".history-digest-answer")
    expect(answer).to_have_attribute("data-state", "ok")
    expect(answer.locator("h4.history-digest-title")).to_have_text("Summary · Tue 1 Sep – Mon 7 Sep")
    expect(answer.locator(".history-digest-text li")).to_have_count(4)
    # the model's `***` is a divider, never literal asterisks
    expect(answer.locator(".history-digest-text hr")).to_be_visible()
    expect(answer.locator(".history-digest-text")).not_to_contain_text("***")
    # the card names the summary's own model, not ``ai.model`` ("fake" here)
    expect(answer.locator(".history-digest-model")).to_have_text("Written by Gemma4 E4b")
    # another period is another answer: this one is only shown for its own window
    digest.locator("[data-value='30']").click()
    expect(answer).to_have_count(0)
    digest.locator("[data-value='7']").click()
    expect(answer).to_have_attribute("data-state", "ok")
    expect(digest).to_have_attribute("data-state", "ok")


def _summarize_in(page: Page, scheme: str) -> None:
    """The same walk again in ``scheme``: a reload takes the theme and forgets the answer."""
    page.emulate_media(color_scheme=scheme)
    page.reload()
    _summarize(page)


def _switch_sections(page: Page, keys: tuple[str, ...], *, on: bool) -> None:
    page.get_by_role("button", name="Settings", exact=True).click()
    for key in keys:
        toggle = page.locator(f"#paneSettings [data-section-key='{key}'] .toggle")
        toggle.click()
        expect(toggle).to_have_attribute("aria-checked", "true" if on else "false")


def _summarize_without_sections(page: Page, shots: Path) -> None:
    """Two sections off: the answer held for the old set is dropped, and the next
    one is asked for over a line that has no word of them."""
    off = ("energy", "mail")
    _switch_sections(page, off, on=False)
    page.locator("#settingsGroupDigest").evaluate("el => el.scrollIntoView({ block: 'center' })")
    shot(page, shots / "story-37-digest-sections-3-desktop.png")
    leave_settings(page)
    digest = page.locator("#historyDigest")
    expect(digest).to_have_attribute("data-state", "ok")
    expect(digest.locator(".history-digest-answer")).to_have_count(0)
    line = digest.locator("p.history-digest-line").first
    expect(line).to_contain_text("planned done")
    expect(line).not_to_contain_text("tracked")
    expect(line).not_to_contain_text("filed")
    digest.locator(".history-digest-summarize").click()
    answer = digest.locator(".history-digest-answer")
    expect(answer).to_have_attribute("data-state", "ok")
    expect(answer.locator("h2, h3, h4, h5").last).to_have_text("What came of it")
    shot(page, shots / "story-37-digest-sections-4-desktop.png")
    _switch_sections(page, off, on=True)
    leave_settings(page)


def test_ai_inbox_triage(ai_webapp: AIInstance, browser: Browser, shots: Path) -> None:
    base = ai_webapp.base
    desktop = browser.new_context(viewport=DESKTOP, color_scheme="light")
    page: Page = desktop.new_page()
    page.goto(base + "/")
    page.click("nav.tabs .tab[data-tab='board']")   # Today is the landing tab (#319)
    expect(page.locator("#paneBoard")).to_be_visible()
    # Triage works on the Inbox column, so its row of the Filters & sort sheet
    # shows in Status mode only, never on the week planner nor in a column head (#396)
    expect(open_filter_sheet(page, "paneBoard").locator(".board-triage")).to_be_hidden()
    close_filter_sheet(page)
    board_mode(page, "status")

    triage = open_filter_sheet(page, "paneBoard").locator(".board-triage")
    expect(triage).to_be_enabled()
    hold_toasts(page)                  # shot 2 frames the triage toast and the accept toast
    triage.click()                     # a started action leaves the sheet
    expect(page.locator("#filterSheet")).to_be_hidden()
    suggestions = page.locator("#paneBoard .board-status .board-col[data-col='inbox'] .ai-suggestion")
    expect(suggestions.first).to_be_visible()
    assert suggestions.count() >= 1
    shot(page, shots / "story-23-ai-triage-1-desktop.png")

    first_task_id = int(suggestions.first.locator("xpath=..").get_attribute("data-id"))
    suggestions.first.get_by_role("button", name="Accept suggestion").click()
    expect(page.locator(f"#paneBoard .board-status .board-col[data-col='todo'] .trow[data-id='{first_task_id}']")).to_be_visible()
    task = _get(base, f"/api/tasks/{first_task_id}")
    assert task["status"] == "todo" and task["priority"] == "medium"
    assert {row["actor"] for row in task["activity"] if row["field"] in {"parent", "priority", "status"}} == {"ai"}
    shot(page, shots / "story-23-ai-triage-2-desktop.png")

    page.get_by_role("button", name="Settings", exact=True).click()
    expect(page.locator("#aiCardMeta")).to_have_text("on")       # the row's word (#397)
    card = open_settings_sheet(page, "ai")
    expect(card.locator("#statusAI")).to_contain_text("reachable")
    surface(page, "settings.ai-triage")

    # one comment of the owner's, so the digest has a commented task to list
    assert desktop.request.post(
        f"{base}/api/tasks/{first_task_id}/comments",
        data={"body": "Asked two neighbours for a name; waiting to hear back before booking anything."},
    ).ok
    history = desktop.new_page()
    history.goto(base + "/")
    _summarize(history)
    expect(history.locator("#historyDigest .history-digest-comment")).to_have_count(1)
    shot(history, shots / "story-37-digest-summary-1-desktop.png")
    surface(history, "history.digest-summary")
    _summarize_in(history, "dark")
    shot(history, shots / "story-37-digest-summary-2-desktop.png")
    _summarize_without_sections(history, shots)
    surface(history, "history.digest-summary")
    desktop.close()

    phone = browser.new_context(
        viewport=PHONE, device_scale_factor=3, is_mobile=True, has_touch=True, color_scheme="dark",
    )
    mobile = phone.new_page()
    mobile.goto(base + "/")
    mobile.get_by_role("tab", name="Planner").click()
    board_mode(mobile, "status")
    mobile.locator(".board-strip-btn[data-col='inbox']").click()
    expect(open_filter_sheet(mobile, "paneBoard").locator(".board-triage")).to_be_visible()
    close_filter_sheet(mobile)
    expect(mobile.locator("#paneBoard .board-status .board-col[data-col='inbox'] .ai-suggestion").first).to_be_visible()
    shot(mobile, shots / "story-23-ai-triage-3-phone.png")

    history = phone.new_page()
    history.goto(base + "/")
    _summarize_in(history, "light")
    shot(history, shots / "story-37-digest-summary-3-phone.png")
    _summarize_in(history, "dark")
    shot(history, shots / "story-37-digest-summary-4-phone.png")
    phone.close()
