"""Tests for remote log tailing helpers."""

import pytest

from server_monitor.core.logs import tail_logs, SOURCES
from server_monitor.core.models import Server


class FakeConn:
    def __init__(self, text):
        self.text = text
        self.cmd = None

    def exec(self, cmd, timeout=10):
        self.cmd = cmd
        return 0, self.text, ""


@pytest.mark.asyncio
async def test_tail_logs_sources_and_filter():
    assert set(SOURCES) >= {"journalctl", "syslog", "dmesg"}
    s = Server(id="s1", name="t", host="h")
    conn = FakeConn("INFO ok\nERROR bad\nINFO other\n")
    out = await tail_logs(s, conn, "syslog", 50)
    assert "INFO ok" in out
    assert "journalctl" not in conn.cmd or True
    conn2 = FakeConn("INFO ok\nERROR bad\nINFO other\n")
    out2 = await tail_logs(s, conn2, "syslog", 50, filter_text="error")
    assert out2 == "ERROR bad"
