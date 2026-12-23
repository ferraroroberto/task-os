"""The period digest's *Calendar time*: hours per category from the private calendar.

The feed is the synthetic ``tests/fixtures/calendar/week.ics`` (floating times, so the
numbers do not depend on this machine's zone) over a week of 2026-08-31 … 2026-09-06; the
address is a loopback :class:`~tests.fixtures.calendar_fake.FakeCalendar`. No real
calendar, title or category appears here.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from collections.abc import Iterator
from datetime import UTC, date, datetime, time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.capture import ics
from src.capture.calendar_lane import WindowRead
from src.core import clock
from src.core import db as dbmod
from src.settings import config as cfgmod
from src.settings.digest import (
    CalendarDigest,
    CalendarRule,
    Workday,
    calendar_digest,
    default_sections,
)
from src.tasks import digest_calendar
from src.tasks.digest import digest
from src.tasks.digest import prompt as digest_prompt
from src.tasks.schema import SourceUnreadable
from tests.conftest import write_test_config
from tests.fixtures.calendar_fake import FIXTURES, FakeCalendar

FIRST, LAST = date(2026, 8, 31), date(2026, 9, 6)
AFTER_THE_WEEK = datetime(2026, 9, 7, 12, 0, tzinfo=UTC)
RULES = (
    CalendarRule("Meetings", keywords=("standup", "call")),
    CalendarRule("Admin", keywords=("invoice",)),
    CalendarRule("Family", ics_categories=("family",)),
    CalendarRule("Learning", keywords=("class",)),
)
CONFIG = CalendarDigest(rules=RULES)


def read(name: str = "week.ics", first: date = FIRST, last: date = LAST, *, stale: bool = False) -> WindowRead:
    cal = ics.parse_calendar((FIXTURES / name).read_text(encoding="utf-8"))
    return WindowRead(ics.window_events(cal, first, last, UTC), "calendar.example.com", stale, None, None)


def build(config: CalendarDigest = CONFIG, now: datetime = AFTER_THE_WEEK, **kw) -> dict:
    return digest_calendar.build(read(**kw), config, FIRST, LAST, now)


def rows(section: dict) -> dict[str, tuple[int, int, int]]:
    return {r["category"]: (r["events"], r["minutes"], r["workday_minutes"]) for r in section["rows"]}


# ----------------------------------------------------------------- the reader
def test_categories_are_read_from_any_line_and_split_on_unescaped_commas() -> None:
    cal = ics.parse_calendar(
        "BEGIN:VCALENDAR\nBEGIN:VEVENT\nUID:a\nDTSTART:20260901T100000\nDTEND:20260901T110000\n"
        "CATEGORIES:Work\\, deep,Plans\nCATEGORIES:Errands\nEND:VEVENT\nEND:VCALENDAR\n"
    )
    assert cal.events[0].categories == ("Work, deep", "Plans", "Errands")


def test_a_window_holds_what_each_day_shows() -> None:
    """Whatever a day's agenda shows, the window holds: the lane and the digest read one feed one way."""
    cal = ics.parse_calendar((FIXTURES / "week.ics").read_text(encoding="utf-8"))
    window = ics.window_events(cal, FIRST, LAST, UTC)
    per_day = [ics.day_agenda(cal, date.fromordinal(d), UTC) for d in range(FIRST.toordinal(), LAST.toordinal() + 1)]
    assert sum(len(a.timed) for a in per_day) == len(window.timed)
    assert sum(len(a.all_day) for a in per_day) == window.all_day == 1
    assert window.skipped_recurring == 1


# ------------------------------------------------------------------- the hours
def test_hours_per_category_follow_the_rules_first_match_wins_and_overlaps_add_up() -> None:
    s = build()
    assert rows(s) == {
        # standups Mon-Wed (3 x 15) + the moved Thursday one (15), two overlapping calls (60 + 60)
        "Meetings": (6, 180, 180),
        "Admin": (1, 120, 120),
        "Family": (2, 60, 60),            # matched by the feed's own CATEGORIES, case-insensitively
        "Learning": (1, 120, 0),          # after 17:30: the calendar's, not the working day's
        "Uncategorised": (1, 360, 0),     # a night shift cut at the window's first midnight
    }
    assert [r["category"] for r in s["rows"]] == ["Uncategorised", "Meetings", "Admin", "Learning", "Family"]
    assert s["total_minutes"] == 840 and s["outside_workday_minutes"] == 360 + 120
    assert s["capacity_minutes"] == 5 * 510
    assert next(r for r in s["rows"] if r["category"] == "Admin")["share"] == round(120 / 2550, 4)


