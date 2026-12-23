"""REST surface under ``/api/`` — shapes, status codes, the JSON error envelope."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from src.core import clock
from src.core import db as dbmod
from src.core.schema import SCHEMA_VERSION
from tests.fixtures.seed import PINNED_ANCHOR, seed_db


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    path = tmp_path / "tasks.db"
    monkeypatch.setenv(dbmod.DB_PATH_ENV, str(path))
    from app.webapp.server import create_app

    with TestClient(create_app(), client=("127.0.0.1", 50000)) as c:
        yield c


@pytest.fixture
def seeded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    path = tmp_path / "seeded.db"
    monkeypatch.setenv(dbmod.DB_PATH_ENV, str(path))
    seed_db(path, PINNED_ANCHOR)   # absolute-date assertions below are written against the pin
    from app.webapp.server import create_app

    with TestClient(create_app(), client=("127.0.0.1", 50000)) as c:
        yield c


def test_version_reports_schema(client: TestClient) -> None:
    assert client.get("/api/version").json()["schema_version"] == SCHEMA_VERSION == 26


def test_story_02_over_http(client: TestClient) -> None:
    """add → add --parent → comment → tree → due → show (activity old → new)."""
    r = client.post("/api/tasks", json={"title": "Renew passport", "due": "2026-08-21"})
    assert r.status_code == 201
    t1 = r.json()
    # No status given → To Do, the hand-made default (#148); Inbox is for what arrives.
    assert t1["id"] == 1 and t1["due"] == "2026-08-21" and t1["status"] == "todo"

    t2 = client.post("/api/tasks", json={"title": "Book appointment", "parent_id": 1}).json()
    assert t2["parent_id"] == 1 and t2["breadcrumb"] == [{"id": 1, "title": "Renew passport"}]

    c = client.post("/api/tasks/2/comments", json={"body": "called the office", "origin": "cli"})
    assert c.status_code == 201 and c.json()["origin"] == "cli"

    tree = client.get("/api/tasks/tree").json()["items"]
    assert tree[0]["title"] == "Renew passport"
    assert [n["title"] for n in tree[0]["children"]] == ["Book appointment"]

    p = client.patch("/api/tasks/2", json={"due": "2026-09-01"}, headers={"X-Actor": "cli-user"})
    assert p.status_code == 200 and p.json()["due"] == "2026-09-01"

    show = client.get("/api/tasks/2").json()
    assert show["comments"][0]["body"] == "called the office"
    top = show["activity"][0]
    assert (top["field"], top["old_value"], top["new_value"], top["actor"]) == (
        "due", None, "2026-09-01", "cli-user",
    )
    assert show["activity"][-1]["field"] == "created"
    act = client.get("/api/activity?task=2").json()["items"]
    assert [a["field"] for a in act] == ["due", "created"]


def test_error_envelope_is_consistent(client: TestClient) -> None:
    nf = client.get("/api/tasks/99")
    assert nf.status_code == 404 and nf.json() == {"error": {"code": "not_found", "message": "task 99 not found"}}
    ve = client.post("/api/tasks", json={"title": ""})
    assert ve.status_code == 422 and ve.json()["error"]["code"] == "validation_error"
    rv = client.post("/api/tasks", json={"nope": 1})
    assert rv.status_code == 422 and rv.json()["error"]["code"] == "validation_error"
    assert rv.json()["error"]["detail"][0]["loc"] == ["body", "title"]
    route = client.get("/api/does-not-exist")
    assert route.status_code == 404 and route.json()["error"]["code"] == "not_found"
    coding = client.post("/api/tasks", json={"title": "x", "type": "coding"})
    assert coding.status_code == 422 and "issue" in coding.json()["error"]["message"]
    # natural phrases resolve at the API (Step 4); an unknown one is still a 422
    ok_date = client.post("/api/tasks", json={"title": "x", "due": "friday"})
    assert ok_date.status_code == 201 and len(ok_date.json()["due"]) == 10
    bad_date = client.post("/api/tasks", json={"title": "x", "due": "someday"})
    assert bad_date.status_code == 422 and bad_date.json()["error"]["code"] == "validation_error"


def test_a_service_that_is_off_or_missing_answers_409_with_a_reason(client: TestClient) -> None:
    """One 409 for every background service's run route: its own reason when
    it is off, a sentence of ours when the lifespan built none or it gave no
    reason — never a null message."""
    state = client.app.state
    real = {name: getattr(state, name) for name in ("capture", "mirror", "backup")}
    state.capture = SimpleNamespace(enabled=False, reason="capture.email_poll_minutes is 0")
    state.mirror = None
    state.backup = SimpleNamespace(enabled=False, reason="")
    try:
        for url, body in (
            ("/api/capture/email/run", {"code": "capture_disabled", "message": "capture.email_poll_minutes is 0"}),
            ("/api/mirror/export", {"code": "mirror_disabled", "message": "mirror service not started"}),
            ("/api/backup", {"code": "backup_disabled", "message": "backup is off"}),
        ):
            r = client.post(url)
            assert (r.status_code, r.json()) == (409, {"error": body}), url
    finally:
        for name, service in real.items():   # the lifespan stops these on the way out
            setattr(state, name, service)


def test_move_cycle_done_and_delete(client: TestClient) -> None:
    a = client.post("/api/tasks", json={"title": "A"}).json()["id"]
    b = client.post("/api/tasks", json={"title": "B", "parent_id": a}).json()["id"]
    cyc = client.post(f"/api/tasks/{a}/move", json={"parent_id": b})
    assert cyc.status_code == 409 and cyc.json()["error"]["code"] == "cycle"
    ok = client.post(f"/api/tasks/{b}/move", json={"parent_id": None})
    assert ok.status_code == 200 and ok.json()["parent_id"] is None
    # recurring done rolls; plain done closes
    # (a far-future due so the #112 catch-up cannot make the expectation
    # depend on the day the suite runs — the arithmetic itself is test_dates')
    r = client.post("/api/tasks", json={"title": "R", "recurrence": "monthly", "due": "2099-01-31"}).json()["id"]
    rolled = client.post(f"/api/tasks/{r}/done").json()
    assert rolled["due"] == "2099-02-28" and rolled["status"] == "todo"
    d = client.post(f"/api/tasks/{b}/done", json={"actor": "x"}).json()
    assert d["status"] == "done" and d["done_at"]
    assert client.get("/api/tasks").json()["count"] == 2            # A + R (B done hidden)
    assert client.get("/api/tasks?include_closed=true").json()["count"] == 3
    assert client.get("/api/tasks?status=done").json()["count"] == 1
    assert client.delete(f"/api/tasks/{a}").json() == {"id": a, "deleted": 1}
    assert client.get(f"/api/tasks/{a}").status_code == 404


def test_move_makes_a_leaf_a_project_and_null_takes_it_back(client: TestClient) -> None:
    """#468: the drawer's Change parent offers any open task, so a leaf must
    become a project the moment a child is filed under it, and stop being one
    when Remove parent (`parent_id: null`) takes the child out again."""
    leaf = client.post("/api/tasks", json={"title": "Leaf"}).json()["id"]
    kid = client.post("/api/tasks", json={"title": "Kid"}).json()["id"]
    assert client.get(f"/api/tasks/{leaf}").json()["is_project"] is False
    assert client.get("/api/projects").json()["items"] == []

    moved = client.post(f"/api/tasks/{kid}/move", json={"parent_id": leaf})
    assert moved.status_code == 200 and moved.json()["parent_id"] == leaf
    assert [c["title"] for c in moved.json()["breadcrumb"]] == ["Leaf"]
    assert client.get(f"/api/tasks/{leaf}").json()["is_project"] is True
    assert [p["id"] for p in client.get("/api/projects").json()["items"]] == [leaf]

    # and a project may not be filed under its own child — the picker never
    # offers it, the server refuses it all the same
    cyc = client.post(f"/api/tasks/{leaf}/move", json={"parent_id": kid})
    assert cyc.status_code == 409 and cyc.json()["error"]["code"] == "cycle"

    out = client.post(f"/api/tasks/{kid}/move", json={"parent_id": None})
    assert out.status_code == 200 and out.json()["parent_id"] is None and out.json()["breadcrumb"] == []
    assert client.get(f"/api/tasks/{leaf}").json()["is_project"] is False
    assert client.get("/api/projects").json()["items"] == []


def test_blockers_add_remove_cycle_and_the_blocked_filter(client: TestClient) -> None:
    """#100: POST/GET/DELETE /api/tasks/{id}/blockers, a self-block and a
    cycle both 409, and the status list's `blocked` pseudo-filter narrows
    like `deferred` does — the same one-URL-vocabulary shape."""
    x = client.post("/api/tasks", json={"title": "X"}).json()["id"]
    y = client.post("/api/tasks", json={"title": "Y"}).json()["id"]

    self_block = client.post(f"/api/tasks/{x}/blockers", json={"blocker_id": x})
    assert self_block.status_code == 409 and self_block.json()["error"]["code"] == "cycle"

    add = client.post(f"/api/tasks/{x}/blockers", json={"blocker_id": y, "actor": "tester"})
    assert add.status_code == 201
    task = add.json()
    assert task["blocked"] is True and task["blocker_count"] == 1
    assert [b["id"] for b in task["blocked_by"]] == [y]
    assert client.get(f"/api/tasks/{x}/blockers").json()["items"][0]["id"] == y

    cyc = client.post(f"/api/tasks/{y}/blockers", json={"blocker_id": x})
    assert cyc.status_code == 409 and cyc.json()["error"]["code"] == "cycle"

    # the blocked pseudo-filter rides the status list, same shape as deferred
    assert client.get("/api/tasks").json()["count"] == 1                       # X hidden by default
    only = client.get("/api/tasks?status=blocked").json()
    assert only["count"] == 1 and only["items"][0]["id"] == x
    assert client.get("/api/tasks?include_closed=true").json()["count"] == 2   # blocked shows with include_closed

    rm = client.delete(f"/api/tasks/{x}/blockers/{y}")
    assert rm.status_code == 200 and rm.json()["blocked"] is False
    missing = client.delete(f"/api/tasks/{x}/blockers/{y}")
    assert missing.status_code == 404
    assert client.get("/api/tasks").json()["count"] == 2


def test_bulk_delete_reports_per_id(client: TestClient) -> None:
    """#121: the Select bar's delete — every id attempted, subtrees counted,
    a child ticked with its parent folds into it, an unknown id is named."""
    p = client.post("/api/tasks", json={"title": "P"}).json()["id"]
    c = client.post("/api/tasks", json={"title": "C", "parent_id": p}).json()["id"]
    g = client.post("/api/tasks", json={"title": "G", "parent_id": c}).json()["id"]
    loose = client.post("/api/tasks", json={"title": "L"}).json()["id"]
    detail = client.get(f"/api/tasks/{p}").json()
    assert (detail["child_count"], detail["descendant_count"]) == (1, 2)
    res = client.post("/api/tasks/bulk/delete", json={"ids": [p, g, loose, 424242]}).json()
    assert (res["deleted"], res["failed"]) == (4, 1)
    assert [(r["id"], r["ok"], r.get("deleted")) for r in res["results"]] == [
        (p, True, 3), (g, True, 0), (loose, True, 1), (424242, False, None),
    ]
    assert res["results"][3]["error"]["code"] == "not_found"
    assert client.get("/api/tasks?include_closed=true").json()["count"] == 0
    assert client.post("/api/tasks/bulk/delete", json={"ids": []}).status_code == 422


def test_list_filters_tree_and_search_on_seed(seeded: TestClient) -> None:
    items = seeded.get("/api/tasks?project=1&status=standby").json()["items"]
    assert [t["title"] for t in items] == ["Plant tomatoes", "Garden"]
    assert seeded.get("/api/tasks?parent=root").json()["count"] >= 8
    assert seeded.get("/api/tasks?parent=2").json()["count"] == 3
    # a bad id is a classified 422 on both id parameters, never a 500
    for bad in ("parent=abc", "person=abc"):
        r = seeded.get(f"/api/tasks?{bad}")
        assert r.status_code == 422 and r.json()["error"]["code"] == "validation_error", bad
    assert seeded.get("/api/tasks?type=coding").json()["items"][0]["issue_ref"]["number"] == 12
    assert seeded.get("/api/tasks?status=todo&due_from=2026-08-17&due_to=2026-08-19").json()["count"] >= 3
    assert seeded.get("/api/tasks?person=1").json()["count"] == 2  # Sam: quotes + plumber
    assert seeded.get("/api/tasks?limit=5").json()["count"] == 5
    sub = seeded.get("/api/tasks/tree?root=20").json()["items"]
    assert sub[0]["title"] == "Side project: garden-bot" and sub[0]["children"]
    s = seeded.get("/api/search?q=washer").json()
    tasks = next(g for g in s["groups"] if g["kind"] == "tasks")
    assert tasks["count"] == 1 and tasks["hits"][0]["matched_in"] == "comment"
    assert [g["kind"] for g in s["groups"]] == ["tasks", "folders", "emails", "issues"]
    assert seeded.get("/api/search?q=").status_code == 422
    assert seeded.get("/api/tasks?q=balcony").json()["items"][0]["title"] == "Side project: garden-bot"


def test_updated_before_lists_the_dormant_task(seeded: TestClient) -> None:
    """#101 over HTTP: the stale windows' `updated_before` is a plain date the
    client computed — the seed's dormant task (last touched anchor−45) is the
    one hit at the 30-day boundary and gone at 60."""
    items = seeded.get("/api/tasks?updated_before=2026-07-18").json()["items"]  # anchor−30
    assert [t["title"] for t in items] == ["Sort the garage shelves"]
    assert seeded.get("/api/tasks?updated_before=2026-06-18").json()["count"] == 0  # anchor−60
    # composes with the rest of the filter card
    assert seeded.get("/api/tasks?updated_before=2026-07-18&project=1").json()["count"] == 1
    assert seeded.get("/api/tasks?updated_before=2026-07-18&person=1").json()["count"] == 0
    assert seeded.get("/api/tasks?updated_before=someday").status_code == 422


def test_the_plan_routes_are_gone(client: TestClient) -> None:
    """#369: My plan was removed — no plan endpoints, no ``plan`` group in the
    Today payload."""
    assert client.get("/api/plan/candidates").status_code == 404
    assert client.post("/api/plan/reorder", json={"ids": [1]}).status_code == 404
    assert "plan" not in client.get("/api/today").json()


def test_starts_accepts_phrases_and_the_deferred_filter(client: TestClient) -> None:
    """#87 over HTTP: `starts` takes the same natural phrases `due` does, and
    `status=deferred` is the one URL spelling of "show me the sleeping ones"."""
    # Phrases resolve against the real clock here (the route has no `today`
    # pin), so the expected values are computed, never hardcoded — a literal
    # would start failing the day it went past.
    soon = date.today() + timedelta(days=30)
    later = date.today() + timedelta(days=60)
    created = client.post("/api/tasks", json={
        "title": "Renew insurance", "due": "in 60 days", "starts": "in 30 days", "status": "todo",
    })
    assert created.status_code == 201
    t = created.json()
    assert (t["due"], t["starts"]) == (later.isoformat(), soon.isoformat())

    # sleeping: out of the default list, out of the Board and Today, in the
    # Tree, and back under the Deferred filter
    assert client.get("/api/tasks").json()["count"] == 0
    board = client.get("/api/board").json()["columns"]
    assert all(not col for col in board.values())
    assert client.get("/api/today").json()["counts"] == {"overdue": 0, "today": 0, "week": 0}
    assert client.get("/api/tasks/tree").json()["items"][0]["id"] == t["id"]
    only = client.get("/api/tasks?status=deferred").json()
    assert only["count"] == 1 and only["items"][0]["starts"] == soon.isoformat()
    # it intersects with a real status rather than replacing it
    assert client.get("/api/tasks?status=deferred,todo").json()["count"] == 1
    assert client.get("/api/tasks?status=deferred,standby").json()["count"] == 0

    # clearing wakes it, and every change is in the log
    assert client.patch(f"/api/tasks/{t['id']}", json={"starts": ""}).json()["starts"] is None
    assert client.get("/api/tasks").json()["count"] == 1
    assert client.get("/api/tasks?status=deferred").json()["count"] == 0
    fields = [a["field"] for a in client.get(f"/api/tasks/{t['id']}").json()["activity"]]
    assert "starts" in fields

    # an unparseable phrase is a 422, never a silently unset date
    assert client.patch(f"/api/tasks/{t['id']}", json={"starts": "someday"}).status_code == 422


def test_parse_splits_both_dates(client: TestClient) -> None:
    r = client.post("/api/parse", json={
        "text": "renew insurance due oct 15 starts oct 1", "today": "2026-08-30",
    }).json()
    assert r["title"] == "renew insurance"
    assert (r["due"], r["due_phrase"]) == ("2026-10-15", "due oct 15")
    assert (r["starts"], r["starts_phrase"]) == ("2026-10-01", "starts oct 1")


def test_comment_edit_and_delete_routes(client: TestClient) -> None:
    """#155 — the drawer's pencil and trash, over HTTP."""
    t = client.post("/api/tasks", json={"title": "Chat"}).json()["id"]
    other = client.post("/api/tasks", json={"title": "Elsewhere"}).json()["id"]
    c = client.post(f"/api/tasks/{t}/comments", json={"body": "sent new emial"}).json()

    ed = client.patch(f"/api/tasks/{t}/comments/{c['id']}", json={"body": "sent new email"})
    assert ed.status_code == 200 and ed.json()["body"] == "sent new email"
    assert ed.json()["origin"] == c["origin"] and ed.json()["author"] == c["author"]
    assert client.get(f"/api/tasks/{t}").json()["comments"][0]["body"] == "sent new email"
    # the FTS index follows the edit: the new words hit, the old ones no longer do
    def task_hits(q: str) -> int:
        groups = client.get(f"/api/search?q={q}").json()["groups"]
        hits = next(g for g in groups if g["kind"] == "tasks")["hits"]
        return sum(1 for h in hits if h["match_kind"] != "closest")   # closest = nothing matched

    assert task_hits("email") == 1 and task_hits("emial") == 0

    assert client.patch(f"/api/tasks/{t}/comments/{c['id']}", json={"body": " "}).status_code == 422
    assert client.patch(f"/api/tasks/{other}/comments/{c['id']}", json={"body": "x"}).status_code == 404
    assert client.delete(f"/api/tasks/{other}/comments/{c['id']}").status_code == 404
    assert client.get(f"/api/tasks/{t}").json()["comments"]  # nothing landed on a 404

    rm = client.delete(f"/api/tasks/{t}/comments/{c['id']}")
    assert rm.status_code == 200 and rm.json() == {"id": c["id"], "deleted": 1}
    assert client.get(f"/api/tasks/{t}").json()["comments"] == []
    assert client.delete(f"/api/tasks/{t}/comments/{c['id']}").status_code == 404


