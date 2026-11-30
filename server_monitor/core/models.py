"""Domain models for Server Monitor."""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from datetime import datetime
from enum import Enum
from typing import Any, Optional
import uuid


def new_id() -> str:
    return uuid.uuid4().hex[:12]


class AuthType(str, Enum):
    KEY = "key"
    PASSWORD = "password"


class Severity(str, Enum):
    INFO = "info"
    WARN = "warn"
    CRIT = "crit"


class PortStatus(str, Enum):
    UP = "up"
    DOWN = "down"
    TIMEOUT = "timeout"
    ERROR = "error"
    UNKNOWN = "unknown"


@dataclass
class Server:
    id: str = field(default_factory=new_id)
    name: str = ""
    host: str = ""
    ssh_port: int = 22
    username: str = ""
    auth_type: AuthType = AuthType.KEY
    key_path: str = ""
    password: str = ""
    group: str = ""
    client: str = ""          # multi-tenant / client grouping
    jump_host: str = ""       # ProxyJump host (user@jump:port)
    tags: list[str] = field(default_factory=list)
    metrics_enabled: bool = True
    interval_s: int = 5
    port_interval_s: int = 10
    created_at: str = field(default_factory=lambda: datetime.utcnow().isoformat())
    last_seen: Optional[str] = None
    status: str = "unknown"
    inventory: str = ""       # JSON string of hardware/OS info

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["auth_type"] = self.auth_type.value
        return d

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Server":
        d = dict(d)
        if "auth_type" in d and isinstance(d["auth_type"], str):
            d["auth_type"] = AuthType(d["auth_type"])
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


@dataclass
class MaintenanceWindow:
    id: str = field(default_factory=new_id)
    server_id: Optional[str] = None   # None = global
    name: str = ""
    start: str = ""
    end: str = ""
    reason: str = ""
    created_at: str = field(default_factory=lambda: datetime.utcnow().isoformat())

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "MaintenanceWindow":
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


@dataclass
class User:
    id: str = field(default_factory=new_id)
    username: str = ""
    email: str = ""
    email_verified: bool = False
    password_hash: str = ""
    role: str = "viewer"          # owner / admin / viewer
    created_at: str = field(default_factory=lambda: datetime.utcnow().isoformat())

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d.pop("password_hash", None)
        return d

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "User":
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


@dataclass
class Workspace:
    id: str = field(default_factory=new_id)
    name: str = ""
    description: str = ""
    owner_id: str = ""
    layout_json: str = "{}"
    created_at: str = field(default_factory=lambda: datetime.utcnow().isoformat())

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Workspace":
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


@dataclass
class Tunnel:
    id: str = field(default_factory=new_id)
    server_id: str = ""
    name: str = ""
    kind: str = "local"          # local / remote / dynamic
    local_port: int = 0
    remote_host: str = ""
    remote_port: int = 0
    enabled: bool = True
    created_at: str = field(default_factory=lambda: datetime.utcnow().isoformat())

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Tunnel":
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


@dataclass
class Credential:
    id: str = field(default_factory=new_id)
    name: str = ""
    username: str = ""
    host: str = ""
    created_at: str = field(default_factory=lambda: datetime.utcnow().isoformat())

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Credential":
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


@dataclass
class Snippet:
    id: str = field(default_factory=new_id)
    name: str = ""
    command: str = ""
    description: str = ""
    tags: list[str] = field(default_factory=list)
    created_at: str = field(default_factory=lambda: datetime.utcnow().isoformat())

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Snippet":
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


@dataclass
class ServerTemplate:
    id: str = field(default_factory=new_id)
    name: str = ""
    description: str = ""
    groups_json: str = "[]"   # list of PortGroup dicts
    ports_json: str = "[]"     # list of Port dicts
    created_at: str = field(default_factory=lambda: datetime.utcnow().isoformat())

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "ServerTemplate":
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


@dataclass
class PortGroup:
    id: str = field(default_factory=new_id)
    server_id: Optional[str] = None
    name: str = ""
    description: str = ""
    color: str = "#4a90d9"
    is_system: bool = False
    created_at: str = field(default_factory=lambda: datetime.utcnow().isoformat())

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "PortGroup":
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


@dataclass
class Port:
    id: str = field(default_factory=new_id)
    group_id: str = ""
    name: str = ""
    number: int = 0
    protocol: str = "tcp"
    check_type: str = "tcp"
    http_path: str = "/"
    expected_status: int = 200
    timeout_s: float = 5.0
    enabled: bool = True
    created_at: str = field(default_factory=lambda: datetime.utcnow().isoformat())

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Port":
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


@dataclass
class MetricSample:
    id: str = field(default_factory=new_id)
    server_id: str = ""
    ts: str = field(default_factory=lambda: datetime.utcnow().isoformat())
    cpu_percent: float = 0.0
    mem_percent: float = 0.0
    mem_used_b: int = 0
    mem_total_b: int = 0
    disk_percent: float = 0.0
    disk_used_b: int = 0
    disk_total_b: int = 0
    load1: float = 0.0
    load5: float = 0.0
    load15: float = 0.0
    net_rx_bps: float = 0.0
    net_tx_bps: float = 0.0
    proc_count: int = 0
    uptime_s: float = 0.0
    error: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class PortCheck:
    id: str = field(default_factory=new_id)
    port_id: str = ""
    server_id: str = ""
    ts: str = field(default_factory=lambda: datetime.utcnow().isoformat())
    status: PortStatus = PortStatus.UNKNOWN
    latency_ms: float = 0.0
    http_status: int = 0
    message: str = ""

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["status"] = self.status.value
        return d


@dataclass
class Alert:
    id: str = field(default_factory=new_id)
    server_id: str = ""
    port_id: Optional[str] = None
    severity: Severity = Severity.INFO
    kind: str = ""
    message: str = ""
    created_at: str = field(default_factory=lambda: datetime.utcnow().isoformat())
    acknowledged_at: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["severity"] = self.severity.value
        return d