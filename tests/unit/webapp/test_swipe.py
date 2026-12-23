"""``swipe.js`` — when a touch on a task row becomes a swipe or a long-press (#311, #1133).

The gesture's rules are the part a desktop browser cannot walk honestly —
slop, direction lock, threshold, flick, the iOS edge zone — so the pure
classifier at the top of the module is held to them here, under node. The DOM
binding below it is walked by story 07 with synthetic touch pointers; the real
feel is the owner's iPhone checklist.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.fixtures.node_js import CALL_RUNNER, call_js, requires_node

MODULE = Path(__file__).resolve().parents[3] / "app" / "webapp" / "static" / "js" / "rows" / "swipe.js"

pytestmark = requires_node


def _call_js(calls: list[tuple[str, list]]) -> list:
    return call_js(MODULE, CALL_RUNNER, calls)


def test_a_touch_in_the_edge_zone_is_never_tracked() -> None:
    """The outer 20px of either side belong to iOS's edge-back / edge-forward."""
    got = _call_js([("startAllowed", [x, 390]) for x in (0, 19, 20, 200, 370, 371, 390)])
    assert got == [False, False, True, True, True, False, False]


def test_nothing_happens_inside_the_slop_then_the_direction_locks() -> None:
    got = _call_js([
        ("lockDirection", [6, 6]),       # under 10px of travel
        ("lockDirection", [9, 0]),
        ("lockDirection", [12, 2]),      # clearly sideways
        ("lockDirection", [-30, 10]),
        ("lockDirection", [15, 10]),     # 1.5 ratio exactly: not more, so the scroll's
        ("lockDirection", [3, 40]),      # a scroll
    ])
    assert got == ["pending", "pending", "x", "x", "y", "y"]


def test_a_hold_is_500ms_inside_the_slop_and_a_move_cancels_it() -> None:
    got = _call_js([
        ("holdVerdict", [499, 0, 0]),    # not long enough yet
        ("holdVerdict", [500, 0, 0]),
        ("holdVerdict", [500, 6, 6]),    # jitter under 10px of travel
        ("holdVerdict", [500, 0, 10]),   # a scroll
        ("holdVerdict", [100, -12, 0]),  # a swipe, cancelled before the time is up
        ("holdVerdict", [900, 8, 8]),    # past the slop on the diagonal
    ])
    assert got == ["waiting", "held", "held", "cancelled", "cancelled", "cancelled"]


def test_the_commit_distance_is_96px_or_35_percent_of_the_row() -> None:
    got = _call_js([("commitDistance", [w]) for w in (200, 274, 390, 1024)])
    assert got == [96, 96, pytest.approx(136.5), pytest.approx(358.4)]


def test_a_release_commits_past_the_distance_or_on_a_flick() -> None:
    got = _call_js([
        ("releaseSide", [140, 390, 0]),       # past 136.5 → right
        ("releaseSide", [-140, 390, 0]),      # → left
        ("releaseSide", [120, 390, 0.2]),     # short and slow → back
        ("releaseSide", [60, 390, 0.8]),      # a flick that travelled 48+ → right
        ("releaseSide", [40, 390, 0.9]),      # a flick under 48px → back
        ("releaseSide", [60, 390, -0.8]),     # flicked the other way → back
        ("releaseSide", [0, 390, 0]),
    ])
    assert got == ["right", "left", None, "right", None, None, None]


def test_armed_is_the_distance_alone() -> None:
    """The reveal arms on distance; a flick commits without ever having armed."""
    got = _call_js([("isArmed", [135, 390]), ("isArmed", [137, 390]), ("isArmed", [-137, 390])])
    assert got == [False, True, True]
