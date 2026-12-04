"""The period digest: tasks, energy per folder, mail filed and plan vs reality over a window."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src import archive_store, time_repo
from src import config as cfgmod
from src import db as dbmod
from src import tasks_repo as repo
from src.tasks.digest import MAX_WINDOW_DAYS, digest, prompt
from tests.conftest import write_test_config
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


def test_tasks_closed_added_comments_and_slips(conn: sqlite3.Connection, week: dict[str, int]) -> None:
    t = digest(conn, ME, **WINDOW)["tasks"]
    assert t["state"] == "ok"
    assert [c["title"] for c in t["closed"]] == ["Water the plants", "Pay the invoice"]
    assert [a["title"] for a in t["added"]] == ["Build a bird box"]
    assert t["comments"] == [{"id": week["fence"], "title": "Fix the fence", "count": 1}]
    # the recurring roll is a completion, not a slip; the change after the window is out
    assert t["slips"] == [
        {"id": week["report"], "title": "Draft the report", "from": "2026-08-20", "to": "2026-08-27", "moves": 1}
    ]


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
    assert d["mail"] == {"state": "ok", "total": 0, "rows": []}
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
    assert "- Draft the report — 2026-08-20 → 2026-08-27" in md
    assert "- Fix the fence (high priority)" in md
    assert "### Tangents — activity outside the plan (2)\n- Sort the photos — 1 change\n" in md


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
    assert all(d[k]["state"] == "ok" for k in ("tasks", "folders", "time", "mail", "plan"))
    assert d["plan"]["planned"] > 0


def test_the_prompt_is_the_versioned_file() -> None:
    text = prompt()
    assert "Where did my energy go?" in text and "Unknown" in text


def test_the_endpoint_returns_data_markdown_and_prompt(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = write_test_config(tmp_path / "config.json")
    raw = json.loads(path.read_text(encoding="utf-8"))
    raw["your_name"] = "Ada Example"
    path.write_text(json.dumps(raw), encoding="utf-8")
    monkeypatch.setenv(cfgmod.CONFIG_PATH_ENV, str(path))
    monkeypatch.setenv(dbmod.DB_PATH_ENV, str(tmp_path / "tasks.db"))
    from app.webapp.server import create_app

    with TestClient(create_app(), client=("127.0.0.1", 50000)) as c:
        tid = c.post("/api/tasks", json={"title": "Water the plants"}).json()["id"]
        c.patch(f"/api/tasks/{tid}", json={"status": "done"})
        d = c.get("/api/digest").json()
        assert d["actors"] == ["Ada Example", "me"] and d["days"] == 7
        assert [t["title"] for t in d["tasks"]["closed"]] == ["Water the plants"]
        assert d["prompt"] == prompt() and d["markdown"].startswith("# My period digest")
        assert d["time"]["state"] in ("ok", "unknown")
        bad = c.get("/api/digest", params={"from": "2026-01-01", "to": "2026-12-31"})
        assert bad.status_code == 422 and bad.json()["error"]["code"]
