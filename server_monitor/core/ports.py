"""Port checking utilities (TCP/HTTP/HTTPS) with latency."""

from __future__ import annotations

import asyncio
import socket
import time
from typing import Optional

import httpx

from .models import Port, PortCheck, PortStatus


async def check_port(host: str, port: Port, timeout: float = 5.0) -> PortCheck:
    pc = PortCheck(port_id=port.id, server_id="", status=PortStatus.UNKNOWN)
    # server_id filled by caller if needed
    start = time.perf_counter()
    try:
        if port.check_type == "tcp":
            await asyncio.wait_for(_tcp_connect(host, port.number, timeout), timeout=timeout + 1)
            pc.status = PortStatus.UP
        elif port.check_type in ("http", "https"):
            scheme = "https" if port.check_type == "https" else "http"
            url = f"{scheme}://{host}:{port.number}{port.http_path}"
            async with httpx.AsyncClient(verify=False, timeout=timeout) as client:
                resp = await client.get(url)
            pc.http_status = resp.status_code
            if port.expected_status and resp.status_code != port.expected_status:
                # accept 2xx/3xx as up by default
                if not (200 <= resp.status_code < 400):
                    pc.status = PortStatus.DOWN
                    pc.message = f"unexpected status {resp.status_code}"
                else:
                    pc.status = PortStatus.UP
            else:
                pc.status = PortStatus.UP
        else:
            await asyncio.wait_for(_tcp_connect(host, port.number, timeout), timeout=timeout + 1)
            pc.status = PortStatus.UP
    except asyncio.TimeoutError:
        pc.status = PortStatus.TIMEOUT
        pc.message = "timeout"
    except Exception as e:
        pc.status = PortStatus.DOWN
        pc.message = str(e)[:200]
    pc.latency_ms = (time.perf_counter() - start) * 1000.0
    return pc


async def _tcp_connect(host: str, port: int, timeout: float) -> None:
    loop = asyncio.get_event_loop()
    await loop.run_in_executor(None, _tcp_connect_sync, host, port, timeout)


def _tcp_connect_sync(host: str, port: int, timeout: float) -> None:
    with socket.create_connection((host, port), timeout=timeout):
        pass


def check_port_sync(host: str, port: Port, timeout: float = 5.0) -> PortCheck:
    return asyncio.run(check_port(host, port, timeout))