"""Async SQLite persistence layer (aiosqlite)."""

from __future__ import annotations

import json
import time
from typing import Any, Optional

import aiosqlite

from .models import Server, PortGroup, Port, MetricSample, PortCheck, Alert, AuthType, MaintenanceWindow, ServerTemplate, Snippet, Credential, Tunnel, User, Workspace
from . import crypto

_ENC_PREFIX = "enc:"


def _encode_secret(value: str) -> str:
    if not value or value.startswith(_ENC_PREFIX):
        return value
    return _ENC_PREFIX + crypto.encrypt(value, crypto.get_passphrase())


def _decode_secret(value: str) -> str:
    if not value or not value.startswith(_ENC_PREFIX):
        return value
    return crypto.decrypt(value[len(_ENC_PREFIX):], crypto.get_passphrase())


SCHEMA = """
CREATE TABLE IF NOT EXISTS servers (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    host TEXT NOT NULL,
    ssh_port INTEGER NOT NULL DEFAULT 22,
    username TEXT NOT NULL DEFAULT '',
    auth_type TEXT NOT NULL DEFAULT 'key',
    key_path TEXT NOT NULL DEFAULT '',
    password TEXT NOT NULL DEFAULT '',
    grp TEXT NOT NULL DEFAULT '',
    tags TEXT NOT NULL DEFAULT '[]',
    metrics_enabled INTEGER NOT NULL DEFAULT 1,
    interval_s INTEGER NOT NULL DEFAULT 5,
    port_interval_s INTEGER NOT NULL DEFAULT 10,
    created_at TEXT NOT NULL,
    last_seen TEXT,
    status TEXT NOT NULL DEFAULT 'unknown'
);

CREATE TABLE IF NOT EXISTS port_groups (
    id TEXT PRIMARY KEY,
    server_id TEXT,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    color TEXT NOT NULL DEFAULT '#4a90d9',
    is_system INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    FOREIGN KEY(server_id) REFERENCES servers(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS ports (
    id TEXT PRIMARY KEY,
    group_id TEXT NOT NULL,
    name TEXT NOT NULL,
    number INTEGER NOT NULL,
    protocol TEXT NOT NULL DEFAULT 'tcp',
    check_type TEXT NOT NULL DEFAULT 'tcp',
    http_path TEXT NOT NULL DEFAULT '/',
    expected_status INTEGER NOT NULL DEFAULT 200,
    timeout_s REAL NOT NULL DEFAULT 5.0,
    enabled INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    FOREIGN KEY(group_id) REFERENCES port_groups(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS metrics (
    id TEXT PRIMARY KEY,
    server_id TEXT NOT NULL,
    ts TEXT NOT NULL,
    cpu_percent REAL NOT NULL DEFAULT 0,
    mem_percent REAL NOT NULL DEFAULT 0,
    mem_used_b INTEGER NOT NULL DEFAULT 0,
    mem_total_b INTEGER NOT NULL DEFAULT 0,
    disk_percent REAL NOT NULL DEFAULT 0,
    disk_used_b INTEGER NOT NULL DEFAULT 0,
    disk_total_b INTEGER NOT NULL DEFAULT 0,
    load1 REAL NOT NULL DEFAULT 0,
    load5 REAL NOT NULL DEFAULT 0,
    load15 REAL NOT NULL DEFAULT 0,
    net_rx_bps REAL NOT NULL DEFAULT 0,
    net_tx_bps REAL NOT NULL DEFAULT 0,
    proc_count INTEGER NOT NULL DEFAULT 0,
    uptime_s REAL NOT NULL DEFAULT 0,
    error TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS port_checks (
    id TEXT PRIMARY KEY,
    port_id TEXT NOT NULL,
    server_id TEXT NOT NULL,
    ts TEXT NOT NULL,
    status TEXT NOT NULL,
    latency_ms REAL NOT NULL DEFAULT 0,
    http_status INTEGER NOT NULL DEFAULT 0,
    message TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS alerts (
    id TEXT PRIMARY KEY,
    server_id TEXT NOT NULL,
    port_id TEXT,
    severity TEXT NOT NULL,
    kind TEXT NOT NULL,
    message TEXT NOT NULL,
    created_at TEXT NOT NULL,
    acknowledged_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_metrics_server_ts ON metrics(server_id, ts);
CREATE INDEX IF NOT EXISTS idx_port_checks_port_ts ON port_checks(port_id, ts);
CREATE INDEX IF NOT EXISTS idx_alerts_server ON alerts(server_id, created_at);

CREATE TABLE IF NOT EXISTS maintenance_windows (
    id TEXT PRIMARY KEY,
    server_id TEXT,
    name TEXT NOT NULL,
    start TEXT NOT NULL,
    end TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    FOREIGN KEY(server_id) REFERENCES servers(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_maint_server ON maintenance_windows(server_id, start, end);

CREATE TABLE IF NOT EXISTS command_history (
    id TEXT PRIMARY KEY,
    server_id TEXT NOT NULL DEFAULT '',
    command TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    username TEXT NOT NULL UNIQUE,
    email TEXT NOT NULL DEFAULT '',
    email_verified INTEGER NOT NULL DEFAULT 0,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'viewer',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS workspaces (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    owner_id TEXT NOT NULL DEFAULT '',
    layout_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS share_links (
    id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL,
    token TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'viewer',
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS chat_messages (
    id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL,
    user_id TEXT NOT NULL DEFAULT '',
    message TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_log (
    id TEXT PRIMARY KEY,
    actor TEXT NOT NULL DEFAULT '',
    action TEXT NOT NULL,
    target_type TEXT NOT NULL DEFAULT '',
    target_id TEXT NOT NULL DEFAULT '',
    details TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS invitations (
    id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL,
    email TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'viewer',
    token TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    invited_by TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    responded_at TEXT
);

CREATE TABLE IF NOT EXISTS email_tokens (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    token TEXT NOT NULL,
    created_at TEXT NOT NULL,
    used_at TEXT
);

CREATE TABLE IF NOT EXISTS workspace_shares (
    workspace_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'viewer',
    PRIMARY KEY (workspace_id, user_id),
    FOREIGN KEY(workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS host_shares (
    server_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'viewer',
    PRIMARY KEY (server_id, user_id),
    FOREIGN KEY(server_id) REFERENCES servers(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL,
    user_id TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    last_seen TEXT NOT NULL,
    view TEXT NOT NULL DEFAULT 'dashboard',
    server_id TEXT NOT NULL DEFAULT '',
    FOREIGN KEY(workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS workspace_servers (
    workspace_id TEXT NOT NULL,
    server_id TEXT NOT NULL,
    PRIMARY KEY (workspace_id, server_id),
    FOREIGN KEY(workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE,
    FOREIGN KEY(server_id) REFERENCES servers(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS tunnels (
    id TEXT PRIMARY KEY,
    server_id TEXT NOT NULL,
    name TEXT NOT NULL,
    kind TEXT NOT NULL,
    local_port INTEGER NOT NULL DEFAULT 0,
    remote_host TEXT NOT NULL DEFAULT '',
    remote_port INTEGER NOT NULL DEFAULT 0,
    enabled INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    FOREIGN KEY(server_id) REFERENCES servers(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS credentials (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    username TEXT NOT NULL DEFAULT '',
    host TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS snippets (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    command TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    tags TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS offline_queue (
    id TEXT PRIMARY KEY,
    op TEXT NOT NULL,
    payload TEXT NOT NULL,
    created_at TEXT NOT NULL,
    synced INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS server_templates (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    groups_json TEXT NOT NULL DEFAULT '[]',
    ports_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL
);
"""


