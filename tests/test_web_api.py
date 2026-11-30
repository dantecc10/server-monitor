"""Smoke tests for the web API (Playwright not required)."""

import pytest

from server_monitor.config import DB_PATH
from server_monitor.core.db import Database
from server_monitor.core.security import RateLimiter, new_token
from server_monitor.core.state import StateStore
from server_monitor.core.ssh import SSHManager
from server_monitor.core.scheduler import Scheduler
from server_monitor.ui.web.server import create_app


@pytest.mark.asyncio
async def test_collab_api(tmp_path):
    import server_monitor.config as config
    old = config.DB_PATH
    config.DB_PATH = tmp_path / "collab.db"
    try:
        db = Database(str(config.DB_PATH))
        await db.connect()
        state = StateStore(); ssh = SSHManager(); sched = Scheduler(db, state, ssh)
        app = create_app(db, state, ssh, sched)
        from fastapi.testclient import TestClient
        with TestClient(app) as c:
            r = c.post("/api/auth/register", json={"username": "owner", "password": "pw", "role": "owner"})
            assert r.status_code == 200
            r = c.post("/api/auth/login", json={"username": "owner", "password": "pw"})
            assert r.status_code == 200
            token = r.json()["token"]
            r = c.get("/api/users", headers={"Authorization": f"Bearer {token}"})
            assert r.status_code == 200 and len(r.json()) == 1
            r = c.post("/api/workspaces", json={"name": "NOC", "owner_id": "x", "servers": []})
            assert r.status_code == 200
            assert c.get("/api/workspaces").json()[0]["name"] == "NOC"
        sched.stop(); ssh.close_all(); await db.close()
    finally:
        config.DB_PATH = old


@pytest.mark.asyncio
async def test_share_links(tmp_path):
    import server_monitor.config as config
    old = config.DB_PATH
    config.DB_PATH = tmp_path / "links.db"
    try:
        db = Database(str(config.DB_PATH)); await db.connect()
        state = StateStore(); ssh = SSHManager(); sched = Scheduler(db, state, ssh)
        from server_monitor.core.models import Workspace, User, Server, MetricSample
        from server_monitor.core.auth import hash_password
        w = Workspace(name="Team"); await db.add_workspace(w)
        await db.add_user(User(username="owner", password_hash=hash_password("pw"), role="owner"))
        s = Server(name="web", host="10.0.0.1"); await db.upsert_server(s)
        await db.set_workspace_servers(w.id, [s.id])
        await state.set_metric(s.id, MetricSample(server_id=s.id, cpu_percent=33.0))
        app = create_app(db, state, ssh, sched)
        from fastapi.testclient import TestClient
        with TestClient(app) as c:
            token = c.post("/api/auth/login", json={"username": "owner", "password": "pw"}).json()["token"]
            h = {"Authorization": f"Bearer {token}"}
            link = c.post(f"/api/workspaces/{w.id}/share-link", json={"ttl_hours": 1}, headers=h).json()
            r = c.get(f"/api/shared/{link['token']}")
            assert r.status_code == 200 and r.json()["servers"][0]["cpu"] == 33.0
            assert c.get("/api/shared/invalid").status_code == 404
        sched.stop(); ssh.close_all(); await db.close()
    finally:
        config.DB_PATH = old


@pytest.mark.asyncio
async def test_broadcast_permissions(tmp_path):
    import server_monitor.config as config
    old = config.DB_PATH
    config.DB_PATH = tmp_path / "broadcast.db"
    try:
        db = Database(str(config.DB_PATH)); await db.connect()
        state = StateStore(); ssh = SSHManager(); sched = Scheduler(db, state, ssh)
        from server_monitor.core.models import User
        from server_monitor.core.auth import hash_password
        await db.add_user(User(username="viewer", password_hash=hash_password("pw"), role="viewer"))
        app = create_app(db, state, ssh, sched)
        from fastapi.testclient import TestClient
        with TestClient(app) as c:
            token = c.post("/api/auth/login", json={"username": "viewer", "password": "pw"}).json()["token"]
            r = c.post("/api/teams/broadcast", json={"servers": [], "command": "uptime"},
                       headers={"Authorization": f"Bearer {token}"})
            assert r.status_code == 403
        sched.stop(); ssh.close_all(); await db.close()
    finally:
        config.DB_PATH = old


