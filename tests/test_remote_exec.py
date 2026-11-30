"""Tests for authorized multi-host command execution."""

import pytest

from server_monitor.core.models import Server
from server_monitor.core.remote_exec import run_command_on_servers


class FakeDB:
    async def get_server(self, sid):
        return Server(id=sid, name=sid, host="h") if sid != "missing" else None


class FakeConn:
    def exec(self, cmd, timeout=10):
        return 0, f"output of {cmd}", ""


class FakeSSH:
    def get(self, s):
        return FakeConn()


@pytest.mark.asyncio
async def test_run_command_on_servers():
    res = await run_command_on_servers(FakeDB(), FakeSSH(), ["a", "b", "missing"], "uptime")
    assert res["a"]["ok"] and "uptime" in res["a"]["stdout"]
    assert res["b"]["ok"]
    assert res["missing"]["ok"] is False
    assert await run_command_on_servers(FakeDB(), FakeSSH(), ["a"], "  ") == {}