class Database:
    def __init__(self, path: str):
        self.path = path
        self._conn: Optional[aiosqlite.Connection] = None

    async def connect(self) -> None:
        self._conn = await aiosqlite.connect(self.path)
        self._conn.row_factory = aiosqlite.Row
        await self._conn.execute("PRAGMA journal_mode=WAL;")
        await self._conn.execute("PRAGMA busy_timeout=5000;")
        await self._conn.executescript(SCHEMA)
        # migrations
        for col, ddl in (("client", "ALTER TABLE servers ADD COLUMN client TEXT NOT NULL DEFAULT ''"),
                         ("inventory", "ALTER TABLE servers ADD COLUMN inventory TEXT NOT NULL DEFAULT ''"),
                         ("jump_host", "ALTER TABLE servers ADD COLUMN jump_host TEXT NOT NULL DEFAULT ''"),
                         ("email", "ALTER TABLE users ADD COLUMN email TEXT NOT NULL DEFAULT ''"),
                         ("email_verified", "ALTER TABLE users ADD COLUMN email_verified INTEGER NOT NULL DEFAULT 0")):
            try:
                await self._conn.execute(ddl)
            except Exception:
                pass
        # Migrate legacy plaintext SSH passwords to encrypted storage.
        try:
            cur = await self._conn.execute(
                "SELECT id, password FROM servers WHERE password != '' AND password NOT LIKE ?",
                (_ENC_PREFIX + "%",),
            )
            for row in await cur.fetchall():
                await self._conn.execute(
                    "UPDATE servers SET password=? WHERE id=?",
                    (_encode_secret(row["password"]), row["id"]),
                )
        except Exception:
            pass
        await self._conn.commit()
        try:
            from pathlib import Path
            Path(self.path).chmod(0o600)
        except Exception:
            pass

    async def close(self) -> None:
        if self._conn:
            await self._conn.close()
            self._conn = None

    @property
    def conn(self) -> aiosqlite.Connection:
        if self._conn is None:
            raise RuntimeError("Database not connected")
        return self._conn

    # ---------- servers ----------
    async def upsert_server(self, s: Server) -> None:
        await self.conn.execute(
            """INSERT INTO servers (id,name,host,ssh_port,username,auth_type,key_path,password,grp,client,jump_host,tags,metrics_enabled,interval_s,port_interval_s,created_at,last_seen,status,inventory)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(id) DO UPDATE SET
            name=excluded.name,host=excluded.host,ssh_port=excluded.ssh_port,username=excluded.username,
            auth_type=excluded.auth_type,key_path=excluded.key_path,password=excluded.password,grp=excluded.grp,
            client=excluded.client,jump_host=excluded.jump_host,tags=excluded.tags,metrics_enabled=excluded.metrics_enabled,interval_s=excluded.interval_s,
            port_interval_s=excluded.port_interval_s,last_seen=excluded.last_seen,status=excluded.status,inventory=excluded.inventory""",
            (s.id, s.name, s.host, s.ssh_port, s.username, s.auth_type.value, s.key_path, _encode_secret(s.password),
             s.group, s.client, s.jump_host, json.dumps(s.tags), int(s.metrics_enabled), s.interval_s, s.port_interval_s,
             s.created_at, s.last_seen, s.status, s.inventory),
        )
        await self.conn.commit()

    async def delete_server(self, server_id: str) -> None:
        await self.conn.execute("DELETE FROM servers WHERE id=?", (server_id,))
        await self.conn.commit()

    async def list_servers(self) -> list[Server]:
        cur = await self.conn.execute("SELECT * FROM servers ORDER BY name")
        rows = await cur.fetchall()
        out = []
        for r in rows:
            out.append(Server(
                id=r["id"], name=r["name"], host=r["host"], ssh_port=r["ssh_port"],
                username=r["username"], auth_type=AuthType(r["auth_type"]) if r["auth_type"] else AuthType.KEY, key_path=r["key_path"],
                password=_decode_secret(r["password"]), group=r["grp"], client=(r["client"] if "client" in r.keys() else ""), jump_host=(r["jump_host"] if "jump_host" in r.keys() else ""), tags=json.loads(r["tags"] or "[]"),
                metrics_enabled=bool(r["metrics_enabled"]), interval_s=r["interval_s"],
                port_interval_s=r["port_interval_s"], created_at=r["created_at"],
                last_seen=r["last_seen"], status=r["status"],
                inventory=(r["inventory"] if "inventory" in r.keys() else ""),
            ))
        return out

    async def get_server(self, server_id: str) -> Optional[Server]:
        cur = await self.conn.execute("SELECT * FROM servers WHERE id=?", (server_id,))
        r = await cur.fetchone()
        if not r:
            return None
        return Server(
            id=r["id"], name=r["name"], host=r["host"], ssh_port=r["ssh_port"],
            username=r["username"], auth_type=AuthType(r["auth_type"]) if r["auth_type"] else AuthType.KEY, key_path=r["key_path"],
            password=_decode_secret(r["password"]), group=r["grp"], client=(r["client"] if "client" in r.keys() else ""), jump_host=(r["jump_host"] if "jump_host" in r.keys() else ""), tags=json.loads(r["tags"] or "[]"),
            metrics_enabled=bool(r["metrics_enabled"]), interval_s=r["interval_s"],
            port_interval_s=r["port_interval_s"], created_at=r["created_at"],
            last_seen=r["last_seen"], status=r["status"],
            inventory=(r["inventory"] if "inventory" in r.keys() else ""),
        )

    async def update_server_status(self, server_id: str, status: str, last_seen: Optional[str] = None) -> None:
        await self.conn.execute(
            "UPDATE servers SET status=?, last_seen=? WHERE id=?",
            (status, last_seen, server_id),
        )
        await self.conn.commit()

    # ---------- maintenance windows ----------
    async def add_maintenance_window(self, w: MaintenanceWindow) -> None:
        await self.conn.execute(
            """INSERT INTO maintenance_windows (id,server_id,name,start,end,reason,created_at)
            VALUES (?,?,?,?,?,?,?)""",
            (w.id, w.server_id, w.name, w.start, w.end, w.reason, w.created_at),
        )
        await self.conn.commit()

    async def delete_maintenance_window(self, wid: str) -> None:
        await self.conn.execute("DELETE FROM maintenance_windows WHERE id=?", (wid,))
        await self.conn.commit()

    async def list_maintenance_windows(self, server_id: Optional[str] = None) -> list[MaintenanceWindow]:
        if server_id is None:
            cur = await self.conn.execute("SELECT * FROM maintenance_windows ORDER BY start")
        else:
            cur = await self.conn.execute(
                "SELECT * FROM maintenance_windows WHERE server_id IS NULL OR server_id=? ORDER BY start", (server_id,))
        rows = await cur.fetchall()
        return [MaintenanceWindow(
            id=r["id"], server_id=r["server_id"], name=r["name"], start=r["start"],
            end=r["end"], reason=r["reason"], created_at=r["created_at"],
        ) for r in rows]

    async def in_maintenance(self, server_id: str) -> bool:
        from datetime import datetime
        now = datetime.utcnow().isoformat()
        cur = await self.conn.execute(
            """SELECT 1 FROM maintenance_windows
            WHERE (server_id IS NULL OR server_id=?) AND start <= ? AND end >= ? LIMIT 1""",
            (server_id, now, now),
        )
        return (await cur.fetchone()) is not None

    async def update_server_inventory(self, server_id: str, inventory: str) -> None:
        await self.conn.execute("UPDATE servers SET inventory=? WHERE id=?", (inventory, server_id))
        await self.conn.commit()

    # ---------- server templates ----------
    async def add_template(self, t: ServerTemplate) -> None:
        await self.conn.execute(
            """INSERT INTO server_templates (id,name,description,groups_json,ports_json,created_at)
            VALUES (?,?,?,?,?,?)""",
            (t.id, t.name, t.description, t.groups_json, t.ports_json, t.created_at),
        )
        await self.conn.commit()

    async def list_templates(self) -> list[ServerTemplate]:
        cur = await self.conn.execute("SELECT * FROM server_templates ORDER BY name")
        rows = await cur.fetchall()
        return [ServerTemplate(
            id=r["id"], name=r["name"], description=r["description"],
            groups_json=r["groups_json"], ports_json=r["ports_json"], created_at=r["created_at"],
        ) for r in rows]

    async def delete_template(self, tid: str) -> None:
        await self.conn.execute("DELETE FROM server_templates WHERE id=?", (tid,))
        await self.conn.commit()

    # ---------- command history ----------
    async def add_command_history(self, server_id: str, command: str) -> None:
        import uuid
        await self.conn.execute(
            "INSERT INTO command_history (id,server_id,command,created_at) VALUES (?,?,?,?)",
            (uuid.uuid4().hex[:12], server_id, command, __import__("datetime").datetime.utcnow().isoformat()),
        )
        await self.conn.commit()

    async def clear_command_history(self, server_id: str = None) -> None:
        if server_id:
            await self.conn.execute("DELETE FROM command_history WHERE server_id=?", (server_id,))
        else:
            await self.conn.execute("DELETE FROM command_history")
        await self.conn.commit()

    async def list_command_history(self, server_id: str = None, limit: int = 200) -> list[str]:
        if server_id:
            cur = await self.conn.execute(
                "SELECT command FROM command_history WHERE server_id=? ORDER BY created_at DESC LIMIT ?",
                (server_id, limit))
        else:
            cur = await self.conn.execute(
                "SELECT command FROM command_history ORDER BY created_at DESC LIMIT ?", (limit,))
        rows = await cur.fetchall()
        return [r["command"] for r in rows]

    # ---------- users / workspaces (offline collaboration groundwork) ----------
    async def add_user(self, u: User) -> None:
        await self.conn.execute(
            "INSERT INTO users (id,username,email,email_verified,password_hash,role,created_at) VALUES (?,?,?,?,?,?,?)",
            (u.id, u.username, u.email, int(u.email_verified), u.password_hash, u.role, u.created_at),
        )
        await self.conn.commit()

    async def get_user(self, username: str) -> User | None:
        cur = await self.conn.execute("SELECT * FROM users WHERE username=? OR email=?", (username, username))
        r = await cur.fetchone()
        if not r:
            return None
        return User(id=r["id"], username=r["username"], email=(r["email"] if "email" in r.keys() else ""),
                    email_verified=bool(r["email_verified"]) if "email_verified" in r.keys() else False,
                    password_hash=r["password_hash"], role=r["role"], created_at=r["created_at"])

    async def list_users(self) -> list[User]:
        cur = await self.conn.execute("SELECT * FROM users ORDER BY username")
        rows = await cur.fetchall()
        return [User(id=r["id"], username=r["username"], email=(r["email"] if "email" in r.keys() else ""),
                     email_verified=bool(r["email_verified"]) if "email_verified" in r.keys() else False,
                     password_hash=r["password_hash"], role=r["role"], created_at=r["created_at"]) for r in rows]

    async def delete_user(self, uid: str) -> None:
        await self.conn.execute("DELETE FROM users WHERE id=?", (uid,))
        await self.conn.commit()

    async def create_email_token(self, user_id: str, kind: str, token: str) -> None:
        import uuid
        await self.conn.execute(
            "INSERT INTO email_tokens (id,user_id,kind,token,created_at) VALUES (?,?,?,?,?)",
            (uuid.uuid4().hex[:12], user_id, kind, token, __import__("datetime").datetime.utcnow().isoformat()),
        )
        await self.conn.commit()

    async def consume_email_token(self, token: str, kind: str) -> str | None:
        cur = await self.conn.execute(
            "SELECT user_id FROM email_tokens WHERE token=? AND kind=? AND used_at IS NULL", (token, kind))
        r = await cur.fetchone()
        if not r:
            return None
        await self.conn.execute(
            "UPDATE email_tokens SET used_at=? WHERE token=?",
            (__import__("datetime").datetime.utcnow().isoformat(), token))
        await self.conn.commit()
        return r["user_id"]

    async def set_email_verified(self, uid: str) -> None:
        await self.conn.execute("UPDATE users SET email_verified=1 WHERE id=?", (uid,))
        await self.conn.commit()

    async def set_password(self, uid: str, password_hash: str) -> None:
        await self.conn.execute("UPDATE users SET password_hash=? WHERE id=?", (password_hash, uid))
        await self.conn.commit()

    async def add_workspace(self, w: Workspace) -> None:
        await self.conn.execute(
            """INSERT INTO workspaces (id,name,description,owner_id,layout_json,created_at)
            VALUES (?,?,?,?,?,?)""",
            (w.id, w.name, w.description, w.owner_id, w.layout_json, w.created_at),
        )
        await self.conn.commit()

    async def list_workspaces(self) -> list[Workspace]:
        cur = await self.conn.execute("SELECT * FROM workspaces ORDER BY name")
        rows = await cur.fetchall()
        return [Workspace(id=r["id"], name=r["name"], description=r["description"],
                          owner_id=r["owner_id"], layout_json=r["layout_json"],
                          created_at=r["created_at"]) for r in rows]

    async def set_workspace_servers(self, wid: str, server_ids: list[str]) -> None:
        await self.conn.execute("DELETE FROM workspace_servers WHERE workspace_id=?", (wid,))
        await self.conn.executemany(
            "INSERT INTO workspace_servers (workspace_id,server_id) VALUES (?,?)",
            [(wid, sid) for sid in server_ids],
        )
        await self.conn.commit()

    async def workspace_servers(self, wid: str) -> list[str]:
        cur = await self.conn.execute("SELECT server_id FROM workspace_servers WHERE workspace_id=?", (wid,))
        rows = await cur.fetchall()
        return [r["server_id"] for r in rows]

    # ---------- read-only share links ----------
    async def create_share_link(self, wid: str, token: str, role: str = "viewer", ttl_hours: int = 168) -> dict:
        import uuid
        from datetime import datetime, timedelta
        sid = uuid.uuid4().hex[:12]
        now = datetime.utcnow()
        item = {"id": sid, "workspace_id": wid, "token": token, "role": role,
                "created_at": now.isoformat(), "expires_at": (now + timedelta(hours=ttl_hours)).isoformat()}
        await self.conn.execute(
            "INSERT INTO share_links (id,workspace_id,token,role,created_at,expires_at) VALUES (?,?,?,?,?,?)",
            (item["id"], wid, token, role, item["created_at"], item["expires_at"]))
        await self.conn.commit()
        return item

    async def get_share_link(self, token: str) -> dict | None:
        cur = await self.conn.execute("SELECT * FROM share_links WHERE token=?", (token,))
        r = await cur.fetchone()
        if not r:
            return None
        item = dict(r)
        if item["expires_at"] and item["expires_at"] < __import__("datetime").datetime.utcnow().isoformat():
            return None
        return item

    async def list_share_links(self, wid: str) -> list[dict]:
        cur = await self.conn.execute("SELECT * FROM share_links WHERE workspace_id=?", (wid,))
        return [dict(r) for r in await cur.fetchall()]

    # ---------- team chat ----------
    async def add_chat(self, wid: str, user_id: str, message: str) -> dict:
        import uuid
        m = {"id": uuid.uuid4().hex[:12], "workspace_id": wid, "user_id": user_id,
             "message": message, "created_at": __import__("datetime").datetime.utcnow().isoformat()}
        await self.conn.execute(
            "INSERT INTO chat_messages (id,workspace_id,user_id,message,created_at) VALUES (?,?,?,?,?)",
            (m["id"], wid, user_id, message, m["created_at"]))
        await self.conn.commit()
        return m

    async def list_chat(self, wid: str, limit: int = 100) -> list[dict]:
        cur = await self.conn.execute(
            "SELECT * FROM chat_messages WHERE workspace_id=? ORDER BY created_at DESC LIMIT ?", (wid, limit))
        return [dict(r) for r in reversed(await cur.fetchall())]

    # ---------- audit log ----------
    async def audit(self, actor: str, action: str, target_type: str = "", target_id: str = "", details: str = "") -> None:
        import uuid
        await self.conn.execute(
            "INSERT INTO audit_log (id,actor,action,target_type,target_id,details,created_at) VALUES (?,?,?,?,?,?,?)",
            (uuid.uuid4().hex[:12], actor, action, target_type, target_id, details,
             __import__("datetime").datetime.utcnow().isoformat()))
        await self.conn.commit()

    async def list_audit(self, limit: int = 200, action: str = "") -> list[dict]:
        if action:
            cur = await self.conn.execute("SELECT * FROM audit_log WHERE action=? ORDER BY created_at DESC LIMIT ?",
                                          (action, limit))
        else:
            cur = await self.conn.execute("SELECT * FROM audit_log ORDER BY created_at DESC LIMIT ?", (limit,))
        return [dict(r) for r in await cur.fetchall()]

    # ---------- team invitations ----------
    async def create_invitation(self, wid: str, email: str, role: str, invited_by: str, token: str) -> dict:
        import uuid
        iid = uuid.uuid4().hex[:12]
        await self.conn.execute(
            """INSERT INTO invitations (id,workspace_id,email,role,token,status,invited_by,created_at)
            VALUES (?,?,?,?,?,'pending',?,?)""",
            (iid, wid, email, role, token, invited_by, __import__("datetime").datetime.utcnow().isoformat()))
        await self.conn.commit()
        return {"id": iid, "workspace_id": wid, "email": email, "role": role, "token": token, "status": "pending"}

    async def list_invitations(self, wid: str = None) -> list[dict]:
        if wid:
            cur = await self.conn.execute("SELECT * FROM invitations WHERE workspace_id=? ORDER BY created_at", (wid,))
        else:
            cur = await self.conn.execute("SELECT * FROM invitations ORDER BY created_at")
        return [dict(r) for r in await cur.fetchall()]

    async def get_invitation(self, token: str) -> dict | None:
        cur = await self.conn.execute("SELECT * FROM invitations WHERE token=?", (token,))
        r = await cur.fetchone()
        return dict(r) if r else None

    async def respond_invitation(self, token: str, accept: bool) -> dict | None:
        inv = await self.get_invitation(token)
        if not inv or inv["status"] != "pending":
            return None
        status = "accepted" if accept else "rejected"
        await self.conn.execute(
            "UPDATE invitations SET status=?, responded_at=? WHERE token=?",
            (status, __import__("datetime").datetime.utcnow().isoformat(), token))
        await self.conn.commit()
        inv["status"] = status
        return inv

    # ---------- sharing ----------
    async def grant_workspace(self, wid: str, user_id: str, role: str) -> None:
        await self.conn.execute(
            "INSERT INTO workspace_shares (workspace_id,user_id,role) VALUES (?,?,?) "
            "ON CONFLICT(workspace_id,user_id) DO UPDATE SET role=excluded.role",
            (wid, user_id, role))
        await self.conn.commit()

    async def revoke_workspace(self, wid: str, user_id: str) -> None:
        await self.conn.execute("DELETE FROM workspace_shares WHERE workspace_id=? AND user_id=?", (wid, user_id))
        await self.conn.commit()

    async def workspace_shares(self, wid: str) -> list[dict]:
        cur = await self.conn.execute("SELECT user_id,role FROM workspace_shares WHERE workspace_id=?", (wid,))
        return [{"user_id": r["user_id"], "role": r["role"]} for r in await cur.fetchall()]

    async def grant_host(self, server_id: str, user_id: str, role: str) -> None:
        await self.conn.execute(
            "INSERT INTO host_shares (server_id,user_id,role) VALUES (?,?,?) "
            "ON CONFLICT(server_id,user_id) DO UPDATE SET role=excluded.role",
            (server_id, user_id, role))
        await self.conn.commit()

    async def revoke_host(self, server_id: str, user_id: str) -> None:
        await self.conn.execute("DELETE FROM host_shares WHERE server_id=? AND user_id=?", (server_id, user_id))
        await self.conn.commit()

    async def host_shares(self, server_id: str) -> list[dict]:
        cur = await self.conn.execute("SELECT user_id,role FROM host_shares WHERE server_id=?", (server_id,))
        return [{"user_id": r["user_id"], "role": r["role"]} for r in await cur.fetchall()]

    # ---------- teams sessions / presence ----------
    async def create_session(self, wid: str, user_id: str = "", view: str = "dashboard", server_id: str = "") -> dict:
        import uuid
        sid = uuid.uuid4().hex[:12]
        now = __import__("datetime").datetime.utcnow().isoformat()
        await self.conn.execute(
            "INSERT INTO sessions (id,workspace_id,user_id,created_at,last_seen,view,server_id) VALUES (?,?,?,?,?,?,?)",
            (sid, wid, user_id, now, now, view, server_id),
        )
        await self.conn.commit()
        return {"id": sid, "workspace_id": wid, "user_id": user_id, "view": view, "server_id": server_id}

    async def heartbeat(self, sid: str, view: str = None, server_id: str = None) -> None:
        now = __import__("datetime").datetime.utcnow().isoformat()
        if view is not None and server_id is not None:
            await self.conn.execute(
                "UPDATE sessions SET last_seen=?, view=?, server_id=? WHERE id=?", (now, view, server_id, sid))
        else:
            await self.conn.execute("UPDATE sessions SET last_seen=? WHERE id=?", (now, sid))
        await self.conn.commit()

    async def list_sessions(self, wid: str = None) -> list[dict]:
        if wid:
            cur = await self.conn.execute("SELECT * FROM sessions WHERE workspace_id=? ORDER BY last_seen", (wid,))
        else:
            cur = await self.conn.execute("SELECT * FROM sessions ORDER BY last_seen")
        rows = await cur.fetchall()
        return [{"id": r["id"], "workspace_id": r["workspace_id"], "user_id": r["user_id"],
                 "last_seen": r["last_seen"], "view": r["view"], "server_id": r["server_id"]} for r in rows]

    async def end_session(self, sid: str) -> None:
        await self.conn.execute("DELETE FROM sessions WHERE id=?", (sid,))
        await self.conn.commit()

    async def save_layout(self, wid: str, layout: dict) -> None:
        import json
        await self.conn.execute("UPDATE workspaces SET layout_json=? WHERE id=?", (json.dumps(layout), wid))
        await self.conn.commit()

    async def get_layout(self, wid: str) -> dict:
        import json
        cur = await self.conn.execute("SELECT layout_json FROM workspaces WHERE id=?", (wid,))
        r = await cur.fetchone()
        try:
            return json.loads(r["layout_json"]) if r else {}
        except Exception:
            return {}

    # ---------- tunnels ----------
    async def add_tunnel(self, t: Tunnel) -> None:
        await self.conn.execute(
            """INSERT INTO tunnels (id,server_id,name,kind,local_port,remote_host,remote_port,enabled,created_at)
            VALUES (?,?,?,?,?,?,?,?,?)""",
            (t.id, t.server_id, t.name, t.kind, t.local_port, t.remote_host, t.remote_port, int(t.enabled), t.created_at),
        )
        await self.conn.commit()

    async def delete_tunnel(self, tid: str) -> None:
        await self.conn.execute("DELETE FROM tunnels WHERE id=?", (tid,))
        await self.conn.commit()

    async def list_tunnels(self, server_id: str = None) -> list[Tunnel]:
        if server_id:
            cur = await self.conn.execute("SELECT * FROM tunnels WHERE server_id=? ORDER BY name", (server_id,))
        else:
            cur = await self.conn.execute("SELECT * FROM tunnels ORDER BY name")
        rows = await cur.fetchall()
        return [Tunnel(id=r["id"], server_id=r["server_id"], name=r["name"], kind=r["kind"],
                       local_port=r["local_port"], remote_host=r["remote_host"], remote_port=r["remote_port"],
                       enabled=bool(r["enabled"]), created_at=r["created_at"]) for r in rows]

    # ---------- credentials (metadata only; secrets in keyring) ----------
    async def add_credential(self, c: Credential) -> None:
        await self.conn.execute(
            "INSERT INTO credentials (id,name,username,host,created_at) VALUES (?,?,?,?,?)",
            (c.id, c.name, c.username, c.host, c.created_at),
        )
        await self.conn.commit()

    async def delete_credential(self, cid: str) -> None:
        await self.conn.execute("DELETE FROM credentials WHERE id=?", (cid,))
        await self.conn.commit()

    async def list_credentials(self) -> list[Credential]:
        cur = await self.conn.execute("SELECT * FROM credentials ORDER BY name")
        rows = await cur.fetchall()
        return [Credential(id=r["id"], name=r["name"], username=r["username"],
                           host=r["host"], created_at=r["created_at"]) for r in rows]

    # ---------- snippets ----------
    async def add_snippet(self, s: Snippet) -> None:
        await self.conn.execute(
            "INSERT INTO snippets (id,name,command,description,tags,created_at) VALUES (?,?,?,?,?,?)",
            (s.id, s.name, s.command, s.description, json.dumps(s.tags), s.created_at),
        )
        await self.conn.commit()

    async def update_snippet(self, s: Snippet) -> None:
        await self.conn.execute(
            "UPDATE snippets SET name=?,command=?,description=?,tags=? WHERE id=?",
            (s.name, s.command, s.description, json.dumps(s.tags), s.id),
        )
        await self.conn.commit()

    async def delete_snippet(self, sid: str) -> None:
        await self.conn.execute("DELETE FROM snippets WHERE id=?", (sid,))
        await self.conn.commit()

    async def list_snippets(self) -> list[Snippet]:
        cur = await self.conn.execute("SELECT * FROM snippets ORDER BY name")
        rows = await cur.fetchall()
        return [Snippet(id=r["id"], name=r["name"], command=r["command"], description=r["description"],
                        tags=json.loads(r["tags"] or "[]"), created_at=r["created_at"]) for r in rows]

    # ---------- offline queue ----------
    async def enqueue(self, op: str, payload: dict) -> None:
        import json, uuid
        await self.conn.execute(
            "INSERT INTO offline_queue (id,op,payload,created_at,synced) VALUES (?,?,?,?,0)",
            (uuid.uuid4().hex[:12], op, json.dumps(payload), __import__("datetime").datetime.utcnow().isoformat()),
        )
        await self.conn.commit()

    async def pending_ops(self) -> list[dict]:
        import json
        cur = await self.conn.execute("SELECT * FROM offline_queue WHERE synced=0 ORDER BY created_at")
        rows = await cur.fetchall()
        return [{"id": r["id"], "op": r["op"], "payload": json.loads(r["payload"]), "created_at": r["created_at"]} for r in rows]

    async def mark_synced(self, qid: str) -> None:
        await self.conn.execute("UPDATE offline_queue SET synced=1 WHERE id=?", (qid,))
        await self.conn.commit()

    # ---------- port groups ----------
    async def upsert_port_group(self, g: PortGroup) -> None:
        await self.conn.execute(
            """INSERT INTO port_groups (id,server_id,name,description,color,is_system,created_at)
            VALUES (?,?,?,?,?,?,?)
            ON CONFLICT(id) DO UPDATE SET
            server_id=excluded.server_id,name=excluded.name,description=excluded.description,
            color=excluded.color,is_system=excluded.is_system""",
            (g.id, g.server_id, g.name, g.description, g.color, int(g.is_system), g.created_at),
        )
        await self.conn.commit()

    async def delete_port_group(self, group_id: str) -> None:
        await self.conn.execute("DELETE FROM port_groups WHERE id=?", (group_id,))
        await self.conn.commit()

    async def list_port_groups(self, server_id: Optional[str] = None) -> list[PortGroup]:
        if server_id is None:
            cur = await self.conn.execute("SELECT * FROM port_groups ORDER BY name")
        else:
            cur = await self.conn.execute("SELECT * FROM port_groups WHERE server_id=? ORDER BY name", (server_id,))
        rows = await cur.fetchall()
        return [PortGroup(
            id=r["id"], server_id=r["server_id"], name=r["name"], description=r["description"],
            color=r["color"], is_system=bool(r["is_system"]), created_at=r["created_at"],
        ) for r in rows]

    # ---------- ports ----------
    async def upsert_port(self, p: Port) -> None:
        await self.conn.execute(
            """INSERT INTO ports (id,group_id,name,number,protocol,check_type,http_path,expected_status,timeout_s,enabled,created_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(id) DO UPDATE SET
            group_id=excluded.group_id,name=excluded.name,number=excluded.number,protocol=excluded.protocol,
            check_type=excluded.check_type,http_path=excluded.http_path,expected_status=excluded.expected_status,
            timeout_s=excluded.timeout_s,enabled=excluded.enabled""",
            (p.id, p.group_id, p.name, p.number, p.protocol, p.check_type, p.http_path,
             p.expected_status, p.timeout_s, int(p.enabled), p.created_at),
        )
        await self.conn.commit()

    async def delete_port(self, port_id: str) -> None:
        await self.conn.execute("DELETE FROM ports WHERE id=?", (port_id,))
        await self.conn.commit()

    async def upsert_ports(self, ports: list[Port]) -> None:
        if not ports:
            return
        await self.conn.executemany(
            """INSERT INTO ports (id,group_id,name,number,protocol,check_type,http_path,expected_status,timeout_s,enabled,created_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(id) DO UPDATE SET
            group_id=excluded.group_id,name=excluded.name,number=excluded.number,protocol=excluded.protocol,
            check_type=excluded.check_type,http_path=excluded.http_path,expected_status=excluded.expected_status,
            timeout_s=excluded.timeout_s,enabled=excluded.enabled""",
            [(p.id, p.group_id, p.name, p.number, p.protocol, p.check_type, p.http_path,
              p.expected_status, p.timeout_s, int(p.enabled), p.created_at) for p in ports],
        )
        await self.conn.commit()

    async def list_ports(self, group_id: Optional[str] = None) -> list[Port]:
        if group_id is None:
            cur = await self.conn.execute("SELECT * FROM ports ORDER BY number")
        else:
            cur = await self.conn.execute("SELECT * FROM ports WHERE group_id=? ORDER BY number", (group_id,))
        rows = await cur.fetchall()
        return [Port(
            id=r["id"], group_id=r["group_id"], name=r["name"], number=r["number"],
            protocol=r["protocol"], check_type=r["check_type"], http_path=r["http_path"],
            expected_status=r["expected_status"], timeout_s=r["timeout_s"],
            enabled=bool(r["enabled"]), created_at=r["created_at"],
        ) for r in rows]

    async def set_ports_enabled(self, server_id: str, enabled: bool) -> None:
        await self.conn.execute(
            """UPDATE ports SET enabled=? WHERE id IN
            (SELECT p.id FROM ports p JOIN port_groups g ON p.group_id=g.id WHERE g.server_id=?)""",
            (int(enabled), server_id),
        )
        await self.conn.commit()

    async def list_ports_for_server(self, server_id: str) -> list[Port]:
        # ports whose group belongs to server
        cur = await self.conn.execute(
            """SELECT p.* FROM ports p JOIN port_groups g ON p.group_id=g.id
            WHERE g.server_id=? ORDER BY p.number""", (server_id,))
        rows = await cur.fetchall()
        return [Port(
            id=r["id"], group_id=r["group_id"], name=r["name"], number=r["number"],
            protocol=r["protocol"], check_type=r["check_type"], http_path=r["http_path"],
            expected_status=r["expected_status"], timeout_s=r["timeout_s"],
            enabled=bool(r["enabled"]), created_at=r["created_at"],
        ) for r in rows]

    # ---------- metrics ----------
    async def add_metric(self, m: MetricSample) -> None:
        await self.conn.execute(
            """INSERT INTO metrics (id,server_id,ts,cpu_percent,mem_percent,mem_used_b,mem_total_b,disk_percent,disk_used_b,disk_total_b,load1,load5,load15,net_rx_bps,net_tx_bps,proc_count,uptime_s,error)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (m.id, m.server_id, m.ts, m.cpu_percent, m.mem_percent, m.mem_used_b, m.mem_total_b,
             m.disk_percent, m.disk_used_b, m.disk_total_b, m.load1, m.load5, m.load15,
             m.net_rx_bps, m.net_tx_bps, m.proc_count, m.uptime_s, m.error),
        )
        await self.conn.commit()

    async def recent_metrics(self, server_id: str, limit: int = 200) -> list[MetricSample]:
        cur = await self.conn.execute(
            "SELECT * FROM metrics WHERE server_id=? ORDER BY ts DESC LIMIT ?", (server_id, limit))
        rows = await cur.fetchall()
        out = []
        for r in rows:
            out.append(MetricSample(
                id=r["id"], server_id=r["server_id"], ts=r["ts"], cpu_percent=r["cpu_percent"],
                mem_percent=r["mem_percent"], mem_used_b=r["mem_used_b"], mem_total_b=r["mem_total_b"],
                disk_percent=r["disk_percent"], disk_used_b=r["disk_used_b"], disk_total_b=r["disk_total_b"],
                load1=r["load1"], load5=r["load5"], load15=r["load15"], net_rx_bps=r["net_rx_bps"],
                net_tx_bps=r["net_tx_bps"], proc_count=r["proc_count"], uptime_s=r["uptime_s"], error=r["error"],
            ))
        out.reverse()
        return out

    async def prune_metrics(self, days: int = 14) -> None:
        cutoff = time.time() - days * 86400
        # ts is ISO; compare as string is ok for ISO UTC
        from datetime import datetime, timedelta, timezone
        cutoff_iso = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
        await self.conn.execute("DELETE FROM metrics WHERE ts < ?", (cutoff_iso,))
        await self.conn.execute("DELETE FROM port_checks WHERE ts < ?", (cutoff_iso,))
        await self.conn.commit()

    # ---------- port checks ----------
    async def add_port_check(self, c: PortCheck) -> None:
        await self.conn.execute(
            """INSERT INTO port_checks (id,port_id,server_id,ts,status,latency_ms,http_status,message)
            VALUES (?,?,?,?,?,?,?,?)""",
            (c.id, c.port_id, c.server_id, c.ts, c.status.value, c.latency_ms, c.http_status, c.message),
        )
        await self.conn.commit()

    async def add_port_checks(self, checks: list[PortCheck]) -> None:
        if not checks:
            return
        await self.conn.executemany(
            """INSERT INTO port_checks (id,port_id,server_id,ts,status,latency_ms,http_status,message)
            VALUES (?,?,?,?,?,?,?,?)""",
            [(c.id, c.port_id, c.server_id, c.ts, c.status.value, c.latency_ms, c.http_status, c.message) for c in checks],
        )
        await self.conn.commit()

    async def latest_port_check(self, port_id: str) -> Optional[PortCheck]:
        cur = await self.conn.execute(
            "SELECT * FROM port_checks WHERE port_id=? ORDER BY ts DESC LIMIT 1", (port_id,))
        r = await cur.fetchone()
        if not r:
            return None
        from .models import PortStatus
        return PortCheck(
            id=r["id"], port_id=r["port_id"], server_id=r["server_id"], ts=r["ts"],
            status=PortStatus(r["status"]), latency_ms=r["latency_ms"], http_status=r["http_status"],
            message=r["message"],
        )

    async def recent_port_checks(self, port_id: str, limit: int = 50) -> list[PortCheck]:
        cur = await self.conn.execute(
            "SELECT * FROM port_checks WHERE port_id=? ORDER BY ts DESC LIMIT ?", (port_id, limit))
        rows = await cur.fetchall()
        from .models import PortStatus
        out = [PortCheck(
            id=r["id"], port_id=r["port_id"], server_id=r["server_id"], ts=r["ts"],
            status=PortStatus(r["status"]), latency_ms=r["latency_ms"], http_status=r["http_status"],
            message=r["message"],
        ) for r in rows]
        out.reverse()
        return out

    async def port_availability(self, port_id: str, hours: int = 24) -> float:
        from datetime import datetime, timedelta
        cutoff = (datetime.utcnow() - timedelta(hours=hours)).isoformat()
        cur = await self.conn.execute(
            "SELECT status FROM port_checks WHERE port_id=? AND ts >= ?", (port_id, cutoff))
        rows = await cur.fetchall()
        if not rows:
            return 100.0
        up = sum(1 for r in rows if r["status"] == "up")
        return up / len(rows) * 100.0

    # ---------- alerts ----------
    async def add_alert(self, a: Alert) -> None:
        await self.conn.execute(
            """INSERT INTO alerts (id,server_id,port_id,severity,kind,message,created_at,acknowledged_at)
            VALUES (?,?,?,?,?,?,?,?)""",
            (a.id, a.server_id, a.port_id, a.severity.value, a.kind, a.message, a.created_at, a.acknowledged_at),
        )
        await self.conn.commit()

    async def list_alerts(self, server_id: Optional[str] = None, limit: int = 200, unacked_only: bool = False) -> list[Alert]:
        q = "SELECT * FROM alerts"
        params: list[Any] = []
        conds = []
        if server_id:
            conds.append("server_id=?"); params.append(server_id)
        if unacked_only:
            conds.append("acknowledged_at IS NULL")
        if conds:
            q += " WHERE " + " AND ".join(conds)
        q += " ORDER BY created_at DESC LIMIT ?"
        params.append(limit)
        cur = await self.conn.execute(q, params)
        rows = await cur.fetchall()
        from .models import Severity
        return [Alert(
            id=r["id"], server_id=r["server_id"], port_id=r["port_id"],
            severity=Severity(r["severity"]), kind=r["kind"], message=r["message"],
            created_at=r["created_at"], acknowledged_at=r["acknowledged_at"],
        ) for r in rows]

    async def ack_alert(self, alert_id: str) -> None:
        from datetime import datetime
        await self.conn.execute(
            "UPDATE alerts SET acknowledged_at=? WHERE id=?",
            (datetime.utcnow().isoformat(), alert_id),
        )
        await self.conn.commit()

    async def export_metrics_csv(self, server_id: str, limit: int = 5000) -> str:
        import csv, io
        rows = await self.recent_metrics(server_id, limit)
        buf = io.StringIO()
        if not rows:
            return ""
        w = csv.DictWriter(buf, fieldnames=list(rows[0].to_dict().keys()))
        w.writeheader()
        for m in rows:
            w.writerow(m.to_dict())
        return buf.getvalue()

    async def export_metrics_json(self, server_id: str, limit: int = 5000) -> str:
        import json
        rows = await self.recent_metrics(server_id, limit)
        return json.dumps([m.to_dict() for m in rows], indent=2)


def create_database(path_or_dsn: str):
    """Return a SQLite or PostgreSQL database adapter.

    PostgreSQL is selected when ``path_or_dsn`` starts with ``postgres://`` or
    ``postgresql://`` (or when ``SERVER_MONITOR_DB_URL`` is set).
    """
    import os
    dsn = os.environ.get("SERVER_MONITOR_DB_URL", "") or path_or_dsn
    if str(dsn).startswith(("postgres://", "postgresql://")):
        from .db_postgres import PostgresDatabase
        return PostgresDatabase(dsn)
    return Database(str(dsn))