def test_an_event_with_no_length_and_a_cancelled_one_have_no_hours() -> None:
    s = build()
    # "Call the plumber" (no end) and "Lunch call" (cancelled) both match the call rule and are not there
    assert rows(s)["Meetings"][0] == 6


def test_all_day_events_are_counted_and_given_no_hours() -> None:
    assert build()["all_day"] == 1


def test_without_rules_every_event_is_uncategorised_and_the_markdown_says_so() -> None:
    s = build(CalendarDigest())
    assert list(rows(s)) == ["Uncategorised"] and s["total_minutes"] == 840 and s["rules"] == 0


def test_the_period_stops_at_the_moment_it_is_read() -> None:
    """Look back only: an event later today is not time that was spent."""
    s = build(now=datetime(2026, 9, 2, 10, 30, tzinfo=UTC))
    assert rows(s)["Meetings"] == (4, 15 * 3 + 30, 15 * 3 + 30)      # three standups, half the planning call
    assert "Admin" in rows(s) and "Learning" not in rows(s)           # Tuesday's invoice run, not Thursday's class
    assert s["through"] == "2026-09-02T10:30+00:00"
    # the working hours counted are those up to then: Mon + Tue (2 x 510) and Wednesday 09:00-10:30
    assert s["capacity_minutes"] == 2 * 510 + 90
    assert build()["through"] is None


def test_a_working_week_of_other_hours_and_days_moves_the_shares() -> None:
    config = CalendarDigest(rules=RULES, workday=Workday(time(14, 0), time(16, 0), frozenset({1})))   # Tuesdays only
    s = build(config)
    assert s["capacity_minutes"] == 120
    assert rows(s)["Admin"][2] == 120 and next(r for r in s["rows"] if r["category"] == "Admin")["share"] == 1.0
    assert rows(s)["Meetings"][2] == 0
    assert s["workday"] == {"start": "14:00", "end": "16:00", "days": ["TU"], "label": "Tue 14:00–16:00"}


def test_a_period_that_has_not_started_has_no_hours_and_no_share() -> None:
    s = build(now=datetime(2026, 8, 30, 12, 0, tzinfo=UTC))
    assert s["rows"] == [] and s["total_minutes"] == 0 and s["capacity_minutes"] == 0


# ------------------------------------------------------------ the gaps are said
def test_a_recurring_rule_that_is_not_expanded_is_reported_and_makes_the_hours_a_minimum() -> None:
    s = build()
    assert s["recurring_not_counted"] == 1 and s["minimum"] is True
    assert "Not counted: 1 recurring event could not be expanded. These hours are a minimum." in _markdown(s)


def test_a_period_before_the_feed_begins_says_so() -> None:
    cal = ics.parse_calendar((FIXTURES / "week.ics").read_text(encoding="utf-8"))
    early = WindowRead(ics.window_events(cal, date(2025, 12, 1), date(2025, 12, 7), UTC), "calendar.example.com", False, None, None)
    s = digest_calendar.build(early, CONFIG, date(2025, 12, 1), date(2025, 12, 7), AFTER_THE_WEEK)
    assert s["feed_starts"] == "2026-01-05" and s["minimum"] is True
    assert "the calendar feed has nothing before 2026-01-05" in _markdown(s)


def test_a_copy_kept_past_a_failure_is_marked_stale_with_the_reason() -> None:
    cal = ics.parse_calendar((FIXTURES / "week.ics").read_text(encoding="utf-8"))
    stale = WindowRead(
        ics.window_events(cal, FIRST, LAST, UTC), "calendar.example.com", True,
        "calendar.example.com did not answer within 2 s", "2026-09-07T09:00:00+00:00",
    )
    s = digest_calendar.build(stale, CONFIG, FIRST, LAST, AFTER_THE_WEEK)
    assert s["stale"] is True
    text = _markdown(s)
    assert "Read from the last copy of the calendar (fetched 2026-09-07 09:00): calendar.example.com did not answer" in text


def _markdown(section: dict) -> str:
    from src.tasks.digest import _md_calendar

    return "\n".join(_md_calendar({"state": "ok", **section}))


