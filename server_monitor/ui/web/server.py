"""FastAPI web dashboard + REST/WebSocket API."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
import uvicorn

from ...config import DEFAULT_SYSTEM_PORTS, load_json_config, ports_for_profile
from ...core.models import Server, PortGroup, Port, AuthType, MaintenanceWindow, ServerTemplate, Snippet, User, Workspace
from ...core.auth import hash_password, verify_password, can


def _public_server(s: Server) -> dict:
    """Serialize a server without leaking its stored SSH password."""
    data = s.to_dict()
    data["password"] = ""
    data["has_password"] = bool(s.password)
    return data


def create_app(db, state, ssh, sched):
    app = FastAPI(title="Server Monitor")
    import time
    tokens: dict[str, tuple[str, float]] = {}  # token -> (user id, expires)
    team_connections: dict[str, set[WebSocket]] = {}
    from ...core.security import RateLimiter, new_token
    limiter = RateLimiter(120, 60)

    @app.middleware("http")
    async def rate_limit(request: Request, call_next):
        ip = request.client.host if request.client else "unknown"
        if not limiter.allow(ip):
            return JSONResponse({"detail": "rate limit exceeded"}, status_code=429)
        return await call_next(request)

    async def current_user(authorization: str | None = None):
        if not authorization:
            return None
        entry = tokens.get(authorization.replace("Bearer ", "").strip())
        if not entry or entry[1] < time.time():
            return None
        uid = entry[0]
        for u in await db.list_users():
            if u.id == uid:
                return u
        return None
    static_dir = Path(__file__).parent / "static"
    try:
        static_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        # Frozen bundles (AppImage) are read-only; fall back to the data dir.
        from ...config import DATA_DIR
        static_dir = DATA_DIR / "web_static"
        static_dir.mkdir(parents=True, exist_ok=True)
        index_file = static_dir / "index.html"
        if not index_file.exists():
            index_file.write_text(
                "<h1>Server Monitor</h1><p>Web UI assets not bundled; the API is available.</p>"
            )
    if static_dir.exists():
        app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

    @app.get("/", response_class=HTMLResponse)
    async def index():
        index_file = static_dir / "index.html"
        if index_file.exists():
            return index_file.read_text()
        return "<h1>Server Monitor</h1><p>static/index.html missing</p>"

    @app.post("/api/auth/register")
    async def register(payload: dict):
        import uuid
        username = payload.get("username", "").strip()
        if not username or await db.get_user(username):
            raise HTTPException(400, "invalid user")
        if not payload.get("password"):
            raise HTTPException(400, "password required")
        u = User(id=uuid.uuid4().hex[:12], username=username, email=payload.get("email", ""),
                 password_hash=hash_password(payload["password"]),
                 role=payload.get("role", "viewer"))
        await db.add_user(u)
        return u.to_dict()

    @app.post("/api/auth/login")
    async def login(payload: dict):
        u = await db.get_user(payload.get("username", ""))
        if not u or not verify_password(payload.get("password", ""), u.password_hash):
            raise HTTPException(401, "invalid credentials")
        import secrets
        from ...config import load_json_config
        token = secrets.token_hex(16)
        ttl = int(load_json_config().get("token_ttl_seconds", 86400))
        tokens[token] = (u.id, time.time() + ttl)
        return {"token": token, "expires_in": ttl, "user": u.to_dict()}

    @app.post("/api/auth/verify-email")
    async def verify_email(payload: dict):
        uid = await db.consume_email_token(payload.get("token", ""), "verify")
        if not uid:
            raise HTTPException(400, "invalid token")
        await db.set_email_verified(uid)
        return {"ok": True}

    @app.post("/api/auth/forgot")
    async def forgot(payload: dict):
        email = payload.get("email", "")
        u = await db.get_user(email)
        if not u:
            return {"ok": True}  # do not disclose account existence
        token = new_token()
        await db.create_email_token(u.id, "reset", token)
        # In a deployed system this token is emailed; offline mode returns it.
        return {"ok": True, "token": token}

    @app.post("/api/auth/reset")
    async def reset_password(payload: dict):
        uid = await db.consume_email_token(payload.get("token", ""), "reset")
        if not uid:
            raise HTTPException(400, "invalid token")
        await db.set_password(uid, hash_password(payload.get("password", "")))
        return {"ok": True}

    @app.post("/api/auth/logout")
    async def logout(authorization: str | None = Header(None)):
        if authorization:
            tokens.pop(authorization.replace("Bearer ", "").strip(), None)
        return {"ok": True}

    @app.get("/api/users")
    async def users(authorization: str | None = Header(None)):
        user = await current_user(authorization)
        if not user or not can(user.role, "manage_users"):
            raise HTTPException(403, "forbidden")
        return [u.to_dict() for u in await db.list_users()]

    async def audit_action(actor, action, target_type="", target_id="", details=""):
        await db.audit(str(actor or "anonymous"), action, target_type, target_id, details)

    def _require_manager(user):
        if not user or not can(user.role, "manage_workspaces"):
            raise HTTPException(403, "forbidden")

    @app.post("/api/workspaces/{wid}/share")
    async def share_workspace(wid: str, payload: dict, authorization: str | None = Header(None)):
        user = await current_user(authorization); _require_manager(user)
        await db.grant_workspace(wid, payload.get("user_id", ""), payload.get("role", "viewer"))
        await audit_action(user.username if user else "?", "share_workspace", "workspace", wid,
                           f"{payload.get('user_id')} as {payload.get('role')}")
        return {"ok": True}

    @app.get("/api/workspaces/{wid}/shares")
    async def workspace_shares(wid: str):
        return {"shares": await db.workspace_shares(wid)}

    @app.delete("/api/workspaces/{wid}/shares/{user_id}")
    async def revoke_workspace_share(wid: str, user_id: str, authorization: str | None = Header(None)):
        user = await current_user(authorization); _require_manager(user)
        await db.revoke_workspace(wid, user_id)
        await audit_action(user.username if user else "?", "revoke_workspace", "workspace", wid, user_id)
        return {"ok": True}

    @app.post("/api/servers/{sid}/share")
    async def share_host(sid: str, payload: dict, authorization: str | None = Header(None)):
        user = await current_user(authorization); _require_manager(user)
        await db.grant_host(sid, payload.get("user_id", ""), payload.get("role", "viewer"))
        await audit_action(user.username if user else "?", "share_host", "server", sid,
                           f"{payload.get('user_id')} as {payload.get('role')}")
        return {"ok": True}

    @app.get("/api/servers/{sid}/shares")
    async def host_shares(sid: str):
        return {"shares": await db.host_shares(sid)}

    @app.delete("/api/servers/{sid}/shares/{user_id}")
    async def revoke_host_share(sid: str, user_id: str, authorization: str | None = Header(None)):
        user = await current_user(authorization); _require_manager(user)
        await db.revoke_host(sid, user_id)
        await audit_action(user.username if user else "?", "revoke_host", "server", sid, user_id)
        return {"ok": True}

    @app.post("/api/workspaces/{wid}/invite")
    async def invite(wid: str, payload: dict, authorization: str | None = Header(None)):
        user = await current_user(authorization)
        _require_manager(user)
        inv = await db.create_invitation(wid, payload.get("email", ""), payload.get("role", "viewer"),
                                        user.id if user else "", new_token())
        await audit_action(user.username if user else "?", "invite", "workspace", wid,
                           f"{payload.get('email')} as {payload.get('role')}")
        return inv

    @app.get("/api/workspaces/{wid}/invitations")
    async def invitations(wid: str):
        return {"invitations": await db.list_invitations(wid)}

    @app.post("/api/invitations/{token}/accept")
    async def accept_invitation(token: str, payload: dict):
        from ...core.invitations import accept_invitation as accept
        try:
            res = await accept(db, token, payload.get("username", ""), payload.get("password", ""))
        except ValueError as e:
            raise HTTPException(400, str(e))
        if not res:
            raise HTTPException(400, "invalid invitation")
        await audit_action(res["user"]["username"], "accept_invitation", "invitation", token, res["user"]["role"])
        return res

    @app.post("/api/invitations/{token}/reject")
    async def reject_invitation(token: str):
        from ...core.invitations import reject_invitation as reject
        res = await reject(db, token)
        if not res:
            raise HTTPException(400, "invalid invitation")
        await audit_action("anonymous", "reject_invitation", "invitation", token)
        return res

    @app.post("/api/teams/broadcast")
    async def broadcast_command(payload: dict, authorization: str | None = Header(None)):
        user = await current_user(authorization)
        if not user or not can(user.role, "terminal"):
            raise HTTPException(403, "forbidden")
        from ...core.remote_exec import run_command_on_servers
        result = await run_command_on_servers(
            db, ssh, payload.get("servers", []), payload.get("command", ""),
            float(payload.get("timeout", 10)))
        await audit_action(user.username, "broadcast_command", "servers",
                           ",".join(payload.get("servers", [])), payload.get("command", ""))
        return {"results": result}

    @app.post("/api/workspaces/{wid}/share-link")
    async def create_share_link(wid: str, payload: dict, authorization: str | None = Header(None)):
        user = await current_user(authorization)
        if not user or not can(user.role, "manage_workspaces"):
            raise HTTPException(403, "forbidden")
        link = await db.create_share_link(wid, new_token(), "viewer", int(payload.get("ttl_hours", 168)))
        await audit_action(user.username, "create_share_link", "workspace", wid, link["expires_at"])
        return link

    @app.get("/api/shared/{token}")
    async def shared_dashboard(token: str):
        link = await db.get_share_link(token)
        if not link:
            raise HTTPException(404, "invalid or expired link")
        sids = await db.workspace_servers(link["workspace_id"])
        servers = []
        for sid in sids:
            s = await db.get_server(sid)
            if not s:
                continue
            m = await state.get_metric(sid)
            servers.append({"name": s.name, "host": s.host, "status": s.status,
                            "cpu": m.cpu_percent if m else None, "mem": m.mem_percent if m else None})
        return {"workspace": link["workspace_id"], "servers": servers}

    @app.get("/api/workspaces/{wid}/chat")
    async def chat_history(wid: str):
        return {"messages": await db.list_chat(wid)}

    @app.get("/api/audit")
    async def audit_log(limit: int = 200, action: str = "", authorization: str | None = Header(None)):
        user = await current_user(authorization)
        if not user or not can(user.role, "manage_workspaces"):
            raise HTTPException(403, "forbidden")
        return {"events": await db.list_audit(limit, action)}

    @app.get("/api/me/can")
    async def me_can(action: str, authorization: str | None = Header(None)):
        user = await current_user(authorization)
        return {"allowed": bool(user and can(user.role, action))}

    @app.get("/api/workspaces")
    async def list_ws():
        return [w.to_dict() for w in await db.list_workspaces()]

    @app.post("/api/workspaces")
    async def create_ws(payload: dict):
        w = Workspace(**{k: v for k, v in payload.items() if k in Workspace.__dataclass_fields__})
        await db.add_workspace(w)
        if "servers" in payload:
            await db.set_workspace_servers(w.id, payload["servers"])
        return w.to_dict()

    @app.get("/api/workspaces/{wid}/layout")
    async def get_layout(wid: str):
        return await db.get_layout(wid)

    @app.post("/api/workspaces/{wid}/layout")
    async def set_layout(wid: str, payload: dict):
        await db.save_layout(wid, payload)
        return {"ok": True}

    @app.post("/api/workspaces/{wid}/sessions")
    async def create_session(wid: str, payload: dict):
        return await db.create_session(wid, payload.get("user_id", ""),
                                       payload.get("view", "dashboard"), payload.get("server_id", ""))

    @app.get("/api/workspaces/{wid}/sessions")
    async def list_sessions(wid: str):
        return {"sessions": await db.list_sessions(wid)}

    @app.post("/api/sessions/{sid}/heartbeat")
    async def heartbeat(sid: str, payload: dict):
        await db.heartbeat(sid, payload.get("view"), payload.get("server_id"))
        return {"ok": True}

    @app.delete("/api/sessions/{sid}")
    async def end_session(sid: str):
        await db.end_session(sid)
        return {"ok": True}

    @app.get("/api/workspaces/{wid}/secrets/export")
    async def export_secrets(wid: str, passphrase: str = "", authorization: str | None = Header(None)):
        user = await current_user(authorization)
        if not user or not can(user.role, "manage_workspaces"):
            raise HTTPException(403, "forbidden")
        from ...core.sync import export_workspace_secrets
        from ...config import load_json_config
        try:
            return {"token": await export_workspace_secrets(db, wid, passphrase or None, load_json_config())}
        except Exception as e:
            raise HTTPException(400, str(e))

    @app.post("/api/workspaces/secrets/import")
    async def import_secrets(payload: dict, authorization: str | None = Header(None)):
        user = await current_user(authorization)
        if not user or not can(user.role, "manage_workspaces"):
            raise HTTPException(403, "forbidden")
        from ...core.sync import import_workspace_secrets
        from ...config import load_json_config
        try:
            return await import_workspace_secrets(db, payload.get("token", ""),
                                                  payload.get("passphrase") or None, load_json_config())
        except Exception as e:
            raise HTTPException(400, str(e))

    @app.get("/api/workspaces/{wid}/export")
    async def export_ws(wid: str, passphrase: str = ""):
        from ...core.sync import export_workspace
        from ...config import load_json_config
        try:
            token = await export_workspace(db, wid, passphrase or None, load_json_config())
            return {"token": token}
        except Exception as e:
            raise HTTPException(400, str(e))

    @app.post("/api/workspaces/import")
    async def import_ws(payload: dict):
        from ...core.sync import import_workspace
        from ...config import load_json_config
        try:
            w = await import_workspace(db, payload.get("token", ""), payload.get("passphrase") or None, load_json_config())
            return w.to_dict()
        except Exception as e:
            raise HTTPException(400, str(e))

    @app.get("/api/workspaces/{wid}/servers")
    async def ws_servers(wid: str):
        return {"servers": await db.workspace_servers(wid)}

    @app.post("/api/workspaces/{wid}/servers")
    async def set_ws_servers(wid: str, payload: dict):
        await db.set_workspace_servers(wid, payload.get("servers", []))
        return {"ok": True}

    @app.get("/api/servers")
    async def list_servers():
        servers = await db.list_servers()
        return [_public_server(s) for s in servers]

    @app.get("/metrics", response_class=PlainTextResponse)
    async def metrics():
        from ...core.prometheus import render_metrics
        return await render_metrics(db, state)

    @app.get("/api/status")
    async def status():
        return {"online": getattr(state, "online", True)}

    @app.post("/api/servers")
    async def add_server(payload: dict):
        data = {k: v for k, v in payload.items() if k in Server.__dataclass_fields__}
        if "auth_type" in data:
            data["auth_type"] = AuthType(data["auth_type"])
        s = Server(**data)
        await db.upsert_server(s)
        # system group
        g = PortGroup(server_id=s.id, name="System", description="Default system ports", is_system=True)
        await db.upsert_port_group(g)
        ports_to_add = []
        profile = load_json_config().get("default_port_profile", "none")
        for pd in ports_for_profile(profile):
            ports_to_add.append(Port(group_id=g.id, name=pd["name"], number=pd["number"],
                     check_type=pd.get("check_type", "tcp"),
                     http_path=pd.get("http_path", "/"),
                     expected_status=pd.get("expected_status", 200),
                     enabled=pd.get("enabled", True)))
        await db.upsert_ports(ports_to_add)
        sched.start_server(s)
        sched.invalidate_ports(s.id)
        return _public_server(s)

    @app.delete("/api/servers/{server_id}")
    async def delete_server(server_id: str):
        await db.delete_server(server_id)
        sched.stop_server(server_id)
        return {"ok": True}

    @app.get("/api/servers/{server_id}/metrics")
    async def server_metrics(server_id: str, limit: int = 200):
        m = await state.get_metric(server_id)
        hist = await state.get_history(server_id, limit)
        return {"latest": m.to_dict() if m else None,
                "history": [x.to_dict() for x in hist]}

    @app.get("/api/servers/{server_id}/ports")
    async def server_ports(server_id: str):
        ports = await db.list_ports_for_server(server_id)
        groups = await db.list_port_groups(server_id)
        checks = await state.get_port_checks(server_id)
        return {
            "groups": [g.to_dict() for g in groups],
            "ports": [p.to_dict() for p in ports],
            "checks": {k: v.to_dict() for k, v in checks.items()},
        }

    @app.post("/api/servers/{server_id}/groups")
    async def add_group(server_id: str, payload: dict):
        g = PortGroup(server_id=server_id, name=payload.get("name", ""),
                      description=payload.get("description", ""), color=payload.get("color", "#4a90d9"))
        await db.upsert_port_group(g)
        sched.invalidate_ports(server_id)
        return g.to_dict()

    @app.post("/api/servers/{server_id}/ports")
    async def add_port(server_id: str, payload: dict):
        p = Port(**{k: v for k, v in payload.items() if k in Port.__dataclass_fields__})
        await db.upsert_port(p)
        sched.invalidate_ports(server_id)
        return p.to_dict()

    @app.get("/api/alerts")
    async def list_alerts(server_id: str = None, limit: int = 200):
        alerts = await db.list_alerts(server_id=server_id, limit=limit)
        return [a.to_dict() for a in alerts]

    @app.get("/api/maintenance")
    async def list_maintenance(server_id: str = None):
        return [w.to_dict() for w in await db.list_maintenance_windows(server_id)]

    @app.post("/api/maintenance")
    async def add_maintenance(payload: dict):
        w = MaintenanceWindow(**{k: v for k, v in payload.items() if k in MaintenanceWindow.__dataclass_fields__})
        await db.add_maintenance_window(w)
        return w.to_dict()

    @app.delete("/api/maintenance/{wid}")
    async def delete_maintenance(wid: str):
        await db.delete_maintenance_window(wid)
        return {"ok": True}

    @app.get("/api/servers/{server_id}/inventory")
    async def server_inventory(server_id: str):
        s = await db.get_server(server_id)
        if s is None:
            return {"error": "not found"}
        import json
        try:
            return json.loads(s.inventory) if s.inventory else {}
        except Exception:
            return {"raw": s.inventory}

    @app.get("/api/snippets")
    async def list_snippets():
        return [s.to_dict() for s in await db.list_snippets()]

    @app.post("/api/snippets")
    async def add_snippet(payload: dict):
        s = Snippet(**{k: v for k, v in payload.items() if k in Snippet.__dataclass_fields__})
        await db.add_snippet(s)
        return s.to_dict()

    @app.delete("/api/snippets/{sid}")
    async def delete_snippet(sid: str):
        await db.delete_snippet(sid)
        return {"ok": True}

    @app.get("/api/templates")
    async def list_templates():
        return [t.to_dict() for t in await db.list_templates()]

    @app.post("/api/templates")
    async def create_template(payload: dict):
        # payload may include server_id to snapshot
        if "server_id" in payload:
            sid = payload["server_id"]
            groups = await db.list_port_groups(sid)
            ports = await db.list_ports_for_server(sid)
            t = ServerTemplate(
                name=payload.get("name", "Template"),
                description=payload.get("description", ""),
                groups_json=json.dumps([g.to_dict() for g in groups]),
                ports_json=json.dumps([p.to_dict() for p in ports]),
            )
        else:
            t = ServerTemplate(**{k: v for k, v in payload.items() if k in ServerTemplate.__dataclass_fields__})
        await db.add_template(t)
        return t.to_dict()

    @app.delete("/api/templates/{tid}")
    async def delete_template(tid: str):
        await db.delete_template(tid)
        return {"ok": True}

    @app.post("/api/servers/from_template")
    async def create_from_template(payload: dict):
        tid = payload.get("template_id")
        tmpl = None
        for t in await db.list_templates():
            if t.id == tid:
                tmpl = t; break
        if tmpl is None:
            return {"error": "template not found"}
        s = Server(name=payload.get("name", "New server"), host=payload.get("host", ""),
                   ssh_port=int(payload.get("ssh_port", 22)), username=payload.get("username", ""),
                   auth_type=AuthType(payload.get("auth_type", "key")), client=payload.get("client", ""))
        await db.upsert_server(s)
        import json
        groups = [PortGroup.from_dict(g) for g in json.loads(tmpl.groups_json or "[]")]
        # remap group ids
        id_map = {}
        new_groups = []
        for g in groups:
            ng = PortGroup(server_id=s.id, name=g.name, description=g.description, color=g.color, is_system=g.is_system)
            id_map[g.id] = ng.id
            new_groups.append(ng)
        await asyncio.gather(*[db.upsert_port_group(g) for g in new_groups])
        ports = [Port.from_dict(p) for p in json.loads(tmpl.ports_json or "[]")]
        new_ports = []
        for p in ports:
            np_ = Port(group_id=id_map.get(p.group_id, p.group_id), name=p.name, number=p.number,
                       protocol=p.protocol, check_type=p.check_type, http_path=p.http_path,
                       expected_status=p.expected_status, timeout_s=p.timeout_s, enabled=p.enabled)
            new_ports.append(np_)
        await db.upsert_ports(new_ports)
        sched.start_server(s)
        sched.invalidate_ports(s.id)
        return _public_server(s)

    @app.post("/api/alerts/{alert_id}/ack")
    async def ack_alert(alert_id: str):
        await db.ack_alert(alert_id)
        return {"ok": True}

    @app.get("/api/export/{server_id}/csv")
    async def export_csv(server_id: str, limit: int = 5000):
        data = await db.export_metrics_csv(server_id, limit)
        return {"csv": data}

    @app.get("/api/export/{server_id}/json")
    async def export_json(server_id: str, limit: int = 5000):
        data = await db.export_metrics_json(server_id, limit)
        return JSONResponse(content=json.loads(data))

    async def _broadcast_team(wid: str, payload: dict, exclude: WebSocket = None):
        for conn in list(team_connections.get(wid, set())):
            if conn is exclude:
                continue
            try:
                await conn.send_json(payload)
            except Exception:
                team_connections.get(wid, set()).discard(conn)

    @app.websocket("/ws/teams/{wid}")
    async def team_ws(ws: WebSocket, wid: str):
        await ws.accept()
        team_connections.setdefault(wid, set()).add(ws)
        try:
            await ws.send_json({"type": "presence", "sessions": await db.list_sessions(wid)})
            while True:
                data = await ws.receive_json()
                kind = data.get("type")
                if kind == "view":
                    sid = data.get("session_id", "")
                    await db.heartbeat(sid, data.get("view", "dashboard"), data.get("server_id", ""))
                    await _broadcast_team(wid, {
                        "type": "presence",
                        "sessions": await db.list_sessions(wid),
                        "event": data,
                    }, exclude=ws)
                elif kind == "maintenance":
                    from ...core.models import MaintenanceWindow
                    p = data.get("window", {})
                    w = MaintenanceWindow(**{k: v for k, v in p.items()
                                             if k in MaintenanceWindow.__dataclass_fields__})
                    await db.add_maintenance_window(w)
                    await _broadcast_team(wid, {"type": "maintenance", "from": data.get("session_id", ""),
                                                "window": w.to_dict()}, exclude=ws)
                elif kind == "alert_ack":
                    await db.ack_alert(data.get("alert_id", ""))
                    await _broadcast_team(wid, {
                        "type": "alert_ack", "from": data.get("session_id", ""),
                        "alert_id": data.get("alert_id", ""),
                    }, exclude=ws)
                elif kind == "chat":
                    msg = await db.add_chat(wid, data.get("user", "guest"), data.get("message", ""))
                    await _broadcast_team(wid, {"type": "chat", "message": msg}, exclude=ws)
                elif kind == "snippet":
                    sn = Snippet(name=data.get("name", ""), command=data.get("command", ""),
                                 description=data.get("description", ""),
                                 tags=data.get("tags", []))
                    await db.add_snippet(sn)
                    await _broadcast_team(wid, {
                        "type": "snippet", "from": data.get("session_id", ""), "snippet": sn.to_dict(),
                    }, exclude=ws)
                elif kind == "layout":
                    await db.save_layout(wid, data.get("layout", {}))
                    await _broadcast_team(wid, {
                        "type": "layout", "from": data.get("session_id", ""),
                        "layout": data.get("layout", {}),
                    }, exclude=ws)
                elif kind in ("input", "cursor"):
                    await _broadcast_team(wid, data, exclude=ws)
        except WebSocketDisconnect:
            pass
        except Exception:
            pass
        finally:
            team_connections.get(wid, set()).discard(ws)

    @app.websocket("/ws")
    async def websocket_endpoint(ws: WebSocket):
        await ws.accept()
        try:
            while True:
                servers = await db.list_servers()
                payload = {"servers": [_public_server(s) for s in servers], "online": getattr(state, "online", True)}
                # include metrics for selected? send all latest
                metrics = {}
                for s in servers:
                    m = await state.get_metric(s.id)
                    if m:
                        metrics[s.id] = m.to_dict()
                payload["metrics"] = metrics
                checks_all = {}
                for s in servers:
                    checks_all[s.id] = {k: v.to_dict() for k, v in (await state.get_port_checks(s.id)).items()}
                payload["checks"] = checks_all
                await ws.send_text(json.dumps(payload))
                await asyncio.sleep(2)
        except WebSocketDisconnect:
            pass

    return app


async def run_web_server(args, db, state, ssh, sched):
    app = create_app(db, state, ssh, sched)
    config = uvicorn.Config(app, host=args.web_host, port=args.web_port, log_level="info")
    server = uvicorn.Server(config)
    await server.serve()