def test_links_issue_and_people(seeded: TestClient) -> None:
    t = seeded.post("/api/tasks", json={"title": "Linky"}).json()["id"]
    lk = seeded.post(f"/api/tasks/{t}/links", json={"url": "https://example.com", "kind": "web"})
    assert lk.status_code == 201
    assert seeded.get(f"/api/tasks/{t}/links").json()["items"][0]["url"] == "https://example.com"
    lid = lk.json()["id"]
    ren = seeded.patch(f"/api/tasks/{t}/links/{lid}", json={"label": "renamed"})
    assert ren.status_code == 200 and ren.json()["label"] == "renamed"
    assert ren.json()["url"] == "https://example.com"
    assert seeded.patch(f"/api/tasks/{t}/links/{lid + 999}", json={"label": "x"}).status_code == 404
    # a new URL re-detects the kind and leaves the label it was not sent
    moved = seeded.patch(f"/api/tasks/{t}/links/{lid}", json={"url": "https://claude.ai/code/session_01TestOnly"})
    assert moved.status_code == 200, moved.text
    assert (moved.json()["id"], moved.json()["kind"], moved.json()["label"]) == (lid, "ai", "renamed")
    both = seeded.patch(f"/api/tasks/{t}/links/{lid}", json={"url": "https://example.com", "label": None})
    assert (both.json()["kind"], both.json()["label"]) == ("web", None)
    for bad in ("", None):
        refused = seeded.patch(f"/api/tasks/{t}/links/{lid}", json={"url": bad, "label": "not applied"})
        assert refused.status_code == 422 and refused.json()["error"]["message"] == "link url is required"
    assert seeded.get(f"/api/tasks/{t}/links").json()["items"] == [both.json()]
    assert seeded.delete(f"/api/tasks/{t}/links/{lk.json()['id']}").json()["deleted"] == 1
    assert seeded.delete(f"/api/tasks/{t}/links/{lk.json()['id']}").status_code == 404

    # ai kind (#77): accepted, and the FIRST ai link surfaces on every list
    # summary as ai_url/ai_label — the row's bot chip reads it from there.
    assert seeded.post(f"/api/tasks/{t}/links", json={"url": "x", "kind": "bogus"}).status_code == 422
    ai = seeded.post(
        f"/api/tasks/{t}/links",
        json={"url": "https://claude.ai/code/session_01TestOnly", "label": "drift chat", "kind": "ai"},
    )
    assert ai.status_code == 201 and ai.json()["kind"] == "ai"
    seeded.post(f"/api/tasks/{t}/links", json={"url": "https://chatgpt.com/c/2", "kind": "ai"})
    linky = next(i for i in seeded.get("/api/tasks?q=Linky").json()["items"] if i["id"] == t)
    assert linky["ai_url"] == "https://claude.ai/code/session_01TestOnly"
    assert linky["ai_label"] == "drift chat"

    iss = seeded.put(f"/api/tasks/{t}/issue", json={"repo": "example/repo", "number": 3})
    assert iss.status_code == 200 and iss.json()["type"] == "coding"
    assert seeded.patch(f"/api/tasks/{t}", json={"type": "task"}).status_code == 422
    assert seeded.delete(f"/api/tasks/{t}/issue").json()["type"] == "task"
    assert seeded.put(f"/api/tasks/{t}/issue", json={"repo": "r", "number": 0}).status_code == 422

    people = seeded.get("/api/people").json()
    assert people["count"] == 3 and people["items"][0]["name"] == "Alex Chen"
    p = seeded.post("/api/people", json={"name": "New Person"})
    assert p.status_code == 201
    pid = p.json()["id"]
    assert seeded.patch(f"/api/people/{pid}", json={"email": "n@example.com"}).json()["email"] == "n@example.com"
    assert seeded.get(f"/api/people/{pid}").json()["open_tasks"] == 0
    assert seeded.delete(f"/api/people/{pid}").json()["deleted"] == 1
    assert seeded.get(f"/api/people/{pid}").status_code == 404