@pytest.mark.asyncio
async def test_audit_log_permissions(tmp_path):
    import server_monitor.config as config
    old = config.DB_PATH
    config.DB_PATH = tmp_path / "audit.db"
    try:
        db = Database(str(config.DB_PATH))
        await db.connect()
        state = StateStore(); ssh = SSHManager(); sched = Scheduler(db, state, ssh)
        app = create_app(db, state, ssh, sched)
        from server_monitor.core.models import Workspace, User
        from server_monitor.core.auth import hash_password
        w = Workspace(name="Team"); await db.add_workspace(w)
        for name, role in (("owner", "owner"), ("viewer", "viewer")):
            await db.add_user(User(username=name, password_hash=hash_password("pw"), role=role))
        from fastapi.testclient import TestClient
        with TestClient(app) as c:
            tokens = {n: c.post("/api/auth/login", json={"username": n, "password": "pw"}).json()["token"]
                      for n in ("owner", "viewer")}
            h = lambda n: {"Authorization": f"Bearer {tokens[n]}"}
            users = {u["username"]: u["id"] for u in c.get("/api/users", headers=h("owner")).json()}
            c.post(f"/api/workspaces/{w.id}/share", json={"user_id": users["viewer"], "role": "viewer"}, headers=h("owner"))
            assert c.get("/api/audit", headers=h("owner")).json()["events"][0]["action"] == "share_workspace"
            assert c.get("/api/audit", headers=h("viewer")).status_code == 403
            assert c.get("/api/audit", params={"action": "share_workspace"}, headers=h("owner")).json()["events"]
        sched.stop(); ssh.close_all(); await db.close()
    finally:
        config.DB_PATH = old


@pytest.mark.asyncio
async def test_team_invitation_flow(tmp_path):
    import server_monitor.config as config
    old = config.DB_PATH
    config.DB_PATH = tmp_path / "invite.db"
    try:
        db = Database(str(config.DB_PATH))
        await db.connect()
        state = StateStore(); ssh = SSHManager(); sched = Scheduler(db, state, ssh)
        app = create_app(db, state, ssh, sched)
        from server_monitor.core.models import Workspace, User
        from server_monitor.core.auth import hash_password
        w = Workspace(name="Team"); await db.add_workspace(w)
        await db.add_user(User(username="owner", password_hash=hash_password("pw"), role="owner"))
        from fastapi.testclient import TestClient
        with TestClient(app) as c:
            token = c.post("/api/auth/login", json={"username": "owner", "password": "pw"}).json()["token"]
            h = {"Authorization": f"Bearer {token}"}
            r = c.post(f"/api/workspaces/{w.id}/invite",
                       json={"email": "alice@example.org", "role": "admin"}, headers=h)
            assert r.status_code == 200
            itoken = r.json()["token"]
            assert c.get(f"/api/workspaces/{w.id}/invitations").json()["invitations"][0]["status"] == "pending"
            r = c.post(f"/api/invitations/{itoken}/accept", json={"username": "alice", "password": "pw2"})
            assert r.status_code == 200 and r.json()["user"]["role"] == "admin"
            assert len(await db.workspace_shares(w.id)) == 1
            assert c.post(f"/api/invitations/{itoken}/accept", json={}).status_code == 400
            r2 = c.post(f"/api/workspaces/{w.id}/invite", json={"email": "bob@example.org"}, headers=h).json()["token"]
            assert c.post(f"/api/invitations/{r2}/reject").status_code == 200
        sched.stop(); ssh.close_all(); await db.close()
    finally:
        config.DB_PATH = old


@pytest.mark.asyncio
async def test_prometheus_metrics(tmp_path):
    import server_monitor.config as config
    old = config.DB_PATH
    config.DB_PATH = tmp_path / "metrics.db"
    try:
        db = Database(str(config.DB_PATH))
        await db.connect()
        state = StateStore(); ssh = SSHManager(); sched = Scheduler(db, state, ssh)
        from server_monitor.core.models import Server, MetricSample
        s = Server(name="web-01", host="10.0.0.1", status="online")
        await db.upsert_server(s)
        m = MetricSample(server_id=s.id, cpu_percent=42.5, mem_percent=61.0,
                         disk_percent=70.0, load1=0.5, proc_count=100)
        await state.set_metric(s.id, m)
        app = create_app(db, state, ssh, sched)
        from fastapi.testclient import TestClient
        with TestClient(app) as c:
            r = c.get("/metrics")
            assert r.status_code == 200
            text = r.text
            assert "server_monitor_build_info" in text
            assert 'server_monitor_up{id="' in text
            assert "server_monitor_cpu_percent" in text and "42.5" in text
            assert "server_monitor_mem_percent" in text and "61.0" in text
        sched.stop(); ssh.close_all(); await db.close()
    finally:
        config.DB_PATH = old