def test_the_markdown_states_how_the_hours_were_counted() -> None:
    text = _markdown(build())
    assert "events that overlap each add their full length" in text
    assert "(Mon–Fri 09:00–17:30) over all 42h 30m of working hours" in text
    assert "- Meetings — 3h 00m, 6 events, 7% of the working day" in text
    assert "Outside the working day: 8h 00m" in text and "All-day events: 1 (no hours counted)." in text


# ------------------------------------------------------------------ the config
def test_the_config_block_is_read_leniently(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.WARNING)
    cfg = calendar_digest({
        "rules": [
            {"category": " Admin ", "keywords": ["Invoice", " ", 7], "ics_categories": ["Paperwork"]},
            {"category": "No matcher"},
            {"keywords": ["orphan"]},
            "not a row",
        ],
        "workday": {"start": "08:00", "end": "16:00", "days": ["mo", "Tu"]},
    })
    assert cfg.rules == (CalendarRule("Admin", ("Invoice",), ("Paperwork",)),)
    assert cfg.workday == Workday(time(8, 0), time(16, 0), frozenset({0, 1}))
    assert caplog.text.count("digest.calendar.rules[") == 3


@pytest.mark.parametrize("workday", [
    {"start": "17:00", "end": "09:00"}, {"start": "9am"}, {"days": []}, {"days": ["XX"]}, "always",
])
def test_a_workday_that_cannot_be_read_is_the_default_one(workday: object) -> None:
    assert calendar_digest({"workday": workday}).workday == Workday()


def test_the_default_is_monday_to_friday_nine_to_half_past_five_and_the_section_is_off() -> None:
    assert Workday().label() == "Mon–Fri 09:00–17:30" and Workday().minutes == 510
    assert calendar_digest(None) == CalendarDigest()
    assert "calendar" not in default_sections()


# ------------------------------------------------------------------ the digest
WINDOW = {"day_from": "2026-08-31", "day_to": "2026-09-06"}


def test_off_by_default_the_section_is_absent_and_never_read(conn: sqlite3.Connection) -> None:
    def never(first: date, last: date) -> dict:
        raise AssertionError("an off section reads nothing")

    d = digest(conn, ["me"], calendar=never, **WINDOW)
    assert "calendar" not in d and "calendar" not in d["sections"] and "Calendar" not in d["markdown"]


def test_on_it_sits_after_the_mail_in_the_data_and_the_copy(conn: sqlite3.Connection) -> None:
    d = digest(
        conn, ["me"], sections={"mail", "calendar", "plan"},
        calendar=lambda a, b: digest_calendar.build(read(), CONFIG, a, b, AFTER_THE_WEEK), **WINDOW,
    )
    assert d["sections"] == ["mail", "calendar", "plan"]
    assert d["calendar"]["state"] == "ok" and d["calendar"]["total_minutes"] == 840
    text = d["markdown"]
    assert text.index("## Mail filed") < text.index("## Calendar time") < text.index("## Plan vs reality")


def test_an_unreadable_calendar_is_unknown_never_zero(conn: sqlite3.Connection) -> None:
    def down(first: date, last: date) -> dict:
        raise SourceUnreadable("calendar.example.com did not answer within 2 s")

    d = digest(conn, ["me"], sections={"calendar"}, calendar=down, **WINDOW)
    assert d["calendar"] == {"state": "unknown", "reason": "calendar.example.com did not answer within 2 s"}
    assert "## Calendar time\nUnknown — calendar.example.com did not answer" in d["markdown"]
    assert digest(conn, ["me"], sections={"calendar"}, **WINDOW)["calendar"]["state"] == "unknown"


def test_the_prompt_asks_about_the_calendar_only_when_it_is_on() -> None:
    off, on = digest_prompt(default_sections()), digest_prompt(default_sections() | {"calendar"})
    assert "calendar" not in off.lower()
    assert "hours per category" in on and "Calendar hours are what was scheduled" in on
    assert "which categories took most of it" in on


# --------------------------------------------------------------------- the API
@pytest.fixture
def fake_calendar() -> Iterator[FakeCalendar]:
    with FakeCalendar(feed="week.ics") as fake:
        yield fake