# ------------------------------------------------------------- step 4 additions


def test_list_items_carry_breadcrumb_root_and_last_comment(seeded: TestClient) -> None:
    items = seeded.get("/api/tasks?status=todo").json()["items"]
    by_title = {t["title"]: t for t in items}
    quotes = by_title["Get three quotes"]
    assert [b["title"] for b in quotes["breadcrumb"]] == ["Home renovation", "Kitchen"]
    assert quotes["root"] == {"id": quotes["breadcrumb"][0]["id"], "title": "Home renovation"}
    assert quotes["last_comment"]["author"] == "Alex Chen"
    assert "{onedrive}/house/kitchen/plans" in quotes["last_comment"]["body"]
    assert quotes["comment_count"] >= 1                    # the Board renders the count, not the body (#32)
    home = by_title["Home renovation"]
    assert home["breadcrumb"] == [] and home["root"] is None and home["last_comment"] is None
    assert home["comment_count"] == 0


def test_natural_due_on_create_and_update(client: TestClient) -> None:
    r = client.post("/api/tasks", json={"title": "Renew passport", "due": "2026-08-21"})
    tid = r.json()["id"]
    p = client.patch(f"/api/tasks/{tid}", json={"due": "2026-09-01"})
    assert p.status_code == 200 and p.json()["due"] == "2026-09-01"
    # a natural phrase resolves through src.core.dates (relative to today, so only its shape is asserted)
    p = client.patch(f"/api/tasks/{tid}", json={"due": "in 2 weeks"})
    assert p.status_code == 200 and len(p.json()["due"]) == 10
    bad = client.patch(f"/api/tasks/{tid}", json={"due": "someday"})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "validation_error"
    cleared = client.patch(f"/api/tasks/{tid}", json={"due": ""})
    assert cleared.status_code == 200 and cleared.json()["due"] is None
    log = [a for a in cleared.json()["activity"] if a["field"] == "due"]
    assert log[0]["old_value"] and log[0]["new_value"] is None


