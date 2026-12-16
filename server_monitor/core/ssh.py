"""SSH connection manager built on paramiko."""

from __future__ import annotations

import socket
import time
from typing import Optional

import paramiko

from .models import Server


class SSHConnection:
    def __init__(self, server: Server, timeout: float = 10.0):
        self.server = server
        self.timeout = timeout
        self.client: Optional[paramiko.SSHClient] = None
        self.last_used = 0.0
        self.locked = False

    def connect(self) -> None:
        if self.client is not None:
            try:
                transport = self.client.get_transport()
                if transport is not None and transport.is_active():
                    return
            except Exception:
                pass
            # Stale/broken client: drop it so a fresh connection is made.
            self.close()
        c = paramiko.SSHClient()
        try:
            from ..config import load_json_config
            policy = load_json_config().get("ssh_host_key_policy", "auto")
        except Exception:
            policy = "auto"
        if policy == "reject":
            c.set_missing_host_key_policy(paramiko.RejectPolicy())
        else:
            c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        try:
            c.load_system_host_keys()
        except Exception:
            pass
        kwargs = {
            "hostname": self.server.host,
            "port": self.server.ssh_port,
            "username": self.server.username,
            "timeout": self.timeout,
            "banner_timeout": self.timeout,
            "auth_timeout": self.timeout,
        }
        if self.server.auth_type.value == "key":
            if self.server.key_path:
                kwargs["key_filename"] = self.server.key_path
                # Explicit key: don't ask the SSH agent. Some agents (e.g.
                # gcr-ssh-agent) spawn a blocking `ssh-add` per query when a
                # key needs a passphrase, leaving runaway CPU-bound processes.
                kwargs["allow_agent"] = False
                kwargs["look_for_keys"] = False
        else:
            kwargs["password"] = self.server.password
            # Password auth doesn't need public-key probing either.
            kwargs["allow_agent"] = False
            kwargs["look_for_keys"] = False
        c.connect(**kwargs)
        try:
            transport = c.get_transport()
            if transport is not None:
                # Keep idle pooled connections alive through NAT/firewalls.
                transport.set_keepalive(30)
        except Exception:
            pass
        self.client = c
        self.last_used = time.time()

    def close(self) -> None:
        if self.client is not None:
            try:
                self.client.close()
            except Exception:
                pass
        self.client = None

    def exec(self, command: str, timeout: Optional[float] = None) -> tuple[int, str, str]:
        self.connect()
        assert self.client is not None
        t = timeout or self.timeout
        channel = None
        try:
            stdin, stdout, stderr = self.client.exec_command(command, timeout=t)
            channel = stdout.channel
            # exec_command's timeout only covers opening the channel; bound the
            # reads too so a stalled remote command can't hang the poller.
            channel.settimeout(t)
            out = stdout.read().decode("utf-8", "replace")
            err = stderr.read().decode("utf-8", "replace")
            rc = channel.recv_exit_status() if channel.exit_status_ready() else -1
            self.last_used = time.time()
            return rc, out, err
        except Exception:
            # A timed-out or broken command invalidates this connection; the
            # next call will establish a fresh one.
            self.close()
            raise
        finally:
            if channel is not None:
                try:
                    channel.close()
                except Exception:
                    pass

    def is_alive(self) -> bool:
        if self.client is None:
            return False
        try:
            tr = self.client.get_transport()
            return tr is not None and tr.is_active()
        except Exception:
            return False


class SSHManager:
    """Pool of SSH connections keyed by server id."""

    def __init__(self, timeout: float = 10.0):
        self.timeout = timeout
        self._conns: dict[str, SSHConnection] = {}

    def get(self, server: Server) -> SSHConnection:
        c = self._conns.get(server.id)
        if c is None or c.server.host != server.host or c.server.ssh_port != server.ssh_port:
            c = SSHConnection(server, self.timeout)
            self._conns[server.id] = c
        else:
            c.server = server
        return c

    def remove(self, server_id: str) -> None:
        c = self._conns.pop(server_id, None)
        if c:
            c.close()

    def close_all(self) -> None:
        for c in self._conns.values():
            c.close()
        self._conns.clear()


def tcp_reachable(host: str, port: int, timeout: float = 5.0) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except Exception:
        return False