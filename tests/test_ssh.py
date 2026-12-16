"""Regression tests for SSH connection reuse, timeouts and agent handling."""

from __future__ import annotations

import socket
from unittest.mock import MagicMock, patch

import pytest

from server_monitor.core.models import AuthType, Server
from server_monitor.core.ssh import SSHConnection


def make_server(auth: AuthType = AuthType.KEY, key_path: str = "/tmp/key",
                password: str = "") -> Server:
    return Server(name="test", host="example.com", username="root",
                  auth_type=auth, key_path=key_path, password=password)


def make_client(active: bool = True):
    client = MagicMock()
    client.get_transport.return_value.is_active.return_value = active
    return client


def test_connect_reuses_live_client():
    conn = SSHConnection(make_server())
    client = make_client(True)
    conn.client = client
    conn.connect()
    assert conn.client is client
    client.connect.assert_not_called()


def test_connect_replaces_stale_client():
    """A dead transport must trigger a fresh connection (was ignored before)."""
    stale = make_client(False)
    fresh = make_client(True)
    with patch("server_monitor.core.ssh.paramiko.SSHClient", return_value=fresh):
        conn = SSHConnection(make_server())
        conn.client = stale
        conn.connect()
    stale.close.assert_called_once()
    assert conn.client is fresh
    fresh.connect.assert_called_once()
    fresh.get_transport.return_value.set_keepalive.assert_called_once_with(30)


def test_key_auth_does_not_query_agent():
    client = make_client(True)
    with patch("server_monitor.core.ssh.paramiko.SSHClient", return_value=client):
        conn = SSHConnection(make_server(key_path="/tmp/id_ed25519"))
        conn.connect()
    kwargs = client.connect.call_args.kwargs
    assert kwargs["key_filename"] == "/tmp/id_ed25519"
    assert kwargs["allow_agent"] is False
    assert kwargs["look_for_keys"] is False


def test_password_auth_does_not_query_agent():
    client = make_client(True)
    with patch("server_monitor.core.ssh.paramiko.SSHClient", return_value=client):
        conn = SSHConnection(make_server(auth=AuthType.PASSWORD, password="secret",
                                         key_path=""))
        conn.connect()
    kwargs = client.connect.call_args.kwargs
    assert kwargs["password"] == "secret"
    assert kwargs["allow_agent"] is False
    assert kwargs["look_for_keys"] is False


def make_exec_client():
    client = make_client(True)
    stdout = MagicMock()
    stdout.channel.exit_status_ready.return_value = True
    stdout.channel.recv_exit_status.return_value = 0
    stdout.read.return_value = b"example.com"
    stderr = MagicMock()
    stderr.read.return_value = b""
    client.exec_command.return_value = (MagicMock(), stdout, stderr)
    return client, stdout, stderr


def test_exec_bounds_reads_and_closes_channel():
    client, stdout, _ = make_exec_client()
    with patch("server_monitor.core.ssh.paramiko.SSHClient", return_value=client):
        conn = SSHConnection(make_server(), timeout=5)
        rc, out, err = conn.exec("hostname", timeout=2)
    assert (rc, out, err) == (0, "example.com", "")
    client.exec_command.assert_called_once_with("hostname", timeout=2)
    stdout.channel.settimeout.assert_called_once_with(2)
    stdout.channel.close.assert_called_once()


def test_exec_timeout_invalidates_connection():
    client, stdout, _ = make_exec_client()
    stdout.read.side_effect = socket.timeout("read timed out")
    with patch("server_monitor.core.ssh.paramiko.SSHClient", return_value=client):
        conn = SSHConnection(make_server(), timeout=5)
        with pytest.raises(socket.timeout):
            conn.exec("hostname", timeout=1)
    assert conn.client is None
    stdout.channel.close.assert_called_once()
