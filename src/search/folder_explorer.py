"""Thin client for folder-explorer's v1 read API (``/api/v1/search/...`` and ``/api/v1/mail/...``).

folder-explorer is the fleet's one folder and email search; task-os asks it
over HTTP and keeps no index of its own. Every call ends in exactly one of
five states, so a caller never reads "folder-explorer is down" or "it has
nothing to search yet" as "no match":

- ``ok``              the answer is the part's real result (an empty list is "no match");
- ``indexing``        the part has nothing to search yet, its first build is running;
- ``not-configured``  folder-explorer cannot search that part on its PC, or this
                      install names no folder-explorer address at all;
- ``failed``          folder-explorer answered but could not read its index, or
                      answered something that is not the contract;
- ``unreachable``     the request itself failed (connection refused, timeout).

Anything but ``ok`` raises :class:`Unavailable` carrying the state and a
plain-text reason; the federated layer turns it into a group's visible
"unavailable" state. The states are taken from the answer as folder-explorer
sends them: this module does not second-guess one (``docs/service-api.md`` in
that repo is the contract).

folder-explorer serves https when it has a certificate and plain http when it
has none. So a loopback ``https://`` address whose handshake fails is asked once
over ``http://``: only a v1 envelope there makes the client use it, and
:attr:`FolderExplorerClient.mismatch` says the configured address is wrong.
"""

from __future__ import annotations

import logging
from datetime import date
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import requests

from src.pooled_http import pooled_request
from src.tasks.schema import SourceUnreadable

logger = logging.getLogger(__name__)

__all__ = [
    "FAILED", "FILED_TIMEOUT_S", "INDEXING", "NOT_CONFIGURED", "OK", "UNREACHABLE", "FolderExplorerClient",
    "Unavailable",
]

OK, INDEXING, NOT_CONFIGURED, FAILED, UNREACHABLE = "ok", "indexing", "not-configured", "failed", "unreachable"
SCHEMA_VERSION = 1
#: A hung folder-explorer must not hold the Search tab: the federated layer
#: bounds each group at 2 s, so the request gives up a little sooner.
DEFAULT_TIMEOUT_S = 1.8
#: The filed-mail read belongs to the period digest, which has no 2 s group bound to keep.
FILED_TIMEOUT_S = 5.0
#: The most mails ``mail/filed`` answers at once.
_FILED_PAGE = 200
#: How the wire names a state → the name used here. folder-explorer reports a
#: part it could not read as ``error`` today; ``failed`` is the same state.
_WIRE_STATES = {"ok": OK, "indexing": INDEXING, "not-configured": NOT_CONFIGURED, "error": FAILED, "failed": FAILED}
_LOOPBACK = frozenset({"127.0.0.1", "localhost", "::1"})
_STATUS_PATH = "/api/v1/search/status"


class Unavailable(SourceUnreadable):
    """A search part that cannot answer right now: its ``state`` and a plain-text ``reason``."""

    def __init__(self, state: str, reason: str, *, timed_out: bool = False) -> None:
        super().__init__(reason)
        self.args = (f"{state}: {reason}",)
        self.state = state
        #: ``unreachable`` splits in two for a caller that waits long enough to tell them
        #: apart: nothing answered (down) versus an answer that did not come in time.
        self.timed_out = timed_out


def _is_day(value: Any) -> bool:
    try:
        date.fromisoformat(value)
    except (TypeError, ValueError):
        return False
    return True


