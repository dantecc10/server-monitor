"""Configuration, paths and defaults for Server Monitor."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

APP_NAME = "server-monitor"

# Base directories (XDG-aware)
CONFIG_DIR = Path(os.environ.get("SERVER_MONITOR_CONFIG", "") or
                  os.path.join(os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config")), APP_NAME))
DATA_DIR = Path(os.environ.get("SERVER_MONITOR_DATA", "") or
                os.path.join(os.environ.get("XDG_DATA_HOME", str(Path.home() / ".local/share")), APP_NAME))
LOG_DIR = DATA_DIR / "logs"

DB_PATH = DATA_DIR / "monitor.db"
CONFIG_PATH = CONFIG_DIR / "config.json"

# Polling / retention defaults
DEFAULT_METRICS_INTERVAL = 5       # seconds
DEFAULT_PORT_INTERVAL = 10         # seconds
DEFAULT_TIMEOUT = 8               # seconds for SSH/HTTP
MAX_METRIC_SAMPLES = 5000         # per server retention in memory
DB_RETENTION_DAYS = 14

# Alert thresholds (percent)
DEFAULT_CPU_WARN = 80.0
DEFAULT_CPU_CRIT = 95.0
DEFAULT_MEM_WARN = 80.0
DEFAULT_MEM_CRIT = 95.0
DEFAULT_DISK_WARN = 85.0
DEFAULT_DISK_CRIT = 95.0
DEFAULT_LATENCY_WARN_MS = 500.0
DEFAULT_LATENCY_CRIT_MS = 2000.0

# Sound files (best-effort)
SOUND_WARN = "/usr/share/sounds/freedesktop/stereo/dialog-warning.oga"
SOUND_CRIT = "/usr/share/sounds/freedesktop/stereo/alarm-clock-elapsed.oga"

# Web server
DEFAULT_WEB_HOST = "0.0.0.0"
DEFAULT_WEB_PORT = 8765

# Default ports (system group)
DEFAULT_SYSTEM_PORTS: list[dict[str, Any]] = [
    {"name": "SSH", "number": 22, "check_type": "tcp"},
    {"name": "HTTP", "number": 80, "check_type": "http", "http_path": "/", "expected_status": 200},
    {"name": "HTTPS", "number": 443, "check_type": "https", "http_path": "/", "expected_status": 200},
    {"name": "FTP", "number": 21, "check_type": "tcp"},
    {"name": "SMTP", "number": 25, "check_type": "tcp"},
    {"name": "DNS", "number": 53, "check_type": "tcp"},
    {"name": "POP3", "number": 110, "check_type": "tcp"},
    {"name": "IMAP", "number": 143, "check_type": "tcp"},
    {"name": "MySQL", "number": 3306, "check_type": "tcp"},
    {"name": "PostgreSQL", "number": 5432, "check_type": "tcp"},
    {"name": "Redis", "number": 6379, "check_type": "tcp"},
    {"name": "MongoDB", "number": 27017, "check_type": "tcp"},
    {"name": "Elasticsearch", "number": 9200, "check_type": "http", "http_path": "/", "expected_status": 200},
    {"name": "RabbitMQ AMQP", "number": 5672, "check_type": "tcp"},
    {"name": "RabbitMQ Mgmt", "number": 15672, "check_type": "http", "http_path": "/", "expected_status": 200},
    {"name": "VNC", "number": 5900, "check_type": "tcp"},
    {"name": "RDP", "number": 3389, "check_type": "tcp"},
    {"name": "Telnet", "number": 23, "check_type": "tcp"},
    {"name": "LDAP", "number": 389, "check_type": "tcp"},
    {"name": "LDAPS", "number": 636, "check_type": "tcp"},
    {"name": "Kafka", "number": 9092, "check_type": "tcp"},
    {"name": "Memcached", "number": 11211, "check_type": "tcp"},
    {"name": "Docker", "number": 2375, "check_type": "tcp"},
    {"name": "Docker TLS", "number": 2376, "check_type": "tcp"},
    {"name": "Kubernetes API", "number": 6443, "check_type": "tcp"},
    {"name": "Grafana", "number": 3000, "check_type": "http", "http_path": "/api/health", "expected_status": 200},
    {"name": "Prometheus", "number": 9090, "check_type": "http", "http_path": "/-/healthy", "expected_status": 200},
    {"name": "Node Exporter", "number": 9100, "check_type": "http", "http_path": "/metrics", "expected_status": 200},
    {"name": "Jenkins", "number": 8080, "check_type": "http", "http_path": "/login", "expected_status": 200},
]


MINIMAL_PORTS = {22, 80, 443}
STANDARD_PORTS = MINIMAL_PORTS | {
    3306, 5432, 6379, 27017, 8080, 3000, 9090, 9100, 9200, 5672, 15672, 6443,
}


def ports_for_profile(profile: str = "minimal") -> list[dict[str, Any]]:
    """Return default ports with enabled flags according to a profile.

    Profiles: minimal (SSH/HTTP/HTTPS), standard (common services), all.
    """
    if profile == "standard":
        enabled_set = STANDARD_PORTS
    elif profile == "all":
        enabled_set = {p["number"] for p in DEFAULT_SYSTEM_PORTS}
    elif profile == "minimal":
        enabled_set = MINIMAL_PORTS
    else:  # none: no port scanning by default
        enabled_set = set()
    return [{**p, "enabled": p["number"] in enabled_set} for p in DEFAULT_SYSTEM_PORTS]


def ensure_dirs() -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    LOG_DIR.mkdir(parents=True, exist_ok=True)


def load_json_config() -> dict[str, Any]:
    import json
    if CONFIG_PATH.exists():
        try:
            return json.loads(CONFIG_PATH.read_text())
        except Exception:
            return {}
    return {}


def save_json_config(data: dict[str, Any]) -> None:
    import json
    ensure_dirs()
    CONFIG_PATH.write_text(json.dumps(data, indent=2))


ensure_dirs()
DEFAULTS_LOADED = True