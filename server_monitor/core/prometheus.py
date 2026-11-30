"""Prometheus text exposition format generator."""

from __future__ import annotations


def esc(value: str) -> str:
    return str(value).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


async def render_metrics(db, state) -> str:
    lines = [
        "# HELP server_monitor_build_info Build information.",
        "# TYPE server_monitor_build_info gauge",
        'server_monitor_build_info{version="1.0.0"} 1',
    ]
    servers = await db.list_servers()
    lines.append("# HELP server_monitor_up Server reachability (1 online, 0 otherwise).")
    lines.append("# TYPE server_monitor_up gauge")
    for s in servers:
        up = 1 if s.status == "online" else 0
        lines.append(f'server_monitor_up{{id="{esc(s.id)}",name="{esc(s.name)}"}} {up}')

    gauges = {
        "cpu_percent": ("# HELP server_monitor_cpu_percent CPU usage percent.\n# TYPE server_monitor_cpu_percent gauge", "cpu_percent"),
        "mem_percent": ("# HELP server_monitor_mem_percent Memory usage percent.\n# TYPE server_monitor_mem_percent gauge", "mem_percent"),
        "disk_percent": ("# HELP server_monitor_disk_percent Disk usage percent.\n# TYPE server_monitor_disk_percent gauge", "disk_percent"),
        "load1": ("# HELP server_monitor_load1 Load average 1m.\n# TYPE server_monitor_load1 gauge", "load1"),
        "proc_count": ("# HELP server_monitor_processes Process count.\n# TYPE server_monitor_processes gauge", "proc_count"),
    }
    for name, (help_block, attr) in gauges.items():
        lines.append(help_block)
        metric_name = "server_monitor_processes" if name == "proc_count" else f"server_monitor_{name}"
        for s in servers:
            m = await state.get_metric(s.id)
            if m is None:
                continue
            val = getattr(m, attr)
            lines.append(f'{metric_name}{{id="{esc(s.id)}",name="{esc(s.name)}"}} {float(val)}')

    lines.append("# HELP server_monitor_port_up Port check status (1 up).")
    lines.append("# TYPE server_monitor_port_up gauge")
    for s in servers:
        ports = await db.list_ports_for_server(s.id)
        checks = await state.get_port_checks(s.id)
        for p in ports:
            c = checks.get(p.id)
            if c is None:
                continue
            val = 1 if c.status.value == "up" else 0
            lines.append(
                f'server_monitor_port_up{{id="{esc(s.id)}",port="{esc(p.name)}",number="{p.number}",status="{esc(c.status.value)}"}} {val}')

    lines.append("# HELP server_monitor_alerts Number of unacknowledged alerts.")
    lines.append("# TYPE server_monitor_alerts gauge")
    alerts = await db.list_alerts(limit=1000, unacked_only=True)
    for a in alerts:
        lines.append(
            f'server_monitor_alerts{{id="{esc(a.server_id)}",severity="{esc(a.severity.value)}",kind="{esc(a.kind)}"}} 1')
    return "\n".join(lines) + "\n"