def test_retired_doing_status_is_rejected_by_api(client: TestClient) -> None:
    assert client.post("/api/tasks", json={"title": "Legacy", "status": "doing"}).status_code == 422
    task = client.post("/api/tasks", json={"title": "Current"}).json()
    assert client.patch(f"/api/tasks/{task['id']}", json={"status": "doing"}).status_code == 422
    assert client.get("/api/tasks?status=doing").status_code == 422


def test_parse_endpoint(seeded: TestClient) -> None:
    r = seeded.post("/api/parse", json={"text": "renew passport next friday", "today": "2026-08-17"})
    assert r.status_code == 200
    body = r.json()
    assert body["title"] == "renew passport" and body["due"] == "2026-08-28"
    assert body["due_phrase"] == "next friday" and body["parent"] is None

    r = seeded.post("/api/parse", json={"text": "order sensor › garden-bot", "today": "2026-08-17"})
    body = r.json()
    assert body["parent"]["title"] == "Side project: garden-bot"
    assert body["parent_ref"] == {"title": "garden-bot"}

    r = seeded.post("/api/parse", json={"text": "x › no such project"})
    assert r.json()["parent"] is None and r.json()["parent_ref"] == {"title": "no such project"}

    r = seeded.post("/api/parse", json={"text": "x", "today": "17/08/2026"})
    assert r.status_code == 422


