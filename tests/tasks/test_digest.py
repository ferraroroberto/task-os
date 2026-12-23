"""The period digest: tasks, energy per folder, mail filed and plan vs reality over a window."""

from __future__ import annotations

import sqlite3

import pytest
from fastapi.testclient import TestClient

from src import tasks_repo as repo
from src.archive import archive_store
from src.settings import digest as sections
from src.tasks import time_repo
from src.tasks.digest import COMMENT_DIGEST_CHARS, MAX_WINDOW_DAYS, digest, prompt
from tests.fixtures.seed import seed
from tests.tasks._support import ANCHOR, _at

ME = ["me"]
WINDOW = {"day_from": "2026-08-17", "day_to": "2026-08-23"}


def _make(conn: sqlite3.Connection, title: str, **fields) -> int:
    with _at(2026, 8, 10, 8):
        return repo.create_task(conn, title=title, actor="me", **fields)["id"]


@pytest.fixture
def week(conn: sqlite3.Connection) -> dict[str, int]:
    """A week of work over tasks planned before it: one of each plan outcome,
    a recurring completion, a tangent and a task added inside the week."""
    ids = {
        "invoice": _make(conn, "Pay the invoice", due="2026-08-19", folder_ref="{docs}/Money"),
        "report": _make(conn, "Draft the report", due="2026-08-20", folder_ref="{docs}/Work"),
        "fence": _make(conn, "Fix the fence", priority="high"),
        "bank": _make(conn, "Call the bank", due="2026-08-21"),
        "promoted": _make(conn, "Sort the photos"),
        "early": _make(conn, "Renew the card", due="2026-08-19"),
        "plants": _make(conn, "Water the plants", due="2026-08-17", recurrence="weekly"),
    }
    with _at(2026, 8, 12):
        repo.set_status(conn, ids["early"], "done", actor="me")
    with _at(2026, 8, 17):
        repo.done(conn, ids["plants"], actor="me")
    with _at(2026, 8, 18):
        repo.set_status(conn, ids["invoice"], "done", actor="me")
        repo.update_task(conn, ids["promoted"], actor="me", priority="high")
        ids["side"] = repo.create_task(conn, title="Build a bird box", actor="me", folder_ref="{docs}/Work")["id"]
    with _at(2026, 8, 19):
        repo.update_task(conn, ids["report"], actor="me", due="2026-08-27")
    with _at(2026, 8, 20):
        repo.add_comment(conn, ids["fence"], "ordered the posts", author="me")
        repo.add_comment(conn, ids["bank"], "they called me", author="someone")
    with _at(2026, 8, 25):
        repo.update_task(conn, ids["bank"], actor="me", due="2026-08-28")
    return ids


def test_tasks_closed_added_and_slips(conn: sqlite3.Connection, week: dict[str, int]) -> None:
    t = digest(conn, ME, **WINDOW)["tasks"]
    assert t["state"] == "ok"
    assert [c["title"] for c in t["closed"]] == ["Water the plants", "Pay the invoice"]
    assert [a["title"] for a in t["added"]] == ["Build a bird box"]
    assert "comments" not in t  # their own section
    # the recurring roll is a completion, not a slip; the change after the window is out
    assert t["slips"] == [
        {"id": week["report"], "title": "Draft the report", "priority": "none", "status": "todo",
         "from": "2026-08-20", "to": "2026-08-27", "moves": 1}
    ]


def test_comments_are_counted_inside_the_window_only(conn: sqlite3.Connection, week: dict[str, int]) -> None:
    long = "Posts are in.\n\n" + "Next: dig the holes and set them. " * 10
    for day, hour, task, body, author in (
        (16, 23, "fence", "the evening before", "me"),
        (17, 0, "bank", "first thing on the first day", "me"),
        (23, 23, "fence", long, "me"),
        (23, 23, "bank", "someone else's words", "someone"),
        (24, 0, "fence", "the morning after", "me"),
    ):
        with _at(2026, 8, day, hour):
            repo.add_comment(conn, week[task], body, author=author)
    d = digest(conn, ME, **WINDOW)
    c = d["comments"]
    assert c["state"] == "ok" and c["total"] == 3  # the week's own one, the first day's, the last day's
    assert [(r["title"], r["count"]) for r in c["rows"]] == [("Fix the fence", 2), ("Call the bank", 1)]
    # the latest comment's start, on one line, marked where it was cut
    assert c["rows"][0]["latest"] == " ".join(long.split())[:COMMENT_DIGEST_CHARS].rstrip() + "…"
    assert c["rows"][1]["latest"] == "first thing on the first day"
    md = d["markdown"]
    assert "## Comments written\nTotal: 3\n" in md
    assert (
        "- Call the bank [priority: none; status: todo] — 1 comment, latest: “first thing on the first day”\n"
    ) in md
    for outside in ("the evening before", "someone else's words", "the morning after"):
        assert outside not in md


