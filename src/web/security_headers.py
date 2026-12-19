"""One ASGI layer that stamps the browser-hardening headers on every HTTP response.

Nothing in this app is meant to be framed by another site, so the frame policy refuses it
(`X-Frame-Options: SAMEORIGIN` plus CSP `frame-ancestors 'self'`, for old and new browsers alike).
`nosniff` stops a browser guessing a script out of an upload or an error body, and the
Referrer-Policy keeps a task's URL out of the `Referer` a followed link sends.

A header a route already set is left as it is, so a route that needs a looser value says so itself.
"""

from __future__ import annotations

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

SECURITY_HEADERS: dict[str, str] = {
    "X-Frame-Options": "SAMEORIGIN",
    "Content-Security-Policy": "frame-ancestors 'self'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "same-origin",
}


class SecurityHeadersMiddleware:
    """Adds `SECURITY_HEADERS` to each HTTP response; websockets pass through untouched."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in SECURITY_HEADERS.items():
                    if name not in headers:
                        headers[name] = value
            await send(message)

        await self.app(scope, receive, send_with_headers)
