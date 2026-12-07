"""Waiting for a disposable instance's ES-module bundle, or the reason it will not come."""

from __future__ import annotations

import time
import urllib.request
from pathlib import Path

# The line `src/js_bundle.py` logs when its build ends without a bundle (no Node, a failed or
# timed-out esbuild): the page then serves the separate modules for good.
_BUNDLE_FAILED_MARKER = "could not bundle the ES modules"


def bundle_failure(log_path: Path) -> str | None:
    """The webapp log's own line saying the bundle build gave up, or None while it has not."""
    try:
        text = log_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    for line in text.splitlines():
        if _BUNDLE_FAILED_MARKER in line:
            return line.strip()
    return None


def wait_js_bundle(base: str, timeout: float, log_path: Path | None = None) -> str | None:
    """Wait for the shell to load the ES-module bundle: the build runs on a background thread
    and the page serves the separate modules until it lands, so a story that walked a page
    before then would walk a different page shape than every later one.

    Returns None once it loads, else why it will not: the build's own logged failure the
    moment it appears (a build that gave up never recovers, so waiting on is waste), or a
    timeout note.
    """
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"{base}/", timeout=5) as res:
                if "/static/js-bundle/app.js" in res.read().decode("utf-8", errors="replace"):
                    return None
        except OSError:
            pass
        if log_path is not None and (failure := bundle_failure(log_path)):
            return failure
        time.sleep(0.25)
    return f"no bundle within {timeout:.0f}s and no build failure logged"
