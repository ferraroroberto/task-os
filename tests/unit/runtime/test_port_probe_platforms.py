"""The webapp's listener check and the hub connect probe, fed what each platform's socket answers.

The gate runs on Windows only, so the macOS answers are faked at each module's `socket` seam:
the two systems number a refused or unanswered connect differently, and a probe that reads one
number as "listening" or "refused" would only show it on the other machine.
"""

from __future__ import annotations

import socket
from types import SimpleNamespace

import pytest

from app.webapp import manager as mgr
from src.runtime import hub_probe

#: What `connect_ex` returns on a socket with a timeout when no connection is made.
CONNECT_EX_ERRNOS = {
    "windows": {"refused": 10061, "unanswered": 10035},   # WSAECONNREFUSED, WSAEWOULDBLOCK
    "macos": {"refused": 61, "unanswered": 35},           # ECONNREFUSED, EWOULDBLOCK
}


def _manager_socket(answer: int, dialled: list[tuple[tuple[str, int], float]]) -> SimpleNamespace:
    """Stands in for `socket` in the manager: every `connect_ex` records the target and returns `answer`."""

    class FakeSocket:
        def __init__(self, *_args: object) -> None:
            self.timeout = 0.0

        def __enter__(self) -> FakeSocket:
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

        def settimeout(self, seconds: float) -> None:
            self.timeout = seconds

        def connect_ex(self, address: tuple[str, int]) -> int:
            dialled.append((address, self.timeout))
            return answer

    return SimpleNamespace(socket=FakeSocket, AF_INET=socket.AF_INET, SOCK_STREAM=socket.SOCK_STREAM)


@pytest.mark.parametrize("platform", ["windows", "macos"])
@pytest.mark.parametrize(("outcome", "in_use"), [("listening", True), ("refused", False), ("unanswered", False)])
def test_only_an_accepted_connect_counts_as_a_port_in_use(
    monkeypatch: pytest.MonkeyPatch, platform: str, outcome: str, in_use: bool
) -> None:
    answer = 0 if outcome == "listening" else CONNECT_EX_ERRNOS[platform][outcome]
    dialled: list[tuple[tuple[str, int], float]] = []
    monkeypatch.setattr(mgr, "socket", _manager_socket(answer, dialled))
    manager = mgr.WebappManager(mgr.WebappManagerConfig(port=18448))

    assert manager.is_port_in_use() is in_use
    # The wildcard bind address is not dialable everywhere, so the check goes to loopback, bounded.
    assert dialled == [(("127.0.0.1", 18448), 0.2)]

    # With `/healthz` silent, the same connect answer alone decides whose webapp `status` reports.
    monkeypatch.setattr(manager, "is_reachable", lambda: False)
    status = manager.status()
    assert status.running is in_use
    assert status.ownership == (mgr.OWNERSHIP_EXTERNAL if in_use else mgr.OWNERSHIP_NONE)


@pytest.mark.parametrize(("host", "expected"), [("", "127.0.0.1"), ("192.0.2.1", "192.0.2.1")])
def test_only_a_wildcard_bind_address_is_swapped_for_loopback(
    monkeypatch: pytest.MonkeyPatch, host: str, expected: str
) -> None:
    dialled: list[tuple[tuple[str, int], float]] = []
    monkeypatch.setattr(mgr, "socket", _manager_socket(0, dialled))
    manager = mgr.WebappManager(mgr.WebappManagerConfig(host=host, port=18448))

    assert manager.is_port_in_use() is True
    assert dialled == [((expected, 18448), 0.2)]
    assert manager.base_url.endswith(f"://{expected}:18448")


def _hub_socket(error: OSError | None, dialled: list[tuple[tuple[str, int], float]]) -> SimpleNamespace:
    """Stands in for `socket` in the hub probe: `create_connection` raises `error`, or accepts."""

    class Accepted:
        def __enter__(self) -> Accepted:
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

    def create_connection(address: tuple[str, int], timeout: float) -> Accepted:
        dialled.append((address, timeout))
        if error is not None:
            raise error
        return Accepted()

    return SimpleNamespace(create_connection=create_connection)


@pytest.mark.parametrize(
    ("platform", "error", "expected"),
    [
        ("windows", None, None),
        ("macos", None, None),
        ("windows", ConnectionRefusedError(10061, "No connection could be made because the target "
                                                  "machine actively refused it"), "nothing is listening on"),
        ("macos", ConnectionRefusedError(61, "Connection refused"), "nothing is listening on"),
        # Windows can take longer than the probe waits to report a dead port, and macOS has its
        # own errno-carrying timeout. Neither establishes which failure it was.
        ("windows", TimeoutError("timed out"), "did not answer within"),
        ("macos", TimeoutError(60, "Operation timed out"), "did not answer within"),
    ],
)
def test_the_hub_probe_tells_accepted_refused_and_unanswered_apart(
    monkeypatch: pytest.MonkeyPatch, platform: str, error: OSError | None, expected: str | None
) -> None:
    dialled: list[tuple[tuple[str, int], float]] = []
    monkeypatch.setattr(hub_probe, "socket", _hub_socket(error, dialled))

    reason = hub_probe.connect_failure("http://127.0.0.1:8000/v1")

    assert dialled == [(("127.0.0.1", 8000), hub_probe.PROBE_TIMEOUT_S)], platform
    if expected is None:
        assert reason is None, platform
    else:
        assert reason is not None and expected in reason and "127.0.0.1:8000" in reason, platform