class FolderExplorerClient:
    """One folder-explorer address; calls are read-only GETs over the shared keep-alive pool."""

    def __init__(self, base_url: str, timeout_s: float = DEFAULT_TIMEOUT_S) -> None:
        self.base_url = (base_url or "").strip().rstrip("/")
        self.timeout_s = float(timeout_s)
        parts = urlsplit(self.base_url)
        # folder-explorer's certificate names the tailnet host, so a loopback
        # https address cannot verify; a non-loopback one always does.
        self._loopback_https = parts.scheme == "https" and (parts.hostname or "") in _LOOPBACK
        self._verify = not self._loopback_https
        #: the ``http://`` address found answering where the configured ``https://`` one did not
        self._plain_url: str | None = None

    @property
    def configured(self) -> bool:
        return bool(self.base_url)

    @property
    def host(self) -> str:
        """The address with no path or credentials — what a log line or a reason may show."""
        parts = urlsplit(self.base_url)
        return f"{parts.scheme}://{parts.hostname}" + (f":{parts.port}" if parts.port else "")

    @property
    def mismatch(self) -> str | None:
        """What to say while folder-explorer is being reached over http against an https setting."""
        if not self._plain_url:
            return None
        return ("folder-explorer answers on http, not https: set search.folder_explorer_url to "
                + self.host.replace("https://", "http://", 1))

    def name_mismatch(self, state: str, reason: str | None, note: str | None) -> tuple[str, str | None, str | None]:
        """A part's ``(state, reason, note)`` with :attr:`mismatch` added where the Settings
        row shows it: the note of an ``ok`` part, else the reason."""
        said = self.mismatch
        if not said:
            return state, reason, note
        if state == OK:
            return state, reason, f"{note} · {said}" if note else said
        return state, f"{reason} · {said}" if reason else said, note

    def summary(self) -> dict[str, Any]:
        """What this install is set to — no request, so ``/api/status`` never waits on folder-explorer.

        The live state of each part is :meth:`part_state` (the Search sheet's rows).
        """
        if not self.configured:
            return {"enabled": False, "reason": "search.folder_explorer_url not configured", "url": None}
        return {"enabled": True, "reason": None, "url": self.host}

    def status(self) -> dict[str, Any]:
        """``GET /api/v1/search/status`` — each part's state (the route itself answers ``ok``)."""
        return self._get(_STATUS_PATH, {})

    def folders(self, q: str, limit: int, within: list[str] | None = None) -> dict[str, Any]:
        """``GET /api/v1/search/folders``; the body when ``ok``, else :class:`Unavailable`."""
        params: dict[str, Any] = {"q": q, "limit": limit}
        if within:
            params["within"] = list(within)
        return self._get("/api/v1/search/folders", params)

    def emails(self, q: str, limit: int) -> dict[str, Any]:
        """``GET /api/v1/search/emails``; the body when ``ok``, else :class:`Unavailable`."""
        return self._get("/api/v1/search/emails", {"q": q, "limit": limit})

    def resolve_folder(self, path: str) -> dict[str, Any]:
        """``GET /api/v1/folders/resolve`` — where the folder once at ``path`` is now; the body when ``ok``.

        ``answer`` is ``found`` · ``moved`` · ``candidates`` · ``gone``; a path outside every
        scanned root is ``not-configured`` and a disk that cannot say is ``failed``, both raised.
        """
        return self._get("/api/v1/folders/resolve", {"path": path})

    def flagged(self, limit: int, offset: int = 0) -> dict[str, Any]:
        """``GET /api/v1/mail/flagged`` — one page of flagged mail, oldest first; the body when ``ok``."""
        return self._get("/api/v1/mail/flagged", {"limit": limit, "offset": offset})

    def filed(self, day_from: str, day_to: str) -> tuple[str, list[dict[str, Any]]]:
        """``GET /api/v1/mail/filed``, every page: ``(since, mails)`` for the mails filed between
        two local days, both inclusive. ``since`` is the first fully recorded day, so a window
        that starts before it is incomplete: the caller's to judge. Else :class:`Unavailable`."""
        mails: list[dict[str, Any]] = []
        while True:
            body = self._get("/api/v1/mail/filed", {
                "from": day_from, "to": day_to, "offset": len(mails), "limit": _FILED_PAGE,
            })
            page, total, since = body.get("mails"), body.get("total"), body.get("since")
            if not (isinstance(page, list) and all(isinstance(m, dict) for m in page)
                    and isinstance(total, int) and _is_day(since)):
                raise Unavailable(FAILED, "folder-explorer's filed-mail answer is not the documented shape")
            mails += page
            if len(mails) >= total:
                return since, mails
            if not page:
                raise Unavailable(FAILED, f"folder-explorer sent only {len(mails)} of {total} filed mails")

    def post(self, path: str, body: dict[str, Any], timeout_s: float) -> requests.Response:
        """One JSON POST over the shared pool, never resent: a write whose reply was lost may have run.

        The archive client interprets the answer; transport errors propagate as ``requests`` ones.
        """
        return self._send("POST", path, timeout=timeout_s, json=body)

    def get(self, path: str, timeout_s: float) -> requests.Response:
        """One JSON GET over the shared pool; the caller interprets the answer, transport errors propagate."""
        return self._send("GET", path, timeout=timeout_s)

    def _send(self, method: str, path: str, *, timeout: float, **kwargs: Any) -> requests.Response:
        """One request to the configured address, or to its plain-http twin once that is known."""
        plain = self._plain_url
        if plain:
            try:
                # security-exempt: `plain` is the http twin of `search.folder_explorer_url`, an address the owner typed into the config file for their own sibling service
                return pooled_request(method, plain + path, timeout=timeout, **kwargs)
            except requests.ConnectionError:
                # Gone, or back on https: the next call starts from the configured address again.
                self._plain_url = None
                raise
        try:
            # security-exempt: `base_url` is `search.folder_explorer_url`, an address the owner typed into the config file for their own sibling service; `path` is a constant of this module
            return pooled_request(method, self.base_url + path, timeout=timeout, verify=self._verify, **kwargs)
        except requests.exceptions.SSLError:
            plain = self._plain_http_address(timeout) if self._loopback_https else None
            if plain is None:
                raise
            self._plain_url = plain
            logger.warning("⚠️ %s", self.mismatch)
            # No handshake means nothing was delivered, so even a write is still sent once.
            # security-exempt: `plain` is the http twin of `search.folder_explorer_url`, an address the owner typed into the config file for their own sibling service
            return pooled_request(method, plain + path, timeout=timeout, **kwargs)

    def _plain_http_address(self, timeout: float) -> str | None:
        """The ``http://`` twin of the configured address, only if a v1 envelope answers there."""
        plain = urlunsplit(urlsplit(self.base_url)._replace(scheme="http"))
        try:
            # security-exempt: `plain` is the http twin of `search.folder_explorer_url`, an address the owner typed into the config file for their own sibling service
            body = pooled_request("GET", plain + _STATUS_PATH, timeout=timeout, allow_redirects=False).json()
        except (requests.RequestException, ValueError):
            return None
        is_v1 = isinstance(body, dict) and body.get("schema_version") == SCHEMA_VERSION and "state" in body
        return plain if is_v1 else None

    def _get(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        if not self.configured:
            raise Unavailable(NOT_CONFIGURED, "search.folder_explorer_url is not set")
        try:
            resp = self._send("GET", path, timeout=self.timeout_s, params=params)
        except requests.RequestException as exc:
            logger.warning("⚠️ folder-explorer %s: %s", path, type(exc).__name__)
            raise Unavailable(
                UNREACHABLE, f"folder-explorer at {self.host} did not answer ({type(exc).__name__})",
                timed_out=isinstance(exc, requests.Timeout),
            ) from exc
        try:
            body = resp.json()
        except ValueError:
            body = None
        if not isinstance(body, dict) or "state" not in body:
            # A 422 (a query out of range) or a proxy page: no envelope to read.
            logger.warning("⚠️ folder-explorer %s: HTTP %s without a v1 envelope", path, resp.status_code)
            raise Unavailable(FAILED, f"folder-explorer answered HTTP {resp.status_code} without a v1 envelope")
        if body.get("schema_version") != SCHEMA_VERSION:
            raise Unavailable(FAILED, f"folder-explorer speaks schema_version {body.get('schema_version')!r}, not {SCHEMA_VERSION}")
        state = _WIRE_STATES.get(str(body["state"]))
        if state is None:
            raise Unavailable(FAILED, f"folder-explorer answered an unknown state {body['state']!r}")
        if state != OK:
            raise Unavailable(state, str(body.get("reason") or f"folder-explorer reports {state}"))
        return body

    def part_state(self, part: str) -> tuple[str, str | None, dict[str, Any]]:
        """``(state, reason, detail)`` of ``"folders"`` or ``"emails"`` from the status route.

        ``detail`` is that part's own fields (counts); empty unless the part is ``ok``.
        """
        try:
            body = self.status()
        except Unavailable as exc:
            return exc.state, exc.reason, {}
        section = body.get(part)
        if not isinstance(section, dict) or "state" not in section:
            return FAILED, f"folder-explorer's status has no {part} section", {}
        state = _WIRE_STATES.get(str(section["state"]))
        if state is None:
            return FAILED, f"folder-explorer reported an unknown {part} state {section['state']!r}", {}
        reason = section.get("reason")
        return state, (str(reason) if reason else None), (section if state == OK else {})