def _client(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake: FakeCalendar, *, on: bool = True, url: str | None = None,
) -> TestClient:
    address = fake.url if url is None else url
    path = write_test_config(tmp_path / "config.json", calendar={"ics_url": address, "timeout_seconds": 1.0})
    raw = json.loads(path.read_text(encoding="utf-8"))
    raw["digest"] = {
        "sections": {"calendar": on},
        "calendar": {"rules": [
            {"category": "Meetings", "keywords": ["standup", "call"]},
            {"category": "Admin", "keywords": ["invoice"]},
            {"category": "Family", "ics_categories": ["Family"]},
        ]},
    }
    path.write_text(json.dumps(raw), encoding="utf-8")
    monkeypatch.setenv(cfgmod.CONFIG_PATH_ENV, str(path))
    monkeypatch.setenv(dbmod.DB_PATH_ENV, str(tmp_path / "tasks.db"))
    from app.webapp.server import create_app

    return TestClient(create_app(), client=("127.0.0.1", 50000))


def test_the_endpoint_reads_the_calendar_through_the_lane_and_the_copy_carries_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake_calendar: FakeCalendar
) -> None:
    with _client(tmp_path, monkeypatch, fake_calendar) as c, clock.use_clock(
        lambda: datetime(2026, 9, 7, 12, 0).astimezone()
    ):
        body = c.get("/api/digest", params={"from": "2026-08-31", "to": "2026-09-06"}).json()
        section = body["calendar"]
        assert section["state"] == "ok" and section["source"] == "127.0.0.1"
        by_name = {r["category"]: r["minutes"] for r in section["rows"]}
        assert by_name == {"Uncategorised": 360 + 120, "Meetings": 180, "Admin": 120, "Family": 60}
        assert "## Calendar time" in body["markdown"] and "hours per category" in body["prompt"]
        assert fake_calendar.requests == 1
        # the feed's address never reaches the digest
        assert fake_calendar.url not in json.dumps(body)
        # the lane's own copy serves the next read: one fetch, not one per digest
        c.get("/api/digest", params={"from": "2026-08-31", "to": "2026-09-06"})
        assert fake_calendar.requests == 1


def test_a_calendar_that_cannot_be_read_makes_the_section_unknown_and_the_rest_still_reads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake_calendar: FakeCalendar
) -> None:
    fake_calendar.mode = "404"
    with _client(tmp_path, monkeypatch, fake_calendar) as c:
        body = c.get("/api/digest", params={"from": "2026-08-31", "to": "2026-09-06"}).json()
    assert body["calendar"]["state"] == "unknown" and "HTTP 404" in body["calendar"]["reason"]
    assert body["tasks"]["state"] == "ok"


def test_a_blank_address_says_no_calendar_is_connected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake_calendar: FakeCalendar
) -> None:
    with _client(tmp_path, monkeypatch, fake_calendar, url="") as c:
        body = c.get("/api/digest").json()
    assert body["calendar"] == {"state": "unknown", "reason": "calendar.ics_url is blank — no calendar connected"}


def test_the_section_is_off_until_it_is_switched_on_and_never_fetches_while_off(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake_calendar: FakeCalendar
) -> None:
    with _client(tmp_path, monkeypatch, fake_calendar, on=False) as c:
        body = c.get("/api/digest").json()
        listed = {s["key"]: s for s in c.get("/api/digest/sections").json()["sections"]}
    assert "calendar" not in body and fake_calendar.requests == 0
    assert listed["calendar"]["enabled"] is False and listed["calendar"]["label"] == "Calendar time"


def test_switching_the_section_saves_only_that_choice_and_keeps_the_rules(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake_calendar: FakeCalendar
) -> None:
    with _client(tmp_path, monkeypatch, fake_calendar, on=False) as c:
        assert c.put("/api/digest/sections/calendar", json={"enabled": True}).status_code == 200
        saved = json.loads((tmp_path / "config.json").read_text(encoding="utf-8"))
        assert saved["digest"]["sections"] == {"calendar": True}
        assert [r["category"] for r in saved["digest"]["calendar"]["rules"]] == ["Meetings", "Admin", "Family"]
        assert "calendar" in cfgmod.load_config(tmp_path / "config.json").digest_sections
        assert c.put("/api/digest/sections/calendar", json={"enabled": False}).status_code == 200
        saved = json.loads((tmp_path / "config.json").read_text(encoding="utf-8"))
        assert "sections" not in saved["digest"] and "rules" in saved["digest"]["calendar"]
