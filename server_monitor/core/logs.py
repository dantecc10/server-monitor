"""Remote log tailing helpers (journalctl / syslog / dmesg)."""

from __future__ import annotations

import asyncio

from .models import Server
from .ssh import SSHConnection


SOURCES = {
    "journalctl": "journalctl -n {lines} --no-pager 2>/dev/null",
    "syslog": "tail -n {lines} /var/log/syslog 2>/dev/null",
    "messages": "tail -n {lines} /var/log/messages 2>/dev/null",
    "dmesg": "dmesg | tail -n {lines} 2>/dev/null",
}


async def tail_logs(server: Server, conn: SSHConnection, source: str = "journalctl",
                    lines: int = 100, unit: str = "", filter_text: str = "",
                    timeout: float = 15.0) -> str:
    template = SOURCES.get(source, SOURCES["journalctl"])
    cmd = template.format(lines=max(1, min(int(lines), 2000)))
    if source == "journalctl" and unit.strip():
        cmd = f"journalctl -u {unit.strip()} -n {max(1, min(int(lines), 2000))} --no-pager 2>/dev/null"
    try:
        rc, out, err = await asyncio.to_thread(conn.exec, cmd, timeout)
        text = out or err
        if filter_text.strip():
            needle = filter_text.strip().lower()
            text = "\n".join(l for l in text.splitlines() if needle in l.lower())
        return text.strip()
    except Exception as e:
        return f"error: {e}"
