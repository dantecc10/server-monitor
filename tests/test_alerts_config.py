"""Alert thresholds configured in Settings must be honoured."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from server_monitor.core.alerts import AlertManager
from server_monitor.core.models import MetricSample, Severity


@pytest.mark.asyncio
async def test_cpu_warning_uses_configured_threshold():
    db = MagicMock()
    db.in_maintenance = AsyncMock(return_value=False)
    db.add_alert = AsyncMock()
    manager = AlertManager(db)
    sample = MetricSample(server_id="s1", cpu_percent=42.0)

    # 42% would be normal with the built-in 80% default.
    with patch("server_monitor.core.alerts.load_json_config",
               return_value={"cpu_warn": 40.0, "cpu_crit": 90.0}):
        alerts = await manager.evaluate_metric("s1", sample)

    assert any(a.kind == "cpu" and a.severity == Severity.WARN for a in alerts)
    db.add_alert.assert_awaited()


@pytest.mark.asyncio
async def test_defaults_apply_when_config_missing():
    db = MagicMock()
    db.in_maintenance = AsyncMock(return_value=False)
    db.add_alert = AsyncMock()
    manager = AlertManager(db)
    sample = MetricSample(server_id="s2", cpu_percent=42.0)

    with patch("server_monitor.core.alerts.load_json_config", return_value={}):
        alerts = await manager.evaluate_metric("s2", sample)

    assert alerts == []
