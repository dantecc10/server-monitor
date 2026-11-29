"""Shared in-memory state, thread/async safe."""

from __future__ import annotations

import asyncio
from typing import Any, Optional

from .models import MetricSample, PortCheck


class StateStore:
    def __init__(self):
        self._lock = asyncio.Lock()
        self.servers: dict[str, dict[str, Any]] = {}   # server_id -> info
        self.online: bool = True
        self.latest_metrics: dict[str, MetricSample] = {}
        self.metrics_history: dict[str, list[MetricSample]] = {}
        self.latest_port_checks: dict[str, dict[str, PortCheck]] = {}  # server_id -> {port_id: check}
        self.alerts: list[Any] = []

    async def set_metric(self, server_id: str, m: MetricSample) -> None:
        async with self._lock:
            self.latest_metrics[server_id] = m
            hist = self.metrics_history.setdefault(server_id, [])
            hist.append(m)
            if len(hist) > 5000:
                del hist[: len(hist) - 5000]

    async def get_metric(self, server_id: str) -> Optional[MetricSample]:
        async with self._lock:
            return self.latest_metrics.get(server_id)

    async def get_history(self, server_id: str, limit: int = 200) -> list[MetricSample]:
        async with self._lock:
            hist = self.metrics_history.get(server_id, [])
            return list(hist[-limit:])

    async def set_port_check(self, server_id: str, port_id: str, check: PortCheck) -> None:
        async with self._lock:
            self.latest_port_checks.setdefault(server_id, {})[port_id] = check

    async def get_port_checks(self, server_id: str) -> dict[str, PortCheck]:
        async with self._lock:
            return dict(self.latest_port_checks.get(server_id, {}))

    async def set_server_status(self, server_id: str, status: str) -> None:
        async with self._lock:
            info = self.servers.setdefault(server_id, {})
            info["status"] = status

    def set_server_info_sync(self, server_id: str, info: dict[str, Any]) -> None:
        self.servers[server_id] = {**self.servers.get(server_id, {}), **info}