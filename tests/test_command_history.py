"""Tests for command history used by IDE-style completion."""

import pytest

from server_monitor.config import DB_PATH
from server_monitor.core.db import Database


@pytest.mark.asyncio
async def test_command_history(tmp_path):
    import server_monitor.config as cfg
    old = cfg.DB_PATH
    cfg.DB_PATH = tmp_path / "hist.db"
    try:
        db = Database(str(cfg.DB_PATH))
        await db.connect()
        await db.add_command_history("srv1", "ls -la")
        await db.add_command_history("srv1", "top")
        await db.add_command_history("srv2", "docker ps")
        assert await db.list_command_history("srv1") == ["top", "ls -la"]
        assert "docker ps" in await db.list_command_history(None)
        await db.clear_command_history("srv1")
        assert await db.list_command_history("srv1") == []
        await db.close()
    finally:
        cfg.DB_PATH = old
