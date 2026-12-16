"""SSH passwords must be encrypted at rest and never exposed by the API."""

from __future__ import annotations

import sqlite3

import pytest

from server_monitor.core.db import Database
from server_monitor.core.models import AuthType, Server


def _server(**kwargs) -> Server:
    return Server(name="web", host="10.0.0.5", username="root",
                  auth_type=AuthType.PASSWORD, password="supersecret", **kwargs)


@pytest.mark.asyncio
async def test_password_encrypted_at_rest(tmp_path, monkeypatch):
    monkeypatch.setenv("SERVER_MONITOR_KEY", "unit-test-key")
    path = str(tmp_path / "monitor.db")
    db = Database(path)
    await db.connect()
    server = _server()
    await db.upsert_server(server)

    raw = sqlite3.connect(path).execute("SELECT password FROM servers").fetchone()[0]
    assert raw.startswith("enc:")
    assert "supersecret" not in raw

    loaded = await db.get_server(server.id)
    assert loaded.password == "supersecret"
    assert (await db.list_servers())[0].password == "supersecret"
    await db.close()


@pytest.mark.asyncio
async def test_password_not_exposed_by_web_api(tmp_path, monkeypatch):
    monkeypatch.setenv("SERVER_MONITOR_KEY", "unit-test-key")
    db = Database(str(tmp_path / "monitor.db"))
    await db.connect()
    await db.upsert_server(_server())

    from server_monitor.core.scheduler import Scheduler
    from server_monitor.core.state import StateStore
    from server_monitor.core.ssh import SSHManager
    from server_monitor.ui.web.server import create_app
    from fastapi.testclient import TestClient

    state = StateStore()
    ssh = SSHManager()
    sched = Scheduler(db, state, ssh)
    app = create_app(db, state, ssh, sched)
    with TestClient(app) as client:
        response = client.get("/api/servers")
        assert response.status_code == 200
        body = response.text
        data = response.json()
        assert "supersecret" not in body
        assert data[0]["password"] == ""
        assert data[0]["has_password"] is True

    sched.stop()
    ssh.close_all()
    await db.close()
