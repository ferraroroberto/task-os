"""A stand-in for folder-explorer's v1 search API — never a real mailbox or folder index.

:class:`FakeFolderExplorer` is a real ``ThreadingHTTPServer`` on a loopback port
answering ``/api/v1/search/{status,folders,emails}``, ``/api/v1/mail/{flagged,filed}`` and
``/api/v1/folders/resolve`` in the documented shapes
(``docs/service-api.md`` in folder-explorer), so the client under test does its
real GET and its real parse; only the data is imaginary. Each part has its own
state (``ok`` · ``not-configured`` · ``indexing`` · ``error``) and ``mode``
picks a failure the client has to tell apart:

``ok``        answer from the state and the data
``garbled``   ``200`` with a page that is not JSON
``bare422``   ``422`` with FastAPI's validation body (no envelope)
``v2``        an envelope claiming ``schema_version`` 2
``mystery``   an envelope with a state the contract does not name

``explorer`` is what ``GET /api/v1/explorer/folder`` (the front File Explorer
window's folder) answers: ``("ok", path)`` · ``("none", None)`` no folder window
open · ``("unavailable", None)`` Windows could not be asked · ``("not_this_pc",
None)`` · ``("absent", None)`` a build with no such route. The window is never real.

It serves plain http only, and answers a TLS handshake with an unencrypted 400,
as folder-explorer does without a certificate. A ``POST`` is recorded and
answered with an empty document (the archive routes have their own fake).

``stop()`` closes the connections it still serves (like :mod:`.loopback_fake`),
so a stopped fake reads as folder-explorer *down* to a pooled client.

Used in-process by ``tests/search`` and, from the pytest process, by the e2e
stories' disposable instances.
"""

from __future__ import annotations

import json
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from tests.fixtures.emails_fixture import EMAILS
from tests.fixtures.flagged_mail import flagged_page

MARK_START, MARK_END = "", ""
_HTTP = {"ok": 200, "not-configured": 503, "indexing": 503, "error": 500, "failed": 500}


def fixture_mails(root: Path) -> list[dict[str, Any]]:
    """The six synthetic mails of ``emails_fixture`` as v1 hits; their ``.msg`` paths sit under ``root``."""
    out: list[dict[str, Any]] = []
    for i, (rel_folder, filename, subject, sender, recipients, date_sent, body) in enumerate(EMAILS, start=1):
        name, _, addr = sender.partition(" <")
        folder = str(Path(root) / rel_folder)
        out.append({
            "id": i, "subject": subject, "from_name": name if addr else "", "from_addr": addr.rstrip(">") if addr else sender,
            "recipients": recipients, "date": date_sent + "+02:00", "folder": folder,
            "path": str(Path(folder) / filename), "filename": filename, "snippet": body,
            "flagged": False, "attachments": 0, "size": 1000 + i,
        })
    return out


def filed_mail(folder: str, n: int, day: str, message_id: str | None = None) -> dict[str, Any]:
    """One synthetic ``mail/filed`` entry: mail ``n``, filed into ``folder`` on ``day``."""
    filename = f"{n:03d} - Note {n}.msg"
    return {
        "path": f"{folder}\\{filename}","filename": filename, "folder": folder,
        "message_id": f"filed-{n}@example.com" if message_id is None else message_id,
        "subject": f"Note {n}", "filed_at": f"{day}T09:00:00+02:00",
    }


def folders_under(root: Path) -> list[str]:
    """Every directory under ``root`` (and ``root``), as the paths a scan would list."""
    root = Path(root)
    return [str(root)] + [str(p) for p in sorted(root.rglob("*")) if p.is_dir()]


