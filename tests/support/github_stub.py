"""In-memory GitHub Git Data API stub (T41). Used through ``httpx.MockTransport``."""

from __future__ import annotations

import base64
import hashlib
import json
import re

import httpx

from docsync.publish.github import git_blob_sha

REPO = "/repos/acme/docs"


class FakeGitHub:
    def __init__(self, branch: str = "main", empty: bool = False):
        self.branch = branch
        self.blobs: dict[str, str] = {}
        self.trees: dict[str, dict[str, str]] = {}
        self.commits: dict[str, dict] = {}
        self.tip: str | None = None
        self.counter = 0
        self.mode = "ok"  # ok | unauthorized | protected | down | race_once
        self.requests: list[tuple[str, str]] = []
        self.seen_headers: list[dict] = []
        self.force_values: list[object] = []
        if not empty:
            self.tip = self._commit({}, [], "initial")

    # -- helpers -----------------------------------------------------------------------
    def _sha(self, label: str) -> str:
        self.counter += 1
        return hashlib.sha1(f"{label}-{self.counter}".encode()).hexdigest()  # noqa: S324

    def _tree(self, entries: dict[str, str]) -> str:
        sha = self._sha("tree")
        self.trees[sha] = dict(entries)
        return sha

    def _commit(self, entries: dict[str, str], parents: list[str], message: str) -> str:
        sha = self._sha("commit")
        self.commits[sha] = {"tree": self._tree(entries), "parents": parents, "message": message}
        return sha

    def files(self) -> dict[str, str]:
        if not self.tip:
            return {}
        tree = self.trees[self.commits[self.tip]["tree"]]
        return {p: self.blobs[s] for p, s in tree.items()}

    def commit_count(self) -> int:
        n, sha = 0, self.tip
        while sha:
            n += 1
            parents = self.commits[sha]["parents"]
            sha = parents[0] if parents else None
        return n

    def last_message(self) -> str:
        return self.commits[self.tip]["message"] if self.tip else ""

    def external_commit(self) -> None:
        """Another writer moves the branch (simulates a concurrent push)."""
        tree = dict(self.trees[self.commits[self.tip]["tree"]]) if self.tip else {}
        content = "other writer"
        sha = git_blob_sha(content)
        self.blobs[sha] = content
        tree["OTHER.md"] = sha
        self.tip = self._commit(tree, [self.tip] if self.tip else [], "external")

    # -- transport ---------------------------------------------------------------------
    def client(self) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self.handle))

    def handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.requests.append((request.method, path))
        self.seen_headers.append(dict(request.headers))
        if self.mode == "unauthorized":
            return httpx.Response(401, json={"message": "Bad credentials"})
        if self.mode == "down":
            return httpx.Response(503, json={"message": "unavailable"})
        if not path.startswith(REPO):
            return httpx.Response(404, json={"message": "Not Found"})
        sub = path[len(REPO):]
        body = json.loads(request.content) if request.content else {}

        if request.method == "GET" and sub == f"/git/ref/heads/{self.branch}":
            if not self.tip:
                return httpx.Response(404, json={"message": "Not Found"})
            return httpx.Response(200, json={"object": {"sha": self.tip}})
        if request.method == "GET" and (m := re.fullmatch(r"/git/commits/(\w+)", sub)):
            c = self.commits.get(m.group(1))
            if not c:
                return httpx.Response(404, json={"message": "Not Found"})
            return httpx.Response(200, json={"tree": {"sha": c["tree"]}})
        if request.method == "GET" and (m := re.fullmatch(r"/git/trees/(\w+)", sub)):
            t = self.trees.get(m.group(1))
            if t is None:
                return httpx.Response(404, json={"message": "Not Found"})
            return httpx.Response(
                200, json={"tree": [{"path": p, "sha": s, "type": "blob"} for p, s in t.items()]}
            )
        if request.method == "POST" and sub == "/git/blobs":
            sha = git_blob_sha(body["content"])
            self.blobs[sha] = body["content"]
            return httpx.Response(201, json={"sha": sha})
        if request.method == "POST" and sub == "/git/trees":
            base = dict(self.trees[body["base_tree"]])
            for e in body["tree"]:
                base[e["path"]] = e["sha"]
            return httpx.Response(201, json={"sha": self._tree(base)})
        if request.method == "POST" and sub == "/git/commits":
            sha = self._sha("commit")
            self.commits[sha] = {"tree": body["tree"], "parents": body["parents"], "message": body["message"]}
            return httpx.Response(201, json={"sha": sha})
        if request.method == "PATCH" and sub == f"/git/refs/heads/{self.branch}":
            self.force_values.append(body.get("force"))
            if self.mode == "protected":
                return httpx.Response(403, json={"message": "Protected branch update failed"})
            if self.mode == "race_once":
                self.mode = "ok"
                self.external_commit()
            if self.commits[body["sha"]]["parents"] != [self.tip]:
                return httpx.Response(422, json={"message": "Update is not a fast forward"})
            self.tip = body["sha"]
            return httpx.Response(200, json={"object": {"sha": self.tip}})
        if request.method == "PUT" and sub.startswith("/contents/"):
            if self.tip:
                return httpx.Response(422, json={"message": "exists"})
            name = sub[len("/contents/"):]
            content = base64.b64decode(body["content"]).decode()
            blob = git_blob_sha(content)
            self.blobs[blob] = content
            self.tip = self._commit({name: blob}, [], body["message"])
            return httpx.Response(201, json={"commit": {"sha": self.tip}})
        return httpx.Response(404, json={"message": "Not Found"})
