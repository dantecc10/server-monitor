"""Async scheduler: polls metrics and ports for all servers."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Callable, Optional

from .models import Server, Port, PortCheck, Alert, Severity
from .db import Database
from .ssh import SSHManager
from .metrics import collect_remote, collect_local, collect_inventory
from .ports import check_port
from .alerts import AlertManager
from .state import StateStore
from ..config import DEFAULT_METRICS_INTERVAL, DEFAULT_PORT_INTERVAL

log = logging.getLogger("server_monitor.scheduler")


class Scheduler:
    def __init__(self, db: Database, state: StateStore, ssh: SSHManager):
        self.db = db
        self.state = state
        self.ssh = ssh
        self.alerts = AlertManager(db)
        self._tasks: dict[str, asyncio.Task] = {}
        self._running = False
        self._port_cache: dict[str, list[Port]] = {}

    async def start(self) -> None:
        self._running = True
        servers = await self.db.list_servers()
        for s in servers:
            self.start_server(s)
        # periodic prune
        asyncio.create_task(self._prune_loop())
        # periodic report
        asyncio.create_task(self._report_loop())
        # escalation loop
        asyncio.create_task(self._escalation_loop())
        # connectivity loop
        asyncio.create_task(self._connectivity_loop())

    def stop(self) -> None:
        self._running = False
        for t in self._tasks.values():
            t.cancel()
        self._tasks.clear()
        self.alerts.close()

    def start_server(self, server: Server) -> None:
        if server.id in self._tasks:
            return
        self._tasks[server.id] = asyncio.create_task(self._run_server(server))

    def stop_server(self, server_id: str) -> None:
        t = self._tasks.pop(server_id, None)
        if t:
            t.cancel()
        self.ssh.remove(server_id)

    async def _run_server(self, server: Server) -> None:
        while self._running:
            try:
                # metrics
                if server.metrics_enabled:
                    await self._collect_metrics(server)
                # ports
                await self._check_ports(server)
            except asyncio.CancelledError:
                return
            except Exception as e:
                # Don't let a single failure kill polling for this server.
                log.warning("server loop error %s: %s", server.id, e)
                self.ssh.remove(server.id)
            await asyncio.sleep(min(server.interval_s, server.port_interval_s))

    async def _collect_metrics(self, server: Server) -> None:
        log.debug("collecting metrics for %s (%s)", server.id, server.host)
        try:
            if server.host in ("localhost", "127.0.0.1", "local"):
                m = await collect_local()
                m.server_id = server.id
            else:
                conn = self.ssh.get(server)
                m = await collect_remote(server, conn, timeout=server.interval_s + 5)
            m.server_id = server.id
            await self.db.add_metric(m)
            await self.state.set_metric(server.id, m)
            if m.error:
                await self.db.update_server_status(server.id, "degraded", datetime.now(timezone.utc).isoformat())
                await self.state.set_server_status(server.id, "degraded")
            else:
                await self.db.update_server_status(server.id, "online", datetime.now(timezone.utc).isoformat())
                await self.state.set_server_status(server.id, "online")
            await self.alerts.evaluate_metric(server.id, m)
            # collect inventory once
            try:
                s = await self.db.get_server(server.id)
                if s is not None and not s.inventory and not s.host in ("localhost", "127.0.0.1", "local"):
                    conn = self.ssh.get(server)
                    inv = await collect_inventory(server, conn)
                    await self.db.update_server_inventory(server.id, inv)
            except Exception as e:
                log.debug("inventory error %s: %s", server.id, e)
        except Exception as e:
            log.warning("metrics error %s: %s", server.id, e)
            await self.db.update_server_status(server.id, "offline", datetime.now(timezone.utc).isoformat())
            await self.state.set_server_status(server.id, "offline")

    async def _check_ports(self, server: Server) -> None:
        try:
            from ..config import load_json_config
            if not load_json_config().get("port_scanning_enabled", False):
                return
        except Exception:
            return
        log.debug("checking ports for %s", server.id)
        try:
            ports = await self._ports_for(server.id)
        except Exception:
            ports = []
        checks_out: list[PortCheck] = []

        async def one(p: Port):
            pc = await check_port(server.host, p, timeout=p.timeout_s)
            pc.server_id = server.id
            pc.port_id = p.id
            checks_out.append(pc)
            await self.state.set_port_check(server.id, p.id, pc)
            await self.alerts.evaluate_port(server.id, p, pc)

        await asyncio.gather(*(one(p) for p in ports if p.enabled), return_exceptions=True)
        try:
            await self.db.add_port_checks(checks_out)
        except Exception as e:
            log.warning("port check persist error %s: %s", server.id, e)
        # SLO availability check
        try:
            from ..config import load_json_config
            cfg = load_json_config()
            target = float(cfg.get("slo_target", 99.0))
            window = int(cfg.get("slo_window_hours", 24))
            for p in ports:
                if not p.enabled:
                    continue
                avail = await self.db.port_availability(p.id, window)
                if avail < target and len(checks_out) > 0:
                    # burn rate: ratio of error rate to allowed error rate
                    error_rate = (100.0 - avail) / 100.0
                    allowed = (100.0 - target) / 100.0
                    burn = (error_rate / allowed) if allowed > 0 else float("inf")
                    sev = Severity.CRIT if burn >= 2.0 else Severity.WARN
                    key = f"{server.id}:slo:{p.id}"
                    if self.alerts._cooldown_ok(key):
                        a = Alert(server_id=server.id, port_id=p.id, severity=sev, kind="slo",
                                  message=f"SLO breach: {p.name} availability {avail:.2f}% < {target}% ({window}h), burn_rate={burn:.2f}")
                        await self.db.add_alert(a)
                        self.alerts._notify(a)
        except Exception as e:
            log.debug("slo check error: %s", e)

    async def _ports_for(self, server_id: str) -> list[Port]:
        if server_id not in self._port_cache:
            self._port_cache[server_id] = await self.db.list_ports_for_server(server_id)
        # refresh occasionally
        return self._port_cache[server_id]

    def invalidate_ports(self, server_id: str) -> None:
        self._port_cache.pop(server_id, None)

    async def _prune_loop(self) -> None:
        while self._running:
            try:
                await self.db.prune_metrics(14)
            except Exception:
                pass
            await asyncio.sleep(3600)

    async def _connectivity_loop(self) -> None:
        import socket
        while self._running:
            try:
                # quick connectivity check
                online = True
                try:
                    sock = socket.create_connection(("8.8.8.8", 53), timeout=3)
                    sock.close()
                except Exception:
                    online = False
                self.state.online = online
                if online:
                    await self._sync_queue()
                await asyncio.sleep(15)
            except asyncio.CancelledError:
                break
            except Exception as e:
                log.debug("connectivity error: %s", e)
                await asyncio.sleep(15)

    async def _sync_queue(self) -> None:
        try:
            ops = await self.db.pending_ops()
            for op in ops:
                try:
                    # For now, just mark synced; real sync logic can be extended
                    await self.db.mark_synced(op["id"])
                except Exception:
                    pass
        except Exception:
            pass

    async def _escalation_loop(self) -> None:
        while self._running:
            try:
                from ..config import load_json_config
                cfg = load_json_config()
                mins = int(cfg.get("escalation_minutes", 0))
                if mins > 0:
                    await self._escalate(cfg, mins)
                await asyncio.sleep(60)
            except asyncio.CancelledError:
                break
            except Exception as e:
                log.warning("escalation loop error: %s", e)
                await asyncio.sleep(60)

    async def _escalate(self, cfg, mins) -> None:
        from datetime import datetime, timedelta
        cutoff = (datetime.utcnow() - timedelta(minutes=mins)).isoformat()
        alerts = await self.db.list_alerts(unacked_only=True, limit=200)
        urls = cfg.get("escalation_webhook_urls", cfg.get("webhook_urls", []))
        if isinstance(urls, str):
            urls = [u.strip() for u in urls.split(",") if u.strip()]
        for a in alerts:
            if a.created_at <= cutoff:
                key = f"escalate:{a.id}"
                if self.alerts._cooldown_ok(key):
                    import requests
                    text = f"[ESCALATED] {a.message}"
                    for url in (urls or []):
                        try:
                            requests.post(url, json={"text": text, "content": text}, timeout=5)
                        except Exception:
                            pass

    async def _report_loop(self) -> None:
        while self._running:
            try:
                from ..config import load_json_config
                cfg = load_json_config()
                if cfg.get("report_enabled", False):
                    interval = int(cfg.get("report_interval_hours", 24)) * 3600
                    await self._send_report(cfg)
                    await asyncio.sleep(interval)
                else:
                    await asyncio.sleep(3600)
            except asyncio.CancelledError:
                break
            except Exception as e:
                log.warning("report loop error: %s", e)
                await asyncio.sleep(3600)

    async def _send_report(self, cfg) -> None:
        import json, requests
        servers = await self.db.list_servers()
        lines = ["Server Monitor Report", "=" * 40]
        for s in servers:
            m = await self.state.get_metric(s.id) if self.state else None
            if m:
                lines.append(f"{s.name} ({s.host}): CPU {m.cpu_percent:.1f}% MEM {m.mem_percent:.1f}% DISK {m.disk_percent:.1f}% status={s.status}")
            else:
                lines.append(f"{s.name} ({s.host}): no metrics status={s.status}")
        alerts = await self.db.list_alerts(limit=50, unacked_only=True)
        lines.append(f"\nUnacknowledged alerts: {len(alerts)}")
        for a in alerts[:10]:
            lines.append(f"  - [{a.severity.value}] {a.message}")
        text = "\n".join(lines)
        urls = cfg.get("report_webhook_urls", cfg.get("webhook_urls", []))
        if isinstance(urls, str):
            urls = [u.strip() for u in urls.split(",") if u.strip()]
        for url in (urls or []):
            try:
                requests.post(url, json={"text": text, "content": text}, timeout=10)
            except Exception:
                pass
        # email optional
        smtp_host = cfg.get("smtp_host")
        if smtp_host:
            try:
                import smtplib
                from email.message import EmailMessage
                msg = EmailMessage()
                msg["Subject"] = "Server Monitor Report"
                msg["From"] = cfg.get("smtp_from", "monitor@localhost")
                msg["To"] = cfg.get("smtp_to", "")
                msg.set_content(text)
                with smtplib.SMTP(smtp_host, int(cfg.get("smtp_port", 25)), timeout=10) as server:
                    if cfg.get("smtp_user"):
                        server.login(cfg.get("smtp_user"), cfg.get("smtp_password", ""))
                    server.send_message(msg)
            except Exception as e:
                log.warning("email report error: %s", e)