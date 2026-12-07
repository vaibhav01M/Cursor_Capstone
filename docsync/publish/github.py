"""GitHub publisher (T32): Git Data API, fast-forward only, never a force push.

Retries up to 3 attempts. A non-fast-forward update rebuilds the tree on the new tip. A
protected branch ends as ``push_rejected``. Tokens never appear in messages or logs.
"""

from __future__ import annotations

import base64
import hashlib
from dataclasses import dataclass

from docsync.adapters.base import AdapterError
from docsync.adapters.http import SafeClient
from docsync.clock import Clock

ATTEMPTS = 3


class PublishError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass
class PublishResult:
    commit_sha: str | None
    note: str


def git_blob_sha(content: str) -> str:
    data = content.encode("utf-8")
    return hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()  # noqa: S324


class GitHubPublisher:
    def __init__(self, cfg: dict, client: SafeClient, clock: Clock | None = None):
        self.cfg, self.client, self.clock = cfg, client, clock or Clock()
        base = (cfg.get("base_url") or "https://api.github.com").rstrip("/")
        self.repo = f"{base}/repos/{cfg['owner']}/{cfg['repo']}"
        self.branch = cfg["branch"]
        self._headers = {
            "Authorization": f"Bearer {cfg['token']}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "docsync",
        }

    # -- HTTP helpers ------------------------------------------------------------------
    def _call(self, method: str, path: str, **kw):
        try:
            return self.client.request(method, f"{self.repo}{path}", headers=self._headers, **kw)
        except AdapterError as exc:
            if exc.code in ("timeout", "unreachable"):
                raise PublishError("github_unreachable") from None
            raise PublishError(exc.code) from None

    @staticmethod
    def _message(resp) -> str:
        try:
            return str(resp.json().get("message", "")).lower()
        except ValueError:
            return ""

    def _check_common(self, resp) -> None:
        if resp.status_code in (401,):
            raise PublishError("github_auth")
        if resp.status_code >= 500 or resp.status_code == 429:
            raise PublishError("github_unreachable")

    # -- publish -----------------------------------------------------------------------
    def publish(self, files: dict[str, str], message: str) -> PublishResult:
        last_error = "github_unreachable"
        bootstrapped = False
        attempt = 0
        while attempt < ATTEMPTS:
            try:
                return self._publish_once(files, message)
            except _BranchMissing:
                if bootstrapped:
                    raise PublishError("branch_not_found") from None
                self._bootstrap(files, message)
                bootstrapped = True
                continue  # bootstrapping does not count as an attempt
            except _NotFastForward:
                last_error = "push_rejected"
            except PublishError as exc:
                if exc.code != "github_unreachable":
                    raise
                last_error = exc.code
            attempt += 1
            if attempt < ATTEMPTS:
                self.clock.sleep(0.2 * 2**attempt)
        raise PublishError(last_error)

    def _publish_once(self, files: dict[str, str], message: str) -> PublishResult:
        resp = self._call("GET", f"/git/ref/heads/{self.branch}")
        if resp.status_code == 404:
            raise _BranchMissing
        self._check_common(resp)
        if resp.status_code in (403,):
            raise PublishError("github_auth")
        if resp.status_code != 200:
            raise PublishError("github_unreachable")
        tip = resp.json()["object"]["sha"]

        commit = self._call("GET", f"/git/commits/{tip}")
        self._check_common(commit)
        if commit.status_code != 200:
            raise PublishError("github_unreachable")
        tree_sha = commit.json()["tree"]["sha"]
        tree = self._call("GET", f"/git/trees/{tree_sha}", params={"recursive": "1"})
        self._check_common(tree)
        if tree.status_code != 200:
            raise PublishError("github_unreachable")
        existing = {e["path"]: e["sha"] for e in tree.json().get("tree", []) if e.get("type") == "blob"}

        changed = {p: c for p, c in files.items() if existing.get(p) != git_blob_sha(c)}
        if not changed:
            return PublishResult(None, "No changes to publish")

        entries = []
        for path, content in sorted(changed.items()):
            blob = self._call("POST", "/git/blobs", json={"content": content, "encoding": "utf-8"})
            self._check_common(blob)
            if blob.status_code not in (200, 201):
                raise PublishError("push_rejected")
            entries.append({"path": path, "mode": "100644", "type": "blob", "sha": blob.json()["sha"]})
        new_tree = self._call("POST", "/git/trees", json={"base_tree": tree_sha, "tree": entries})
        self._check_common(new_tree)
        if new_tree.status_code not in (200, 201):
            raise PublishError("push_rejected")
        new_commit = self._call(
            "POST", "/git/commits",
            json={"message": message, "tree": new_tree.json()["sha"], "parents": [tip]},
        )
        self._check_common(new_commit)
        if new_commit.status_code not in (200, 201):
            raise PublishError("push_rejected")
        sha = new_commit.json()["sha"]
        update = self._call(
            "PATCH", f"/git/refs/heads/{self.branch}", json={"sha": sha, "force": False}
        )
        self._check_common(update)
        if update.status_code == 200:
            return PublishResult(sha, "Published")
        text = self._message(update)
        if update.status_code == 422 and "fast forward" in text:
            raise _NotFastForward
        if update.status_code in (403, 422, 409):
            raise PublishError("push_rejected")
        raise PublishError("github_unreachable")

    def _bootstrap(self, files: dict[str, str], message: str) -> None:
        """An empty repository has no branch. Create the first file through the Contents API,
        which creates the branch and the first commit. The rest follows the normal path."""
        path = sorted(files)[0]
        resp = self._call(
            "PUT", f"/contents/{path}",
            json={
                "message": message,
                "content": base64.b64encode(files[path].encode("utf-8")).decode(),
                "branch": self.branch,
            },
        )
        self._check_common(resp)
        if resp.status_code not in (200, 201):
            raise PublishError("branch_not_found")


class _BranchMissing(Exception):
    pass


class _NotFastForward(Exception):
    pass
