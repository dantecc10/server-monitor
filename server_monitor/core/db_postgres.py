"""Optional PostgreSQL persistence adapter.

Implements the subset of the SQLite ``Database`` interface used by the app.
Enable with ``SERVER_MONITOR_DB_URL=postgresql://user:pass@host:5432/db``.
"""

from __future__ import annotations

import json
from typing import Any

import asyncpg

from .models import (
    Server, PortGroup, Port, MetricSample, PortCheck, Alert, AuthType,
    Severity, PortStatus, User, Workspace, Tunnel, Snippet, Credential,
    MaintenanceWindow, ServerTemplate,
)


def _to_pg(sql: str) -> str:
    """Convert simple `?` placeholders to `$n`."""
    out = []
    n = 0
    for ch in sql:
        if ch == "?":
            n += 1
            out.append(f"${n}")
        else:
            out.append(ch)
    return "".join(out)


SCHEMA = """
CREATE TABLE IF NOT EXISTS servers (
 id TEXT PRIMARY KEY, name TEXT, host TEXT, ssh_port INT DEFAULT 22,
 username TEXT DEFAULT '', auth_type TEXT DEFAULT 'key', key_path TEXT DEFAULT '',
 password TEXT DEFAULT '', grp TEXT DEFAULT '', client TEXT DEFAULT '', jump_host TEXT DEFAULT '',
 tags TEXT DEFAULT '[]', metrics_enabled INT DEFAULT 1, interval_s INT DEFAULT 5,
 port_interval_s INT DEFAULT 10, created_at TEXT, last_seen TEXT, status TEXT DEFAULT 'unknown',
 inventory TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS port_groups (
 id TEXT PRIMARY KEY, server_id TEXT, name TEXT, description TEXT DEFAULT '',
 color TEXT DEFAULT '#4a90d9', is_system INT DEFAULT 0, created_at TEXT
);
CREATE TABLE IF NOT EXISTS ports (
 id TEXT PRIMARY KEY, group_id TEXT, name TEXT, number INT, protocol TEXT DEFAULT 'tcp',
 check_type TEXT DEFAULT 'tcp', http_path TEXT DEFAULT '/', expected_status INT DEFAULT 200,
 timeout_s REAL DEFAULT 5, enabled INT DEFAULT 1, created_at TEXT
);
CREATE TABLE IF NOT EXISTS metrics (
 id TEXT PRIMARY KEY, server_id TEXT, ts TEXT, cpu_percent REAL, mem_percent REAL,
 mem_used_b BIGINT, mem_total_b BIGINT, disk_percent REAL, disk_used_b BIGINT,
 disk_total_b BIGINT, load1 REAL, load5 REAL, load15 REAL, net_rx_bps REAL,
 net_tx_bps REAL, proc_count INT, uptime_s REAL, error TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS alerts (
 id TEXT PRIMARY KEY, server_id TEXT, port_id TEXT, severity TEXT, kind TEXT,
 message TEXT, created_at TEXT, acknowledged_at TEXT
);
CREATE TABLE IF NOT EXISTS users (
 id TEXT PRIMARY KEY, username TEXT UNIQUE, email TEXT DEFAULT '', email_verified INT DEFAULT 0,
 password_hash TEXT, role TEXT DEFAULT 'viewer', created_at TEXT
);
CREATE TABLE IF NOT EXISTS workspaces (
 id TEXT PRIMARY KEY, name TEXT, description TEXT DEFAULT '', owner_id TEXT DEFAULT '',
 layout_json TEXT DEFAULT '{}', created_at TEXT
);
CREATE TABLE IF NOT EXISTS workspace_servers (workspace_id TEXT, server_id TEXT, PRIMARY KEY(workspace_id,server_id));
CREATE TABLE IF NOT EXISTS sessions (
 id TEXT PRIMARY KEY, workspace_id TEXT, user_id TEXT DEFAULT '', created_at TEXT,
 last_seen TEXT, view TEXT DEFAULT 'dashboard', server_id TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS email_tokens (
 id TEXT PRIMARY KEY, user_id TEXT, kind TEXT, token TEXT, created_at TEXT, used_at TEXT
);
CREATE TABLE IF NOT EXISTS snippets (
 id TEXT PRIMARY KEY, name TEXT, command TEXT, description TEXT DEFAULT '', tags TEXT DEFAULT '[]', created_at TEXT
);
CREATE TABLE IF NOT EXISTS command_history (id TEXT PRIMARY KEY, server_id TEXT, command TEXT, created_at TEXT);
CREATE INDEX IF NOT EXISTS idx_metrics_server_ts ON metrics(server_id, ts);
"""


