"""Injectable clock so time-dependent behavior (leases, polling) can be tested."""

from __future__ import annotations

import time
from datetime import datetime, timezone


class Clock:
    def time(self) -> float:
        return time.time()

    def iso(self) -> str:
        return datetime.fromtimestamp(self.time(), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def sleep(self, seconds: float) -> None:
        time.sleep(seconds)