@pytest.mark.asyncio
async def test_email_verification_recovery_and_rate_limit(tmp_path):
    import server_monitor.config as config
    old = config.DB_PATH
    config.DB_PATH = tmp_path / "sec.db"
    try:
        db = Database(str(config.DB_PATH))
        await db.connect()
        state = StateStore(); ssh = SSHManager(); sched = Scheduler(db, state, ssh)
        app = create_app(db, state, ssh, sched)
        from fastapi.testclient import TestClient
        with TestClient(app) as c:
            r = c.post("/api/auth/register", json={"username": "u", "email": "u@example.org", "password": "pw"})
            assert r.status_code == 200
            u = await db.get_user("u")
            assert u.email_verified is False
            token = new_token()
            await db.create_email_token(u.id, "verify", token)
            assert c.post("/api/auth/verify-email", json={"token": token}).status_code == 200
            assert (await db.get_user("u")).email_verified is True
            token2 = new_token()
            await db.create_email_token(u.id, "reset", token2)
            assert c.post("/api/auth/reset", json={"token": token2, "password": "newpw"}).status_code == 200
            assert c.post("/api/auth/login", json={"username": "u", "password": "newpw"}).status_code == 200
            lim = RateLimiter(2, 60)
            assert lim.allow("ip") and lim.allow("ip") and not lim.allow("ip")
        sched.stop(); ssh.close_all(); await db.close()
    finally:
        config.DB_PATH = old


@pytest.mark.asyncio
async def test_sharing_permissions(tmp_path):
    import server_monitor.config as config
    old = config.DB_PATH
    config.DB_PATH = tmp_path / "shares.db"
    try:
        db = Database(str(config.DB_PATH))
        await db.connect()
        state = StateStore(); ssh = SSHManager(); sched = Scheduler(db, state, ssh)
        app = create_app(db, state, ssh, sched)
        from server_monitor.core.models import Workspace, User
        from server_monitor.core.auth import hash_password
        w = Workspace(name="Team"); await db.add_workspace(w)
        for name, role in (("owner", "owner"), ("admin", "admin"), ("viewer", "viewer")):
            await db.add_user(User(username=name, password_hash=hash_password("pw"), role=role))
        from fastapi.testclient import TestClient
        with TestClient(app) as c:
            tokens = {}
            for name in ("owner", "admin", "viewer"):
                tokens[name] = c.post("/api/auth/login", json={"username": name, "password": "pw"}).json()["token"]
            h = lambda n: {"Authorization": f"Bearer {tokens[n]}"}
            users = {u["username"]: u["id"] for u in c.get("/api/users", headers=h("owner")).json()}

            assert c.post(f"/api/workspaces/{w.id}/share", json={"user_id": users["viewer"], "role": "viewer"}, headers=h("owner")).status_code == 200
            assert c.post(f"/api/workspaces/{w.id}/share", json={"user_id": users["viewer"], "role": "admin"}, headers=h("viewer")).status_code == 403
            assert c.get(f"/api/workspaces/{w.id}/shares").json()["shares"][0]["role"] == "viewer"
            assert c.delete(f"/api/workspaces/{w.id}/shares/{users['viewer']}", headers=h("admin")).status_code == 200
            assert c.get("/api/me/can", params={"action": "manage_users"}, headers=h("viewer")).json()["allowed"] is False
        sched.stop(); ssh.close_all(); await db.close()
    finally:
        config.DB_PATH = old


@pytest.mark.asyncio
async def test_sync_endpoints(tmp_path):
    import server_monitor.config as config
    old = config.DB_PATH
    config.DB_PATH = tmp_path / "syncapi.db"
    try:
        db = Database(str(config.DB_PATH))
        await db.connect()
        state = StateStore(); ssh = SSHManager(); sched = Scheduler(db, state, ssh)
        app = create_app(db, state, ssh, sched)
        from server_monitor.core.models import Workspace
        w = Workspace(name="Team")
        await db.add_workspace(w)
        from fastapi.testclient import TestClient
        with TestClient(app) as c:
            token = c.get(f"/api/workspaces/{w.id}/export", params={"passphrase": "pw"}).json()["token"]
            assert token.startswith("gAAAAA")
            r = c.post("/api/workspaces/import", json={"token": token, "passphrase": "pw"})
            assert r.status_code == 200
            assert r.json()["name"] == "Team (imported)"
        sched.stop(); ssh.close_all(); await db.close()
    finally:
        config.DB_PATH = old


