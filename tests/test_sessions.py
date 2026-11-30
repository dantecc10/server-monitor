"""Tests for Teams session presence and workspace layout persistence."""

import pytest

from server_monitor.core.db import Database
from server_monitor.core.models import Workspace


@pytest.mark.asyncio
async def test_sessions_and_layout(tmp_path):
    db = Database(str(tmp_path / "teams.db"))
    await db.connect()
    w = Workspace(name="Team", owner_id="u1")
    await db.add_workspace(w)

    s1 = await db.create_session(w.id, "alice", "terminal", "srv1")
    s2 = await db.create_session(w.id, "bob", "dashboard", "srv2")
    presence = await db.list_sessions(w.id)
    assert {p["user_id"] for p in presence} == {"alice", "bob"}
    assert any(p["view"] == "terminal" and p["server_id"] == "srv1" for p in presence)

    await db.heartbeat(s1["id"], "dashboard", "srv2")
    presence = await db.list_sessions(w.id)
    assert next(p for p in presence if p["id"] == s1["id"])["view"] == "dashboard"

    await db.end_session(s2["id"])
    assert len(await db.list_sessions(w.id)) == 1

    await db.save_layout(w.id, {"split_view": True, "panes": ["dashboard", "terminal"]})
    assert await db.get_layout(w.id) == {"split_view": True, "panes": ["dashboard", "terminal"]}
    await db.close()
