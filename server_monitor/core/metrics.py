"""Metrics collection for local and remote (SSH) servers."""

from __future__ import annotations

import asyncio
import re
import time
from typing import Optional

from .models import Server, MetricSample
from .ssh import SSHConnection


REMOTE_SCRIPT = r'''
set -e
echo "===STAT==="
cat /proc/stat 2>/dev/null | head -n 1
echo "===MEM==="
cat /proc/meminfo 2>/dev/null
echo "===LOAD==="
cat /proc/loadavg 2>/dev/null
echo "===DISK==="
df -B1 / 2>/dev/null | tail -n 1
echo "===NET==="
cat /proc/net/dev 2>/dev/null
echo "===PROC==="
ps -e --no-headers 2>/dev/null | wc -l
echo "===UPTIME==="
cat /proc/uptime 2>/dev/null
'''.strip()


def _parse_meminfo(text: str) -> tuple[int, int]:
    total = avail = 0
    for line in text.splitlines():
        if line.startswith("MemTotal:"):
            total = int(line.split()[1]) * 1024
        elif line.startswith("MemAvailable:"):
            avail = int(line.split()[1]) * 1024
        elif line.startswith("MemFree:") and avail == 0:
            avail = int(line.split()[1]) * 1024
    used = total - avail if total else 0
    return used, total


def _parse_cpu_line(line: str) -> tuple[int, ...]:
    parts = line.split()
    # cpu user nice system idle iowait irq softirq steal guest guest_nice
    vals = [int(x) for x in parts[1:]]
    return tuple(vals)


def _cpu_percent(prev: Optional[tuple[int, ...]], cur: tuple[int, ...]) -> float:
    if prev is None or len(prev) != len(cur):
        return 0.0
    prev_idle = prev[3] + (prev[4] if len(prev) > 4 else 0)
    cur_idle = cur[3] + (cur[4] if len(cur) > 4 else 0)
    prev_total = sum(prev)
    cur_total = sum(cur)
    total_diff = cur_total - prev_total
    idle_diff = cur_idle - prev_idle
    if total_diff <= 0:
        return 0.0
    return max(0.0, min(100.0, (1.0 - idle_diff / total_diff) * 100.0))


async def collect_remote(server: Server, conn: SSHConnection, timeout: float = 10.0) -> MetricSample:
    sample = MetricSample(server_id=server.id)
    try:
        # first cpu sample
        rc, out1, err1 = await asyncio.to_thread(conn.exec, "head -n 1 /proc/stat", timeout)
        await asyncio.sleep(0.5)
        rc2, out2, err2 = await asyncio.to_thread(conn.exec, REMOTE_SCRIPT, timeout)
        # cpu
        cpu_prev = None
        cpu_cur = None
        m = re.search(r"^cpu\s+(.+)$", out1, re.M)
        if m:
            cpu_prev = _parse_cpu_line("cpu " + m.group(1))
        m2 = re.search(r"===STAT===\s*\n(.+)", out2)
        if m2:
            line = m2.group(1).splitlines()[0] if m2.group(1).splitlines() else ""
            if line.startswith("cpu"):
                cpu_cur = _parse_cpu_line(line)
        sample.cpu_percent = _cpu_percent(cpu_prev, cpu_cur) if cpu_cur else 0.0

        # mem
        mem_section = ""
        if "===MEM===" in out2:
            mem_section = out2.split("===MEM===")[1].split("===LOAD===")[0]
        used, total = _parse_meminfo(mem_section)
        sample.mem_used_b = used
        sample.mem_total_b = total
        sample.mem_percent = (used / total * 100.0) if total else 0.0

        # load
        load_section = ""
        if "===LOAD===" in out2:
            load_section = out2.split("===LOAD===")[1].split("===DISK===")[0].strip()
        parts = load_section.split()
        if len(parts) >= 3:
            sample.load1 = float(parts[0])
            sample.load5 = float(parts[1])
            sample.load15 = float(parts[2])

        # disk
        disk_section = ""
        if "===DISK===" in out2:
            disk_section = out2.split("===DISK===")[1].split("===NET===")[0].strip()
        dlines = [l for l in disk_section.splitlines() if l.strip()]
        if dlines:
            cols = dlines[-1].split()
            # Filesystem 1B-blocks Used Available Use% Mounted
            if len(cols) >= 4:
                try:
                    total_b = int(cols[1]); used_b = int(cols[2])
                    sample.disk_total_b = total_b
                    sample.disk_used_b = used_b
                    sample.disk_percent = (used_b / total_b * 100.0) if total_b else 0.0
                except ValueError:
                    pass

        # net
        net_section = ""
        if "===NET===" in out2:
            net_section = out2.split("===NET===")[1].split("===PROC===")[0]
        rx = tx = 0
        for line in net_section.splitlines():
            if ":" in line and not line.strip().startswith("Inter") and not line.strip().startswith("face"):
                iface, data = line.split(":", 1)
                if iface.strip() == "lo":
                    continue
                cols = data.split()
                if len(cols) >= 9:
                    rx += int(cols[0]); tx += int(cols[8])
        # rates would require two samples; store cumulative as bps-ish placeholder (0 here)
        sample.net_rx_bps = float(rx)
        sample.net_tx_bps = float(tx)

        # proc count
        proc_section = ""
        if "===PROC===" in out2:
            proc_section = out2.split("===PROC===")[1].split("===UPTIME===")[0].strip()
        try:
            sample.proc_count = int(proc_section.strip())
        except ValueError:
            sample.proc_count = 0

        # uptime
        up_section = ""
        if "===UPTIME===" in out2:
            up_section = out2.split("===UPTIME===")[1].strip()
        uparts = up_section.split()
        if uparts:
            try:
                sample.uptime_s = float(uparts[0])
            except ValueError:
                pass
    except Exception as e:
        sample.error = str(e)
    return sample


async def collect_inventory(server: Server, conn) -> str:
    import json
    info = {}
    try:
        commands = {
            "hostname": "hostname",
            "os": "cat /etc/os-release 2>/dev/null | head -n 5",
            "kernel": "uname -r",
            "cpu": "nproc",
            "cpu_model": "grep -m1 'model name' /proc/cpuinfo 2>/dev/null",
            "mem": "free -h 2>/dev/null | head -n 2",
            "disk": "lsblk -o NAME,SIZE,TYPE,MOUNTPOINT 2>/dev/null | head -n 20",
            "uptime": "uptime",
        }
        for k, cmd in commands.items():
            try:
                rc, out, err = await asyncio.to_thread(conn.exec, cmd, 10)
                info[k] = out.strip()[:2000]
            except Exception as e:
                info[k] = f"error: {e}"
    except Exception as e:
        info["error"] = str(e)
    return json.dumps(info)

async def collect_local() -> MetricSample:
    import psutil
    sample = MetricSample(server_id="local")
    try:
        sample.cpu_percent = psutil.cpu_percent(interval=0.5)
        vm = psutil.virtual_memory()
        sample.mem_percent = vm.percent
        sample.mem_used_b = vm.used
        sample.mem_total_b = vm.total
        du = psutil.disk_usage("/")
        sample.disk_percent = du.percent
        sample.disk_used_b = du.used
        sample.disk_total_b = du.total
        la = psutil.getloadavg()
        sample.load1, sample.load5, sample.load15 = la
        net = psutil.net_io_counters()
        sample.net_rx_bps = float(net.bytes_recv)
        sample.net_tx_bps = float(net.bytes_sent)
        sample.proc_count = len(psutil.pids())
        sample.uptime_s = time.time() - psutil.boot_time()
    except Exception as e:
        sample.error = str(e)
    return sample