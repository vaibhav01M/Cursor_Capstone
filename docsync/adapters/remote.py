"""Read-only adapters for Jira, Confluence, and SharePoint (T20, T21, T22)."""

from __future__ import annotations

import base64
import json
import re
import tempfile
import time
from pathlib import Path
from urllib.parse import quote, urlparse

from docsync.adapters.base import Adapter, AdapterError, FetchResult
from docsync.adapters.http import SafeClient, status_to_code
from docsync.parsers import kind_for_name

_ISSUE_KEY = re.compile(r"\b([A-Z][A-Z0-9]+-\d+)\b")
_PAGE_ID = re.compile(r"/pages/(\d+)")
MAX_REMOTE_BYTES = 200 * 1024 * 1024
MAX_JSON_BYTES = 20 * 1024 * 1024


def _basic(email: str, token: str) -> str:
    return "Basic " + base64.b64encode(f"{email}:{token}".encode()).decode()


def _json(resp) -> dict:
    try:
        data = resp.json()
    except ValueError:
        raise AdapterError("parse_error") from None
    if not isinstance(data, dict):
        raise AdapterError("parse_error")
    return data


def _check(resp) -> None:
    code = status_to_code(resp.status_code)
    if code:
        raise AdapterError(code)


def _write_temp(data: bytes, suffix: str) -> str:
    fd = tempfile.NamedTemporaryFile(delete=False, suffix=suffix, prefix="docsync-")
    try:
        fd.write(data)
    finally:
        fd.close()
    return fd.name


# --- Jira ---------------------------------------------------------------------------------
class JiraAdapter(Adapter):
    source_type = "jira"
    FIELDS = "summary,description,status,issuetype,project,reporter,assignee,updated,parent"

    def __init__(self, cfg: dict, client: SafeClient):
        self.cfg, self.client = cfg, client

    def _key(self, source: dict) -> str:
        m = _ISSUE_KEY.search(source["location"])
        if not m:
            raise AdapterError("url_invalid")
        return m.group(1)

    def _issue(self, key: str, fields: str) -> dict:
        base = self.cfg["base_url"].rstrip("/")
        api = self.cfg.get("api_path", "/rest/api/3")
        resp = self.client.get(
            f"{base}{api}/issue/{quote(key)}",
            params={"fields": fields},
            max_bytes=MAX_JSON_BYTES,
            headers={
                "Authorization": _basic(self.cfg["email"], self.cfg["api_token"]),
                "Accept": "application/json",
            },
        )
        _check(resp)
        return _json(resp)

    def fingerprint(self, source: dict) -> str:
        key = self._key(source)
        updated = (self._issue(key, "updated").get("fields") or {}).get("updated", "")
        return f"{key}:{updated}"

    def fetch(self, source: dict) -> FetchResult:
        key = self._key(source)
        issue = self._issue(key, self.FIELDS)
        f = issue.get("fields") or {}
        parent = f.get("parent") or {}
        normalized = {
            "key": issue.get("key", key),
            "summary": f.get("summary") or "",
            "issuetype": (f.get("issuetype") or {}).get("name", ""),
            "status": (f.get("status") or {}).get("name", ""),
            "project": {
                "key": (f.get("project") or {}).get("key", ""),
                "name": (f.get("project") or {}).get("name", ""),
            },
            "reporter": (f.get("reporter") or {}).get("displayName", ""),
            "assignee": (f.get("assignee") or {}).get("displayName", ""),
            "parent_summary": ((parent.get("fields") or {}).get("summary", "")),
            "description": f.get("description"),
            "updated": f.get("updated", ""),
        }
        path = _write_temp(json.dumps(normalized).encode("utf-8"), ".json")
        return FetchResult(
            path=path,
            kind="jira",
            fingerprint=f"{normalized['key']}:{normalized['updated']}",
            name=f"{normalized['key']} {normalized['summary']}".strip(),
            recency=normalized["updated"],
            temporary=True,
        )