def test_energy_per_folder_counts_my_changes_and_comments(conn: sqlite3.Connection, week: dict[str, int]) -> None:
    rows = digest(conn, ME, **WINDOW)["folders"]["rows"]
    by = {r["folder"]: (r["changes"], r["comments"]) for r in rows}
    assert by["{docs}/Work"] == (2, 0)  # the report's re-date, the bird box created
    assert by["{docs}/Money"] == (1, 0)
    assert by["(no folder)"] == (3, 1)  # plants done + its due roll, promoted; the fence comment
    assert rows[0]["folder"] == "(no folder)"


def test_plan_vs_reality_and_tangents(conn: sqlite3.Connection, week: dict[str, int]) -> None:
    p = digest(conn, ME, **WINDOW)["plan"]
    assert p["state"] == "ok"
    titles = {k: [t["title"] for t in p[k]] for k in ("done", "moved", "worked", "untouched")}
    # high priority only after the start, and closed before it, are not the plan
    assert titles == {
        "done": ["Water the plants", "Pay the invoice"],
        "moved": ["Draft the report"],
        "worked": ["Fix the fence"],
        "untouched": ["Call the bank"],  # someone else's comment is not my work
    }
    assert p["planned"] == 5
    assert [(t["title"], t["changes"]) for t in p["tangents"]] == [("Sort the photos", 1), ("Build a bird box", 1)]


def test_an_empty_window_says_none_in_every_section(conn: sqlite3.Connection, week: dict[str, int]) -> None:
    d = digest(conn, ME, day_from="2026-07-01", day_to="2026-07-07", people=["me"])
    assert d["tasks"]["closed"] == [] and d["plan"]["planned"] == 0
    assert d["time"] == {"state": "ok", "total_minutes": 0, "rows": []}
    assert d["mail"] == {"state": "ok", "scope": "own", "total": 0, "rows": []}
    assert d["comments"] == {"state": "ok", "total": 0, "rows": []}
    md = d["markdown"]
    for head in ("### Closed (0)", "### Changes per folder", "## Mail filed", "### Untouched (0)"):
        assert head in md
    assert md.count("- none") >= 8


def test_tracked_time_per_area_and_category(conn: sqlite3.Connection, week: dict[str, int]) -> None:
    area = time_repo.create_area(conn, "Garden")
    cat = time_repo.create_category(conn, area["id"], "Digging")
    time_repo.create_entry(conn, person="me", category_id=cat["id"], day="2026-08-18", minutes=90, people=["me", "kim"])
    time_repo.create_entry(conn, person="kim", category_id=cat["id"], day="2026-08-18", minutes=30, people=["me", "kim"])
    time_repo.create_entry(conn, person="me", category_id=cat["id"], day="2026-08-30", minutes=45, people=["me", "kim"])
    d = digest(conn, ME, people=["me"], **WINDOW)
    assert d["time"]["total_minutes"] == 90
    assert d["time"]["rows"] == [{"area": "Garden", "category": "Digging", "minutes": 90}]
    assert "Garden / Digging — 1h 30m" in d["markdown"]


def test_mail_filed_per_folder(conn: sqlite3.Connection, week: dict[str, int]) -> None:
    with _at(2026, 8, 18):
        run = archive_store.create_run(conn)["id"]
    for n, (folder, status) in enumerate([("Bills", "archived"), ("Bills", "moved"), ("Trips", "archived"),
                                          ("Trips", "needs_review"), (None, "reverted")]):
        archive_store.insert_item(conn, run, message_id=f"m{n}", chosen_folder=folder, status=status)
    with _at(2026, 9, 1):
        late = archive_store.create_run(conn)["id"]
    archive_store.insert_item(conn, late, message_id="late", chosen_folder="Bills", status="archived")
    mail = digest(conn, ME, **WINDOW)["mail"]
    assert mail["total"] == 3
    assert mail["rows"] == [{"folder": "Bills", "count": 2}, {"folder": "Trips", "count": 1}]


