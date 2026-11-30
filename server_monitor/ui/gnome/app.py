"""GNOME native UI (GTK4/libadwaita) for Server Monitor."""

from __future__ import annotations

import asyncio
import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Gdk", "4.0")
from gi.repository import Gtk, Adw, Gio, GLib

from ...config import DB_PATH, ensure_dirs
from ...core.db import create_database
from ...core.state import StateStore
from ...core.ssh import SSHManager
from ...core.scheduler import Scheduler
from ...core.models import Server, PortGroup, Port, AuthType
from ...config import DEFAULT_SYSTEM_PORTS, load_json_config, ports_for_profile


_DB = None
_STATE = None
_SCHED = None


class GnomeWindow(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="Server Monitor")
        self.set_default_size(1200, 760)
        self._selected = None
        self._backend_loop = None
        self._start_backend()

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.set_content(root)

        hb = Adw.HeaderBar()
        add = Gtk.Button(label="Add Server")
        add.connect("clicked", self.on_add_server)
        hb.pack_start(add)
        root.append(hb)

        paned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        paned.set_position(280)
        root.append(paned)

        sidebar = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        sidebar.set_size_request(280, -1)
        title = Gtk.Label(label="Servers")
        title.add_css_class("title-2")
        sidebar.append(title)
        self.server_list = Gtk.ListBox()
        self.server_list.connect("row-selected", self.on_server_selected)
        scroll = Gtk.ScrolledWindow()
        scroll.set_child(self.server_list)
        sidebar.append(scroll)
        paned.set_start_child(sidebar)

        self.stack = Adw.ViewStack()
        paned.set_end_child(self.stack)

        # Dashboard
        dash = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        dash.set_margin_top(12); dash.set_margin_start(12); dash.set_margin_end(12)
        self.dash_title = Gtk.Label(label="Dashboard")
        self.dash_title.add_css_class("title-1")
        dash.append(self.dash_title)
        self.cpu_lbl = Gtk.Label(label="CPU: -")
        self.mem_lbl = Gtk.Label(label="MEM: -")
        self.disk_lbl = Gtk.Label(label="DISK: -")
        for l in (self.cpu_lbl, self.mem_lbl, self.disk_lbl):
            l.add_css_class("title-2")
            dash.append(l)
        self.stack.add_titled_with_icon(dash, "dashboard", "Dashboard", "computer-symbolic")

        # Ports
        self.port_list = Gtk.ListBox()
        scroll2 = Gtk.ScrolledWindow()
        scroll2.set_child(self.port_list)
        self.stack.add_titled_with_icon(scroll2, "ports", "Ports", "network-server-symbolic")

        # Terminal (Termius-like shell over SSH)
        term_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        term_box.set_margin_top(8); term_box.set_margin_start(8); term_box.set_margin_end(8)
        term_bar = Gtk.Box(spacing=6)
        connect_btn = Gtk.Button(label="Connect SSH")
        connect_btn.connect("clicked", lambda *_: self.gnome_connect_shell())
        close_btn = Gtk.Button(label="Close shell")
        close_btn.connect("clicked", lambda *_: self.gnome_close_shell())
        term_bar.append(connect_btn); term_bar.append(close_btn)
        self.gnome_term_view = Gtk.TextView()
        self.gnome_term_view.set_editable(False)
        self.gnome_term_view.set_monospace(True)
        self.gnome_term_buffer = self.gnome_term_view.get_buffer()
        term_scroll = Gtk.ScrolledWindow(); term_scroll.set_child(self.gnome_term_view)
        self.gnome_cmd_entry = Gtk.Entry()
        self.gnome_cmd_entry.set_placeholder_text("command...")
        self.gnome_cmd_entry.connect("activate", self.gnome_send_command)
        term_box.append(term_bar); term_box.append(term_scroll); term_box.append(self.gnome_cmd_entry)
        self.stack.add_titled_with_icon(term_box, "terminal", "Terminal", "utilities-terminal-symbolic")
        self.gnome_shell = None
        self.gnome_shell_thread = None

        # Snippets
        self.gnome_snippet_list = Gtk.ListBox()
        snippet_scroll = Gtk.ScrolledWindow(); snippet_scroll.set_child(self.gnome_snippet_list)
        self.stack.add_titled_with_icon(snippet_scroll, "snippets", "Snippets", "edit-symbolic")

        # Team / collaboration parity
        team_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        team_box.set_margin_top(8); team_box.set_margin_start(8); team_box.set_margin_end(8)
        self.gnome_sessions = Gtk.ListBox()
        self.gnome_invites = Gtk.ListBox()
        self.gnome_audit = Gtk.ListBox()
        for title, lst in (("Sessions", self.gnome_sessions), ("Invitations", self.gnome_invites), ("Audit", self.gnome_audit)):
            lbl = Gtk.Label(label=title); lbl.add_css_class("title-3")
            team_box.append(lbl)
            sc = Gtk.ScrolledWindow(); sc.set_child(lst); team_box.append(sc)
        self.stack.add_titled_with_icon(team_box, "team", "Team", "system-users-symbolic")

        # Alerts
        self.alert_list = Gtk.ListBox()
        scroll3 = Gtk.ScrolledWindow()
        scroll3.set_child(self.alert_list)
        self.stack.add_titled_with_icon(scroll3, "alerts", "Alerts", "dialog-warning-symbolic")

        self._start_timer()

    def _start_backend(self):
        import asyncio, threading
        def run():
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            self._backend_loop = loop
            _run_backend_on_loop(loop)
        threading.Thread(target=run, daemon=True).start()

    def _call(self, coro, cb):
        import asyncio
        if self._backend_loop is None:
            return
        fut = asyncio.run_coroutine_threadsafe(coro, self._backend_loop)
        def done(f):
            try:
                res = f.result()
            except Exception as e:
                res = e
            GLib.idle_add(cb, res)
        fut.add_done_callback(done)

    def _start_timer(self):
        GLib.timeout_add_seconds(2, self.refresh)

    def refresh(self):
        if _DB is None:
            return True
        async def fetch():
            return await _DB.list_servers()
        def cb(res):
            if isinstance(res, Exception) or res is None:
                return
            # rebuild
            self.server_list.remove_all()
            for s in res:
                row = Adw.ActionRow(title=s.name, subtitle=f"{s.host} — {s.status}")
                row._server_id = s.id
                self.server_list.append(row)
                if self._selected == s.id:
                    self.server_list.select_row(row)
            if self._selected:
                self._refresh_selected()
            self._refresh_alerts()
            self.refresh_gnome_snippets()
            self.refresh_gnome_team()
        self._call(fetch(), cb)
        return True

    def gnome_append_term(self, text):
        def add():
            buf = self.gnome_term_buffer
            buf.insert(buf.get_end_iter(), text)
        GLib.idle_add(add)

    def gnome_connect_shell(self, *_):
        sid = self._selected
        if not sid or _DB is None:
            return
        async def do():
            s = await _DB.get_server(sid)
            from ...core.ssh import SSHConnection
            conn = SSHConnection(s)
            conn.connect()
            channel = conn.client.invoke_shell()
            return conn, channel
        def cb(res):
            if isinstance(res, Exception):
                self.gnome_append_term(f"error: {res}\n"); return
            conn, channel = res
            self.gnome_shell = (conn, channel)
            import threading, time
            def reader():
                while self.gnome_shell:
                    try:
                        if channel.recv_ready():
                            self.gnome_append_term(channel.recv(4096).decode("utf-8", "replace"))
                        time.sleep(0.1)
                    except Exception:
                        break
            self.gnome_shell_thread = threading.Thread(target=reader, daemon=True)
            self.gnome_shell_thread.start()
            self.gnome_append_term(f"Connected to {sid}\n")
        self._call(do(), cb)

    def gnome_close_shell(self, *_):
        self.gnome_shell = None
        conn = getattr(self, "_gnome_conn", None)
        if conn:
            conn.close()

    def gnome_send_command(self, entry, *_):
        cmd = entry.get_text().strip()
        if not cmd or not self.gnome_shell:
            return
        conn, channel = self.gnome_shell
        self._gnome_conn = conn
        channel.send(cmd + "\n")
        entry.set_text("")
        async def save():
            await _DB.add_command_history(self._selected or "", cmd)
        self._call(save(), lambda r: None)

    def refresh_gnome_team(self):
        if _DB is None: return
        async def do():
            sessions = await _DB.list_sessions()
            invites = await _DB.list_invitations()
            audit = await _DB.list_audit(100)
            return sessions, invites, audit
        def cb(res):
            if isinstance(res, Exception) or res is None: return
            sessions, invites, audit = res
            self.gnome_sessions.remove_all()
            for s in sessions:
                self.gnome_sessions.append(Adw.ActionRow(title=s.get("user_id", "?"),
                                                          subtitle=f"{s.get('view')} / {s.get('server_id', '')}"))
            self.gnome_invites.remove_all()
            for i in invites:
                self.gnome_invites.append(Adw.ActionRow(title=i["email"],
                                                         subtitle=f"{i['status']} · {i['role']} · {i['token']}"))
            self.gnome_audit.remove_all()
            for a in audit:
                self.gnome_audit.append(Adw.ActionRow(title=a["action"],
                                                       subtitle=f"{a['actor']} → {a['target_type']}/{a['target_id']}"))
        self._call(do(), cb)

    def refresh_gnome_snippets(self):
        if _DB is None: return
        async def do(): return await _DB.list_snippets()
        def cb(res):
            if isinstance(res, Exception) or res is None: return
            self.gnome_snippet_list.remove_all()
            for s in res:
                row = Adw.ActionRow(title=s.name, subtitle=s.command)
                self.gnome_snippet_list.append(row)
        self._call(do(), cb)

    def on_server_selected(self, listbox, row):
        if row is None:
            return
        self._selected = getattr(row, "_server_id", None)
        self._refresh_selected()

    def _refresh_selected(self):
        sid = self._selected
        if not sid or _DB is None:
            return
        async def fetch():
            m = await _STATE.get_metric(sid)
            ports = await _DB.list_ports_for_server(sid)
            checks = await _STATE.get_port_checks(sid)
            return m, ports, checks
        def cb(res):
            if isinstance(res, Exception) or res is None:
                return
            m, ports, checks = res
            if m:
                self.cpu_lbl.set_label(f"CPU: {m.cpu_percent:.1f}%")
                self.mem_lbl.set_label(f"MEM: {m.mem_percent:.1f}%")
                self.disk_lbl.set_label(f"DISK: {m.disk_percent:.1f}%")
            self.dash_title.set_label(f"Dashboard — {sid}")
            self.port_list.remove_all()
            for p in ports:
                c = checks.get(p.id)
                status = c.status.value if c else "unknown"
                row = Adw.ActionRow(title=p.name, subtitle=f"{p.number} — {status}")
                self.port_list.append(row)
        self._call(fetch(), cb)

    def _refresh_alerts(self):
        if _DB is None:
            return
        async def fetch():
            return await _DB.list_alerts(limit=100)
        def cb(res):
            if isinstance(res, Exception) or res is None:
                return
            self.alert_list.remove_all()
            for a in res:
                row = Adw.ActionRow(title=f"[{a.severity.value}] {a.kind}", subtitle=a.message)
                self.alert_list.append(row)
        self._call(fetch(), cb)

    def on_add_server(self, *_):
        dlg = Adw.MessageDialog(transient_for=self, heading="Add Server")
        dlg.add_response("cancel", "Cancel")
        dlg.add_response("add", "Add")
        dlg.set_default_response("add")
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        name = Gtk.Entry(); name.set_placeholder_text("Name")
        host = Gtk.Entry(); host.set_placeholder_text("Host")
        user = Gtk.Entry(); user.set_placeholder_text("Username")
        for w in (name, host, user):
            box.append(w)
        dlg.set_extra_child(box)
        dlg.connect("response", lambda d, r: self._create_server(r, name.get_text(), host.get_text(), user.get_text()) if r == "add" else None)
        dlg.present()

    def _create_server(self, resp, name, host, user):
        async def create():
            s = Server(name=name, host=host, username=user, auth_type=AuthType.KEY)
            await _DB.upsert_server(s)
            g = PortGroup(server_id=s.id, name="System", is_system=True)
            await _DB.upsert_port_group(g)
            profile = load_json_config().get("default_port_profile", "none")
            ports = [Port(group_id=g.id, name=p["name"], number=p["number"],
                          check_type=p.get("check_type", "tcp"), http_path=p.get("http_path", "/"),
                          expected_status=p.get("expected_status", 200), enabled=p.get("enabled", True))
                     for p in ports_for_profile(profile)]
            await _DB.upsert_ports(ports)
            if _SCHED:
                _SCHED.start_server(s)
                _SCHED.invalidate_ports(s.id)
        self._call(create(), lambda r: self.refresh())


def _run_backend_on_loop(loop):
    global _DB, _STATE, _SCHED
    async def main():
        ensure_dirs()
        _DB = create_database(str(DB_PATH))
        await _DB.connect()
        _STATE = StateStore()
        ssh = SSHManager()
        _SCHED = Scheduler(_DB, _STATE, ssh)
        await _SCHED.start()
        while True:
            await asyncio.sleep(3600)
    loop.create_task(main())
    loop.run_forever()


class GnomeApp(Adw.Application):
    def __init__(self):
        super().__init__(application_id="org.servermonitor.gnome", flags=Gio.ApplicationFlags.DEFAULT_FLAGS)

    def do_activate(self):
        win = GnomeWindow(self)
        win.present()


def run_gnome(args):
    Adw.init()
    app = GnomeApp()
    app.run(None)
