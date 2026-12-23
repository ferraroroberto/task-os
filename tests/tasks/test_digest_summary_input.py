"""What the summary model reads and how its answer is drawn.

Every task line carries its own priority and status, so the model never infers
them from the section a task sits in; the prompt asks for the numbered answers
and nothing else; a divider in the answer is drawn as one.
"""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path

from src import tasks_repo as repo
from src.settings import digest as sections
from src.tasks.digest import digest, prompt
from tests.fixtures.node_js import CALL_RUNNER, call_js, requires_node
from tests.tasks._support import _at

FORMAT_JS = Path(__file__).resolve().parents[2] / "app" / "webapp" / "static" / "js" / "shared" / "format.js"

WINDOW = {"day_from": "2026-08-17", "day_to": "2026-08-23"}

#: title → (priority, status) as the window leaves each task
EXPECTED = {
    "Pay the invoice": ("high", "done"),
    "Draft the report": ("medium", "todo"),
    "Call the bank": ("low", "standby"),
    "Fix the fence": ("none", "todo"),
    "Build a bird box": ("low", "todo"),
}

_LABEL = re.compile(r"\[priority: ([^;\]]+); status: ([^\]]+)\]")


def _mixed_week(conn: sqlite3.Connection) -> None:
    ids = {}
    with _at(2026, 8, 10, 8):
        for title, priority, due in (
            ("Pay the invoice", "high", "2026-08-19"),
            ("Draft the report", "medium", "2026-08-20"),
            ("Call the bank", "low", "2026-08-21"),
            ("Fix the fence", "none", "2026-08-22"),
        ):
            ids[title] = repo.create_task(conn, title=title, actor="me", priority=priority, due=due)["id"]
    with _at(2026, 8, 18):
        repo.set_status(conn, ids["Pay the invoice"], "done", actor="me")
        repo.update_task(conn, ids["Draft the report"], actor="me", due="2026-08-27")
        repo.set_status(conn, ids["Call the bank"], "standby", actor="me")
        repo.add_comment(conn, ids["Fix the fence"], "ordered the posts", author="me")
        repo.create_task(conn, title="Build a bird box", actor="me", priority="low")


def test_every_task_line_carries_the_tasks_own_priority_and_status(conn: sqlite3.Connection) -> None:
    _mixed_week(conn)
    markdown = digest(conn, ["me"], **WINDOW)["markdown"]
    lines = [line for line in markdown.splitlines() if any(title in line for title in EXPECTED)]
    # closed, added, commented, re-dated, planned and tangent lines are all there
    assert len(lines) >= 8
    for line in lines:
        title = next(t for t in EXPECTED if t in line)
        assert _LABEL.findall(line) == [EXPECTED[title]], line


def test_a_planned_line_keeps_the_priority_it_was_planned_with(conn: sqlite3.Connection) -> None:
    with _at(2026, 8, 10, 8):
        tid = repo.create_task(conn, title="Fix the fence", actor="me", priority="high")["id"]
    with _at(2026, 8, 18):
        repo.update_task(conn, tid, actor="me", priority="low")
    markdown = digest(conn, ["me"], **WINDOW)["markdown"]
    plan = markdown.split("## Plan vs reality")[1].split("Tangents")[0]
    assert "- Fix the fence [priority: high; status: todo] (now priority: low)" in plan


def test_each_plan_heading_states_how_many_are_high_priority(conn: sqlite3.Connection) -> None:
    _mixed_week(conn)
    markdown = digest(conn, ["me"], **WINDOW)["markdown"]
    for heading in (
        "### Done (1; high priority: 1)", "### Moved to a new date (1; high priority: 0)",
        "### Worked on, still open (2; high priority: 0)", "### Untouched (0)",
    ):
        assert heading in markdown


def test_the_prompt_asks_for_the_numbered_answers_and_nothing_else() -> None:
    every = [None, {"energy"}, {"mail"}, {"plan"}, {"tangents"}, *({s.key} for s in sections.SECTIONS)]
    for on in every:
        text = prompt(on)
        assert "Start directly with the answer to question 1" in text
        assert "no introduction, coaching note, closing remark or comment about your answer" in text
        assert "neutral" in text
        assert "coach would" not in text
    assert "never infer them from the section" in prompt()


@requires_node
def test_a_divider_line_is_drawn_as_a_divider() -> None:
    dividers = ["***", "---", "___", "* * *", "- - -"]
    out = call_js(FORMAT_JS, CALL_RUNNER, [["renderMarkdown", [f"Above\n{d}\nBelow"]] for d in dividers])
    assert out == ["<p>Above</p><hr><p>Below</p>"] * len(dividers)
    (listed, bold, code) = call_js(FORMAT_JS, CALL_RUNNER, [
        ["renderMarkdown", ["* one\n* two"]], ["renderMarkdown", ["***x***"]], ["renderMarkdown", ["```\n---\n```"]],
    ])
    assert listed == "<ul><li>one</li><li>two</li></ul>"
    assert "<hr>" not in bold and "<hr>" not in code


@requires_node
def test_a_numbered_list_keeps_counting_across_blank_lines() -> None:
    cases = [
        "1. First.\n\n2. Second.",
        "1. First.\n\n\n2. Second.\n3. Third.",
        "1. First.\n\n2. Second.\n\nA paragraph.",
        "1. First.\n\n## Heading\n\n2. Again.",
        "1. First.\n\n- bullet\n\n- bullet",
        "- one\n\n- two",
    ]
    out = call_js(FORMAT_JS, CALL_RUNNER, [["renderMarkdown", [c]] for c in cases])
    assert out == [
        "<ol><li>First.</li><li>Second.</li></ol>",
        "<ol><li>First.</li><li>Second.</li><li>Third.</li></ol>",
        "<ol><li>First.</li><li>Second.</li></ol><p>A paragraph.</p>",
        "<ol><li>First.</li></ol><h4>Heading</h4><ol><li>Again.</li></ol>",
        "<ol><li>First.</li></ol><ul><li>bullet</li></ul><ul><li>bullet</li></ul>",
        "<ul><li>one</li></ul><ul><li>two</li></ul>",
    ]
