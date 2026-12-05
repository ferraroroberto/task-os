"""The summary's priority claims are held against the digest's own data.

A claim tied to a task the data does not call high is relabelled; a true claim,
advice, and a claim that names no task are left as the model wrote them.
Titles are made up.
"""

from __future__ import annotations

import logging

import pytest

from src.ai.priority_claims import check_priority_claims


def _row(tid: int, title: str, priority: str, **more: str) -> dict:
    return {"id": tid, "title": title, "priority": priority, **more}


DATA = {
    "tasks": {
        "state": "ok",
        "closed": [_row(1, "Pay the water bill", "high")],
        "added": [
            _row(2, "Mend the gate", "medium"),
            _row(3, "Sort the photo boxes", "none"),
            _row(4, "Oil the bike chain", "low"),
            _row(5, "Plan the herb bed", "medium"),
        ],
    },
    # high when the period was planned, lowered since
    "plan": {"state": "ok", "planned": 1, "untouched": [
        _row(6, "Book the boiler service", "high", priority_now="low"),
    ]},
}


@pytest.mark.parametrize(("said", "shown"), [
    ("Mend the gate (high priority) slipped.", "Mend the gate (medium priority) slipped."),
    ("Mend the gate (high) slipped.", "Mend the gate (medium) slipped."),
    ("Mend the gate [priority: high; status: todo].", "Mend the gate [priority: medium; status: todo]."),
    ("**Mend the gate** (top priority, untouched).", "**Mend the gate** (medium priority, untouched)."),
    ("Mend the gate was a high priority.", "Mend the gate was a medium priority."),
    ("Mend the gate remains urgent.", "Mend the gate remains medium-priority."),
    ("Mend the gate, a high-priority task, slipped.", "Mend the gate, a medium-priority task, slipped."),
    ("The high-priority task Mend the gate slipped.", "The medium-priority task Mend the gate slipped."),
    ("The urgent item Oil the bike chain waits.", "The low-priority item Oil the bike chain waits."),
    ("High priority: Mend the gate.", "Medium priority: Mend the gate."),
    ("Review high-priority tasks, specifically Mend the gate.", "Review medium-priority tasks, specifically Mend the gate."),
    ("Sort the photo boxes is an urgent task.", "Sort the photo boxes is an unset-priority task."),
    ("Mend the gate — high priority.", "Mend the gate — medium priority."),
    (
        "High-priority tasks, such as Mend the gate and Plan the herb bed, slipped.",
        "Medium-priority tasks, such as Mend the gate and Plan the herb bed, slipped.",
    ),
    (
        "Mend the gate and Plan the herb bed are high priority.",
        "Mend the gate and Plan the herb bed are medium priority.",
    ),
    # only the wrong one of a mixed group is named beside it
    (
        "High-priority tasks like Pay the water bill and Mend the gate moved.",
        "High-priority tasks like Pay the water bill and Mend the gate (Mend the gate is medium priority) moved.",
    ),
    (
        "Pay the water bill and Sort the photo boxes (both high priority) moved.",
        "Pay the water bill and Sort the photo boxes (both high priority) (Sort the photo boxes has no priority) moved.",
    ),
])
def test_a_wrong_claim_is_corrected(said: str, shown: str) -> None:
    assert check_priority_claims(said, DATA) == shown


@pytest.mark.parametrize("said", [
    "Pay the water bill (high) was finished.",
    "The high priority item Pay the water bill and medium priority task Mend the gate moved.",
    "Pay the water bill is high priority and Mend the gate is not.",
    # high when it was planned
    "Book the boiler service, a high-priority task, was untouched.",
    # the claim is about another task in the same sentence
    "After Mend the gate you left the high-priority work alone.",
    "Mend the gate and Pay the water bill is high priority.",
    "Mend the gate, the high-priority task Pay the water bill and more moved.",
    "Mend the gate is not high priority.",
    # advice, not a claim about the data
    "Make Mend the gate a top priority.",
    "Mend the gate should be high priority next period.",
    "Ensure Mend the gate and Plan the herb bed remain high priority.",
    "Top priority: Mend the gate.",
    "Mend the gate (medium) and Oil the bike chain (low) waited.",
])
def test_a_correct_claim_or_advice_is_left_as_written(said: str) -> None:
    assert check_priority_claims(said, DATA) == said


def test_a_claim_naming_no_known_task_is_kept_and_logged_unchecked(caplog) -> None:
    said = "1. Fine.\n2. Fix the roof (high priority) slipped.\n3. Keep high-priority work from moving."
    caplog.set_level(logging.INFO)
    assert check_priority_claims(said, DATA) == said
    assert "2 priority claim(s) unchecked, no task title tied to them (line(s) 2, 3)" in caplog.text
    assert "corrected" not in caplog.text


def test_a_digest_with_no_task_lines_changes_nothing() -> None:
    assert check_priority_claims("Mend the gate (high).", {"mail": {"state": "ok", "rows": []}}) == "Mend the gate (high)."
