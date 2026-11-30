"""Encrypted workspace export/import for offline sync (no cloud dependency)."""

from __future__ import annotations

import base64
import hashlib
import json

from cryptography.fernet import Fernet

from .models import Workspace, Server, PortGroup, Port, Snippet, AuthType, Credential, Tunnel


def _fernet(passphrase: str) -> Fernet:
    key = base64.urlsafe_b64encode(hashlib.sha256(passphrase.encode()).digest())
    return Fernet(key)


def _default_passphrase(cfg: dict | None = None) -> str:
    import os
    cfg = cfg or {}
    return os.environ.get("SERVER_MONITOR_SYNC_KEY", "") or cfg.get("sync_passphrase", "")


async def export_workspace(db, wid: str, passphrase: str | None = None, cfg: dict | None = None) -> str:
    ws = [w for w in await db.list_workspaces() if w.id == wid]
    if not ws:
        raise ValueError("workspace not found")
    w = ws[0]
    server_ids = await db.workspace_servers(wid)
    servers = []
    for sid in server_ids:
        s = await db.get_server(sid)
        if not s:
            continue
        s.password = ""  # never export secrets
        groups = await db.list_port_groups(sid)
        ports = []
        for g in groups:
            ports.extend([p.to_dict() for p in await db.list_ports(g.id)])
        servers.append({"server": s.to_dict(), "groups": [g.to_dict() for g in groups], "ports": ports})
    payload = {
        "workspace": w.to_dict(),
        "servers": servers,
        "snippets": [s.to_dict() for s in await db.list_snippets()],
    }
    return _fernet(passphrase or _default_passphrase(cfg)).encrypt(json.dumps(payload).encode()).decode()


async def import_workspace(db, token: str, passphrase: str | None = None, cfg: dict | None = None) -> Workspace:
    raw = _fernet(passphrase or _default_passphrase(cfg)).decrypt(token.encode())
    data = json.loads(raw)
    wd = dict(data["workspace"])
    wd.pop("id", None)
    wd["name"] = wd.get("name", "Imported") + " (imported)"
    w = Workspace(**{k: v for k, v in wd.items() if k in Workspace.__dataclass_fields__})
    await db.add_workspace(w)
    server_ids = []
    for entry in data.get("servers", []):
        sd = dict(entry["server"])
        sd.pop("id", None)
        sd["password"] = ""
        if isinstance(sd.get("auth_type"), str):
            sd["auth_type"] = AuthType(sd["auth_type"])
        s = Server(**{k: v for k, v in sd.items() if k in Server.__dataclass_fields__})
        await db.upsert_server(s)
        server_ids.append(s.id)
        gmap = {}
        for gd in entry.get("groups", []):
            gd = dict(gd)
            old_group_id = gd.get("id", "")
            gd.pop("id", None)
            g = PortGroup(**{k: v for k, v in gd.items() if k in PortGroup.__dataclass_fields__})
            g.server_id = s.id
            await db.upsert_port_group(g)
            gmap[old_group_id] = g.id
        ports = []
        for pd in entry.get("ports", []):
            pd = dict(pd)
            old_gid = pd.pop("group_id", "")
            pd.pop("id", None)
            p = Port(**{k: v for k, v in pd.items() if k in Port.__dataclass_fields__})
            p.group_id = gmap.get(old_gid, "")
            ports.append(p)
        await db.upsert_ports(ports)
    if server_ids:
        await db.set_workspace_servers(w.id, server_ids)
    for sn in data.get("snippets", []):
        sd = dict(sn); sd.pop("id", None)
        await db.add_snippet(Snippet(**{k: v for k, v in sd.items() if k in Snippet.__dataclass_fields__}))
    return w


async def export_workspace_secrets(db, wid: str, passphrase: str | None = None,
                                   cfg: dict | None = None) -> str:
    """Export credentials and tunnels for a workspace, encrypted with a passphrase."""
    import keyring
    server_ids = await db.workspace_servers(wid)
    creds = []
    for c in await db.list_credentials():
        creds.append({"name": c.name, "username": c.username, "host": c.host,
                      "password": keyring.get_password("server-monitor", c.id) or ""})
    tunnels = []
    for sid in server_ids:
        for t in await db.list_tunnels(sid):
            tunnels.append(t.to_dict())
    payload = {"workspace_id": wid, "credentials": creds, "tunnels": tunnels}
    return _fernet(passphrase or _default_passphrase(cfg)).encrypt(json.dumps(payload).encode()).decode()


async def import_workspace_secrets(db, token: str, passphrase: str | None = None,
                                   cfg: dict | None = None) -> dict:
    import keyring
    raw = _fernet(passphrase or _default_passphrase(cfg)).decrypt(token.encode())
    data = json.loads(raw)
    for c in data.get("credentials", []):
        cd = {k: v for k, v in c.items() if k != "password"}
        cred = Credential(**{k: v for k, v in cd.items() if k in Credential.__dataclass_fields__})
        await db.add_credential(cred)
        if c.get("password"):
            keyring.set_password("server-monitor", cred.id, c["password"])
    count = 0
    for td in data.get("tunnels", []):
        td = dict(td); td.pop("id", None)
        await db.add_tunnel(Tunnel(**{k: v for k, v in td.items() if k in Tunnel.__dataclass_fields__}))
        count += 1
    return {"credentials": len(data.get("credentials", [])), "tunnels": count}
