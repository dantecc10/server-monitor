"""Tests for encrypted workspace sync."""

import pytest

from server_monitor.core.db import Database
from server_monitor.core.models import Workspace, Server, PortGroup, Port
from server_monitor.core.sync import export_workspace, import_workspace


@pytest.mark.asyncio
async def test_encrypted_workspace_roundtrip(tmp_path):
    db = Database(str(tmp_path / "sync.db"))
    await db.connect()
    w = Workspace(name="Team", owner_id="u1")
    await db.add_workspace(w)
    s = Server(name="web", host="10.0.0.5", username="root")
    s.password = "secret"
    await db.upsert_server(s)
    g = PortGroup(server_id=s.id, name="System")
    await db.upsert_port_group(g)
    await db.upsert_port(Port(group_id=g.id, name="SSH", number=22))
    await db.set_workspace_servers(w.id, [s.id])

    token = await export_workspace(db, w.id, "pass123")
    assert token.startswith("gAAAAA")
    assert "secret" not in token

    imported = await import_workspace(db, token, "pass123")
    assert imported.name == "Team (imported)"
    servers = await db.list_servers()
    assert any(srv.host == "10.0.0.5" and srv.password == "" for srv in servers)
    assert len(await db.list_workspaces()) == 2
    with pytest.raises(Exception):
        await import_workspace(db, token, "wrong-pass")
    await db.close()
