"""folder-explorer is a hard prerequisite: every state that is not a current finished scan is `not confirmed`."""

from __future__ import annotations

import pytest
import requests

from src.disk_cleanup.source import DiskSource, NotConfirmed, drive_of

from . import _fakes as fx


def _source(client: fx.FakeClient) -> DiskSource:
    return DiskSource(client, clock=lambda: fx.NOW)


def test_a_current_finished_scan_is_confirmed_for_any_spelling_of_the_drive() -> None:
    for spelling in ("C:", "c", "C:\\", "c:/"):
        scan = _source(fx.FakeClient()).confirm(spelling)
        assert (scan.root_key, scan.scan_id, round(scan.age_hours, 1)) == ("c", 7, 2.0)
        assert scan.online_size == 40 * fx.GB


def test_the_exact_root_key_is_accepted_too() -> None:
    client = fx.FakeClient(roots=[fx.root(key="work-disk", path="E:\\")])
    assert _source(client).confirm("work-disk").root_path == "E:\\"


@pytest.mark.parametrize("state", ["unreachable", "failed"])
def test_a_service_that_is_down_or_off_contract_is_not_confirmed(state: str) -> None:
    client = fx.FakeClient(status_error=fx.unreachable() if state == "unreachable" else fx.failed())
    with pytest.raises(NotConfirmed) as err:
        _source(client).confirm("C:")
    assert err.value.state == state
    assert client.calls == ["STATUS"]  # nothing else is asked of a service that did not answer


def test_a_missing_folder_explorer_address_is_not_confirmed() -> None:
    from src.search.folder_explorer import NOT_CONFIGURED, Unavailable

    client = fx.FakeClient(status_error=Unavailable(NOT_CONFIGURED, "search.folder_explorer_url is not set"))
    with pytest.raises(NotConfirmed) as err:
        _source(client).confirm("C:")
    assert err.value.state == NOT_CONFIGURED


def test_no_root_for_the_disk_is_not_confirmed() -> None:
    with pytest.raises(NotConfirmed) as err:
        _source(fx.FakeClient()).confirm("D:")
    assert err.value.state == "no-index"


def test_a_root_with_no_finished_scan_is_not_confirmed() -> None:
    with pytest.raises(NotConfirmed) as err:
        _source(fx.FakeClient(roots=[fx.root(state="idle", finished_ago_h=None)])).confirm("C:")
    assert err.value.state == "no-index"


def test_a_first_scan_still_running_reads_as_indexing() -> None:
    with pytest.raises(NotConfirmed) as err:
        _source(fx.FakeClient(roots=[fx.root(state="running", finished_ago_h=None)])).confirm("C:")
    assert err.value.state == "indexing"


@pytest.mark.parametrize("run", ["failed", "interrupted", "unknown"])
def test_a_failed_or_interrupted_latest_scan_is_not_confirmed_even_with_an_older_index(run: str) -> None:
    with pytest.raises(NotConfirmed) as err:
        _source(fx.FakeClient(roots=[fx.root(state=run)])).confirm("C:")
    assert err.value.state == run


def test_a_stale_scan_is_not_confirmed_and_the_limit_is_the_callers() -> None:
    client = fx.FakeClient(roots=[fx.root(finished_ago_h=30)])
    with pytest.raises(NotConfirmed) as err:
        _source(client).confirm("C:")
    assert err.value.state == "stale"
    assert _source(client).confirm("C:", max_age_hours=48).scan_id == 7


def test_a_request_that_fails_is_unreachable_not_empty() -> None:
    with pytest.raises(NotConfirmed) as err:
        _source(fx.FakeClient(get_error=fx.request_error())).confirm("C:")
    assert err.value.state == "unreachable"


def test_a_scan_that_changes_between_two_reads_is_refused() -> None:
    client = fx.FakeClient(scan_id=8)
    source = _source(client)
    scan = source.confirm("C:")
    with pytest.raises(NotConfirmed) as err:
        source.largest_files(scan, 10)
    assert err.value.state == "changed"
    with pytest.raises(NotConfirmed):
        source.top_level(scan)


def test_a_non_200_answer_is_failed_with_the_reason_folder_explorer_gave() -> None:
    client = fx.FakeClient()
    client.routes["/api/roots"] = (404, {"detail": "nope"})
    with pytest.raises(NotConfirmed) as err:
        _source(client).confirm("C:")
    assert err.value.state == "failed" and "nope" in err.value.reason


def test_reclaim_matches_are_kept_for_this_root_only() -> None:
    source = _source(fx.FakeClient())
    rules = source.reclaim_rules(source.confirm("C:"))
    assert {m["root"] for r in rules for m in r["matches"]} == {"c"}


def test_drive_spelling() -> None:
    assert drive_of(" c ") == "C:" and drive_of("work-disk") == "work-disk"
    assert isinstance(fx.request_error(), requests.RequestException)
