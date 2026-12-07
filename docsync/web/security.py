"""Request protections (T35): Host allow-list, same-origin check, signed CSRF token, headers."""

from __future__ import annotations

import secrets
from urllib.parse import urlparse

from itsdangerous import BadSignature, URLSafeTimedSerializer
from starlette.responses import PlainTextResponse

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "[::1]"}
MAX_FORM_BYTES = 1_000_000
CSRF_MAX_AGE = 8 * 3600

CSP = (
    "default-src 'none'; style-src 'self'; img-src 'self' data:; form-action 'self'; "
    "frame-ancestors 'none'; base-uri 'none'"
)
HEADERS = [
    (b"content-security-policy", CSP.encode()),
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"referrer-policy", b"no-referrer"),
    (b"cache-control", b"no-store"),
]


def hostname_of(host_header: str) -> str:
    host = host_header.strip().lower()
    if host.startswith("["):
        return host.split("]")[0] + "]"
    return host.rsplit(":", 1)[0] if ":" in host else host


class Csrf:
    def __init__(self, secret: str):
        self._ser = URLSafeTimedSerializer(secret, salt="docsync-csrf")

    @staticmethod
    def new_secret() -> str:
        return secrets.token_urlsafe(32)

    def issue(self) -> str:
        return self._ser.dumps(secrets.token_hex(8))

    def valid(self, token: str | None) -> bool:
        if not token:
            return False
        try:
            self._ser.loads(token, max_age=CSRF_MAX_AGE)
            return True
        except BadSignature:
            return False


class GuardMiddleware:
    """Pure ASGI middleware so streaming request bodies are not buffered."""

    def __init__(self, app, upload_paths: set[str], allowed_hosts: set[str] | None = None):
        self.app = app
        self.upload_paths = upload_paths
        self.allowed_hosts = allowed_hosts or LOOPBACK_HOSTS

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        if hostname_of(headers.get("host", "")) not in self.allowed_hosts:
            return await PlainTextResponse("Invalid host.", status_code=400)(scope, receive, send)

        if scope["method"] not in SAFE_METHODS:
            origin = headers.get("origin")
            if origin is not None and (origin == "null" or urlparse(origin).netloc != headers.get("host", "")):
                return await PlainTextResponse("Cross-origin request refused.", status_code=403)(
                    scope, receive, send
                )
            if scope["path"] not in self.upload_paths and not scope["path"].endswith("/replace"):
                try:
                    length = int(headers.get("content-length", "0"))
                except ValueError:
                    length = MAX_FORM_BYTES + 1
                if length > MAX_FORM_BYTES:
                    return await PlainTextResponse("Request too large.", status_code=413)(scope, receive, send)

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                existing = {k.lower() for k, _ in message.get("headers", [])}
                message["headers"] = list(message.get("headers", [])) + [
                    h for h in HEADERS if h[0] not in existing
                ]
            await send(message)

        await self.app(scope, receive, send_with_headers)
