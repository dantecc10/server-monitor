"""Smoke tests for the web API (Playwright not required)."""

import pytest

from server_monitor.config import DB_PATH
from server_monitor.core.db import Database
from server_monitor.core.state import StateStore
from server_monitor.core.ssh import SSHManager
from server_monitor.core.scheduler import Scheduler
from server_monitor.ui.web.server import create_app


@pytest.mark.asyncio
async def test_servers_endpoint(tmp_path):
    # use temporary DB by monkeypatching module path
    import server_monitor.config as config
    old = config.DB_PATH
    config.DB_PATH = tmp_path / "test.db"
    try:
        db = Database(str(config.DB_PATH))
        await db.connect()
        state = StateStore()
        ssh = SSHManager()
        sched = Scheduler(db, state, ssh)
        app = create_app(db, state, ssh, sched)
        from fastapi.testclient import TestClient
        with TestClient(app) as c:
            r = c.get("/api/servers")
            assert r.status_code == 200
            assert r.json() == []
            r = c.get("/api/status")
            assert r.status_code == 200
            assert "online" in r.json()
        sched.stop()
        ssh.close_all()
        await db.close()
    finally:
        config.DB_PATH = old
