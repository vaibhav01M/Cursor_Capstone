"""Builds the adapter for a source type from the configuration."""

from __future__ import annotations

from docsync.adapters.base import Adapter, AdapterError
from docsync.adapters.files import FileAdapter
from docsync.adapters.http import SafeClient
from docsync.adapters.remote import ConfluenceAdapter, JiraAdapter, SharePointAdapter
from docsync.config import Config
from docsync.security.guards import HostPolicy


class AdapterRegistry:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self._client: SafeClient | None = None
        self._cache: dict[str, Adapter] = {}

    @property
    def client(self) -> SafeClient:
        if self._client is None:
            self._client = SafeClient(HostPolicy(self.cfg.allowed_hosts(), self.cfg.test_mode))
        return self._client

    def for_source(self, source_type: str) -> Adapter:
        if source_type in self._cache:
            return self._cache[source_type]
        if source_type == "file":
            adapter: Adapter = FileAdapter(
                self.cfg.upload_dir, self.cfg.max_upload_bytes, self.cfg.max_uncompressed_bytes
            )
        elif source_type == "jira" and self.cfg.jira:
            adapter = JiraAdapter(self.cfg.jira, self.client)
        elif source_type == "confluence" and self.cfg.confluence:
            adapter = ConfluenceAdapter(self.cfg.confluence, self.client)
        elif source_type == "sharepoint" and self.cfg.sharepoint:
            adapter = SharePointAdapter(self.cfg.sharepoint, self.client)
        else:
            raise AdapterError("not_configured")
        self._cache[source_type] = adapter
        return adapter

    def close(self) -> None:
        if self._client:
            self._client.close()