def test_dates_endpoint_resolves_each_phrase_on_the_write_clock(client: TestClient) -> None:
    """The date sheet's dates (#391): each phrase as ``parse_date`` resolves it
    on the process clock — the date the PATCH with that phrase would write."""
    with clock.use_clock(lambda: datetime(2026, 10, 10, 9, 0).astimezone()):   # a Saturday
        r = client.get("/api/dates", params={"phrases": "tomorrow,this weekend,next week,today,none"})
        assert r.status_code == 200
        assert r.json() == {"today": "2026-10-10", "dates": {
            "tomorrow": "2026-10-11", "this weekend": "2026-10-10", "next week": "2026-10-17",
            "today": "2026-10-10", "none": None,
        }}
        task = client.post("/api/tasks", json={"title": "Push me out"}).json()
        patched = client.patch(f"/api/tasks/{task['id']}", json={"due": "next week"}).json()
        assert patched["due"] == r.json()["dates"]["next week"]


def test_dates_endpoint_refuses_an_unknown_or_missing_phrase(client: TestClient) -> None:
    assert client.get("/api/dates", params={"phrases": "tomorrow,someday"}).status_code == 422
    assert client.get("/api/dates", params={"phrases": " , "}).status_code == 422
    assert client.get("/api/dates").status_code == 422


