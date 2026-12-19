"""Security layer for the dashboard. It has write actions and no login, so it is loopback-only by default and every
request is checked: Host header (DNS rebinding), CSRF token on every POST, strict CSP, no framing."""
from __future__ import annotations

import hmac
import secrets
from urllib.parse import urlsplit

from starlette.requests import Request
from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp, Receive, Scope, Send

CSRF_COOKIE = "harvest_csrf"
LOOPBACK = ("127.0.0.1", "localhost", "[::1]", "::1")

CSP = ("default-src 'none'; style-src 'self'; script-src 'self'; img-src 'self' data:; font-src 'self'; "
       "form-action 'self'; base-uri 'none'; frame-ancestors 'none'; connect-src 'self'")


class HostGuard:
    """Reject requests whose Host header is not one we serve (blocks DNS-rebinding against a loopback server)."""

    def __init__(self, app: ASGIApp, allowed_hosts: set[str]):
        self.app = app
        self.allowed = {h.lower() for h in allowed_hosts}

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] in ("http", "websocket"):
            host = ""
            for k, v in scope.get("headers", []):
                if k == b"host":
                    host = v.decode("latin-1").lower()
            bare = host.rsplit(":", 1)[0] if not host.endswith("]") and ":" in host else host
            if host not in self.allowed and bare not in self.allowed:
                await PlainTextResponse("Invalid Host header", status_code=400)(scope, receive, send)
                return
        await self.app(scope, receive, send)


class SecurityHeaders:
    """CSP and friends on the app's own pages (the mounted raw SQL browser has its own inline scripts, so it is skipped)."""

    def __init__(self, app: ASGIApp, skip_prefix: str = "/raw"):
        self.app = app
        self.skip = skip_prefix

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"].startswith(self.skip):
            await self.app(scope, receive, send)
            return

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                headers += [(b"content-security-policy", CSP.encode()), (b"x-content-type-options", b"nosniff"),
                            (b"x-frame-options", b"DENY"), (b"referrer-policy", b"no-referrer"),
                            (b"cache-control", b"no-store")]
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, send_wrapper)


def new_token() -> str:
    return secrets.token_urlsafe(32)


def csrf_token(request: Request) -> str:
    """Token for this browser: the cookie value, or a fresh one the response must set (see ensure_cookie)."""
    tok = request.cookies.get(CSRF_COOKIE)
    if not tok:
        tok = getattr(request.state, "new_csrf", None)
        if not tok:
            tok = request.state.new_csrf = new_token()
    return tok


def ensure_cookie(request: Request, response) -> None:
    tok = getattr(request.state, "new_csrf", None)
    if tok:
        response.set_cookie(CSRF_COOKIE, tok, httponly=True, samesite="strict", path="/")


def origin_ok(request: Request) -> bool:
    """If the browser sent Origin (it does on cross-site POSTs), it must match our own Host."""
    origin = request.headers.get("origin")
    if not origin or origin == "null":
        return origin is None  # 'null' origins are refused; a missing one (same-origin form posts in old browsers) is allowed
    return urlsplit(origin).netloc.lower() == request.headers.get("host", "").lower()


def verify_csrf(request: Request, form_token: str | None) -> bool:
    cookie = request.cookies.get(CSRF_COOKIE)
    if not cookie or not form_token or not origin_ok(request):
        return False
    return hmac.compare_digest(cookie, form_token)