# --- Confluence ---------------------------------------------------------------------------
class ConfluenceAdapter(Adapter):
    source_type = "confluence"

    def __init__(self, cfg: dict, client: SafeClient):
        self.cfg, self.client = cfg, client

    def _page(self, source: dict, expand: str) -> dict:
        m = _PAGE_ID.search(source["location"])
        if not m:
            raise AdapterError("url_invalid")
        base = self.cfg["base_url"].rstrip("/")
        resp = self.client.get(
            f"{base}/wiki/rest/api/content/{m.group(1)}",
            params={"expand": expand},
            max_bytes=MAX_JSON_BYTES,
            headers={
                "Authorization": _basic(self.cfg["email"], self.cfg["api_token"]),
                "Accept": "application/json",
            },
        )
        _check(resp)
        return _json(resp)

    @staticmethod
    def _fp(page: dict) -> str:
        return f"{page.get('id', '')}:{(page.get('version') or {}).get('number', '')}"

    def fingerprint(self, source: dict) -> str:
        return self._fp(self._page(source, "version"))

    def fetch(self, source: dict) -> FetchResult:
        page = self._page(source, "body.storage,version")
        body = (((page.get("body") or {}).get("storage")) or {}).get("value") or ""
        if not body.strip():
            raise AdapterError("empty")
        path = _write_temp(body.encode("utf-8"), ".html")
        return FetchResult(
            path=path,
            kind="confluence",
            fingerprint=self._fp(page),
            name=str(page.get("title") or source["display_name"]),
            recency=str((page.get("version") or {}).get("when", "")),
            temporary=True,
        )


# --- SharePoint (Microsoft Graph, app-only) ------------------------------------------------
class SharePointAdapter(Adapter):
    source_type = "sharepoint"

    def __init__(self, cfg: dict, client: SafeClient):
        self.cfg, self.client = cfg, client
        self._token: tuple[str, float] | None = None

    @property
    def graph(self) -> str:
        return (self.cfg.get("graph_base_url") or "https://graph.microsoft.com").rstrip("/")

    @property
    def login(self) -> str:
        return (self.cfg.get("login_base_url") or "https://login.microsoftonline.com").rstrip("/")

    def _bearer(self) -> str:
        if self._token and self._token[1] > time.time() + 60:
            return self._token[0]
        resp = self.client.request(
            "POST",
            f"{self.login}/{self.cfg['tenant_id']}/oauth2/v2.0/token",
            data={
                "grant_type": "client_credentials",
                "client_id": self.cfg["client_id"],
                "client_secret": self.cfg["client_secret"],
                "scope": "https://graph.microsoft.com/.default",
            },
        )
        _check(resp)
        data = _json(resp)
        token = data.get("access_token")
        if not token:
            raise AdapterError("forbidden")
        self._token = (token, time.time() + int(data.get("expires_in", 300)))
        return token

    def _item(self, source: dict) -> dict:
        url = source["location"]
        host = (urlparse(url).hostname or "").lower()
        if host not in {h.lower() for h in self.cfg.get("allowed_hosts", [])}:
            raise AdapterError("host_not_allowed")
        share_id = "u!" + base64.urlsafe_b64encode(url.encode()).decode().rstrip("=")
        resp = self.client.get(
            f"{self.graph}/v1.0/shares/{share_id}/driveItem",
            max_bytes=MAX_JSON_BYTES,
            headers={"Authorization": f"Bearer {self._bearer()}"},
        )
        _check(resp)
        return _json(resp)

    @staticmethod
    def _fp(item: dict) -> str:
        return f"{item.get('id', '')}:{item.get('eTag', '')}"

    def fingerprint(self, source: dict) -> str:
        return self._fp(self._item(source))

    def fetch(self, source: dict) -> FetchResult:
        item = self._item(source)
        name = str(item.get("name") or "")
        kind = kind_for_name(name)
        if kind is None:
            raise AdapterError("unsupported")
        if int(item.get("size") or 0) > MAX_REMOTE_BYTES:
            raise AdapterError("too_large")
        share_id = "u!" + base64.urlsafe_b64encode(source["location"].encode()).decode().rstrip("=")
        resp = self.client.get(
            f"{self.graph}/v1.0/shares/{share_id}/driveItem/content",
            max_bytes=MAX_REMOTE_BYTES,
            headers={"Authorization": f"Bearer {self._bearer()}"},
        )
        if resp.status_code in (301, 302, 303, 307, 308):
            # One manual hop to the pre-signed download URL. The Authorization header is not
            # sent, and the target must pass the same host policy.
            target = resp.headers.get("location", "")
            resp = self.client.get(target, max_bytes=MAX_REMOTE_BYTES)
        _check(resp)
        data = resp.content
        if not data:
            raise AdapterError("empty")
        if len(data) > MAX_REMOTE_BYTES:
            raise AdapterError("too_large")
        path = _write_temp(data, Path(name).suffix or ".bin")
        return FetchResult(
            path=path,
            kind=kind,
            fingerprint=self._fp(item),
            name=name,
            recency=str(item.get("lastModifiedDateTime", "")),
            temporary=True,
        )