# ------------------------------------------------- bulk (issue #81)

def _mk(client: TestClient, title: str, **fields: object) -> int:
    return client.post("/api/tasks", json={"title": title, **fields}).json()["id"]


def test_bulk_status_and_due_across_a_selection(client: TestClient) -> None:
    ids = [_mk(client, f"T{n}") for n in range(3)]
    r = client.post("/api/tasks/bulk", json={"ids": ids, "status": "standby"})
    assert r.status_code == 200
    body = r.json()
    assert body["updated"] == 3 and body["failed"] == 0
    assert {x["task"]["status"] for x in body["results"]} == {"standby"}
    # a natural phrase is resolved once, for the whole selection
    r = client.post("/api/tasks/bulk", json={"ids": ids, "due": "2026-09-01"})
    assert {x["task"]["due"] for x in r.json()["results"]} == {"2026-09-01"}
    # status + due together, and "" clears the date
    r = client.post("/api/tasks/bulk", json={"ids": ids, "status": "todo", "due": ""})
    assert [(x["task"]["status"], x["task"]["due"]) for x in r.json()["results"]] == [("todo", None)] * 3


def test_bulk_sets_starts_and_priority_for_the_row_keys(client: TestClient) -> None:
    """The `s` and `p` keys act on a selection too (#99), so bulk takes both.

    Each id still goes through the single-task path: the start date is
    resolved from the same phrase vocabulary, and the priority cycle sends one
    call per group of tasks that shared a value — which is why a bulk body
    carrying only a priority has to be a valid request.
    """
    ids = [_mk(client, f"T{n}") for n in range(2)]
    r = client.post("/api/tasks/bulk", json={"ids": ids, "starts": "2026-09-10"})
    assert r.status_code == 200 and r.json()["failed"] == 0
    assert {x["task"]["starts"] for x in r.json()["results"]} == {"2026-09-10"}

    r = client.post("/api/tasks/bulk", json={"ids": ids, "priority": "high"})
    assert {x["task"]["priority"] for x in r.json()["results"]} == {"high"}

    # …and the undo of either is the same call carrying the prior value back
    r = client.post("/api/tasks/bulk", json={"ids": ids, "starts": None, "priority": "none"})
    assert [(x["task"]["starts"], x["task"]["priority"]) for x in r.json()["results"]] == [
        (None, "none")
    ] * 2

    # an unparseable start date is one request-level 422, like `due`
    assert client.post("/api/tasks/bulk", json={"ids": ids, "starts": "whenever"}).status_code == 422


def test_bulk_partial_failure_is_a_200_that_names_the_id(client: TestClient) -> None:
    ids = [_mk(client, f"T{n}") for n in range(2)]
    r = client.post("/api/tasks/bulk", json={"ids": [ids[0], 4242, ids[1]], "status": "todo"})
    assert r.status_code == 200
    body = r.json()
    assert body["updated"] == 2 and body["failed"] == 1
    bad = [x for x in body["results"] if not x["ok"]]
    assert bad[0]["id"] == 4242 and bad[0]["error"]["code"] == "not_found"
    assert [client.get(f"/api/tasks/{i}").json()["status"] for i in ids] == ["todo", "todo"]


def test_bulk_complete_rolls_a_recurring_task(client: TestClient) -> None:
    # Far-future dues: the #112 roll now also catches an overdue task up past
    # today, so a due near the suite's own run date would decide the answer.
    rolling = _mk(client, "Weekly", recurrence="weekly", due="2099-08-31", status="todo")
    oneoff = _mk(client, "One-off", due="2099-08-31", status="todo")
    r = client.post("/api/tasks/bulk", json={"ids": [rolling, oneoff], "status": "complete"})
    assert r.status_code == 200 and r.json()["failed"] == 0
    results = {x["id"]: x["task"] for x in r.json()["results"]}
    assert results[rolling]["due"] == "2099-09-07" and results[rolling]["status"] == "todo"
    assert results[oneoff]["status"] == "done"


