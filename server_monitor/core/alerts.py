"""Alert engine: evaluates metrics/port checks and emits alerts."""

from __future__ import annotations

import subprocess
import time
from typing import Optional

from .models import Alert, MetricSample, PortCheck, Port, Severity
from ..config import (
    DEFAULT_CPU_WARN, DEFAULT_CPU_CRIT, DEFAULT_MEM_WARN, DEFAULT_MEM_CRIT,
    DEFAULT_DISK_WARN, DEFAULT_DISK_CRIT, DEFAULT_LATENCY_WARN_MS, DEFAULT_LATENCY_CRIT_MS,
    SOUND_WARN, SOUND_CRIT, load_json_config,
)


def _threshold(key: str, default: float) -> float:
    """Thresholds are configurable from Settings; fall back to defaults."""
    try:
        return float(load_json_config().get(key, default))
    except (TypeError, ValueError):
        return default


class AlertManager:
    def __init__(self, db, cooldown_s: float = 300.0):
        self.db = db
        self.cooldown_s = cooldown_s
        self._last: dict[str, float] = {}
        self._sound_proc = None
        self._last_notify = 0.0
        self._min_notify_interval = 3.0
        import atexit
        atexit.register(self.close)

    def close(self) -> None:
        """Stop any spawned sound process (called at shutdown)."""
        if self._sound_proc is not None:
            try:
                if self._sound_proc.poll() is None:
                    self._sound_proc.terminate()
                    try:
                        self._sound_proc.wait(timeout=2)
                    except Exception:
                        self._sound_proc.kill()
            except Exception:
                pass
            self._sound_proc = None

    def _cooldown_ok(self, key: str) -> bool:
        now = time.time()
        if now - self._last.get(key, 0) < self.cooldown_s:
            return False
        self._last[key] = now
        return True

    async def evaluate_metric(self, server_id: str, m: MetricSample) -> list[Alert]:
        out: list[Alert] = []
        try:
            if await self.db.in_maintenance(server_id):
                import logging
                logging.getLogger("server_monitor.alerts").debug("alert suppressed (maintenance): %s", server_id)
                return out
        except Exception:
            pass
        if m.error:
            key = f"{server_id}:unreachable"
            if self._cooldown_ok(key):
                a = Alert(server_id=server_id, severity=Severity.CRIT, kind="unreachable",
                          message=f"Server unreachable or metric error: {m.error}")
                await self.db.add_alert(a)
                out.append(a)
                self._notify(a)
            return out

        # CPU
        if m.cpu_percent >= _threshold("cpu_crit", DEFAULT_CPU_CRIT):
            key = f"{server_id}:cpu_crit"
            if self._cooldown_ok(key):
                a = Alert(server_id=server_id, severity=Severity.CRIT, kind="cpu",
                          message=f"CPU critical: {m.cpu_percent:.1f}%")
                await self.db.add_alert(a); out.append(a); self._notify(a)
        elif m.cpu_percent >= _threshold("cpu_warn", DEFAULT_CPU_WARN):
            key = f"{server_id}:cpu_warn"
            if self._cooldown_ok(key):
                a = Alert(server_id=server_id, severity=Severity.WARN, kind="cpu",
                          message=f"CPU high: {m.cpu_percent:.1f}%")
                await self.db.add_alert(a); out.append(a); self._notify(a)

        # MEM
        if m.mem_percent >= _threshold("mem_crit", DEFAULT_MEM_CRIT):
            key = f"{server_id}:mem_crit"
            if self._cooldown_ok(key):
                a = Alert(server_id=server_id, severity=Severity.CRIT, kind="memory",
                          message=f"Memory critical: {m.mem_percent:.1f}%")
                await self.db.add_alert(a); out.append(a); self._notify(a)
        elif m.mem_percent >= _threshold("mem_warn", DEFAULT_MEM_WARN):
            key = f"{server_id}:mem_warn"
            if self._cooldown_ok(key):
                a = Alert(server_id=server_id, severity=Severity.WARN, kind="memory",
                          message=f"Memory high: {m.mem_percent:.1f}%")
                await self.db.add_alert(a); out.append(a); self._notify(a)

        # Capacity prediction (disk) - linear extrapolation over recent samples
        try:
            samples = await self.db.recent_metrics(server_id, 60)
            if len(samples) >= 5:
                # use last 10
                recent = samples[-10:]
                if len(recent) >= 3:
                    t0 = 0
                    xs = list(range(len(recent)))
                    ys = [s.disk_percent for s in recent]
                    # simple linear slope
                    n = len(xs)
                    mx = sum(xs) / n
                    my = sum(ys) / n
                    num = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
                    den = sum((x - mx) ** 2 for x in xs) or 1.0
                    slope = num / den  # percent per sample
                    if slope > 0:
                        remaining = 100.0 - m.disk_percent
                        samples_to_full = remaining / slope if slope > 0 else float("inf")
                        # assume ~5s per sample -> seconds
                        seconds_to_full = samples_to_full * 5.0
                        days = seconds_to_full / 86400.0
                        if days < 30 and m.disk_percent > 50:
                            key = f"{server_id}:capacity_disk"
                            if self._cooldown_ok(key):
                                a = Alert(server_id=server_id, severity=Severity.WARN, kind="capacity",
                                          message=f"Disk predicted full in ~{days:.1f} days (current {m.disk_percent:.1f}%)")
                                await self.db.add_alert(a); out.append(a); self._notify(a)
        except Exception:
            pass

        # Capacity prediction (memory) - linear extrapolation
        try:
            samples = await self.db.recent_metrics(server_id, 60)
            if len(samples) >= 5:
                recent = samples[-10:]
                n = len(recent)
                xs = list(range(n))
                for field, label, target in (("mem_percent", "Memory", 100.0), ("cpu_percent", "CPU", 100.0)):
                    ys = [getattr(s, field) for s in recent]
                    mx = sum(xs) / n
                    my = sum(ys) / n
                    num = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
                    den = sum((x - mx) ** 2 for x in xs) or 1.0
                    slope = num / den
                    if slope > 0.1:
                        current = getattr(m, field)
                        remaining = target - current
                        samples_to_full = remaining / slope if slope > 0 else float("inf")
                        days = (samples_to_full * 5.0) / 86400.0
                        if days < 7 and current > 60:
                            key = f"{server_id}:capacity_{field}"
                            if self._cooldown_ok(key):
                                a = Alert(server_id=server_id, severity=Severity.WARN, kind="capacity",
                                          message=f"{label} predicted exhausted in ~{days:.1f} days (current {current:.1f}%)")
                                await self.db.add_alert(a); out.append(a); self._notify(a)
        except Exception:
            pass

        # SLO: simple availability check for ports handled separately

        # Anomaly detection (z-score) for CPU/MEM
        try:
            samples = await self.db.recent_metrics(server_id, 30)
            if len(samples) >= 10:
                import statistics
                cpus = [s.cpu_percent for s in samples[:-1] if not s.error]
                mems = [s.mem_percent for s in samples[:-1] if not s.error]
                if cpus:
                    mean_c = statistics.mean(cpus)
                    std_c = statistics.pstdev(cpus) or 1.0
                    if m.cpu_percent > mean_c + 2 * std_c and m.cpu_percent > 50:
                        key = f"{server_id}:cpu_anomaly"
                        if self._cooldown_ok(key):
                            a = Alert(server_id=server_id, severity=Severity.WARN, kind="anomaly",
                                      message=f"CPU anomaly: {m.cpu_percent:.1f}% (baseline {mean_c:.1f}%)")
                            await self.db.add_alert(a); out.append(a); self._notify(a)
                if mems:
                    mean_m = statistics.mean(mems)
                    std_m = statistics.pstdev(mems) or 1.0
                    if m.mem_percent > mean_m + 2 * std_m and m.mem_percent > 50:
                        key = f"{server_id}:mem_anomaly"
                        if self._cooldown_ok(key):
                            a = Alert(server_id=server_id, severity=Severity.WARN, kind="anomaly",
                                      message=f"Memory anomaly: {m.mem_percent:.1f}% (baseline {mean_m:.1f}%)")
                            await self.db.add_alert(a); out.append(a); self._notify(a)
        except Exception:
            pass

        # DISK
        if m.disk_percent >= _threshold("disk_crit", DEFAULT_DISK_CRIT):
            key = f"{server_id}:disk_crit"
            if self._cooldown_ok(key):
                a = Alert(server_id=server_id, severity=Severity.CRIT, kind="disk",
                          message=f"Disk critical: {m.disk_percent:.1f}%")
                await self.db.add_alert(a); out.append(a); self._notify(a)
        elif m.disk_percent >= _threshold("disk_warn", DEFAULT_DISK_WARN):
            key = f"{server_id}:disk_warn"
            if self._cooldown_ok(key):
                a = Alert(server_id=server_id, severity=Severity.WARN, kind="disk",
                          message=f"Disk high: {m.disk_percent:.1f}%")
                await self.db.add_alert(a); out.append(a); self._notify(a)
        return out

    async def evaluate_port(self, server_id: str, port: Port, check: PortCheck) -> list[Alert]:
        out: list[Alert] = []
        try:
            if await self.db.in_maintenance(server_id):
                return out
        except Exception:
            pass
        if check.status.value in ("down", "timeout", "error"):
            key = f"{server_id}:port:{port.id}:down"
            if self._cooldown_ok(key):
                a = Alert(server_id=server_id, port_id=port.id, severity=Severity.CRIT, kind="port",
                          message=f"Port {port.name} ({port.number}) is {check.status.value}: {check.message}")
                await self.db.add_alert(a); out.append(a); self._notify(a)
        elif check.latency_ms >= _threshold("latency_crit_ms", DEFAULT_LATENCY_CRIT_MS):
            key = f"{server_id}:port:{port.id}:lat_crit"
            if self._cooldown_ok(key):
                a = Alert(server_id=server_id, port_id=port.id, severity=Severity.CRIT, kind="latency",
                          message=f"Port {port.name} latency critical: {check.latency_ms:.0f}ms")
                await self.db.add_alert(a); out.append(a); self._notify(a)
        elif check.latency_ms >= _threshold("latency_warn_ms", DEFAULT_LATENCY_WARN_MS):
            key = f"{server_id}:port:{port.id}:lat_warn"
            if self._cooldown_ok(key):
                a = Alert(server_id=server_id, port_id=port.id, severity=Severity.WARN, kind="latency",
                          message=f"Port {port.name} latency high: {check.latency_ms:.0f}ms")
                await self.db.add_alert(a); out.append(a); self._notify(a)
        return out

    def _notify(self, a: Alert) -> None:
        # global rate limit so a burst of alerts cannot spam sound/notifications
        now = time.time()
        if now - self._last_notify < self._min_notify_interval:
            return
        self._last_notify = now
        # desktop notification + sound (best-effort)
        try:
            subprocess.Popen(["notify-send", "-u",
                              "critical" if a.severity == Severity.CRIT else "normal",
                              "Server Monitor", a.message],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception:
            pass
        # webhooks (Slack/Discord/Telegram/generic)
        try:
            from ..config import load_json_config
            cfg = load_json_config()
            urls = cfg.get("webhook_urls", [])
            if isinstance(urls, str):
                urls = [u.strip() for u in urls.split(",") if u.strip()]
            if urls:
                import requests
                payload = {"text": f"[{a.severity.value.upper()}] {a.message}", "content": f"[{a.severity.value.upper()}] {a.message}"}
                for url in urls:
                    try:
                        requests.post(url, json=payload, timeout=5)
                    except Exception:
                        pass
        except Exception:
            pass
        # PagerDuty Events API v2
        try:
            from ..config import load_json_config
            cfg = load_json_config()
            pd_key = cfg.get("pagerduty_key", "")
            if pd_key:
                import requests
                severity = "critical" if a.severity == Severity.CRIT else "warning"
                payload = {
                    "routing_key": pd_key,
                    "event_action": "trigger",
                    "dedup_key": f"server-monitor-{a.server_id}-{a.kind}-{a.port_id or ''}",
                    "payload": {
                        "summary": a.message,
                        "source": a.server_id,
                        "severity": severity,
                        "custom_details": {"kind": a.kind, "severity": a.severity.value},
                    },
                }
                requests.post("https://events.pagerduty.com/v2/enqueue", json=payload, timeout=10)
        except Exception:
            pass
        sound = SOUND_CRIT if a.severity == Severity.CRIT else SOUND_WARN
        # stop any previous sound before starting a new one
        if self._sound_proc is not None and self._sound_proc.poll() is None:
            try:
                self._sound_proc.terminate()
            except Exception:
                pass
        self.close()
        try:
            import os
            if os.path.exists(sound):
                for cmd in (["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet", sound],
                            ["paplay", sound]):
                    try:
                        self._sound_proc = subprocess.Popen(
                            cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                        break
                    except FileNotFoundError:
                        continue
        except Exception:
            pass