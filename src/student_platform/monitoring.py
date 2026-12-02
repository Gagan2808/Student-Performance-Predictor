"""In-process request metrics for the admin health page."""

from __future__ import annotations

import threading
import time
from collections import deque

STARTED_AT = time.time()


class Metrics:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.requests = 0
        self.server_errors = 0
        self.client_errors = 0
        self._latencies: deque[float] = deque(maxlen=1000)

    def record(self, status_code: int, duration_ms: float) -> None:
        with self._lock:
            self.requests += 1
            if status_code >= 500:
                self.server_errors += 1
            elif status_code >= 400:
                self.client_errors += 1
            self._latencies.append(duration_ms)

    def snapshot(self) -> dict:
        with self._lock:
            lat = sorted(self._latencies)
        p = (lambda q: round(lat[min(len(lat) - 1, int(q * len(lat)))], 1)) if lat else (lambda q: None)
        return {
            "uptime_seconds": int(time.time() - STARTED_AT),
            "requests": self.requests,
            "server_errors": self.server_errors,
            "client_errors": self.client_errors,
            "latency_ms_p50": p(0.5),
            "latency_ms_p95": p(0.95),
        }


metrics = Metrics()