class PostgresDatabase:
    """Drop-in subset of Database backed by asyncpg."""

    def __init__(self, dsn: str):
        self.dsn = dsn
        self._conn = None

    async def connect(self):
        self._conn = await asyncpg.connect(self.dsn)
        await self._conn.execute(SCHEMA)

    async def close(self):
        if self._conn:
            await self._conn.close()
            self._conn = None

    @property
    def conn(self):
        if self._conn is None:
            raise RuntimeError("Postgres not connected")
        return self._conn

    async def execute(self, sql, *params):
        return await self.conn.execute(_to_pg(sql), *params)

    async def fetch(self, sql, *params):
        return await self.conn.fetch(_to_pg(sql), *params)

    async def fetchrow(self, sql, *params):
        return await self.conn.fetchrow(_to_pg(sql), *params)

    # servers
    async def upsert_server(self, s: Server):
        await self.execute(
            """INSERT INTO servers (id,name,host,ssh_port,username,auth_type,key_path,password,grp,client,jump_host,tags,metrics_enabled,interval_s,port_interval_s,created_at,last_seen,status,inventory)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(id) DO UPDATE SET name=excluded.name,host=excluded.host,status=excluded.status,
            client=excluded.client,jump_host=excluded.jump_host,inventory=excluded.inventory,last_seen=excluded.last_seen""",
            s.id, s.name, s.host, s.ssh_port, s.username, s.auth_type.value, s.key_path, s.password,
            s.group, s.client, s.jump_host, json.dumps(s.tags), int(s.metrics_enabled), s.interval_s,
            s.port_interval_s, s.created_at, s.last_seen, s.status, s.inventory)

    def _server(self, r):
        return Server(id=r["id"], name=r["name"], host=r["host"], ssh_port=r["ssh_port"],
                      username=r["username"], auth_type=AuthType(r["auth_type"]), key_path=r["key_path"],
                      password=r["password"], group=r["grp"], client=r["client"] or "",
                      jump_host=r["jump_host"] or "", tags=json.loads(r["tags"] or "[]"),
                      metrics_enabled=bool(r["metrics_enabled"]), interval_s=r["interval_s"],
                      port_interval_s=r["port_interval_s"], created_at=r["created_at"],
                      last_seen=r["last_seen"], status=r["status"], inventory=r["inventory"] or "")

    async def list_servers(self):
        return [self._server(r) for r in await self.fetch("SELECT * FROM servers ORDER BY name")]

    async def get_server(self, sid):
        r = await self.fetchrow("SELECT * FROM servers WHERE id=?", sid)
        return self._server(r) if r else None

    async def delete_server(self, sid):
        await self.execute("DELETE FROM servers WHERE id=?", sid)

    async def update_server_status(self, sid, status, last_seen=None):
        await self.execute("UPDATE servers SET status=?,last_seen=? WHERE id=?", status, last_seen, sid)

    async def update_server_inventory(self, sid, inventory):
        await self.execute("UPDATE servers SET inventory=? WHERE id=?", inventory, sid)

    # metrics
    async def add_metric(self, m: MetricSample):
        await self.execute(
            """INSERT INTO metrics (id,server_id,ts,cpu_percent,mem_percent,mem_used_b,mem_total_b,disk_percent,disk_used_b,disk_total_b,load1,load5,load15,net_rx_bps,net_tx_bps,proc_count,uptime_s,error)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            m.id, m.server_id, m.ts, m.cpu_percent, m.mem_percent, m.mem_used_b, m.mem_total_b,
            m.disk_percent, m.disk_used_b, m.disk_total_b, m.load1, m.load5, m.load15,
            m.net_rx_bps, m.net_tx_bps, m.proc_count, m.uptime_s, m.error)

    async def recent_metrics(self, sid, limit=200):
        rows = await self.fetch("SELECT * FROM metrics WHERE server_id=? ORDER BY ts DESC LIMIT ?", sid, limit)
        return [MetricSample(id=r["id"], server_id=r["server_id"], ts=r["ts"], cpu_percent=r["cpu_percent"],
                             mem_percent=r["mem_percent"], mem_used_b=r["mem_used_b"], mem_total_b=r["mem_total_b"],
                             disk_percent=r["disk_percent"], disk_used_b=r["disk_used_b"], disk_total_b=r["disk_total_b"],
                             load1=r["load1"], load5=r["load5"], load15=r["load15"], net_rx_bps=r["net_rx_bps"],
                             net_tx_bps=r["net_tx_bps"], proc_count=r["proc_count"], uptime_s=r["uptime_s"],
                             error=r["error"] or "") for r in reversed(rows)]

    async def prune_metrics(self, days=14):
        await self.execute("DELETE FROM metrics WHERE ts < NOW() - INTERVAL '$1 days'", days)

    # users
    async def add_user(self, u: User):
        await self.execute(
            "INSERT INTO users (id,username,email,email_verified,password_hash,role,created_at) VALUES (?,?,?,?,?,?,?)",
            u.id, u.username, u.email, int(u.email_verified), u.password_hash, u.role, u.created_at)

    async def get_user(self, username):
        r = await self.fetchrow("SELECT * FROM users WHERE username=? OR email=?", username, username)
        return User(id=r["id"], username=r["username"], email=r["email"] or "",
                    email_verified=bool(r["email_verified"]), password_hash=r["password_hash"],
                    role=r["role"], created_at=r["created_at"]) if r else None

    async def list_users(self):
        rows = await self.fetch("SELECT * FROM users ORDER BY username")
        return [User(id=r["id"], username=r["username"], email=r["email"] or "",
                     email_verified=bool(r["email_verified"]), password_hash=r["password_hash"],
                     role=r["role"], created_at=r["created_at"]) for r in rows]

    async def set_email_verified(self, uid):
        await self.execute("UPDATE users SET email_verified=1 WHERE id=?", uid)

    async def set_password(self, uid, password_hash):
        await self.execute("UPDATE users SET password_hash=? WHERE id=?", password_hash, uid)

    async def create_email_token(self, uid, kind, token):
        import uuid
        from datetime import datetime
        await self.execute("INSERT INTO email_tokens (id,user_id,kind,token,created_at) VALUES (?,?,?,?,?)",
                           uuid.uuid4().hex[:12], uid, kind, token, datetime.utcnow().isoformat())

    async def consume_email_token(self, token, kind):
        r = await self.fetchrow("SELECT user_id FROM email_tokens WHERE token=? AND kind=? AND used_at IS NULL", token, kind)
        if not r:
            return None
        from datetime import datetime
        await self.execute("UPDATE email_tokens SET used_at=? WHERE token=?", datetime.utcnow().isoformat(), token)
        return r["user_id"]

    # workspaces / sessions
    async def add_workspace(self, w: Workspace):
        await self.execute("INSERT INTO workspaces (id,name,description,owner_id,layout_json,created_at) VALUES (?,?,?,?,?,?)",
                           w.id, w.name, w.description, w.owner_id, w.layout_json, w.created_at)

    async def list_workspaces(self):
        rows = await self.fetch("SELECT * FROM workspaces ORDER BY name")
        return [Workspace(id=r["id"], name=r["name"], description=r["description"], owner_id=r["owner_id"],
                          layout_json=r["layout_json"], created_at=r["created_at"]) for r in rows]

    async def save_layout(self, wid, layout):
        await self.execute("UPDATE workspaces SET layout_json=? WHERE id=?", json.dumps(layout), wid)

    async def get_layout(self, wid):
        r = await self.fetchrow("SELECT layout_json FROM workspaces WHERE id=?", wid)
        return json.loads(r["layout_json"]) if r else {}

    async def set_workspace_servers(self, wid, ids):
        await self.execute("DELETE FROM workspace_servers WHERE workspace_id=?", wid)
        for sid in ids:
            await self.execute("INSERT INTO workspace_servers (workspace_id,server_id) VALUES (?,?)", wid, sid)

    async def workspace_servers(self, wid):
        return [r["server_id"] for r in await self.fetch("SELECT server_id FROM workspace_servers WHERE workspace_id=?", wid)]

    async def create_session(self, wid, user_id="", view="dashboard", server_id=""):
        import uuid
        from datetime import datetime
        sid = uuid.uuid4().hex[:12]; now = datetime.utcnow().isoformat()
        await self.execute("INSERT INTO sessions (id,workspace_id,user_id,created_at,last_seen,view,server_id) VALUES (?,?,?,?,?,?,?)",
                           sid, wid, user_id, now, now, view, server_id)
        return {"id": sid, "workspace_id": wid, "user_id": user_id, "view": view, "server_id": server_id}

    async def heartbeat(self, sid, view=None, server_id=None):
        from datetime import datetime
        now = datetime.utcnow().isoformat()
        if view is not None and server_id is not None:
            await self.execute("UPDATE sessions SET last_seen=?,view=?,server_id=? WHERE id=?", now, view, server_id, sid)
        else:
            await self.execute("UPDATE sessions SET last_seen=? WHERE id=?", now, sid)

    async def list_sessions(self, wid=None):
        rows = (await self.fetch("SELECT * FROM sessions WHERE workspace_id=?", wid)) if wid else await self.fetch("SELECT * FROM sessions")
        return [{"id": r["id"], "user_id": r["user_id"], "view": r["view"], "server_id": r["server_id"], "last_seen": r["last_seen"]} for r in rows]

    async def end_session(self, sid):
        await self.execute("DELETE FROM sessions WHERE id=?", sid)

    # alerts
    async def add_alert(self, a: Alert):
        await self.execute("INSERT INTO alerts (id,server_id,port_id,severity,kind,message,created_at,acknowledged_at) VALUES (?,?,?,?,?,?,?,?)",
                           a.id, a.server_id, a.port_id, a.severity.value, a.kind, a.message, a.created_at, a.acknowledged_at)

    async def list_alerts(self, server_id=None, limit=200, unacked_only=False):
        sql = "SELECT * FROM alerts"
        conds, params = [], []
        if server_id:
            conds.append("server_id=?"); params.append(server_id)
        if unacked_only:
            conds.append("acknowledged_at IS NULL")
        if conds:
            sql += " WHERE " + " AND ".join(conds)
        sql += " ORDER BY created_at DESC LIMIT ?"; params.append(limit)
        rows = await self.fetch(sql, *params)
        return [Alert(id=r["id"], server_id=r["server_id"], port_id=r["port_id"], severity=Severity(r["severity"]),
                      kind=r["kind"], message=r["message"], created_at=r["created_at"],
                      acknowledged_at=r["acknowledged_at"]) for r in rows]

    async def ack_alert(self, aid):
        from datetime import datetime
        await self.execute("UPDATE alerts SET acknowledged_at=? WHERE id=?", datetime.utcnow().isoformat(), aid)

    # command history
    async def add_command_history(self, sid, command):
        import uuid
        from datetime import datetime
        await self.execute("INSERT INTO command_history (id,server_id,command,created_at) VALUES (?,?,?,?)",
                           uuid.uuid4().hex[:12], sid, command, datetime.utcnow().isoformat())

    async def list_command_history(self, sid=None, limit=200):
        if sid:
            rows = await self.fetch("SELECT command FROM command_history WHERE server_id=? ORDER BY created_at DESC LIMIT ?", sid, limit)
        else:
            rows = await self.fetch("SELECT command FROM command_history ORDER BY created_at DESC LIMIT ?", limit)
        return [r["command"] for r in rows]

    async def clear_command_history(self, sid=None):
        if sid:
            await self.execute("DELETE FROM command_history WHERE server_id=?", sid)
        else:
            await self.execute("DELETE FROM command_history")
