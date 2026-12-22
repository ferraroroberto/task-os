"""The report ranks by allocated bytes, keeps online-only bytes out of what is recoverable and offers no excluded path."""

from __future__ import annotations

import pytest

from src.disk_cleanup.classify import classify
from src.disk_cleanup.render import human_bytes, render_report
from src.disk_cleanup.report import build_report
from src.disk_cleanup.source import DiskSource, NotConfirmed

from . import _fakes as fx


def _report(client: fx.FakeClient | None = None, **kw):
    return build_report(DiskSource(client or fx.FakeClient(), clock=lambda: fx.NOW), "C:", max_scan_age_hours=24,
                        disk_usage=kw.pop("disk_usage", fx.usage()), clock=lambda: fx.NOW, **kw)


def _by_target(report, suffix: str):
    return next(c for c in report["candidates"] if c["target"].endswith(suffix))


def test_candidates_are_ranked_by_allocated_bytes() -> None:
    disks = [c["disk"] for c in _report()["candidates"]]
    assert disks == sorted(disks, reverse=True)


def test_capacity_and_the_three_byte_kinds_stay_apart() -> None:
    r = _report()
    assert r["capacity"] == {"total": 1000 * fx.GB, "free": 40 * fx.GB, "used": 960 * fx.GB}
    assert r["indexed"] == {"allocated": 800 * fx.GB, "logical": 900 * fx.GB}
    assert r["online_only"]["logical"] == 40 * fx.GB and r["online_only"]["files"] == 3


def test_an_online_only_file_is_listed_but_never_counted_as_recoverable() -> None:
    r = _report()
    cloud = _by_target(r, "archive.zip")
    assert (cloud["disk"], cloud["size"], cloud["online"], cloud["offered"]) == (0, 30 * fx.GB, True, False)
    assert "frees no disk space" in cloud["blocked"]
    assert r["offered_disk"] == sum(c["disk"] for c in r["candidates"] if c["offered"] and not c["named_only"])


def test_session_db_is_never_offered_however_old() -> None:
    session = _by_target(_report(), "run-1\\session.db")
    assert session["level"] == "never" and not session["offered"] and session["age_days"] == 40.0


def test_a_session_backup_follows_the_age_cutoff_and_is_marked_for_review() -> None:
    r = _report()
    old, young = _by_target(r, "session.db.bak"), _by_target(r, "session.db-backup")
    assert (old["category"], old["level"], old["offered"]) == ("copilot-session-backup", "review", True)
    assert not young["offered"] and "7-day cutoff" in young["blocked"]
    assert _by_target(_report(cutoff_days=1), "session.db-backup")["offered"]


def test_system_paths_are_never_offered_and_the_top_level_names_them() -> None:
    r = _report()
    assert not _by_target(r, "setup.msi")["offered"]
    assert r["excluded"] == ["Windows"]


def test_pip_cache_and_downloads_and_environment_land_in_their_categories() -> None:
    r = _report()
    assert _by_target(r, "wheel.bin")["category"] == "pip-cache" and _by_target(r, "wheel.bin")["offered"]
    assert _by_target(r, "movie.zip")["category"] == "downloads"
    assert _by_target(r, "lib.dll")["category"] == "environment"
    assert "pip cache purge" in _by_target(r, "wheel.bin")["executor"]


def test_reclaim_matches_come_from_this_root_and_a_report_only_rule_is_not_offered() -> None:
    r = _report()
    caches = [c for c in r["candidates"] if c["category"] == "python-caches"]
    assert sorted(c["target"].rsplit("\\", 1)[1] for c in caches) == [".pytest_cache", "__pycache__"]
    locked = next(c for c in caches if c["target"].endswith(".pytest_cache"))
    assert not locked["offered"] and "lock file" in locked["blocked"]
    assert not _by_target(r, "$Recycle.Bin")["offered"]


def test_category_totals_sum_what_is_offered() -> None:
    cats = {c["category"]: c for c in _report()["categories"]}
    assert cats["pip-cache"]["offered_disk"] == 9 * fx.GB
    assert cats["copilot-session-state"]["offered_count"] == 0 and cats["copilot-session-state"]["count"] == 1


def test_environments_models_and_unclassified_files_are_named_only_and_out_of_the_category_total() -> None:
    r = _report()
    env = _by_target(r, "lib.dll")
    assert env["offered"] and env["named_only"]
    cats = {c["category"]: c for c in r["categories"]}
    assert cats["environment"]["named_only"] and not cats["pip-cache"]["named_only"]
    assert r["named_only_disk"] >= env["disk"] and r["offered_disk"] < r["offered_disk"] + r["named_only_disk"]


def test_a_file_inside_a_reclaim_match_is_counted_once() -> None:
    inside = {"name": "x.pyc", "path": ["Users", "<you>", "code", "__pycache__"], "disk": fx.GB, "size": fx.GB, "mtime": fx.NOW, "online": False}
    r = _report(fx.FakeClient(files=[inside]))
    assert [c["source"] for c in r["candidates"]].count("largest-files") == 0


def test_an_unmeasurable_free_space_is_not_confirmed() -> None:
    with pytest.raises(NotConfirmed) as err:
        _report(disk_usage=fx.raising_usage)
    assert err.value.state == "unknown"


def test_the_report_is_deterministic_for_the_same_index() -> None:
    assert _report() == _report()


def test_the_text_view_says_nothing_was_changed_and_names_each_byte_kind() -> None:
    text = render_report(_report())
    assert "Nothing has been changed." in text and "online-only" in text and "logical" in text and "allocated" in text
    assert human_bytes(None) == "unknown" and human_bytes(1536) == "1.5 KB"


@pytest.mark.parametrize("path,category,level", [
    ("C:\\Users\\<you>\\.copilot\\session-state\\a\\session.db", "copilot-session-state", "never"),
    ("C:\\Users\\<you>\\.copilot\\session-state\\a\\events.db", "copilot-session-state", "never"),
    ("C:\\Users\\<you>\\AppData\\Local\\Google\\Chrome\\User Data\\Default\\Cache\\f_1", "browser-cache", "ok"),
    ("C:\\pagefile.sys", "system", "never"),
    ("C:\\Users\\<you>\\OneDrive - Example\\a.docx", "cloud-sync", "never"),
    ("C:\\Users\\<you>\\my-pip-cache-notes\\a.txt", "other", "review"),
    ("C:\\data\\app.sqlite", "database", "never"),
])
def test_classification_matches_whole_segments(path: str, category: str, level: str) -> None:
    v = classify(path)
    assert (v.category, v.level) == (category, level)