@pytest.mark.asyncio
async def test_team_websocket_presence(tmp_path):
    import server_monitor.config as config
    old = config.DB_PATH
    config.DB_PATH = tmp_path / "ws.db"
    try:
        db = Database(str(config.DB_PATH))
        await db.connect()
        state = StateStore(); ssh = SSHManager(); sched = Scheduler(db, state, ssh)
        app = create_app(db, state, ssh, sched)
        from server_monitor.core.models import Workspace
        w = Workspace(name="Team")
        await db.add_workspace(w)
        s1 = await db.create_session(w.id, "alice", "dashboard", "srv1")
        s2 = await db.create_session(w.id, "bob", "dashboard", "srv2")

        from fastapi.testclient import TestClient
        with TestClient(app) as c:
            with c.websocket_connect(f"/ws/teams/{w.id}") as ws1, c.websocket_connect(f"/ws/teams/{w.id}") as ws2:
                first = ws1.receive_json()
                assert first["type"] == "presence"
                ws2.receive_json()  # initial presence for second client
                ws1.send_json({"type": "view", "session_id": s1["id"], "view": "terminal", "server_id": "srv1"})
                msg = ws2.receive_json()
                assert msg["type"] == "presence"
                alice = next(p for p in msg["sessions"] if p["user_id"] == "alice")
                assert alice["view"] == "terminal"
                ws2.send_json({"type": "input", "session_id": s2["id"], "data": "ls -la"})
                assert ws1.receive_json()["data"] == "ls -la"
                ws2.send_json({"type": "cursor", "session_id": s2["id"], "user": "bob",
                               "row": 4, "col": 9, "server_id": "srv2"})
                cur = ws1.receive_json()
                assert cur["type"] == "cursor" and cur["row"] == 4 and cur["col"] == 9
                ws1.send_json({"type": "layout", "session_id": s1["id"],
                               "layout": {"split_view": True, "focus": False}})
                lay = ws2.receive_json()
                assert lay["type"] == "layout" and lay["layout"]["split_view"] is True
                assert (await db.get_layout(w.id))["split_view"] is True
                ws2.send_json({"type": "snippet", "session_id": s2["id"],
                               "name": "Check disk", "command": "df -h", "description": "shared"})
                sn = ws1.receive_json()
                assert sn["type"] == "snippet" and sn["snippet"]["command"] == "df -h"
                assert any(s.command == "df -h" for s in await db.list_snippets())
                ws1.send_json({"type": "chat", "user": "alice", "message": "hello team"})
                chat = ws2.receive_json()
                assert chat["type"] == "chat" and chat["message"]["message"] == "hello team"
                assert (await db.list_chat(w.id))[0]["message"] == "hello team"
                from server_monitor.core.models import Alert, Severity
                a = Alert(server_id="srv1", severity=Severity.WARN, kind="cpu", message="high")
                await db.add_alert(a)
                ws1.send_json({"type": "alert_ack", "session_id": s1["id"], "alert_id": a.id})
                ack = ws2.receive_json()
                assert ack["type"] == "alert_ack" and ack["alert_id"] == a.id
                assert (await db.list_alerts(unacked_only=True)) == []
                from datetime import datetime, timedelta
                now = datetime.utcnow(); end = now + timedelta(hours=1)
                ws2.send_json({"type": "maintenance", "session_id": s2["id"],
                               "window": {"name": "deploy", "server_id": "srv1",
                                          "start": now.isoformat(), "end": end.isoformat()}})
                mw = ws1.receive_json()
                assert mw["type"] == "maintenance" and mw["window"]["name"] == "deploy"
                assert len(await db.list_maintenance_windows()) == 1
        sched.stop(); ssh.close_all(); await db.close()
    finally:
        config.DB_PATH = old


@pytest.mark.asyncio
async def test_servers_endpoint(tmp_path):
    # use temporary DB by monkeypatching module path
    import server_monitor.config as config
    old = config.DB_PATH
    config.DB_PATH = tmp_path / "test.db"
    try:
        db = Database(str(config.DB_PATH))
        await db.connect()
        state = StateStore()
        ssh = SSHManager()
        sched = Scheduler(db, state, ssh)
        app = create_app(db, state, ssh, sched)
        from fastapi.testclient import TestClient
        with TestClient(app) as c:
            r = c.get("/api/servers")
            assert r.status_code == 200
            assert r.json() == []
            r = c.get("/api/status")
            assert r.status_code == 200
            assert "online" in r.json()
        sched.stop()
        ssh.close_all()
        await db.close()
    finally:
        config.DB_PATH = old