def test_recurrence_anchor_round_trips_and_rejects_a_bad_pair(client: TestClient) -> None:
    """The anchor is a first-class field on create, PATCH and read (#112)."""
    tid = _mk(client, "Weekly review", recurrence="weekly", recurrence_anchor="Friday")
    assert client.get(f"/api/tasks/{tid}").json()["recurrence_anchor"] == "fri"
    patched = client.patch(f"/api/tasks/{tid}", json={"recurrence_anchor": "mon,thu"}).json()
    assert patched["recurrence_anchor"] == "mon,thu"
    bad = client.patch(f"/api/tasks/{tid}", json={"recurrence_anchor": "funday"})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "validation_error"
    assert client.patch(f"/api/tasks/{tid}", json={"recurrence_anchor": None}).json()[
        "recurrence_anchor"
    ] is None


def test_recurrence_interval_round_trips_and_rejects_a_bad_value(client: TestClient) -> None:
    """The interval is a first-class field on create, PATCH and read (#229)."""
    tid = _mk(client, "Moths", recurrence="weekly", recurrence_anchor="sat", recurrence_interval=7)
    assert client.get(f"/api/tasks/{tid}").json()["recurrence_interval"] == 7
    assert client.patch(f"/api/tasks/{tid}", json={"recurrence_interval": 3}).json()["recurrence_interval"] == 3
    bad = client.patch(f"/api/tasks/{tid}", json={"recurrence_interval": 0})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "validation_error"
    orphan = client.post("/api/tasks", json={"title": "No cadence", "recurrence_interval": 7})
    assert orphan.status_code == 422
    assert client.patch(f"/api/tasks/{tid}", json={"recurrence_interval": None}).json()[
        "recurrence_interval"
    ] is None


@pytest.mark.parametrize(
    ("body", "status"),
    [
        ({"ids": [], "status": "todo"}, 422),                    # nothing selected
        ({"ids": [1]}, 422),                                     # nothing to change
        ({"ids": [1], "status": "complete", "due": "friday"}, 422),  # complete owns the due
        ({"ids": [1], "due": "someday"}, 422),                   # one request-level date error
    ],
)
def test_bulk_refuses_a_malformed_request(client: TestClient, body: dict, status: int) -> None:
    _mk(client, "Present")
    r = client.post("/api/tasks/bulk", json=body)
    assert r.status_code == status and "error" in r.json()


def test_done_window_over_http_orders_newest_first(seeded: TestClient) -> None:
    """#102 — the journal's read: ``status=done,cancelled`` + a ``done_from`` /
    ``done_to`` window comes back newest closing first; the older-probe is the
    same call with ``done_to`` and ``limit=1``; a bad date is a 422."""
    r = seeded.get("/api/tasks", params={"status": "done,cancelled", "done_from": "2026-08-11", "done_to": "2026-08-17"})
    assert r.status_code == 200
    assert [t["title"] for t in r.json()["items"]] == [
        "Descale the kettle", "Send the lease renewal",
        "Fix the watering timezone bug", "Cancel the unused streaming plan",
    ]
    older = seeded.get("/api/tasks", params={"status": "done,cancelled", "done_to": "2026-08-10", "limit": 1}).json()
    assert older["count"] == 1 and older["items"][0]["title"] == "Return the borrowed drill"
    bad = seeded.get("/api/tasks", params={"done_from": "last tuesday"})
    assert bad.status_code == 422 and "done_from" in bad.json()["error"]["message"]


def test_external_id_makes_the_create_idempotent(client: TestClient) -> None:
    """#98's WhatsApp half: a capture source POSTs a message id, so a retry after
    a timeout must return the same task rather than making a second one."""
    body = {
        "title": "Bring the forms on Friday",
        "description": "From WhatsApp: a parent",
        "external_id": "wa:msg-4471",
        "actor": "capture-source",
    }
    first = client.post("/api/tasks", json=body)
    assert first.status_code == 201
    task = first.json()
    # Inbox, and load-bearing since #148: the *create* default is now "todo",
    # so a capture that inherited it would silently stop filling the tray it
    # exists for. `capture_task` names inbox itself; this is what proves it.
    assert task["status"] == "inbox" and task["created_by"] == "capture-source"

    replay = client.post("/api/tasks", json=body)
    assert replay.status_code == 200                       # 200, not a second 201
    assert replay.json()["id"] == task["id"]

    # a replay whose fields drifted still changes nothing — capture only lands
    drifted = client.post("/api/tasks", json={**body, "title": "Different title now"})
    assert drifted.status_code == 200
    assert drifted.json()["id"] == task["id"]
    assert drifted.json()["title"] == "Bring the forms on Friday"

    assert client.get("/api/tasks", params={"status": "inbox"}).json()["count"] == 1


def test_a_capture_replayed_after_its_task_was_deleted_is_410(client: TestClient) -> None:
    """#254 — a delete dismisses the capture: a replay of the same source id
    must not bring the task back, and says why in the one error envelope."""
    body = {"title": "Bring the forms on Friday", "external_id": "wa:msg-9"}
    task = client.post("/api/tasks", json=body).json()
    assert client.delete(f"/api/tasks/{task['id']}").status_code == 200

    replay = client.post("/api/tasks", json=body)

    assert replay.status_code == 410
    assert replay.json()["error"]["code"] == "capture_dismissed"
    assert client.get("/api/tasks", params={"status": "inbox"}).json()["count"] == 0