def test_a_source_that_cannot_be_read_is_unknown_never_zero(conn: sqlite3.Connection, week: dict[str, int]) -> None:
    conn.execute("DROP TABLE archive_items")
    d = digest(conn, ME, **WINDOW)
    assert d["mail"]["state"] == "unknown" and "archive_items" in d["mail"]["reason"]
    assert "total" not in d["mail"]
    # no time-tracker member behind the request: unknown, not 0 minutes
    assert d["time"]["state"] == "unknown"
    md = d["markdown"]
    assert "## Mail filed\nUnknown — could not read it" in md
    assert "### Tracked time\nUnknown — " in md


def test_the_markdown_names_each_section(conn: sqlite3.Connection, week: dict[str, int]) -> None:
    md = digest(conn, ME, **WINDOW)["markdown"]
    assert md.startswith("# My period digest: 2026-08-17 to 2026-08-23 (7 days)\n")
    assert "- Draft the report [priority: none; status: todo] — 2026-08-20 → 2026-08-27" in md
    assert "- Fix the fence [priority: high; status: todo]\n" in md
    assert (
        "### Tangents — activity outside the plan (2)\n- Sort the photos [priority: high; status: todo] — 1 change\n"
    ) in md


def test_a_long_list_is_copied_whole(conn: sqlite3.Connection) -> None:
    ids = [_make(conn, f"Chore {n:02d}") for n in range(30)]
    with _at(2026, 8, 18):
        for task_id in ids:
            repo.set_status(conn, task_id, "done", actor="me")
    md = digest(conn, ME, **WINDOW)["markdown"]
    assert "### Closed (30)" in md
    assert all(f"- Chore {n:02d} [priority: none; status: done]" in md for n in range(30))
    assert " more" not in md and "…" not in md


def test_the_window_defaults_to_the_last_week_and_is_capped(conn: sqlite3.Connection) -> None:
    with _at(2026, 8, 23):
        d = digest(conn, ME)
    assert (d["from"], d["to"], d["days"]) == ("2026-08-17", "2026-08-23", 7)
    with pytest.raises(repo.ValidationError):
        digest(conn, ME, day_from="2026-01-01", day_to="2026-06-30")
    assert MAX_WINDOW_DAYS == 92
    with pytest.raises(repo.ValidationError):
        digest(conn, ME, day_from="2026-08-20", day_to="2026-08-17")
    with pytest.raises(repo.ValidationError):
        digest(conn, [])


def test_reads_the_synthetic_seed_without_an_unknown(conn: sqlite3.Connection) -> None:
    seed(conn, ANCHOR)
    d = digest(conn, ["me"], day_to=ANCHOR.isoformat(), people=["me"])
    assert all(d[k]["state"] == "ok" for k in ("tasks", "comments", "folders", "time", "mail", "plan"))
    assert d["plan"]["planned"] > 0


def test_the_prompt_is_the_versioned_file() -> None:
    text = prompt()
    assert "Where did my energy go?" in text and "Unknown" in text


def test_the_endpoint_returns_data_markdown_and_prompt(owner_client: TestClient) -> None:
    c = owner_client
    tid = c.post("/api/tasks", json={"title": "Water the plants"}).json()["id"]
    c.patch(f"/api/tasks/{tid}", json={"status": "done"})
    d = c.get("/api/digest").json()
    assert d["actors"] == ["Ada Example", "me"] and d["days"] == 7
    assert [t["title"] for t in d["tasks"]["closed"]] == ["Water the plants"]
    assert d["prompt"] == prompt() and d["markdown"].startswith("# My period digest")
    # the test install has no time-tracker members: whose minutes they are is unknown
    assert d["time"]["state"] == "unknown"
    bad = c.get("/api/digest", params={"from": "2026-01-01", "to": "2026-12-31"})
    assert bad.status_code == 422 and bad.json()["error"]["code"]


# ------------------------------------------------------------- sections

