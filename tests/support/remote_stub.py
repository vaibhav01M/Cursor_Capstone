"""Stub servers for Jira, Confluence, and SharePoint/Graph (T42), served through MockTransport."""

from __future__ import annotations

import httpx

JIRA_HOST = "jira.example.test"
CONF_HOST = "wiki.example.test"
GRAPH_HOST = "graph.microsoft.com"
LOGIN_HOST = "login.microsoftonline.com"
SP_HOST = "contoso.sharepoint.com"
EVIL_HOST = "evil.example.net"


def adf(*sections: tuple[str, list[str]]) -> dict:
    content = []
    for title, items in sections:
        content.append({"type": "heading", "attrs": {"level": 2}, "content": [{"type": "text", "text": title}]})
        content.append(
            {
                "type": "bulletList",
                "content": [
                    {
                        "type": "listItem",
                        "content": [{"type": "paragraph", "content": [{"type": "text", "text": i}]}],
                    }
                    for i in items
                ],
            }
        )
    return {"type": "doc", "version": 1, "content": content}


class RemoteStub:
    def __init__(self):
        self.jira_updated = "2026-01-01T00:00:00.000+0000"
        self.jira_status = 200
        self.jira_redirect_to_evil = False
        self.jira_items = ["The system shall export reports as PDF."]
        self.conf_version = 1
        self.conf_html = (
            "<h2>Functional Requirements</h2><ul><li>The system shall support single sign-on.</li></ul>"
        )
        self.sp_etag = "etag-1"
        self.sp_body = b"## Functional Requirements\nFR-1: The system shall print receipts.\n"
        self.sp_reported_size: int | None = None  # a server can report a size that is not true
        self.requests: list[httpx.Request] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        host, path = request.url.host, request.url.path
        if host == JIRA_HOST and path.startswith("/rest/api/3/issue/"):
            if self.jira_redirect_to_evil:
                return httpx.Response(302, headers={"location": f"https://{EVIL_HOST}/steal"})
            if self.jira_status != 200:
                return httpx.Response(self.jira_status, json={"errorMessages": ["SECRET-DETAIL-FROM-SERVER"]})
            fields = {
                "summary": "Sync docs",
                "updated": self.jira_updated,
                "issuetype": {"name": "Story"},
                "status": {"name": "To Do"},
                "project": {"key": "SUP", "name": "Support"},
                "description": adf(("Functional Requirements", self.jira_items)),
            }
            return httpx.Response(200, json={"key": path.rsplit("/", 1)[-1], "fields": fields})
        if host == CONF_HOST and path.startswith("/wiki/rest/api/content/"):
            return httpx.Response(
                200,
                json={
                    "id": path.rsplit("/", 1)[-1],
                    "title": "Spec page",
                    "version": {"number": self.conf_version, "when": "2026-01-02T00:00:00Z"},
                    "body": {"storage": {"value": self.conf_html}},
                },
            )
        if host == LOGIN_HOST and path.endswith("/oauth2/v2.0/token"):
            return httpx.Response(200, json={"access_token": "graph-token-NOT-REAL", "expires_in": 3600})
        if host == GRAPH_HOST and path.endswith("/driveItem"):
            return httpx.Response(
                200, json={"id": "item1", "eTag": self.sp_etag, "name": "spec.md",
                           "size": self.sp_reported_size if self.sp_reported_size is not None else len(self.sp_body),
                           "lastModifiedDateTime": "2026-01-03T00:00:00Z"},
            )
        if host == GRAPH_HOST and path.endswith("/driveItem/content"):
            return httpx.Response(302, headers={"location": f"https://{SP_HOST}/download/abc?sig=SECRETSIG123"})
        if host == SP_HOST and path == "/download/abc":
            return httpx.Response(200, content=self.sp_body)
        return httpx.Response(404, json={"message": "stub: not found"})


class Router:
    """One MockTransport for every host: GitHub goes to FakeGitHub, the rest to RemoteStub."""

    def __init__(self, github, remote: RemoteStub):
        self.github, self.remote = github, remote

    def client(self) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self.handle))

    def handle(self, request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.github.com":
            return self.github.handle(request)
        return self.remote.handle(request)