def test_a_create_without_an_external_id_is_unchanged(client: TestClient) -> None:
    """The plain path keeps its old behaviour: two identical posts, two tasks."""
    body = {"title": "Same title twice"}
    a = client.post("/api/tasks", json=body)
    b = client.post("/api/tasks", json=body)
    assert (a.status_code, b.status_code) == (201, 201)
    assert a.json()["id"] != b.json()["id"]
    assert a.json()["external_id"] is None


def test_capture_run_is_409_with_a_reason_when_the_poller_is_off(client: TestClient) -> None:
    """Not-configured is a visible state, never a silent no-op (#98)."""
    r = client.post("/api/capture/email/run")
    assert r.status_code == 409
    err = r.json()["error"]
    assert err["code"] == "capture_disabled"
    assert "search.folder_explorer_url" in err["message"]


def test_status_carries_the_capture_state(client: TestClient) -> None:
    st = client.get("/api/status").json()
    assert "capture" in st
    assert st["capture"]["enabled"] is False
    assert st["capture"]["reason"] == "search.folder_explorer_url not configured"


def test_link_without_kind_is_classified_server_side(seeded: TestClient) -> None:
    """#257: the drawer and quick-add POST no kind; the server's rule decides."""
    t = seeded.post("/api/tasks", json={"title": "Chat link"}).json()["id"]
    ai = seeded.post(f"/api/tasks/{t}/links", json={"url": "https://chatgpt.com/c/7"})
    assert ai.status_code == 201 and ai.json()["kind"] == "ai"
    web = seeded.post(f"/api/tasks/{t}/links", json={"url": "https://example.com/p", "label": "p"})
    assert web.json()["kind"] == "web"


# ------------------------------------------------ slim boot tree (#280)

def test_tree_descriptions_are_opt_out_and_default_unchanged(client: TestClient) -> None:
    """The boot forest never reads a description (the drawer re-fetches the task),
    and the closed ones are megabytes. Opt out per request; the default shape is
    what the CLI and every other caller already get."""
    a = client.post("/api/tasks", json={"title": "Parent", "description": "long " * 50}).json()
    client.post("/api/tasks", json={"title": "Child", "parent_id": a["id"], "description": "child text"})

    full = client.get("/api/tasks/tree").json()["items"]
    assert full[0]["description"] == "long " * 50
    assert full[0]["children"][0]["description"] == "child text"

    slim = client.get("/api/tasks/tree?descriptions=false").json()["items"]
    assert "description" not in slim[0]
    assert "description" not in slim[0]["children"][0]
    # everything else the views render from is still there
    assert {"id", "title", "status", "children", "depth", "is_project"} <= set(slim[0])
    assert [n["title"] for n in slim[0]["children"]] == ["Child"]


def test_slim_tree_is_much_smaller_for_long_descriptions(client: TestClient) -> None:
    for i in range(10):
        client.post("/api/tasks", json={"title": f"t{i}", "description": "x" * 5000})
    full = client.get("/api/tasks/tree").content
    slim = client.get("/api/tasks/tree?descriptions=false").content
    assert len(slim) * 4 < len(full)


# ------------------------- closed tasks on demand at boot (#309)

def test_list_descriptions_are_opt_out_and_default_unchanged(client: TestClient) -> None:
    """The boot list never reads a description either; the default shape (the
    CLI's, every other caller's) keeps it."""
    client.post("/api/tasks", json={"title": "Has text", "description": "long " * 50})

    full = client.get("/api/tasks").json()["items"]
    assert full[0]["description"] == "long " * 50

    slim = client.get("/api/tasks?descriptions=false").json()["items"]
    assert "description" not in slim[0]
    assert {"id", "title", "status", "breadcrumb", "last_comment", "comment_count"} <= set(slim[0])


def test_projects_lists_every_task_with_children_closed_ones_too(client: TestClient) -> None:
    """A project whose children are all closed is a leaf in the open forest, so
    the project filter reads this list instead."""
    open_p = client.post("/api/tasks", json={"title": "Open project"}).json()["id"]
    client.post("/api/tasks", json={"title": "Open child", "parent_id": open_p})
    sub = client.post("/api/tasks", json={"title": "Sub project", "parent_id": open_p}).json()["id"]
    client.post("/api/tasks", json={"title": "Deep", "parent_id": sub})
    shut = client.post("/api/tasks", json={"title": "Shut project"}).json()["id"]
    kid = client.post("/api/tasks", json={"title": "Shut child", "parent_id": shut}).json()["id"]
    client.post("/api/tasks", json={"title": "Plain leaf"})
    client.patch(f"/api/tasks/{kid}", json={"status": "done"})
    client.patch(f"/api/tasks/{shut}", json={"status": "done"})

    items = client.get("/api/projects").json()["items"]
    assert [(p["title"], p["depth"], p["status"]) for p in items] == [
        ("Open project", 0, "todo"),
        ("Sub project", 1, "todo"),
        ("Shut project", 0, "done"),
    ]
    assert set(items[0]) == {"id", "title", "depth", "status"}

    # the open forest no longer shows the closed project's child — the reason
    # /api/projects exists
    titles = [n["title"] for n in client.get("/api/tasks/tree?descriptions=false").json()["items"]]
    assert "Shut project" not in titles
