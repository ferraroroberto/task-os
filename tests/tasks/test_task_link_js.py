"""``js/tasks/link.js::taskLink``: the clean link the row menu's Copy link puts on the clipboard.

Hand-kept JS the unit tier loads under node. The link is the page's origin and
path plus the task's id, so a filter in the address bar never rides along.
"""

from __future__ import annotations

from pathlib import Path

from tests.fixtures.node_js import CALL_RUNNER, call_js, requires_node

MODULE = Path(__file__).resolve().parents[2] / "app" / "webapp" / "static" / "js" / "tasks" / "link.js"

pytestmark = requires_node


def _link(origin: str, task_id: object) -> str:
    # the page the link was copied from carried a filter and another hash
    loc = {"origin": origin, "pathname": "/", "search": "?status=done&sort=title", "hash": "#settings"}
    return call_js(MODULE, CALL_RUNNER, [["taskLink", [loc, task_id]]])[0]


def test_the_link_is_origin_path_and_the_task_id_only() -> None:
    assert _link("https://host.example:8448", 42) == "https://host.example:8448/#task/42"


def test_a_filter_or_another_hash_in_the_address_bar_is_not_carried() -> None:
    link = _link("http://127.0.0.1:8448", 7)
    assert link == "http://127.0.0.1:8448/#task/7"
    assert "?" not in link and "settings" not in link


def test_the_id_is_always_a_plain_number() -> None:
    assert _link("http://127.0.0.1:8448", "12") == "http://127.0.0.1:8448/#task/12"


def _is_task_link(hash_: str, search: str) -> bool:
    return call_js(MODULE, CALL_RUNNER, [["isTaskLink", [{"hash": hash_, "search": search}]]])[0]


def test_only_a_bare_task_hash_with_no_query_is_a_task_link() -> None:
    assert _is_task_link("#task/42", "") is True
    assert _is_task_link("#task/42", "?status=done") is False   # someone's filtered view with a task open
    assert _is_task_link("#journal/task/42", "") is False
    assert _is_task_link("#task/abc", "") is False
    assert _is_task_link("", "") is False
