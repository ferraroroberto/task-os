"""``tasks`` CLI — every subcommand, human and ``--json``, local and HTTP backends.

The HTTP backend is exercised through a transport bound to the FastAPI
``TestClient`` (no socket), so both code paths run hermetically against the
same temp database.
"""

from __future__ import annotations

import io
import json
from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from src import cli
from src.core import db as dbmod
from tests.fixtures.seed import PINNED_ANCHOR, seed_db

Runner = Callable[..., tuple[int, str, str]]


@pytest.fixture(params=["local", "http"])
def run(request: pytest.FixtureRequest, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> Runner:
    """``run(*argv) → (exit_code, stdout, stderr)`` against a fresh temp DB, per backend."""
    path = tmp_path / "tasks.db"
    monkeypatch.setenv(dbmod.DB_PATH_ENV, str(path))
    dbmod.init_db()

    if request.param == "local":
        backend = cli.LocalBackend(actor="tester")
    else:
        from app.webapp.server import create_app

        client = TestClient(create_app(), client=("127.0.0.1", 50000))
        client.__enter__()
        request.addfinalizer(lambda: client.__exit__(None, None, None))

        def transport(method: str, url_path: str, body: dict[str, Any] | None) -> tuple[int, Any]:
            res = client.request(method, url_path, json=body, headers={"X-Actor": "tester"})
            return res.status_code, (res.json() if res.content else None)

        backend = cli.HttpBackend("http://testserver", actor="tester", transport=transport)

    def _run(*argv: str) -> tuple[int, str, str]:
        code = cli.main(list(argv), backend=backend)
        out = capsys.readouterr()
        return code, out.out, out.err

    return _run


def _json(text: str) -> Any:
    return json.loads(text)


class _TriageBackend:
    name = "fake"

    def __init__(self) -> None:
        self.accepted: list[int] = []
        self.rejected: list[int] = []

    def triage(self) -> list[dict[str, Any]]:
        return [{
            "id": 7, "task_id": 3, "task_title": "Sort receipts",
            "parent": {"id": 1, "title": "Home"}, "priority": "medium",
            "due": None, "person": None, "reason": "Routine home administration.",
        }]

    def accept_suggestion(self, suggestion_id: int) -> dict[str, Any]:
        self.accepted.append(suggestion_id)
        return {"task": {"id": 3, "status": "todo"}}

    def reject_suggestion(self, suggestion_id: int) -> dict[str, Any]:
        self.rejected.append(suggestion_id)
        return {"id": suggestion_id, "status": "rejected"}


def test_triage_json_stages_without_prompting(capsys: pytest.CaptureFixture) -> None:
    backend = _TriageBackend()
    assert cli.main(["triage", "--json"], backend=backend) == 0  # type: ignore[arg-type]
    captured = capsys.readouterr()
    assert _json(captured.out)["items"][0]["task_id"] == 3
    assert backend.accepted == [] and backend.rejected == []


def test_triage_prompts_and_accepts(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> None:
    backend = _TriageBackend()
    monkeypatch.setattr("builtins.input", lambda: "y")
    assert cli.main(["triage"], backend=backend) == 0  # type: ignore[arg-type]
    captured = capsys.readouterr()
    assert "accept and move to Todo" in captured.err
    assert captured.out.strip() == "triage: 1 accepted · 0 rejected · 0 pending"
    assert backend.accepted == [7]


def test_story_02_add_nest_comment_tree_due_show(run: Runner) -> None:
    code, out, _ = run("add", "Renew passport", "--due", "2026-08-21")
    # The status is printed only when it is NOT the default (#148), so a plain
    # add still reads as one line about the task, not about its status.
    assert code == 0 and out.startswith("added #1  Renew passport  (due 2026-08-21)")
    code, out, _ = run("add", "Book appointment", "--parent", "1", "--json")
    t2 = _json(out)
    assert code == 0 and t2["id"] == 2 and t2["parent_id"] == 1
    code, out, _ = run("comment", "2", "called the office")
    assert code == 0 and "called the office" in out
    code, out, _ = run("tree")
    assert code == 0
    assert out.splitlines() == ["#1  Renew passport  (due 2026-08-21)", "  #2  Book appointment"]
    code, out, _ = run("due", "2", "2026-09-01")
    assert code == 0 and out.strip() == "#2 due → 2026-09-01"
    code, out, _ = run("show", "2")
    assert code == 0
    assert "in: Renew passport" in out
    assert "(cli): called the office" in out
    assert "tester  due: ∅ → 2026-09-01" in out
    code, out, _ = run("show", "2", "--json")
    show = _json(out)
    assert show["comments"][0]["origin"] == "cli" and show["comments"][0]["author"] == "tester"
    assert (show["activity"][0]["field"], show["activity"][0]["old_value"], show["activity"][0]["new_value"]) == ("due", None, "2026-09-01")


def test_comment_edit_and_delete_over_both_backends(run: Runner) -> None:
    """#1110: `show` names each comment by id, `comment-edit` rewrites one, `comment-delete` removes one."""
    run("add", "Renew passport")
    run("add", "Book appointment")
    _, out, _ = run("comment", "1", "calld the office", "--json")
    cid = _json(out)["id"]
    run("comment", "1", "second note")
    code, out, _ = run("show", "1")
    assert code == 0 and f"#{cid}  " in out and "(cli): calld the office" in out

    code, out, _ = run("comment-edit", "1", str(cid), "called the office")
    assert code == 0 and out.strip() == f"edited comment #{cid} on #1: called the office"
    code, out, _ = run("show", "1", "--json")
    first = _json(out)["comments"][0]
    assert (first["id"], first["body"], first["author"], first["origin"]) == (cid, "called the office", "tester", "cli")
    code, out, _ = run("show", "1")
    assert "called the office" in out and "calld" not in out

    code, out, _ = run("comment-delete", "1", str(cid))
    assert code == 0 and out.strip() == f"deleted comment #{cid} on #1"
    code, out, _ = run("show", "1", "--json")
    assert [c["body"] for c in _json(out)["comments"]] == ["second note"]


def test_comment_edit_and_delete_refuse_a_wrong_pair_and_change_nothing(run: Runner) -> None:
    run("add", "One")
    run("add", "Two")
    _, out, _ = run("comment", "1", "keep me", "--json")
    cid = _json(out)["id"]
    for argv in (
        ("comment-edit", "2", str(cid), "hijacked"),      # the comment belongs to task 1
        ("comment-edit", "1", "999", "hijacked"),         # no such comment
        ("comment-edit", "99", str(cid), "hijacked"),     # no such task
        ("comment-delete", "2", str(cid)),
        ("comment-delete", "1", "999"),
    ):
        code, out, err = run(*argv)
        assert code == 1 and out == "" and "not found" in err, argv
    code, out, err = run("comment-delete", "2", str(cid), "--json")
    assert code == 1 and _json(out)["error"]["code"] == "not_found"
    code, out, _ = run("show", "1", "--json")
    assert [(c["id"], c["body"]) for c in _json(out)["comments"]] == [(cid, "keep me")]
    code, out, _ = run("show", "2", "--json")
    assert _json(out)["comments"] == []


def test_add_every_seven_weeks_on_saturday_and_roll_it(run: Runner) -> None:
    """#229 over both backends: the flag, the label, and a completion 7 weeks on."""
    code, out, _ = run("add", "Treat clothes against moths", "--due", "2099-09-05",
                       "--recurrence", "weekly", "--recurrence-anchor", "sat", "--recurrence-interval", "7")
    assert code == 0
    assert out.strip() == "added #1  Treat clothes against moths  (due 2099-09-05, every 7 weeks on Saturday)"
    code, out, _ = run("done", "1")
    assert code == 0
    assert out.strip() == "#1 done — recurring every 7 weeks on Saturday, next due 2099-10-24"
    code, out, _ = run("show", "1", "--json")
    assert _json(out)["recurrence_interval"] == 7
    code, _, err = run("add", "Bad", "--recurrence", "daily", "--recurrence-interval", "0")
    assert code != 0 and "interval" in err


def test_natural_dates_and_clear(run: Runner) -> None:
    today = date.today()
    code, out, _ = run("add", "Soon", "--due", "tomorrow", "--json")
    assert code == 0 and _json(out)["due"] == (today + timedelta(days=1)).isoformat()
    code, out, _ = run("add", "Later", "--due", "in 2 weeks", "--json")
    assert _json(out)["due"] == (today + timedelta(days=14)).isoformat()
    code, out, _ = run("due", "1", "none", "--json")
    assert code == 0 and _json(out)["due"] is None
    code, out, err = run("due", "1", "someday")
    assert code == 1 and "cannot parse date" in err
    code, out, _ = run("due", "1", "someday", "--json")
    assert code == 1 and _json(out)["error"]["code"] == "bad_date"


def test_starts_and_deferred_over_both_backends(run: Runner) -> None:
    """#87 CLI parity: `--starts`, `tasks starts N`, `tasks ls --deferred` —
    identical `--json` whether the app answers or the DB is opened directly."""
    today = date.today()
    soon = (today + timedelta(days=20)).isoformat()
    code, out, _ = run("add", "Book boiler service", "--due", "in 40 days",
                       "--starts", "in 20 days", "--json")
    assert code == 0 and _json(out)["starts"] == soon
    run("add", "Awake")

    # sleeping tasks are out of `ls` and are exactly what `--deferred` lists
    code, out, _ = run("ls", "--json")
    assert code == 0 and [t["title"] for t in _json(out)] == ["Awake"]
    code, out, _ = run("ls", "--deferred", "--json")
    assert code == 0 and [t["title"] for t in _json(out)] == ["Book boiler service"]
    code, out, _ = run("ls", "--status", "all", "--json")     # "all" means all
    assert code == 0 and len(_json(out)) == 2
    # …but `show` always finds it, and says when it starts
    code, out, _ = run("show", "1")
    assert code == 0 and f"starts {soon}" in out

    # `tasks starts` sets and clears, same vocabulary as `tasks due`
    code, out, _ = run("starts", "1", "tomorrow", "--json")
    assert code == 0 and _json(out)["starts"] == (today + timedelta(days=1)).isoformat()
    code, out, _ = run("starts", "1", "none")
    assert code == 0 and out.strip() == "#1 starts → none"
    code, out, _ = run("ls", "--json")
    assert {t["title"] for t in _json(out)} == {"Awake", "Book boiler service"}
    code, out, err = run("starts", "1", "someday", "--json")
    assert code == 1 and _json(out)["error"]["code"] == "bad_date"


def test_block_unblock_and_ls_blocked_over_both_backends(run: Runner) -> None:
    """#100 CLI parity: `tasks block --on`, `tasks unblock`, `tasks ls --blocked`
    — a cycle is a CLI error, and `show` names the blocker."""
    run("add", "X")
    run("add", "Y")
    code, out, _ = run("block", "1", "--on", "1", "--json")
    assert code == 1 and _json(out)["error"]["code"] == "cycle"
    code, out, _ = run("block", "1", "--on", "2", "--json")
    assert code == 0
    t = _json(out)
    assert t["blocked"] is True and t["blocker_count"] == 1

    code, out, _ = run("ls", "--json")
    assert code == 0 and [t["title"] for t in _json(out)] == ["Y"]         # X hidden while blocked
    code, out, _ = run("ls", "--blocked", "--json")
    assert code == 0 and [t["title"] for t in _json(out)] == ["X"]
    code, out, _ = run("show", "1")
    assert code == 0 and "blocked by: #2 Y" in out

    code, out, _ = run("block", "2", "--on", "1", "--json")
    assert code == 1 and _json(out)["error"]["code"] == "cycle"

    code, out, _ = run("unblock", "1", "2", "--json")
    assert code == 0 and _json(out)["blocked"] is False
    code, out, _ = run("ls", "--json")
    assert code == 0 and {t["title"] for t in _json(out)} == {"X", "Y"}


def test_owner_over_both_backends(run: Runner) -> None:
    """#476 CLI parity: `add --owner`, `ls --owner`, `set --owner` — the same
    effective owner in `--json` either way (a NULL one is the install owner's)."""
    code, out, _ = run("add", "Mine", "--json")
    assert code == 0 and _json(out)["owner"] == "p1"
    code, out, _ = run("add", "Theirs", "--owner", "p2", "--json")
    assert code == 0 and _json(out)["owner"] == "p2"
    code, out, _ = run("ls", "--owner", "p1", "--json")
    assert code == 0 and [t["title"] for t in _json(out)] == ["Mine"]
    code, out, _ = run("ls", "--owner", "p1,p2", "--json")
    assert code == 0 and len(_json(out)) == 2
    code, out, _ = run("set", "1", "--owner", "p2", "--json")
    assert code == 0 and _json(out)["owner"] == "p2"
    code, out, _ = run("ls", "--owner", "p2", "--json")
    assert code == 0 and {t["title"] for t in _json(out)} == {"Mine", "Theirs"}
    code, out, _ = run("set", "1", "--owner", "nobody", "--json")
    assert code == 1 and _json(out)["error"]["code"] == "validation_error"


def test_ls_updated_before_over_both_backends(run: Runner) -> None:
    """#101 CLI parity: `--updated-before` takes a date or `Nd` (= N days ago,
    resolved CLI-side so the wire only ever sees a plain date)."""
    run("add", "Fresh")
    code, out, _ = run("ls", "--updated-before", "30d", "--json")
    assert code == 0 and _json(out) == []                  # touched today: never stale
    code, out, _ = run("ls", "--updated-before", "tomorrow", "--json")
    assert code == 0 and [t["title"] for t in _json(out)] == ["Fresh"]
    code, _, err = run("ls", "--updated-before", "someday")
    assert code == 1 and "cannot parse date" in err


def test_updated_before_and_journal_windows_follow_the_pinned_clock(run: Runner) -> None:
    """The look-back windows are measured from `src.core.clock`, not the machine's calendar."""
    from datetime import datetime

    from src.core import clock

    pinned = datetime(2031, 3, 15, 9, 0).astimezone()
    with clock.use_clock(lambda: pinned):
        assert cli._parse_before_arg("30d") == "2031-02-13"
        code, out, _ = run("journal", "--weeks", "1", "--json")
        assert code == 0
        assert _json(out)["from"] == "2031-03-09" and _json(out)["to"] == "2031-03-15"


def test_ls_filters_done_move_search_people(run: Runner) -> None:
    run("add", "Project")
    run("add", "Child A", "--parent", "1", "--due", "today", "--priority", "high")
    run("add", "Child B", "--parent", "1", "--due", "2020-01-01")
    # relative, not a literal: the expected order below is "overdue · today ·
    # later · no due", so a hardcoded date silently changes the answer the day
    # it goes past
    run("add", "Chore", "--recurrence", "weekly", "--due", "in 3 days")
    code, out, _ = run("ls", "--json")
    assert code == 0 and [t["title"] for t in _json(out)] == ["Child B", "Child A", "Chore", "Project"]
    code, out, _ = run("ls", "--project", "1", "--json")
    assert {t["title"] for t in _json(out)} == {"Child A", "Child B"}
    code, out, _ = run("ls", "--due", "overdue", "--json")
    assert [t["title"] for t in _json(out)] == ["Child B"]
    code, out, _ = run("ls", "--due", "today")
    assert "Child A" in out and "Child B" not in out
    code, out, _ = run("done", "4")
    assert code == 0 and f"next due {(date.today() + timedelta(days=10)).isoformat()}" in out
    code, out, _ = run("done", "3")
    assert code == 0 and out.strip() == "#3 done"
    code, out, _ = run("ls", "--status", "done", "--json")
    assert [t["id"] for t in _json(out)] == [3]
    code, out, _ = run("ls", "--status", "all", "--json")
    assert len(_json(out)) == 4
    code, out, _ = run("move", "2", "--parent", "root")
    assert code == 0 and out.strip() == "#2 moved → top level"
    code, out, err = run("move", "1", "--parent", "3", "--json")   # 3 is still under 1
    assert code == 1 and _json(out)["error"]["code"] == "cycle"
    code, out, err = run("move", "1", "--parent", "3")
    assert code == 1 and "cycle" in err
    code, out, _ = run("comment", "2", "note about the archive box")
    code, out, _ = run("search", "archive")
    assert code == 0 and "#2  Child A" in out and "comment: note about the [archive] box" in out
    assert "folders: not configured" in out and "emails: not configured" in out and "issues: not configured" in out
    code, out, _ = run("search", "nxthxng", "--json", "--kind", "tasks")       # nothing matches: the closest
    assert code == 0
    groups = {g["kind"]: g for g in _json(out)["groups"]}
    assert groups["tasks"]["configured"] is True
    assert {h["match_kind"] for h in groups["tasks"]["hits"]} == {"closest"}
    assert groups["emails"]["skipped"] is True and groups["emails"]["configured"] is False
    code, out, _ = run("search", "archiv", "--kind", "tasks")           # a prefix of "archive": exact, no label
    assert code == 0 and "(similar)" not in out and "(partial)" not in out
    code, out, _ = run("search", "projekt", "--kind", "tasks")          # a typo of "Project": found, labelled weaker
    assert code == 0 and "#1  Project  (similar)" in out
    code, out, _ = run("people")
    assert code == 0 and out.strip() == "(no people)"
    code, out, err = run("add", "With person", "--person", "Nobody")
    assert code == 1 and "not found" in err
    code, out, err = run("show", "99")
    assert code == 1 and "task 99 not found" in err
    code, out, err = run("show", "99", "--json")
    assert code == 1 and _json(out)["error"]["code"] == "not_found"


def test_seeded_show_and_tree(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> None:
    path = tmp_path / "seed.db"
    monkeypatch.setenv(dbmod.DB_PATH_ENV, str(path))
    seed_db(path, PINNED_ANCHOR)
    backend = cli.LocalBackend(actor="tester")
    assert cli.main(["tree", "1"], backend=backend) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].startswith("#1  Home renovation") and lines[1].startswith("  #2  Kitchen")
    assert cli.main(["show", "3"], backend=backend) == 0
    out = capsys.readouterr().out
    assert "in: Home renovation › Kitchen" in out and "@Sam Rivera" in out and "links:" not in out
    assert cli.main(["show", "2"], backend=backend) == 0
    assert "[folder] Kitchen folder" in capsys.readouterr().out
    assert cli.main(["people", "--json"], backend=backend) == 0
    assert [p["name"] for p in json.loads(capsys.readouterr().out)] == ["Alex Chen", "Jordan Lee", "Sam Rivera"]
    assert cli.main(["add", "Ping", "--person", "sam rivera", "--json"], backend=backend) == 0
    assert json.loads(capsys.readouterr().out)["person"]["name"] == "Sam Rivera"


#: The one shape ``tasks mirror status --json`` emits, whatever the transport.
STATUS_KEYS = {"https", "remote", "auth", "mirror", "backup", "folders", "capture", "voice",
               "enrich", "ai", "archive", "calendar", "opener", "placeholders", "author"}


def test_status_json_shape_is_identical_on_both_backends(run: Runner) -> None:
    """CLAUDE.md: "both backends return the API's shapes so ``--json`` is identical
    either way" — this runs under both fixture params, so a key the local path
    drops (or the HTTP path grows) fails on one of the two."""
    code, out, _ = run("mirror", "status", "--json")
    assert code == 0
    st = _json(out)
    assert set(st) == STATUS_KEYS
    assert set(st["auth"]) == {"enabled", "password", "client"}
    assert set(st["opener"]) >= {"install", "uninstall", "env_template", "installed_here", "mode"}


def test_local_status_reports_request_only_facts_as_unknown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Offline, ``https`` / ``auth.client`` describe a request that does not exist.
    They must say so explicitly — not be omitted, and not be folded into ``False``
    (which would assert plain HTTP, a fact this process never established)."""
    monkeypatch.setenv(dbmod.DB_PATH_ENV, str(tmp_path / "t.db"))
    dbmod.init_db()
    st = cli.LocalBackend(actor="tester").status()

    assert set(st) == STATUS_KEYS
    assert st["https"] == cli.UNKNOWN and st["https"] is not False
    assert st["auth"]["client"] == cli.UNKNOWN
    # the bind belongs to a running process; offline there is none to ask, and "no restart needed" is not known either
    assert st["remote"] == {"state": cli.UNKNOWN, "hint": "", "restart_needed": None}
    # everything else is a property of the install, so it is answered for real
    assert st["auth"]["enabled"] is False and st["auth"]["password"] is False
    assert isinstance(st["placeholders"], dict)
    assert st["opener"]["install"] and st["opener"]["base_url_token"] == "<base-url>"


def test_no_command_prints_help(capsys: pytest.CaptureFixture) -> None:
    assert cli.main([]) == 2
    assert "usage: tasks" in capsys.readouterr().out


def test_server_probe_false_on_closed_port() -> None:
    assert cli.server_answers("http://127.0.0.1:9", timeout=0.3) is False


def test_pick_backend_falls_back_to_local_when_app_is_down(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.web import certs

    monkeypatch.setenv(dbmod.DB_PATH_ENV, str(tmp_path / "t.db"))
    monkeypatch.delenv(cli.SERVER_ENV, raising=False)
    # the scheme asserted below is the no-cert one (#365): the checkout's own
    # webapp/certificates/ is real state this test must not read — a live
    # install holds the pair, a fresh clone or worktree does not. The https
    # leg is the sibling test (#259) further down.
    monkeypatch.setattr(certs, "cert_paths", lambda project_root=None: None)
    monkeypatch.setattr(cli, "server_answers", lambda base, timeout=0.0: False)
    args = cli.build_parser().parse_args(["ls"])
    assert isinstance(cli.pick_backend(args), cli.LocalBackend)
    # an explicit --server that does not answer is an error, not a silent fallback
    args = cli.build_parser().parse_args(["--server", "http://127.0.0.1:1", "ls"])
    with pytest.raises(cli.CliError):
        cli.pick_backend(args)
    # and when it answers, HTTP wins
    monkeypatch.setattr(cli, "server_answers", lambda base, timeout=0.0: True)
    args = cli.build_parser().parse_args(["ls"])
    be = cli.pick_backend(args)
    assert isinstance(be, cli.HttpBackend) and be.base.startswith("http://127.0.0.1:")


def test_journal_over_both_backends(run: Runner) -> None:
    """#102 CLI parity: `tasks journal` groups what closed by local day,
    newest first, through either backend; `--weeks` widens the window; the
    `--json` shape is the same both ways."""
    run("add", "Ship the thing")
    run("add", "Still open")
    run("done", "1")
    today = date.today()
    code, out, _ = run("journal", "--json")
    assert code == 0
    j = _json(out)
    assert (j["from"], j["to"], j["count"]) == ((today - timedelta(days=6)).isoformat(), today.isoformat(), 1)
    assert [d["day"] for d in j["days"]] == [today.isoformat()] and j["days"][0]["count"] == 1
    assert [t["title"] for t in j["days"][0]["items"]] == ["Ship the thing"]
    code, out, _ = run("journal")
    assert code == 0 and "1 done" in out and "[x] #1  Ship the thing" in out and "Still open" not in out
    code, out, _ = run("journal", "--weeks", "3", "--json")
    assert code == 0 and _json(out)["from"] == (today - timedelta(days=20)).isoformat()


def test_rm_over_both_backends(run: Runner, monkeypatch: pytest.MonkeyPatch) -> None:
    """#121: `tasks rm N` names what goes (the subtree count) on stderr and
    asks; a refusal is a clean error so a script that forgot --yes fails
    loud; `delete` is the alias; --yes is silent; an unknown id is exit 1."""
    run("add", "Kitchen")                        # 1
    run("add", "Quotes", "--parent", "1")        # 2
    run("add", "Loose end")                      # 3
    monkeypatch.setattr("sys.stdin", io.StringIO("n\n"))
    code, out, err = run("rm", "1", "--json")
    assert code == 1 and _json(out)["error"]["code"] == "cancelled"
    assert "Kitchen" in err and "1 child task" in err and "[y/N]" in err
    assert run("show", "1", "--json")[0] == 0     # nothing happened
    monkeypatch.setattr("sys.stdin", io.StringIO("y\n"))
    code, out, err = run("delete", "1", "--json")
    assert code == 0 and _json(out) == {"id": 1, "deleted": 2}
    assert run("show", "2", "--json")[0] == 1     # the child went with it
    code, out, err = run("rm", "3", "--yes")
    assert (code, out.strip()) == (0, "#3 deleted")
    assert "delete?" not in err and "[y/N]" not in err      # --yes: no dialogue
    code, out, _ = run("rm", "3", "--yes", "--json")
    assert code == 1 and _json(out)["error"]["code"] == "not_found"


def test_capture_status_over_both_backends(run: Runner) -> None:
    """#98 — the poller's state reaches `tasks mirror status` identically
    whether the app answers or the DB is opened directly, and an off poller
    always says why."""
    code, out, _ = run("mirror", "status", "--json")
    assert code == 0
    c = _json(out)["capture"]
    assert set(c) == {"enabled", "reason", "source", "poll_minutes", "last_run",
                      "last_result", "last_error", "next_run", "running"}
    assert c["enabled"] is False and c["reason"] == "search.folder_explorer_url not configured"

    code, out, _ = run("mirror", "status")
    assert code == 0
    assert "capture  not configured — search.folder_explorer_url not configured" in out


def test_voice_status_over_both_backends(run: Runner) -> None:
    """#92 — whether the whisper endpoint answers is a property of this PC, so
    the offline backend can establish it for real (unlike `https` /
    `auth.client`, which describe a live request) and must report the same
    shape the API does."""
    code, out, _ = run("mirror", "status", "--json")
    assert code == 0
    v = _json(out)["voice"]
    assert set(v) == {"enabled", "reason", "url", "source", "serving", "partial_interval_seconds", "checked_at"}
    assert v["enabled"] is False and v["reason"] == "voice.transcribe_url is not an http(s) URL: none"

    code, out, _ = run("mirror", "status")
    assert code == 0
    assert "voice    off — voice.transcribe_url is not an http(s) URL: none" in out


def test_cli_add_starts_in_to_do_and_can_still_say_inbox(run: Runner) -> None:
    """The terminal and the UI agree on what "no status given" means (#148).

    ``tasks add`` had no ``--status`` before this, so the create default was
    the CLI's *only* status — flipping that default to To Do would otherwise
    have left the terminal with no way to file something for later triage.
    """
    code, out, _ = run("add", "Renew passport", "--json")
    assert code == 0 and _json(out)["status"] == "todo"

    code, out, _ = run("add", "Read this later", "--status", "inbox", "--json")
    assert code == 0 and _json(out)["status"] == "inbox"

    # The line only names the status when it is not the default, so the common
    # case stays a sentence about the task.
    code, out, _ = run("add", "Plain one")
    assert code == 0 and "todo" not in out
    code, out, _ = run("add", "Triage one", "--status", "inbox")
    assert code == 0 and "inbox" in out


def test_folder_links_and_set_over_both_backends(run: Runner) -> None:
    """#257: an agent attaches the conversation and the folder, and edits fields, from the CLI."""
    session = "https://claude.ai/code/session_01TestOnlyAgentLink"
    code, out, _ = run("add", "Call the clinic", "--folder", "{onedrive}/health/records",
                       "--link", session, "--link-label", "health: results", "--json")
    assert code == 0
    t = _json(out)
    assert t["folder_ref"] == "{onedrive}/health/records"
    assert [(lk["kind"], lk["label"], lk["url"]) for lk in t["links"]] == [("ai", "health: results", session)]

    code, out, _ = run("link", str(t["id"]), "https://chatgpt.com/c/abc", "--json")
    assert code == 0 and _json(out)["kind"] == "ai"
    code, out, _ = run("link", str(t["id"]), "https://example.com/doc")
    assert code == 0 and out.strip() == f"#{t['id']} linked [web] https://example.com/doc"
    code, out, _ = run("link", str(t["id"]), "https://example.com/x", "--kind", "folder", "--json")
    assert _json(out)["kind"] == "folder"

    code, out, _ = run("set", str(t["id"]), "--status", "standby", "--title", "Call the clinic back",
                       "--desc", "ask for the report", "--priority", "high", "--json")
    assert code == 0
    t2 = _json(out)
    assert (t2["status"], t2["title"], t2["description"], t2["priority"]) == (
        "standby", "Call the clinic back", "ask for the report", "high")
    acts = _json(run("show", str(t["id"]), "--json")[1])["activity"]
    fields = [a["field"] for a in acts]
    for f in ("status", "title", "description", "priority"):
        assert fields.count(f) == 1, (f, fields)
    assert {a["actor"] for a in acts if a["field"] in ("status", "title")} == {"tester"}

    code, out, _ = run("set", str(t["id"]), "--folder", "none", "--json")
    assert code == 0 and _json(out)["folder_ref"] is None


def test_set_and_link_refuse_bad_input(run: Runner) -> None:
    run("add", "Thing")
    code, _, err = run("set", "1")
    assert code != 0 and "at least one" in err
    code, _, err = run("add", "Other", "--link-label", "orphan")
    assert code != 0 and "--link" in err
    code, _, err = run("link", "99", "https://example.com")
    assert code != 0
    with pytest.raises(SystemExit):
        run("link", "1", "https://example.com", "--kind", "carrier-pigeon")


def test_plan_is_no_longer_a_command(run: Runner) -> None:
    """#369: ``tasks plan`` went with the My plan feature."""
    with pytest.raises(SystemExit):
        run("plan")
    with pytest.raises(SystemExit):
        run("plan", "ls")


def test_folder_absolute_path_folds_onto_placeholders(run: Runner, monkeypatch: pytest.MonkeyPatch) -> None:
    """#257: an absolute --folder is stored as the portable ref, like the drawer's paste."""
    import dataclasses

    real = cli.load_config()
    monkeypatch.setattr(cli, "load_config", lambda: dataclasses.replace(real, placeholders={"onedrive": "D:/Cloud"}))
    code, out, _ = run("add", "Scan the invoice", "--folder", r"D:\Cloud\house\boiler", "--json")
    assert code == 0 and _json(out)["folder_ref"] == "{onedrive}/house/boiler"
    code, out, _ = run("set", str(_json(out)["id"]), "--folder", "E:/elsewhere/x", "--json")
    assert _json(out)["folder_ref"] == "E:/elsewhere/x"


def test_pick_backend_prefers_https_on_loopback_when_a_cert_is_served(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#259: the tray serves HTTPS whenever the cert pair exists, so the default
    probe must try https://127.0.0.1 first — a plain-HTTP-only probe made every
    command on a real install fall back to the database."""
    from src.web import certs

    monkeypatch.setenv(dbmod.DB_PATH_ENV, str(tmp_path / "t.db"))
    monkeypatch.delenv(cli.SERVER_ENV, raising=False)
    monkeypatch.setattr(certs, "cert_paths", lambda project_root=None: (Path("c"), Path("k")))
    monkeypatch.setattr(cli, "server_answers", lambda base, timeout=0.0: base.startswith("https://"))
    be = cli.pick_backend(cli.build_parser().parse_args(["ls"]))
    assert isinstance(be, cli.HttpBackend) and be.base.startswith("https://127.0.0.1:")
    # no cert → plain HTTP, as before
    monkeypatch.setattr(certs, "cert_paths", lambda project_root=None: None)
    monkeypatch.setattr(cli, "server_answers", lambda base, timeout=0.0: base.startswith("http://"))
    be = cli.pick_backend(cli.build_parser().parse_args(["ls"]))
    assert isinstance(be, cli.HttpBackend) and be.base.startswith("http://127.0.0.1:")


def test_https_loopback_probe_and_calls_accept_a_cert_for_another_name(tmp_path: Path) -> None:
    """#259: the served leaf names the tailnet host, not 127.0.0.1 — loopback
    (already the owner, src/web/auth.py) is reached without the hostname check,
    both by the probe and by the HTTP backend's calls."""
    import datetime as dt
    import http.server
    import ssl
    import threading

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "box.example.ts.net")])
    now = dt.datetime.now(dt.UTC)
    cert = (
        x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
        .serial_number(1).not_valid_before(now - dt.timedelta(days=1)).not_valid_after(now + dt.timedelta(days=1))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName("box.example.ts.net")]), critical=False)
        .sign(key, hashes.SHA256())
    )
    cert_file, key_file = tmp_path / "cert.pem", tmp_path / "key.pem"
    cert_file.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_file.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                           serialization.NoEncryption()))

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 — http.server's hook name
            body = b'{"items": []}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: Any) -> None:
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(cert_file, key_file)
    server.socket = ctx.wrap_socket(server.socket, server_side=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        base = f"https://127.0.0.1:{server.server_address[1]}"
        assert cli.server_answers(base, timeout=3) is True
        assert cli.HttpBackend(base).ls() == []
    finally:
        server.shutdown()
        server.server_close()