#: What only that section puts in the Markdown, and only it makes the prompt say.
OWN_DATA = {
    "tasks": ("## Tasks", "### Closed"),
    "comments": ("## Comments written", "ordered the posts"),
    "energy": ("## Energy", "{docs}/Money", "Garden / Digging"),
    "mail": ("## Mail filed", "Bills"),
    "plan": ("## Plan vs reality", "Call the bank"),
    "tangents": ("Tangents", "Sort the photos"),
}
OWN_PROMPT = {
    "tasks": ("the tasks I closed",),
    "comments": ("the comments I wrote",),
    "energy": ("my tracked time", "Where did my energy go?"),
    "mail": ("mail",),
    "plan": ("set against what happened", "Did I follow the plan"),
    "tangents": ("tangents", "outside that plan", "outside my plan"),
}


@pytest.fixture
def full(conn: sqlite3.Connection, week: dict[str, int]) -> sqlite3.Connection:
    """The week with tracked time and filed mail, so every section has data."""
    area = time_repo.create_area(conn, "Garden")
    cat = time_repo.create_category(conn, area["id"], "Digging")
    time_repo.create_entry(conn, person="me", category_id=cat["id"], day="2026-08-18", minutes=90, people=["me"])
    with _at(2026, 8, 18):
        run = archive_store.create_run(conn)["id"]
    archive_store.insert_item(conn, run, message_id="m1", chosen_folder="Bills", status="archived")
    return conn


@pytest.mark.parametrize("off", [s.key for s in sections.SECTIONS if s.default_on])
def test_an_off_section_is_in_neither_the_data_the_markdown_nor_the_prompt(full: sqlite3.Connection, off: str) -> None:
    everything = digest(full, ME, people=["me"], **WINDOW)
    assert all(word in everything["markdown"] for word in OWN_DATA[off])
    assert any(word in prompt() for word in OWN_PROMPT[off])

    on = sections.default_sections() - {off}
    d = digest(full, ME, people=["me"], sections=on, **WINDOW)
    assert d["sections"] == sections.ordered(on)
    assert not [word for word in OWN_DATA[off] if word in d["markdown"]]
    assert not [word for word in OWN_PROMPT[off] if word in prompt(on)]
    keys = {"tasks": ("tasks",), "comments": ("comments",), "energy": ("folders", "time"), "mail": ("mail",), "plan": ("planned", "untouched"),
            "tangents": ("tangents",)}[off]
    held = d["plan"] if off in ("plan", "tangents") else d
    assert not [k for k in keys if k in held]
    # every other section keeps its own
    for other in on:
        assert all(word in d["markdown"] for word in OWN_DATA[other]), other


def test_tangents_alone_have_their_own_heading_and_question(full: sqlite3.Connection) -> None:
    d = digest(full, ME, sections={"tangents"}, **WINDOW)
    assert set(d["plan"]) == {"state", "tangents"}
    assert "\n## Tangents — activity outside the plan (2)\n- Sort the photos [priority: high; status: todo] — 1 change\n" in d["markdown"]
    assert "Call the bank" not in d["markdown"]
    asked = prompt({"tangents"})
    assert "1. What pulled me outside my plan?" in asked and "2. What should I change" in asked


def test_no_section_leaves_only_the_title(full: sqlite3.Connection) -> None:
    d = digest(full, ME, people=["me"], sections=set(), **WINDOW)
    assert d["markdown"] == "# My period digest: 2026-08-17 to 2026-08-23 (7 days)\n"
    assert d["sections"] == []


def test_the_default_prompt_keeps_its_four_numbered_questions() -> None:
    text = prompt()
    assert "how much mail I filed; and my plan at the start" in text
    assert [line[:2] for line in text.splitlines() if line[:1].isdigit()] == ["1.", "2.", "3.", "4."]


def test_a_section_off_by_default_needs_an_explicit_true(monkeypatch: pytest.MonkeyPatch) -> None:
    outside = sections.DigestSection("outside", "Outside", "Another app's data.", default_on=False)
    monkeypatch.setattr(sections, "SECTIONS", (*sections.SECTIONS, outside))
    for raw in (None, {}, {"outside": "yes"}, {"mail": False}):
        assert "outside" not in sections.on_sections(raw)
    assert "outside" in sections.on_sections({"outside": True})
    # only a choice that differs from the default is written
    assert sections.sections_block(sections.default_sections()) == {}
    assert sections.sections_block(sections.default_sections() | {"outside"}) == {"outside": True}
    # a stray value leaves a default-on section on
    assert "mail" in sections.on_sections({"mail": "no"}) and "mail" not in sections.on_sections({"mail": False})