class FakeFolderExplorer:
    def __init__(self, *, folders: list[str] | None = None, emails: list[dict[str, Any]] | None = None,
                 flagged: list[dict[str, Any]] | None = None) -> None:
        self.folders = list(folders or [])
        self.emails = list(emails or [])
        #: ``mail/flagged``'s mails (``flagged_mail.flagged_mails``), oldest first
        self.flagged = list(flagged or [])
        #: ``mail/filed``'s mails (:func:`filed_mail`), oldest first, and the first day it has them all from
        self.filed: list[dict[str, Any]] = []
        self.filed_since = "2000-01-01"
        self.state = {part: ("ok", None) for part in ("folders", "emails", "flagged", "filed", "resolve")}
        #: ``folders/resolve``: a queried path → the answer's own fields (``answer``, ``path``,
        #: ``candidates``, ``nearest_existing``); a path not listed answers ``found``
        self.resolves: dict[str, dict[str, Any]] = {}
        self.mode = "ok"
        #: when a query matches no folder, list them all as ``closest`` guesses
        self.closest = False
        self.explorer: tuple[str, str | None] = ("none", None)
        #: seconds every answer waits first — a hung folder-explorer, for the client's timeout
        self.delay = 0.0
        self.requests: list[str] = []
        self._live: set[socket.socket] = set()
        fake = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def setup(self) -> None:
                super().setup()
                fake._live.add(self.connection)

            def finish(self) -> None:
                fake._live.discard(self.connection)
                super().finish()

            def handle(self) -> None:
                if self.connection.recv(1, socket.MSG_PEEK) == b"\x16":  # a TLS ClientHello
                    self.connection.recv(65536)
                    self.connection.sendall(
                        b"HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
                    return
                super().handle()

            def do_POST(self) -> None:  # noqa: N802 — BaseHTTPRequestHandler's name
                fake.requests.append(f"POST {self.path}")
                self.rfile.read(int(self.headers.get("Content-Length", "0") or 0))
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"{}")

            def do_GET(self) -> None:  # noqa: N802 — BaseHTTPRequestHandler's name
                fake.requests.append(self.path)
                if fake.delay:
                    time.sleep(fake.delay)
                status, body = fake._answer(self.path)
                payload = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json" if not isinstance(body, bytes) else "text/html")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *args: Any) -> None:
                """Silence: pytest's captured output is for the test, not this."""

        class Server(ThreadingHTTPServer):
            def handle_error(self, request: Any, client_address: Any) -> None:
                """A client that went away (or was cut off by stop()) is not worth a traceback in the test log."""

        self._server = Server(("127.0.0.1", 0), Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self._server.server_address[1]}"

    def set_state(self, part: str, state: str, reason: str | None = None) -> None:
        self.state[part] = (state, reason)

    def stop(self) -> None:
        self._server.shutdown()
        self._server.server_close()
        for conn in list(self._live):
            try:
                conn.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    # ------------------------------------------------------------ answers

    def _answer(self, raw: str) -> tuple[int, Any]:
        if self.mode == "garbled":
            return 200, b"<html>sign in</html>"
        if self.mode == "bare422":
            return 422, {"detail": [{"loc": ["query", "limit"], "msg": "out of range"}]}
        parts = urlsplit(raw)
        q = {k: v[-1] for k, v in parse_qs(parts.query).items()}
        route = parts.path.rsplit("/", 1)[-1]
        if parts.path == "/api/v1/explorer/folder":
            return self._explorer_answer()
        if parts.path == "/api/v1/folders/resolve":
            return self._resolve_answer(q.get("path", ""))
        if route == "status":
            return 200, self._envelope("ok", None, folders=self._part("folders"), emails=self._part("emails"))
        if route not in ("folders", "emails", "flagged", "filed"):
            return 404, {"detail": "Not Found"}
        state, reason = self.state[route]
        if route == "flagged":
            if state != "ok":
                return _HTTP[state], self._envelope(state, reason, mails=[], total=0)
            return 200, self._envelope("ok", None, **flagged_page(self.flagged, raw))
        if route == "filed":
            return self._filed_answer(state, reason, q)
        empty = {"results": [], "total": 0} if route == "folders" else {"hits": [], "total": 0}
        if state != "ok":
            return _HTTP[state], self._envelope(state, reason, query=q.get("q", ""), **empty)
        words = [w.lower() for w in q.get("q", "").replace(";", " ").split()]
        limit = int(q.get("limit", "30"))
        if route == "folders":
            # the contract's tiers, as far as the tests need them: every word, else any word
            held = [(p, sum(1 for w in words if w in p.lower())) for p in self.folders]
            exact = [self._folder(p) for p, n in held if words and n == len(words)]
            hits = exact or [self._folder(p, "partial") for p, n in held if n]
            if not hits and words and self.closest:
                hits = [self._folder(p, "closest") for p in self.folders]
            hits = hits[:limit]
            return 200, self._envelope("ok", None, query=q.get("q", ""), results=hits, total=len(hits), truncated=False,
                                       needs_rescan=[], missing=[], page="/#search?mode=folders")
        hits = [self._mark(m, words) for m in self.emails if words and all(w in self._text(m) for w in words)]
        hits.sort(key=lambda h: 0 if any(w in h["subject"].replace(MARK_START, "").lower() for w in words) else 1)
        return 200, self._envelope("ok", None, query=q.get("q", ""), hits=hits[:limit], total=len(hits), notes=[],
                                   facets=None, marks={"start": MARK_START, "end": MARK_END}, page="/#search?mode=emails")

    def _resolve_answer(self, path: str) -> tuple[int, Any]:
        state, reason = self.state["resolve"]
        blank = {"query": path, "answer": None, "path": None, "moved_at": None, "candidates": [],
                 "truncated": False, "nearest_existing": None}
        if state != "ok":
            return _HTTP[state], self._envelope(state, reason, **blank)
        said = self.resolves.get(path, {"answer": "found", "path": path})
        return 200, self._envelope("ok", None, **{**blank, **said})

    def _filed_answer(self, state: str, reason: str | None, q: dict[str, str]) -> tuple[int, Any]:
        if state != "ok":
            return _HTTP[state], self._envelope(state, reason, mails=[], total=0, since=self.filed_since)
        held = [m for m in self.filed if q["from"] <= m["filed_at"][:10] <= q["to"]]
        offset, limit = int(q.get("offset", "0")), int(q.get("limit", "200"))
        return 200, self._envelope("ok", None, mails=held[offset:offset + limit], total=len(held),
                                   since=self.filed_since)

    def _explorer_answer(self) -> tuple[int, Any]:
        kind, path = self.explorer
        if kind == "ok":
            return 200, {"schema_version": 1, "state": "ok", "folder_path": path}
        if kind == "absent":
            return 404, {"detail": "Not Found"}
        code, status, reason = {
            "none": ("no_explorer_folder", 404, "No Explorer folder is open."),
            "unavailable": ("explorer_unavailable", 502, "Windows did not say which folders are open."),
            "not_this_pc": ("not_this_pc", 403, "Not this PC."),
        }[kind]
        return status, {"schema_version": 1, "state": "error", "code": code, "reason": reason}

    def _envelope(self, state: str, reason: str | None, **fields: Any) -> dict[str, Any]:
        if self.mode == "mystery":
            state = "melting"
        return {"schema_version": 2 if self.mode == "v2" else 1, "state": state, "reason": reason, **fields}

    def _part(self, part: str) -> dict[str, Any]:
        state, reason = self.state[part]
        extra = ({"roots": 1, "scanned": 1, "scanning": False} if part == "folders" else {"count": len(self.emails)}) \
            if state == "ok" else {}
        return {"state": state, "reason": reason, **extra}

    @staticmethod
    def _text(m: dict[str, Any]) -> str:
        return " ".join(str(m.get(k) or "") for k in ("subject", "from_name", "from_addr", "recipients", "snippet")).lower()

    @staticmethod
    def _folder(path: str, tier: str = "exact") -> dict[str, Any]:
        name = path.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
        return {"root": "d", "root_name": "D:", "kind": "local", "id": 1, "name": name, "path": path,
                "depth": path.replace("\\", "/").rstrip("/").count("/"), "score": 1.0, "size": 0, "files": 0, "people": 0,
                "tier": tier}

    @staticmethod
    def _mark(m: dict[str, Any], words: list[str]) -> dict[str, Any]:
        def mark(text: str) -> str:
            low = text.lower()
            out, i = "", 0
            while i < len(text):
                hit = next((w for w in sorted(words, key=len, reverse=True) if low.startswith(w, i)), None)
                if hit:
                    out += MARK_START + text[i:i + len(hit)] + MARK_END
                    i += len(hit)
                else:
                    out += text[i]
                    i += 1
            return out
        return {**m, "subject": mark(m["subject"]), "snippet": mark(m["snippet"]), "tier": "exact"}
