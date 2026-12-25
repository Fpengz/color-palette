"""Keep other websites open in the same browser away from this local server."""

from __future__ import annotations

from urllib.parse import urlsplit

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

HEADERS = {
    "Content-Security-Policy": "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; "
    "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}
# FastAPI's reference pages load their viewer from a public CDN.
REFERENCE = ("/docs", "/redoc")


class LocalOnly:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        origin = headers.get("origin")
        if scope["method"] not in ("GET", "HEAD") and origin and urlsplit(origin).netloc != headers.get("host"):
            await JSONResponse({"detail": {"code": "other_site"}}, status_code=403)(scope, receive, send)
            return

        async def protect(message: Message) -> None:
            if message["type"] == "http.response.start":
                response = MutableHeaders(scope=message)
                if not scope["path"].startswith(REFERENCE):
                    for name, value in HEADERS.items():
                        response.setdefault(name, value)
                if not scope["path"].startswith("/api/"):
                    # Ask for a newer page after an update instead of running an old one.
                    response.setdefault("Cache-Control", "no-cache")
            await send(message)

        await self.app(scope, receive, protect)
