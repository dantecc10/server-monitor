"""Textual TUI for Server Monitor (basic)."""

from __future__ import annotations

import asyncio

from textual.app import App, ComposeResult
from textual.widgets import Header, Footer, DataTable, Static
from textual.containers import Container

from ..config import ensure_dirs, DB_PATH
from ..core.db import create_database
from ..core.state import StateStore
from ..core.ssh import SSHManager
from ..core.scheduler import Scheduler


class ServerMonitorTUI(App):
    CSS = """
    Screen { background: #0f1115; }
    DataTable { height: 1fr; }
    """
    BINDINGS = [("q", "quit", "Quit")]

    def __init__(self, args):
        super().__init__()
        self.args = args
        self.db = None
        self.state = None
        self.sched = None

    async def on_mount(self):
        ensure_dirs()
        self.db = create_database(str(DB_PATH))
        await self.db.connect()
        self.state = StateStore()
        ssh = SSHManager()
        self.sched = Scheduler(self.db, self.state, ssh)
        await self.sched.start()
        self.set_interval(2, self.refresh_data)
        await self.refresh_data()

    async def refresh_data(self):
        table = self.query_one("#servers", DataTable)
        table.clear()
        servers = await self.db.list_servers()
        for s in servers:
            m = await self.state.get_metric(s.id)
            cpu = f"{m.cpu_percent:.1f}%" if m else "-"
            mem = f"{m.mem_percent:.1f}%" if m else "-"
            table.add_row(s.name, s.host, s.status, cpu, mem)

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        yield Static("Server Monitor — TUI", id="title")
        table = DataTable(id="servers")
        table.add_columns("Name", "Host", "Status", "CPU", "Mem")
        yield table
        yield Footer()


def run_tui(args):
    app = ServerMonitorTUI(args)
    app.run()