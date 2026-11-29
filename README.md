# Server Monitor

Real-time multi-server monitoring panel in Python with GTK GUI, web dashboard, and Textual TUI.

## Install

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Run

```bash
# GTK GUI (default)
python -m server_monitor --gui

# Web dashboard
python -m server_monitor --web

# TUI
python -m server_monitor --tui

# Headless
python -m server_monitor --headless
```

## Features

- Multi-server SSH monitoring (CPU, RAM, disk, load, processes, uptime).
- Port groups and projects per server; default system ports.
- TCP/HTTP/HTTPS port checks with latency.
- Alerts with desktop notifications and sound.
- SQLite persistence, CSV/JSON export.
- Docker support (Dockerfile/docker-compose).