"""A plan names exact targets, is stable, and is never widened; a recheck reports each target's own state."""

from __future__ import annotations

import json
from types import SimpleNamespace

from src.disk_cleanup.plan import build_plan, recheck
from src.disk_cleanup.render import render_plan, render_recheck
from src.disk_cleanup.report import build_report
from src.disk_cleanup.source import DiskSource

from . import _fakes as fx


def _report():
    return build_report(DiskSource(fx.FakeClient(), clock=lambda: fx.NOW), "C:", max_scan_age_hours=24,
                        disk_usage=fx.usage(), clock=lambda: fx.NOW)


def _stat(size: int, mtime: float):
    return lambda _p: SimpleNamespace(st_size=size, st_mtime=mtime)


def _plan():
    return build_plan(_report(), ["copilot-session-backup"])


def _only_target(plan) -> dict:
    (section,) = plan["sections"]
    (entry,) = section["targets"]
    return entry


def test_a_plan_lists_the_exact_target_with_its_recheck_key_and_asks_for_a_second_confirmation() -> None:
    plan = _plan()
    (section,) = plan["sections"]
    entry = _only_target(plan)
    assert entry["target"].endswith("run-1\\session.db.bak") and not entry["target"].endswith("session.db")
    assert entry["recheck"] == {"size": 7 * fx.GB, "mtime": fx.NOW - 10 * fx.DAY}
    assert (entry["risk"], entry["age_days"]) == ("review", 10.0)
    assert section["reconfirm"] and section["expected_disk"] == 7 * fx.GB
    assert "not an approval" in plan["approval"] and plan["free_before"] == 40 * fx.GB


def test_session_db_and_online_only_never_enter_a_plan_even_when_named_exactly() -> None:
    report = _report()
    session = next(c["target"] for c in report["candidates"] if c["target"].endswith("run-1\\session.db"))
    cloud = next(c["target"] for c in report["candidates"] if c["online"])
    plan = build_plan(report, ["copilot-session-state"], [session, cloud])
    assert plan["sections"] == []
    assert len(plan["unresolved"]) == 3
    assert any("session database" in u["reason"] for u in plan["unresolved"])


def test_a_wildcard_a_broad_name_and_an_unknown_path_are_unresolved_not_widened() -> None:
    plan = build_plan(_report(), ["*", "pip"], ["C:\\Users\\*", "C:\\Users\\<you>"])
    assert plan["sections"] == []
    assert [u["selector"] for u in plan["unresolved"]] == ["*", "pip", "C:\\Users\\*", "C:\\Users\\<you>"]


def test_a_named_only_category_cannot_be_selected_as_a_whole() -> None:
    plan = build_plan(_report(), ["environment"])
    assert plan["sections"] == []
    assert [u["reason"] for u in plan["unresolved"]] == ["this category is acted on by exact --target only"]


def test_a_named_exact_target_is_a_section_of_its_own() -> None:
    report = _report()
    env = next(c["target"] for c in report["candidates"] if c["category"] == "environment")
    plan = build_plan(report, [], [env.upper()])
    assert [s["category"] for s in plan["sections"]] == ["named-target"] and plan["sections"][0]["reconfirm"]


def test_the_plan_and_its_digest_are_stable_and_change_with_the_target_set() -> None:
    assert json.dumps(_plan(), sort_keys=True) == json.dumps(_plan(), sort_keys=True)
    one = build_plan(_report(), ["pip-cache"])["sections"][0]["target_set_digest"]
    two = build_plan(_report(), ["pip-cache", "downloads"])
    assert one == two["sections"][0]["target_set_digest"]  # a category's digest depends on its own set only
    assert two["sections"][1]["target_set_digest"] != one
    assert "pip-cache" in render_plan(two)


def test_recheck_passes_a_file_that_still_matches() -> None:
    e = _only_target(_plan())
    out = recheck(_plan(), stat=_stat(e["size"], e["mtime"]), real=lambda p: p)
    assert out["all_unchanged"] and out["counts"] == {"unchanged": 1}


def test_recheck_reports_each_failure_state_and_never_folds_it_into_a_pass() -> None:
    plan = _plan()
    e = _only_target(plan)
    same = lambda p: p  # noqa: E731

    def states(**kw):
        out = recheck(plan, **kw)
        assert not out["all_unchanged"]
        return out["results"][0]["state"]

    assert states(stat=_stat(e["size"] + 1, e["mtime"]), real=same) == "changed"
    assert states(stat=_stat(e["size"], e["mtime"] + 60), real=same) == "changed"
    assert states(stat=_stat(e["size"], e["mtime"]), real=lambda p: "C:\\elsewhere\\x") == "out-of-scope"

    def gone(_p):
        raise FileNotFoundError

    def locked(_p):
        raise PermissionError

    assert states(stat=gone, real=same) == "missing"
    assert states(stat=locked, real=same) == "unknown"


def test_recheck_refuses_a_target_that_moved_into_an_excluded_path() -> None:
    plan = _plan()
    _only_target(plan)["target"] = "C:\\Windows\\Installer\\x.msi"
    out = recheck(plan, stat=_stat(1, 1), real=lambda p: p)
    assert out["results"][0]["state"] == "out-of-scope"


def test_a_folder_target_is_unknown_not_unchanged_because_its_contents_are_not_measured() -> None:
    plan = build_plan(_report(), ["python-caches"])
    entry = plan["sections"][0]["targets"][0]
    assert entry["kind"] == "folder"
    out = recheck(plan, stat=_stat(0, entry["mtime"] or 0), real=lambda p: p)
    assert out["counts"] == {"unknown": 1} and not out["all_unchanged"]
    assert "unknown" in render_recheck(out)


def test_an_empty_plan_is_not_an_all_clear() -> None:
    assert recheck({"sections": []})["all_unchanged"] is False


def test_rerunning_a_recheck_after_the_target_is_gone_says_missing_not_failed() -> None:
    def gone(_p):
        raise FileNotFoundError

    out = recheck(_plan(), stat=gone, real=lambda p: p)
    assert out["counts"] == {"missing": 1} and "already absent" in out["results"][0]["detail"]
