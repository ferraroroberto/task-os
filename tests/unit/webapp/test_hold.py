"""``hold.js`` — when a touch on a task row is a long-press (#1133).

The swipe's own rules are tested in the scaffold that owns the shared
action-row; this holds the one gesture rule the app still keeps, under node.
"""

from __future__ import annotations

from pathlib import Path

from tests.fixtures.node_js import CALL_RUNNER, call_js, requires_node

MODULE = Path(__file__).resolve().parents[3] / "app" / "webapp" / "static" / "js" / "rows" / "hold.js"

pytestmark = requires_node


def test_a_hold_is_500ms_inside_the_dead_zone_and_a_move_cancels_it() -> None:
    got = call_js(MODULE, CALL_RUNNER, [
        ("holdVerdict", [499, 0, 0]),    # not long enough yet
        ("holdVerdict", [500, 0, 0]),
        ("holdVerdict", [500, 6, 6]),    # jitter under the swipe's 8px dead zone
        ("holdVerdict", [500, 0, 8]),    # a scroll
        ("holdVerdict", [100, -12, 0]),  # a swipe, cancelled before the time is up
    ])
    assert got == ["waiting", "held", "held", "cancelled", "cancelled"]
