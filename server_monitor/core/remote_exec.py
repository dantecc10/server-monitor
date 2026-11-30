"""Authorized remote command execution across selected hosts."""

from __future__ import annotations

import asyncio


async def run_command_on_servers(db, ssh, server_ids: list[str], command: str,
                                 timeout: float = 10.0) -> dict[str, dict]:
    """Run a fixed command on several hosts concurrently and collect output."""
    results: dict[str, dict] = {}
    if not command.strip():
        return results

    async def one(sid: str):
        try:
            s = await db.get_server(sid)
            if s is None:
                results[sid] = {"ok": False, "error": "server not found"}
                return
            conn = ssh.get(s)
            rc, out, err = await asyncio.to_thread(conn.exec, command, timeout)
            results[sid] = {"ok": rc == 0, "rc": rc, "stdout": out.strip(), "stderr": err.strip()}
        except Exception as e:
            results[sid] = {"ok": False, "error": str(e)}

    await asyncio.gather(*(one(sid) for sid in server_ids))
    return results
