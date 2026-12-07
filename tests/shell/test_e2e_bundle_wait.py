"""The e2e boot's bundle wait: a build that gave up is reported at once, not after the full wait."""

from __future__ import annotations

import http.server
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from tests.e2e._js_bundle_wait import wait_js_bundle


@contextmanager
def _page(body: str) -> Iterator[str]:
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 — the stdlib's name
            payload = body.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *args: object) -> None:
            return

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


def test_logged_build_failure_ends_the_wait_at_once(tmp_path: Path) -> None:
    log = tmp_path / "webapp.log"
    log.write_text(
        "2026-12-07 WARNING src.js_bundle: ⚠️ could not bundle the ES modules; serving them "
        "separately: npx not found on PATH (Node.js is not installed)\n", encoding="utf-8")
    with _page("<script type=module src=/static/main.js></script>") as base:
        started = time.monotonic()
        why = wait_js_bundle(base, 60, log)
    assert why is not None and "npx not found on PATH" in why
    assert time.monotonic() - started < 10


def test_bundled_shell_passes_without_reading_the_log(tmp_path: Path) -> None:
    with _page('<script type="module" src="/static/js-bundle/app.js"></script>') as base:
        assert wait_js_bundle(base, 5, tmp_path / "missing.log") is None


def test_no_bundle_and_no_logged_failure_times_out_with_its_own_reason(tmp_path: Path) -> None:
    log = tmp_path / "webapp.log"
    log.write_text("started\n", encoding="utf-8")
    with _page("<p>modules</p>") as base:
        why = wait_js_bundle(base, 1, log)
    assert why is not None and "no build failure logged" in why
