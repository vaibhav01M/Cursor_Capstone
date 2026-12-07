"""Safe outbound HTTP client: exact hosts, TLS 1.2 minimum, no automatic redirects."""

from __future__ import annotations

import ssl

import httpx

from docsync.adapters.base import AdapterError
from docsync.security.guards import GuardError, HostPolicy


def _tls_context() -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    return ctx


class SafeClient:
    def __init__(self, policy: HostPolicy, timeout: float = 15.0):
        self.policy = policy
        self._client = httpx.Client(timeout=timeout, follow_redirects=False, verify=_tls_context())

    def request(self, method: str, url: str, max_bytes: int | None = None, **kwargs) -> httpx.Response:
        """Send a request. With ``max_bytes`` the body is read in pieces and the call fails with
        ``too_large`` as soon as the limit is passed, instead of loading it all into memory."""
        try:
            self.policy.check(url)
        except GuardError as exc:
            raise AdapterError(exc.code) from None
        try:
            if max_bytes is None:
                return self._client.request(method, url, **kwargs)
            with self._client.stream(method, url, **kwargs) as resp:
                body = bytearray()
                for chunk in resp.iter_bytes():
                    body += chunk
                    if len(body) > max_bytes:
                        raise AdapterError("too_large")
                skip = ("content-encoding", "content-length")  # the body is already decoded
                headers = {k: v for k, v in resp.headers.items() if k.lower() not in skip}
                return httpx.Response(resp.status_code, headers=headers, content=bytes(body), request=resp.request)
        except httpx.TimeoutException:
            raise AdapterError("timeout") from None
        except httpx.HTTPError:
            raise AdapterError("unreachable") from None

    def get(self, url: str, **kwargs) -> httpx.Response:
        return self.request("GET", url, **kwargs)

    def close(self) -> None:
        self._client.close()


def status_to_code(status: int) -> str | None:
    """Map an HTTP status to a failure code, or None when the status is a success."""
    if status < 400:
        return None
    if status in (401, 403):
        return "forbidden"
    if status == 404:
        return "not_found"
    if status == 429 or status >= 500:
        return "unreachable"
    return "unreadable"
