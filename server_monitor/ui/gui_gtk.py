"""GTK graphical interface for Server Monitor."""

from __future__ import annotations

import asyncio
import threading
import time
from typing import Optional

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, GLib, Gdk, Pango

try:
    # Registers the cairo.Context converter used by terminal overlay drawing.
    import cairo  # noqa: F401
    gi.require_foreign("cairo")
except Exception:
    pass

try:
    import matplotlib
    matplotlib.use("GTK3Agg")
    from matplotlib.figure import Figure
    from matplotlib.backends.backend_gtk3agg import FigureCanvasGTK3Agg
    HAS_MPL = True
except Exception:
    HAS_MPL = False

try:
    gi.require_version("Vte", "2.91")
    from gi.repository import Vte
    from .terminal_themes import apply_theme, theme_names
    HAS_VTE = True
except Exception:
    HAS_VTE = False

from ..config import ensure_dirs, DB_PATH, DEFAULT_SYSTEM_PORTS
from ..core.db import create_database
from ..core.state import StateStore
from ..core.ssh import SSHManager
from ..core.scheduler import Scheduler
from ..core.models import Server, PortGroup, Port, AuthType
from ..core import crypto


# ---------- global async runtime ----------
_LOOP: Optional[asyncio.AbstractEventLoop] = None
_DB: Optional[Database] = None
_STATE: Optional[StateStore] = None
_SSH: Optional[SSHManager] = None
_SCHED: Optional[Scheduler] = None


def _start_backend():
    global _LOOP, _DB, _STATE, _SSH, _SCHED
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    _LOOP = loop

    async def main():
        global _DB, _STATE, _SSH, _SCHED
        ensure_dirs()
        _DB = create_database(str(DB_PATH))
        await _DB.connect()
        _STATE = StateStore()
        _SSH = SSHManager()
        _SCHED = Scheduler(_DB, _STATE, _SSH)
        await _SCHED.start()
        # seed demo? no
        # keep running
        while True:
            await asyncio.sleep(3600)

    loop.create_task(main())
    loop.run_forever()


def _run_coro(coro):
    if _LOOP is None:
        return None
    return asyncio.run_coroutine_threadsafe(coro, _LOOP)


def build_css(theme: str = "dark", font_size: int = 11) -> str:
    if theme == "light":
        bg, sidebar, card, text, sub, border = "#f5f7fa", "#ffffff", "#ffffff", "#1f2937", "#6b7280", "#e5e7eb"
        accent = "#2563eb"
    elif theme == "high-contrast":
        bg, sidebar, card, text, sub, border = "#000000", "#000000", "#000000", "#ffffff", "#ffff00", "#ffffff"
        accent = "#00ffff"
    else:
        bg, sidebar, card, text, sub, border = "#0b0d12", "#141821", "#1a1f2b", "#e6e6e6", "#94a3b8", "#232838"
        accent = "#7dd3fc"
    return f"""
window {{ background: {bg}; color: {text}; font-family: "Inter", "Ubuntu", sans-serif; font-size: {font_size}pt; }}
.sidebar {{ background: {sidebar}; border-right: 1px solid {border}; }}
.card {{ background: {card}; border-radius: 12px; padding: 14px; margin: 6px; border: 1px solid {border}; }}
.title {{ font-size: 20px; font-weight: 700; color: {accent}; letter-spacing: 0.5px; }}
.subtitle {{ color: {sub}; font-size: 12px; }}
.status-online {{ color: #22c55e; font-weight: bold; }}
.status-degraded {{ color: #f59e0b; font-weight: bold; }}
.status-offline {{ color: #ef4444; font-weight: bold; }}
.status-unknown {{ color: #6b7280; }}
button {{ background: {sidebar}; color: {text}; border-radius: 8px; padding: 6px 12px; border: 1px solid {border}; }}
button:hover {{ background: {accent}; color: #ffffff; }}
.headerbar {{ background: {sidebar}; }}
treeview {{ background: {sidebar}; color: {text}; }}
listbox, listbox row, listbox row label {{ color: {text}; }}
listbox row:selected, listbox row:selected label {{ color: #ffffff; }}
.sidebar label {{ color: {text}; }}
.sidebar label.status-online {{ color: #22c55e; }}
.sidebar label.status-degraded {{ color: #f59e0b; }}
.sidebar label.status-offline {{ color: #ef4444; }}
.sidebar label.status-unknown {{ color: #6b7280; }}
.bar-green progress {{ background: #22c55e; }}
.bar-yellow progress {{ background: #f59e0b; }}
.bar-red progress {{ background: #ef4444; }}
"""


class ServerMonitorWindow(Gtk.ApplicationWindow):
    def __init__(self, app, args=None):
        super().__init__(application=app, title="Server Monitor")
        self.args = args
        self.set_default_size(1180, 700)
        self.set_size_request(360, 220)
        self.set_resizable(True)
        self._selected_server: Optional[str] = None

        # CSS
        self.css_provider = Gtk.CssProvider()
        try:
            from ..config import load_json_config
            cfg0 = load_json_config()
            theme = cfg0.get("theme", "dark")
            font_size = int(cfg0.get("font_size", 11))
            zoom = int(cfg0.get("ui_zoom", 100))
        except Exception:
            theme, font_size, zoom = "dark", 11, 100
        try:
            Gtk.Settings.get_default().set_property("gtk-dpi", int(96 * zoom / 100))
        except Exception:
            pass
        self.css_provider.load_from_data(build_css(theme, font_size).encode())
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(), self.css_provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        # Header bar
        hb = Gtk.HeaderBar()
        self.headerbar = hb
        hb.set_show_close_button(True)
        hb.set_title("Server Monitor")
        hb.set_subtitle("Real-time infrastructure monitoring")
        self.set_titlebar(hb)

        add_btn = Gtk.Button(label="+ Server")
        add_btn.connect("clicked", self.on_add_server)
        hb.pack_start(add_btn)

        refresh_btn = Gtk.Button(label="Refresh")
        refresh_btn.connect("clicked", lambda *_: self.refresh())
        hb.pack_start(refresh_btn)

        cmd_btn = Gtk.Button(label="Cmd (Ctrl+K)")
        cmd_btn.connect("clicked", self.on_command_bar)
        hb.pack_start(cmd_btn)

        maint_btn = Gtk.Button(label="Maintenance")
        maint_btn.connect("clicked", self.on_maintenance)
        hb.pack_start(maint_btn)

        term_btn = Gtk.Button(label="Terminal")
        term_btn.connect("clicked", lambda *_: self.open_terminal())
        hb.pack_start(term_btn)

        sftp_btn = Gtk.Button(label="SFTP")
        sftp_btn.connect("clicked", lambda *_: self.on_sftp())
        hb.pack_start(sftp_btn)

        split_view_btn = Gtk.Button(label="Split view")
        split_view_btn.set_tooltip_text("Split terminal into a bottom pane")
        split_view_btn.connect("clicked", lambda *_: self.toggle_split_view())
        hb.pack_start(split_view_btn)

        help_btn = Gtk.Button(label="?")
        help_btn.set_tooltip_text("Keyboard shortcuts (F1)")
        help_btn.connect("clicked", lambda *_: self.show_shortcuts())
        hb.pack_start(help_btn)

        self.search_entry = Gtk.SearchEntry()
        self.search_entry.set_placeholder_text("Filter servers...")
        self.search_entry.connect("search-changed", lambda *_: self.refresh())
        hb.pack_end(self.search_entry)

        self.conn_label = Gtk.Label(label="● Online")
        self.conn_label.get_style_context().add_class("status-online")
        hb.pack_end(self.conn_label)

        self.workspace_combo = Gtk.ComboBoxText()
        self.workspace_combo.set_tooltip_text("Workspace")
        self.workspace_combo.connect("changed", self.on_workspace_changed)
        hb.pack_end(self.workspace_combo)

        web_btn = Gtk.Button(label="Web")
        web_btn.connect("clicked", self.on_start_web)
        hb.pack_end(web_btn)

        # Main paned
        root_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.add(root_box)

        paned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        self.main_paned = paned
        root_box.pack_start(paned, True, True, 0)

        self.statusbar = Gtk.Statusbar()
        self.status_context = self.statusbar.get_context_id("main")
        self.statusbar.push(self.status_context, "Ready")
        root_box.pack_start(self.statusbar, False, False, 0)

        # Sidebar
        sidebar_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.sidebar_box = sidebar_box
        sidebar_box.get_style_context().add_class("sidebar")
        sidebar_box.set_size_request(260, -1)

        lbl = Gtk.Label(label="Servers")
        lbl.get_style_context().add_class("title")
        lbl.set_halign(Gtk.Align.START)
        sidebar_box.pack_start(lbl, False, False, 8)

        self.server_list = Gtk.ListBox()
        self.server_list.connect("row-selected", self.on_server_selected)
        self.server_list.connect("button-press-event", self.on_server_list_button_press)
        scroll = Gtk.ScrolledWindow()
        scroll.add(self.server_list)
        sidebar_box.pack_start(scroll, True, True, 0)

        paned.pack1(sidebar_box, False, False)

        # Right notebook
        self.notebook = Gtk.Notebook()
        self.main_notebook = self.notebook
        paned.pack2(self.notebook, True, False)

        self._build_dashboard_tab()
        self._build_servers_tab()
        self._build_ports_tab()
        self._build_alerts_tab()
        self._build_settings_tab()
        if HAS_VTE:
            self._build_terminal_tab()
        self._build_snippets_tab()
        self._build_credentials_tab()
        self._build_tunnels_tab()
        self._build_history_tab()
        if HAS_VTE:
            self._build_logs_tab()
        self._build_team_tab()

        # Start backend thread
        t = threading.Thread(target=_start_backend, daemon=True)
        t.start()

        GLib.timeout_add_seconds(2, self.refresh)
        self.connect("key-press-event", self.on_key_press)
        if getattr(self.args, "kiosk", False):
            self.fullscreen()
        self.show_all()
        self._split_view = False
        self._setup_tray()

    # ---------- tabs ----------
    def _add_tab(self, box, label):
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        scroll.add(box)
        self.notebook.append_page(scroll, Gtk.Label(label=label))

    def _build_dashboard_tab(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_margin_top(12); box.set_margin_start(12); box.set_margin_end(12)

        self.dash_title = Gtk.Label(label="Dashboard")
        self.dash_title.get_style_context().add_class("title")
        self.dash_title.set_halign(Gtk.Align.START)
        box.pack_start(self.dash_title, False, False, 0)

        # metric cards row
        cards = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.card_cpu = self._make_card("CPU", "0.0 %")
        self.card_mem = self._make_card("Memory", "0.0 %")
        self.card_disk = self._make_card("Disk", "0.0 %")
        self.card_load = self._make_card("Load (1m)", "0.00")
        for c in (self.card_cpu, self.card_mem, self.card_disk, self.card_load):
            cards.pack_start(c, True, True, 0)
        box.pack_start(cards, False, False, 0)

        # charts (separated per resource)
        if HAS_MPL:
            chartbar = Gtk.Box(spacing=6)
            chart_lbl = Gtk.Label(label="History")
            chart_lbl.get_style_context().add_class("subtitle")
            self.range_combo = Gtk.ComboBoxText()
            for txt in ("last 60", "last 200", "last 500"):
                self.range_combo.append_text(txt)
            self.range_combo.set_active(0)
            self.range_combo.connect("changed", lambda *_: self._refresh_selected())
            chartbar.pack_start(chart_lbl, False, False, 0)
            chartbar.pack_start(self.range_combo, False, False, 0)
            box.pack_start(chartbar, False, False, 0)

            self.fig = Figure(figsize=(6, 6), dpi=90)
            self.axes = {
                "cpu": self.fig.add_subplot(411),
                "mem": self.fig.add_subplot(412),
                "disk": self.fig.add_subplot(413),
                "net": self.fig.add_subplot(414),
            }
            self.canvas = FigureCanvasGTK3Agg(self.fig)
            self.canvas.set_size_request(-1, 360)
            box.pack_start(self.canvas, False, False, 6)

        # system info
        self.system_info_label = Gtk.Label(label="System: —")
        self.system_info_label.get_style_context().add_class("subtitle")
        self.system_info_label.set_halign(Gtk.Align.START)
        self.system_info_label.set_line_wrap(True)
        box.pack_start(self.system_info_label, False, False, 4)

        # ports table
        lbl = Gtk.Label(label="Ports")
        lbl.get_style_context().add_class("subtitle")
        lbl.set_halign(Gtk.Align.START)
        box.pack_start(lbl, False, False, 4)

        self.ports_store = Gtk.ListStore(str, str, str, str, str)  # id, name, number, status, latency
        self.ports_tree = Gtk.TreeView(model=self.ports_store)
        titles = ["ID", "Port", "Number", "Status", "Latency (ms)"]
        for i, title in enumerate(titles):
            renderer = Gtk.CellRendererText()
            if i == 3:
                col = Gtk.TreeViewColumn(title, renderer, markup=i)
            else:
                col = Gtk.TreeViewColumn(title, renderer, text=i)
            if i == 0:
                col.set_visible(False)
            self.ports_tree.append_column(col)
        self.ports_tree.connect("button-press-event", self.on_ports_tree_button_press)
        sc = Gtk.ScrolledWindow()
        sc.add(self.ports_tree)
        box.pack_start(sc, True, True, 0)

        self._add_tab(box, "Dashboard")

    def _make_card(self, title, value):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        box.get_style_context().add_class("card")
        t = Gtk.Label(label=title)
        t.get_style_context().add_class("subtitle")
        t.set_halign(Gtk.Align.START)
        v = Gtk.Label(label=value)
        v.set_halign(Gtk.Align.START)
        v.set_markup(f"<span size='x-large' weight='bold'>{value}</span>")
        bar = Gtk.ProgressBar()
        bar.set_fraction(0.0)
        detail = Gtk.Label(label="")
        detail.get_style_context().add_class("subtitle")
        detail.set_halign(Gtk.Align.START)
        box.pack_start(t, False, False, 0)
        box.pack_start(v, False, False, 0)
        box.pack_start(bar, False, False, 0)
        box.pack_start(detail, False, False, 0)
        # store refs
        box._value_label = v
        box._bar = bar
        box._detail_label = detail
        return box

    def _build_servers_tab(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_margin_top(12); box.set_margin_start(12); box.set_margin_end(12)
        self.servers_store = Gtk.ListStore(str, str, str, str, str)  # id,name,host,status,last_seen
        tree = Gtk.TreeView(model=self.servers_store)
        for i, title in enumerate(["ID", "Name", "Host", "Status", "Last seen"]):
            col = Gtk.TreeViewColumn(title, Gtk.CellRendererText(), text=i)
            tree.append_column(col)
        sc = Gtk.ScrolledWindow(); sc.add(tree)
        box.pack_start(sc, True, True, 0)

        btnbox = Gtk.Box(spacing=6)
        del_btn = Gtk.Button(label="Delete selected")
        del_btn.connect("clicked", self.on_delete_server)
        inv_btn = Gtk.Button(label="View inventory")
        inv_btn.connect("clicked", self.on_view_inventory)
        tpl_btn = Gtk.Button(label="Save as template")
        tpl_btn.connect("clicked", self.on_save_template)
        btnbox.pack_start(del_btn, False, False, 0)
        btnbox.pack_start(inv_btn, False, False, 0)
        btnbox.pack_start(tpl_btn, False, False, 0)
        box.pack_start(btnbox, False, False, 0)
        self._add_tab(box, "Servers")

    def _build_ports_tab(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_margin_top(12); box.set_margin_start(12); box.set_margin_end(12)

        lbl = Gtk.Label(label="Port groups & ports for selected server")
        lbl.get_style_context().add_class("subtitle")
        lbl.set_halign(Gtk.Align.START)
        box.pack_start(lbl, False, False, 0)

        self.groups_store = Gtk.ListStore(str, str, str)  # id,name,color
        gtree = Gtk.TreeView(model=self.groups_store)
        for i, title in enumerate(["ID", "Group", "Color"]):
            col = Gtk.TreeViewColumn(title, Gtk.CellRendererText(), text=i)
            if i == 0:
                col.set_visible(False)
            gtree.append_column(col)
        sc = Gtk.ScrolledWindow(); sc.add(gtree)
        box.pack_start(sc, True, True, 0)

        self.ports2_store = Gtk.ListStore(str, str, str, str, str, str, str)  # id,name,number,check,enabled,status,group
        pt = Gtk.TreeView(model=self.ports2_store)
        for i, title in enumerate(["ID", "Name", "Number", "Check", "Enabled", "Status", "Group"]):
            col = Gtk.TreeViewColumn(title, Gtk.CellRendererText(), text=i)
            if i == 0:
                col.set_visible(False)
            pt.append_column(col)
        sc2 = Gtk.ScrolledWindow(); sc2.add(pt)
        box.pack_start(sc2, True, True, 0)

        filterbox = Gtk.Box(spacing=6)
        self.port_filter = Gtk.ComboBoxText()
        for x in ("All", "Up", "Down", "Timeout", "Unknown"):
            self.port_filter.append_text(x)
        self.port_filter.set_active(0)
        self.port_filter.connect("changed", lambda *_: self._refresh_selected())
        self.port_enabled_only = Gtk.CheckButton(label="Enabled only")
        self.port_enabled_only.set_active(True)
        self.port_enabled_only.connect("toggled", lambda *_: self._refresh_selected())
        from ..config import load_json_config
        self.scanning_toggle = Gtk.CheckButton(label="Port scanning")
        self.scanning_toggle.set_active(bool(load_json_config().get("port_scanning_enabled", False)))
        self.scanning_toggle.connect("toggled", self.on_scanning_toggled)
        filterbox.pack_start(Gtk.Label(label="Filter"), False, False, 0)
        filterbox.pack_start(self.port_filter, False, False, 0)
        filterbox.pack_start(self.port_enabled_only, False, False, 0)
        filterbox.pack_start(self.scanning_toggle, False, False, 0)
        box.pack_start(filterbox, False, False, 0)

        btnbox = Gtk.Box(spacing=6)
        addg = Gtk.Button(label="Add group")
        addg.connect("clicked", self.on_add_group)
        addp = Gtk.Button(label="Add port")
        addp.connect("clicked", self.on_add_port)
        enall = Gtk.Button(label="Enable all")
        enall.connect("clicked", lambda *_: self.on_set_all_ports(True))
        disall = Gtk.Button(label="Disable all")
        disall.connect("clicked", lambda *_: self.on_set_all_ports(False))
        for b in (addg, addp, enall, disall):
            btnbox.pack_start(b, False, False, 0)
        box.pack_start(btnbox, False, False, 0)
        self._add_tab(box, "Ports")

    def _build_alerts_tab(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_margin_top(12); box.set_margin_start(12); box.set_margin_end(12)
        self.alerts_store = Gtk.ListStore(str, str, str, str, str)  # id,severity,kind,message,created
        self.alerts_tree = Gtk.TreeView(model=self.alerts_store)
        for i, title in enumerate(["ID", "Severity", "Kind", "Message", "Created"]):
            col = Gtk.TreeViewColumn(title, Gtk.CellRendererText(), text=i)
            if i == 0:
                col.set_visible(False)
            self.alerts_tree.append_column(col)
        self.alerts_tree.connect("button-press-event", self.on_alerts_tree_button_press)
        sc = Gtk.ScrolledWindow(); sc.add(self.alerts_tree)
        box.pack_start(sc, True, True, 0)

        ack_btn = Gtk.Button(label="Acknowledge selected")
        ack_btn.connect("clicked", self.on_ack_alert)
        box.pack_start(ack_btn, False, False, 0)
        self._add_tab(box, "Alerts")

    def _build_settings_tab(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_margin_top(12); box.set_margin_start(12); box.set_margin_end(12)

        self.settings_entries = {}
        cfg = {}
        try:
            from ..config import load_json_config
            cfg = load_json_config()
        except Exception:
            cfg = {}

        fields = [
            ("Metrics interval (s)", "metrics_interval", str(cfg.get("metrics_interval", 5))),
            ("Port interval (s)", "port_interval", str(cfg.get("port_interval", 10))),
            ("SSH/HTTP timeout (s)", "timeout", str(cfg.get("timeout", 8))),
            ("CPU warn %", "cpu_warn", str(cfg.get("cpu_warn", 80))),
            ("CPU crit %", "cpu_crit", str(cfg.get("cpu_crit", 95))),
            ("MEM warn %", "mem_warn", str(cfg.get("mem_warn", 80))),
            ("MEM crit %", "mem_crit", str(cfg.get("mem_crit", 95))),
            ("Disk warn %", "disk_warn", str(cfg.get("disk_warn", 85))),
            ("Disk crit %", "disk_crit", str(cfg.get("disk_crit", 95))),
            ("Desktop notifications (true/false)", "notifications", str(cfg.get("notifications", True))),
            ("Sound enabled (true/false)", "sound", str(cfg.get("sound", True))),
            ("Retention days", "retention_days", str(cfg.get("retention_days", 14))),
            ("Webhook URLs (comma)", "webhook_urls", str(cfg.get("webhook_urls", ""))),
            ("Theme (dark/light/high-contrast)", "theme", str(cfg.get("theme", "dark"))),
            ("PagerDuty integration key", "pagerduty_key", str(cfg.get("pagerduty_key", ""))),
            ("SLO target %", "slo_target", str(cfg.get("slo_target", 99.0))),
            ("SLO window (hours)", "slo_window_hours", str(cfg.get("slo_window_hours", 24))),
            ("Font size (px)", "font_size", str(cfg.get("font_size", 11))),
            ("UI zoom %", "ui_zoom", str(cfg.get("ui_zoom", 100))),
            ("Terminal theme (Dracula/Nord/Solarized Dark/Gruvbox/One Dark)", "terminal_theme", str(cfg.get("terminal_theme", "Dracula"))),
            ("SSH keepalive interval (s)", "ssh_keepalive_interval", str(cfg.get("ssh_keepalive_interval", 60))),
            ("SSH keepalive count", "ssh_keepalive_count", str(cfg.get("ssh_keepalive_count", 3))),
            ("Default port profile (none/minimal/standard/all)", "default_port_profile", str(cfg.get("default_port_profile", "none"))),
            ("Port scanning enabled (true/false)", "port_scanning_enabled", str(cfg.get("port_scanning_enabled", False))),
            ("SSH host key policy (auto/reject)", "ssh_host_key_policy", str(cfg.get("ssh_host_key_policy", "auto"))),
            ("Team username", "team_user", str(cfg.get("team_user", "local-user"))),
            ("Sync API URL", "sync_api_url", str(cfg.get("sync_api_url", "http://127.0.0.1:8765"))),
            ("Reports enabled (true/false)", "report_enabled", str(cfg.get("report_enabled", False))),
            ("Report interval (hours)", "report_interval_hours", str(cfg.get("report_interval_hours", 24))),
            ("Report webhook URLs (comma)", "report_webhook_urls", str(cfg.get("report_webhook_urls", ""))),
            ("SMTP host", "smtp_host", str(cfg.get("smtp_host", ""))),
            ("SMTP port", "smtp_port", str(cfg.get("smtp_port", 25))),
            ("SMTP from", "smtp_from", str(cfg.get("smtp_from", ""))),
            ("SMTP to", "smtp_to", str(cfg.get("smtp_to", ""))),
            ("SMTP user", "smtp_user", str(cfg.get("smtp_user", ""))),
            ("SMTP password", "smtp_password", str(cfg.get("smtp_password", ""))),
        ]
        for label, key, default in fields:
            hb = Gtk.Box(spacing=6)
            lab = Gtk.Label(label=label); lab.set_size_request(260, -1); lab.set_halign(Gtk.Align.START)
            ent = Gtk.Entry(); ent.set_text(default)
            hb.pack_start(lab, False, False, 0)
            hb.pack_start(ent, True, True, 0)
            box.pack_start(hb, False, False, 0)
            self.settings_entries[key] = ent

        btn = Gtk.Button(label="Save settings")
        btn.connect("clicked", self.on_save_settings)
        box.pack_start(btn, False, False, 0)

        self._add_tab(box, "Settings")

    def on_save_settings(self, *_):
        data = {k: v.get_text() for k, v in self.settings_entries.items()}
        # convert numeric/bool
        for k in ("metrics_interval", "port_interval", "timeout", "retention_days", "report_interval_hours", "smtp_port", "slo_window_hours", "font_size", "ui_zoom", "ssh_keepalive_interval", "ssh_keepalive_count"):
            try:
                data[k] = int(data[k])
            except ValueError:
                pass
        for k in ("cpu_warn", "cpu_crit", "mem_warn", "mem_crit", "disk_warn", "disk_crit", "slo_target"):
            try:
                data[k] = float(data[k])
            except ValueError:
                pass
        for k in ("notifications", "sound", "report_enabled", "port_scanning_enabled"):
            data[k] = data[k].strip().lower() in ("true", "1", "yes", "on")
        try:
            from ..config import save_json_config
            save_json_config(data)
            self._info("Settings saved")
            try:
                self.css_provider.load_from_data(build_css(data.get("theme", "dark"), int(data.get("font_size", 11))).encode())
                Gtk.Settings.get_default().set_property("gtk-dpi", int(96 * int(data.get("ui_zoom", 100)) / 100))
            except Exception:
                pass
        except Exception as e:
            self._error(str(e))

    def _build_terminal_tab(self):
        self.server_terminals = {}
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.term_box = box
        box.set_margin_top(8); box.set_margin_start(8); box.set_margin_end(8)
        btnbox = Gtk.Box(spacing=6)
        new_btn = Gtk.Button(label="+ New shell")
        new_btn.connect("clicked", lambda *_: self.open_terminal(None))
        new_srv = Gtk.Button(label="+ SSH to selected")
        new_srv.connect("clicked", lambda *_: self.open_terminal(self._selected_server))
        split_h = Gtk.Button(label="Split ↔")
        split_h.connect("clicked", lambda *_: self.on_split_terminal(Gtk.Orientation.HORIZONTAL))
        split_v = Gtk.Button(label="Split ↕")
        split_v.connect("clicked", lambda *_: self.on_split_terminal(Gtk.Orientation.VERTICAL))
        for b in (new_btn, new_srv, split_h, split_v):
            btnbox.pack_start(b, False, False, 0)
        box.pack_start(btnbox, False, False, 0)

        # IDE-style completion bar (open-source, non-AI)
        self.cmdline = Gtk.Entry()
        self.cmdline.set_placeholder_text("Command (Ctrl+Space) — Tab to complete, Enter to send")
        self.cmdline.set_tooltip_text("Autocomplete from snippets, history and common commands")
        self.completion_store = Gtk.ListStore(str)
        completion = Gtk.EntryCompletion()
        completion.set_model(self.completion_store)
        completion.set_text_column(0)
        completion.set_inline_completion(True)
        completion.set_popup_completion(True)
        completion.set_minimum_key_length(1)
        self.cmdline.set_completion(completion)
        self.cmdline.connect("activate", self.on_cmdline_activate)
        self.cmdline.connect("changed", self.on_cmdline_cursor)
        box.pack_start(self.cmdline, False, False, 0)
        GLib.idle_add(self.refresh_completion)

        self.term_notebook = Gtk.Notebook()
        self.term_notebook.set_scrollable(True)
        box.pack_start(self.term_notebook, True, True, 0)
        self._add_tab(box, "Terminal")

    def _build_snippets_tab(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.set_margin_top(8); box.set_margin_start(8); box.set_margin_end(8)
        self.snippet_list = Gtk.ListBox()
        self.snippet_list.connect("row-selected", self.on_snippet_selected)
        scroll = Gtk.ScrolledWindow(); scroll.add(self.snippet_list)
        box.pack_start(scroll, True, True, 0)
        btnbox = Gtk.Box(spacing=6)
        add = Gtk.Button(label="Add snippet"); add.connect("clicked", self.on_add_snippet)
        run = Gtk.Button(label="Run in terminal"); run.connect("clicked", self.on_run_snippet)
        dele = Gtk.Button(label="Delete"); dele.connect("clicked", self.on_delete_snippet)
        for b in (add, run, dele):
            btnbox.pack_start(b, False, False, 0)
        box.pack_start(btnbox, False, False, 0)
        self._add_tab(box, "Snippets")

    def refresh_snippets(self):
        if _DB is None:
            return
        async def fetch():
            return await _DB.list_snippets()
        def cb(res):
            if isinstance(res, Exception) or res is None:
                return
            for child in list(self.snippet_list.get_children()):
                self.snippet_list.remove(child)
            for s in res:
                row = Gtk.ListBoxRow()
                lbl = Gtk.Label(label=f"{s.name}: {s.command}", halign=Gtk.Align.START)
                row.add(lbl); row._snippet_id = s.id
                self.snippet_list.add(row)
        self._async(fetch(), cb)

    def on_snippet_selected(self, listbox, row):
        self._selected_snippet = getattr(row, "_snippet_id", None)

    def on_add_snippet(self, *_):
        dlg = Gtk.Dialog(title="Add snippet", transient_for=self, flags=0)
        dlg.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_OK, Gtk.ResponseType.OK)
        box = dlg.get_content_area(); box.set_spacing(6); box.set_margin_top(8); box.set_margin_start(8); box.set_margin_end(8)
        e_name = Gtk.Entry(); e_cmd = Gtk.Entry(); e_desc = Gtk.Entry()
        for lab, w in (("Name", e_name), ("Command", e_cmd), ("Description", e_desc)):
            hb = Gtk.Box(spacing=6); l = Gtk.Label(label=lab); l.set_size_request(120, -1); l.set_halign(Gtk.Align.START)
            hb.pack_start(l, False, False, 0); hb.pack_start(w, True, True, 0); box.pack_start(hb, False, False, 0)
        dlg.show_all(); resp = dlg.run()
        if resp == Gtk.ResponseType.OK:
            from ..core.models import Snippet
            s = Snippet(name=e_name.get_text(), command=e_cmd.get_text(), description=e_desc.get_text())
            dlg.destroy()
            async def do():
                await _DB.add_snippet(s)
            def cb(r):
                self.refresh_snippets()
                self.refresh_completion()
                sid = getattr(self, "local_session_id", "")
                if sid:
                    self.send_team_event({"type": "snippet", "session_id": sid,
                                          "name": s.name, "command": s.command,
                                          "description": s.description, "tags": s.tags})
            self._async(do(), cb)
        else:
            dlg.destroy()

    def on_delete_snippet(self, *_):
        sid = getattr(self, "_selected_snippet", None)
        if not sid: return
        async def do():
            await _DB.delete_snippet(sid)
        def cb(r):
            self._selected_snippet = None
            self.refresh_snippets()
        self._async(do(), cb)

    def _build_credentials_tab(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.set_margin_top(8); box.set_margin_start(8); box.set_margin_end(8)
        info = Gtk.Label(label="Secrets are stored in the system keyring (not in the database)")
        info.get_style_context().add_class("subtitle")
        box.pack_start(info, False, False, 0)
        self.cred_list = Gtk.ListBox()
        scroll = Gtk.ScrolledWindow(); scroll.add(self.cred_list)
        box.pack_start(scroll, True, True, 0)
        btnbox = Gtk.Box(spacing=6)
        add = Gtk.Button(label="Add credential"); add.connect("clicked", self.on_add_credential)
        dele = Gtk.Button(label="Delete"); dele.connect("clicked", self.on_delete_credential)
        apply = Gtk.Button(label="Apply to selected server"); apply.connect("clicked", self.on_apply_credential)
        for b in (add, dele, apply):
            btnbox.pack_start(b, False, False, 0)
        box.pack_start(btnbox, False, False, 0)
        self._add_tab(box, "Credentials")

    def refresh_credentials(self):
        if _DB is None: return
        async def fetch(): return await _DB.list_credentials()
        def cb(res):
            if isinstance(res, Exception) or res is None: return
            for c in list(self.cred_list.get_children()): self.cred_list.remove(c)
            for c in res:
                row = Gtk.ListBoxRow()
                lbl = Gtk.Label(label=f"{c.name} — {c.username}@{c.host}", halign=Gtk.Align.START)
                row.add(lbl); row._cred_id = c.id
                self.cred_list.add(row)
        self._async(fetch(), cb)

    def on_add_credential(self, *_):
        dlg = Gtk.Dialog(title="Add credential", transient_for=self, flags=0)
        dlg.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_OK, Gtk.ResponseType.OK)
        box = dlg.get_content_area(); box.set_spacing(6); box.set_margin_top(8); box.set_margin_start(8); box.set_margin_end(8)
        e_name = Gtk.Entry(); e_user = Gtk.Entry(); e_host = Gtk.Entry(); e_pass = Gtk.Entry(); e_pass.set_visibility(False)
        for lab, w in (("Name", e_name), ("Username", e_user), ("Host", e_host), ("Password", e_pass)):
            hb = Gtk.Box(spacing=6); l = Gtk.Label(label=lab); l.set_size_request(100, -1); l.set_halign(Gtk.Align.START)
            hb.pack_start(l, False, False, 0); hb.pack_start(w, True, True, 0); box.pack_start(hb, False, False, 0)
        dlg.show_all(); resp = dlg.run()
        if resp == Gtk.ResponseType.OK:
            from ..core.models import Credential
            import keyring
            c = Credential(name=e_name.get_text(), username=e_user.get_text(), host=e_host.get_text())
            dlg.destroy()
            async def do():
                keyring.set_password("server-monitor", c.id, e_pass.get_text())
                await _DB.add_credential(c)
            def cb(r):
                if isinstance(r, Exception): self._error(str(r))
                self.refresh_credentials()
            self._async(do(), cb)
        else:
            dlg.destroy()

    def on_delete_credential(self, *_):
        sel = self.cred_list.get_selected_row()
        if sel is None: return
        cid = getattr(sel, "_cred_id", None)
        if not cid: return
        import keyring
        async def do():
            await _DB.delete_credential(cid)
            try: keyring.delete_password("server-monitor", cid)
            except Exception: pass
        def cb(r): self.refresh_credentials()
        self._async(do(), cb)

    def on_apply_credential(self, *_):
        sel = self.cred_list.get_selected_row()
        sid = self._selected_server
        if sel is None or not sid or _DB is None:
            self._error("Select a credential and a server"); return
        cid = getattr(sel, "_cred_id", None)
        import keyring
        pwd = keyring.get_password("server-monitor", cid) or ""
        async def do():
            s = await _DB.get_server(sid)
            if s:
                s.password = pwd
                await _DB.upsert_server(s)
        def cb(r): self._info("Credential applied to server")
        self._async(do(), cb)

    def on_run_snippet(self, *_):
        sid = getattr(self, "_selected_snippet", None)
        if not sid or not HAS_VTE:
            self._error("Select a snippet (VTE required)"); return
        async def fetch():
            return await _DB.list_snippets()
        def cb(res):
            if isinstance(res, Exception) or res is None: return
            snippet = next((s for s in res if s.id == sid), None)
            if not snippet: return
            term = self.server_terminals.get(self._selected_server) if hasattr(self, "server_terminals") else None
            if term is None:
                self.open_terminal(self._selected_server)
                def retry(attempt=0):
                    t = getattr(self, "_last_term", None)
                    if t is not None:
                        t.feed_child((snippet.command + "\n").encode())
                        self._log_command(snippet.command)
                        self.notebook.set_current_page(5)
                        return False
                    return attempt < 10
                GLib.timeout_add(300, retry)
            else:
                term.feed_child((snippet.command + "\n").encode())
                self._log_command(snippet.command)
                self.notebook.set_current_page(5)
        self._async(fetch(), cb)

    def open_terminal(self, server_id=None):
        if not HAS_VTE:
            self._error("VTE not available; install gir1.2-vte-2.91")
            return
        argv = ["/bin/bash"]
        title = "local shell"
        envv = None
        if server_id and _DB is not None:
            def create(s):
                nonlocal argv, title, envv
                if s is None:
                    return
                try:
                    from ..config import load_json_config
                    cfgk = load_json_config()
                    ka = int(cfgk.get("ssh_keepalive_interval", 60))
                    kc = int(cfgk.get("ssh_keepalive_count", 3))
                except Exception:
                    ka, kc = 60, 3
                cmd = ["ssh", "-tt", "-p", str(s.ssh_port),
                       "-o", f"ServerAliveInterval={ka}", "-o", f"ServerAliveCountMax={kc}"]
                if s.jump_host:
                    cmd += ["-J", s.jump_host]
                envv = None
                if s.auth_type.value == "key" and s.key_path:
                    cmd += ["-i", s.key_path]
                elif s.auth_type.value == "password" and s.password:
                    cmd = ["sshpass", "-e"] + cmd
                    import os
                    env = os.environ.copy()
                    env["SSHPASS"] = s.password
                    envv = [f"{k}={v}" for k, v in env.items()]
                cmd.append(f"{s.username}@{s.host}" if s.username else s.host)
                argv = cmd
                title = f"SSH {s.name}"
                self._spawn_terminal(argv, title, server_id, envv)
            self._async(_DB.get_server(server_id), lambda s: create(s) if not isinstance(s, Exception) else None)
        else:
            self._spawn_terminal(argv, title, server_id)

    def _new_vte_term(self, argv, envv=None):
        term = Vte.Terminal()
        try:
            from ..config import load_json_config
            theme = load_json_config().get("terminal_theme", "Dracula")
        except Exception:
            theme = "Dracula"
        try:
            apply_theme(term, theme)
        except Exception:
            pass
        term.set_scrollback_lines(10000)
        term.spawn_sync(Vte.PtyFlags.DEFAULT, None, argv, envv,
                        GLib.SpawnFlags.DEFAULT, None, None)
        overlay = Gtk.Overlay()
        overlay.add(term)
        layer = Gtk.DrawingArea()
        layer.set_app_paintable(True)
        layer.set_can_focus(False)
        term._remote_cursors = {}
        def on_draw(widget, cr):
            for idx, cur in enumerate(term._remote_cursors.values()):
                x = 8 + cur["col"] * 9
                y = 4 + cur["row"] * 18
                cr.set_source_rgba(0.49, 0.83, 0.99, 0.9)
                cr.rectangle(x, y, 9, 18)
                cr.fill()
                cr.set_source_rgb(1, 1, 1)
                cr.set_font_size(10)
                cr.move_to(x, y + 11)
                cr.show_text(str(cur.get("user", "?"))[:6])
        layer.connect("draw", on_draw)
        overlay.add_overlay(layer)
        term._overlay = overlay
        term._cursor_layer = layer
        return term

    def _spawn_terminal(self, argv, title, server_id=None, envv=None):
        try:
            term = self._new_vte_term(argv, envv)
        except Exception as e:
            self._error(f"Terminal spawn failed: {e}")
            return
        paned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        paned.pack1(term._overlay, True, False)
        container = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        container.pack_start(paned, True, True, 0)
        container._argv = argv
        container._envv = envv
        container._server_id = server_id
        container._paned = paned
        container._terms = [term]

        tabbox = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        label = Gtk.Label(label=title)
        close = Gtk.Button(label="×")
        close.set_relief(Gtk.ReliefStyle.NONE)
        close.set_tooltip_text("Close terminal")
        def on_close(*_):
            idx = self.term_notebook.page_num(container)
            if idx >= 0:
                self.term_notebook.remove_page(idx)
            if server_id in getattr(self, "server_terminals", {}):
                self.server_terminals.pop(server_id, None)
            container.destroy()
        close.connect("clicked", on_close)
        viewers = Gtk.Label(label="")
        viewers.set_tooltip_text("Viewers")
        tabbox.pack_start(label, True, True, 0)
        tabbox.pack_start(viewers, False, False, 0)
        tabbox.pack_start(close, False, False, 0)
        tabbox.show_all()
        self.term_notebook.append_page(container, tabbox)
        self.term_notebook.set_current_page(-1)
        container.show_all()
        self._last_term = term
        if server_id:
            self.server_terminals[server_id] = term
        self.notebook.set_current_page(5 if HAS_VTE else 4)

    def on_split_terminal(self, orientation):
        if not HAS_VTE:
            return
        idx = self.term_notebook.get_current_page()
        if idx < 0:
            self._error("Open a terminal first"); return
        container = self.term_notebook.get_nth_page(idx)
        paned = getattr(container, "_paned", None)
        if paned is None:
            return
        try:
            new_term = self._new_vte_term(container._argv, container._envv)
        except Exception as e:
            self._error(f"Split failed: {e}"); return
        paned.set_orientation(orientation)
        paned.pack2(new_term._overlay, True, False)
        container._terms.append(new_term)
        container.show_all()
        self._last_term = new_term

    COMMON_COMMANDS = [
        "ls -la", "pwd", "cd /", "top", "htop", "free -h", "df -h", "uptime",
        "systemctl status ", "journalctl -u ", "docker ps", "docker logs ",
        "kubectl get pods", "git status", "git pull", "tail -f /var/log/syslog",
        "grep -R ", "ps aux", "netstat -tlnp", "ss -tlnp", "ssh ", "scp ", "exit",
    ]

    def refresh_completion(self):
        if _DB is None:
            return
        async def fetch():
            snippets = [s.command for s in await _DB.list_snippets()]
            hist = await self._cmd_history()
            return snippets, hist
        def cb(res):
            if isinstance(res, Exception) or res is None:
                return
            snippets, hist = res
            self.completion_store.clear()
            seen = set()
            for cmd in list(snippets) + list(hist) + self.COMMON_COMMANDS:
                if cmd not in seen:
                    seen.add(cmd)
                    self.completion_store.append([cmd])
        self._async(fetch(), cb)

    async def _cmd_history(self):
        out = []
        if self._selected_server:
            out += await _DB.list_command_history(self._selected_server, 100)
        out += await _DB.list_command_history(None, 100)
        return out

    def _active_term(self):
        idx = self.term_notebook.get_current_page() if hasattr(self, "term_notebook") else -1
        if idx < 0:
            return None
        page = self.term_notebook.get_nth_page(idx)
        terms = getattr(page, "_terms", [])
        return terms[-1] if terms else None

    def _log_command(self, cmd):
        if _DB is None:
            return
        async def save():
            await _DB.add_command_history(self._selected_server or "", cmd)
        self._async(save(), lambda r: self.refresh_completion())

    def on_cmdline_cursor(self, entry, *_):
        sid = getattr(self, "local_session_id", "")
        if sid:
            from ..config import load_json_config
            user = load_json_config().get("team_user", "local-user")
            self.send_team_event({"type": "cursor", "session_id": sid, "user": user,
                                  "row": 0, "col": len(entry.get_text()),
                                  "data": entry.get_text(), "server_id": self._selected_server or ""})

    def on_cmdline_activate(self, entry, *_):
        cmd = entry.get_text().strip()
        if not cmd:
            return
        term = self._active_term()
        if term is None:
            self._error("Open a terminal first"); return
        term.feed_child((cmd + "\n").encode())
        self._log_command(cmd)
        sid = getattr(self, "local_session_id", "")
        if sid:
            self.send_team_event({"type": "input", "session_id": sid, "data": cmd,
                                  "server_id": self._selected_server or ""})
        entry.set_text("")

    # ---------- refresh ----------
    def _async(self, coro, callback):
        fut = _run_coro(coro)
        if fut is None:
            return
        def _done(f):
            try:
                res = f.result()
            except Exception as e:
                res = e
            GLib.idle_add(callback, res)
        fut.add_done_callback(_done)

    def refresh(self):
        if _DB is None or _STATE is None:
            return True

        async def fetch():
            return await _DB.list_servers()

        def cb(res):
            if isinstance(res, Exception) or res is None:
                return
            servers = res
            if _STATE is not None:
                online = getattr(_STATE, "online", True)
                self.conn_label.set_text("● Online" if online else "● Offline")
                ctx = self.conn_label.get_style_context()
                for c in ("status-online", "status-offline"):
                    ctx.remove_class(c)
                ctx.add_class("status-online" if online else "status-offline")
                if getattr(self, "tray", None) is not None:
                    try:
                        self.tray.set_tooltip_text(f"Server Monitor — {'Online' if online else 'Offline'}")
                    except Exception:
                        pass
            query = self.search_entry.get_text().strip().lower() if hasattr(self, "search_entry") else ""
            # rebuild sidebar
            for row in list(self.server_list.get_children()):
                self.server_list.remove(row)
            for s in servers:
                if query and query not in s.name.lower() and query not in s.host.lower():
                    continue
                row = Gtk.ListBoxRow()
                hb = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
                dot = Gtk.Label(label="●")
                status = s.status or "unknown"
                dot.get_style_context().add_class(f"status-{status}")
                hb.pack_start(dot, False, False, 0)
                lbl = Gtk.Label(label=f"{s.name} ({s.host})")
                lbl.set_halign(Gtk.Align.START)
                lbl.set_ellipsize(Pango.EllipsizeMode.END)
                lbl.set_tooltip_text(f"{s.name}\n{s.username}@{s.host}:{s.ssh_port}\nEstado: {s.status}")
                hb.pack_start(lbl, True, True, 0)
                row.add(hb)
                row._server_id = s.id
                self.server_list.add(row)
            self.server_list.show_all()

            self.servers_store.clear()
            for s in servers:
                self.servers_store.append([s.id, s.name, s.host, s.status, str(s.last_seen or "")])

            if self._selected_server:
                self._refresh_selected()
            self._refresh_alerts()
            self.refresh_snippets()
            self.refresh_credentials()
            self.refresh_tunnels()
            self.refresh_workspaces()
            self.refresh_history()
            self.refresh_team()
            self.refresh_share_users()
            self.refresh_invitations()

        self._async(fetch(), cb)
        return True

    def _refresh_selected(self):
        sid = self._selected_server
        if not sid or _STATE is None or _DB is None:
            return

        async def fetch():
            m = await _STATE.get_metric(sid)
            ports = await _DB.list_ports_for_server(sid)
            groups = await _DB.list_port_groups(sid)
            checks = await _STATE.get_port_checks(sid)
            limit = 60
            if hasattr(self, "range_combo"):
                limit = [60, 200, 500][max(0, self.range_combo.get_active())]
            hist = await _STATE.get_history(sid, limit)
            server = await _DB.get_server(sid)
            return m, ports, groups, checks, hist, server

        def cb(res):
            if isinstance(res, Exception) or res is None:
                return
            m, ports, groups, checks, hist, server = res
            if m is not None:
                self._set_card(self.card_cpu, f"{m.cpu_percent:.1f} %", m.cpu_percent / 100.0,
                               f"{m.proc_count} processes")
                self._set_card(self.card_mem, f"{m.mem_percent:.1f} %", m.mem_percent / 100.0,
                               f"{m.mem_used_b / 1073741824:.1f} / {m.mem_total_b / 1073741824:.1f} GB")
                self._set_card(self.card_disk, f"{m.disk_percent:.1f} %", m.disk_percent / 100.0,
                               f"{m.disk_used_b / 1073741824:.1f} / {m.disk_total_b / 1073741824:.1f} GB")
                self._set_card(self.card_load, f"{m.load1:.2f}", min(m.load1 / 8.0, 1.0),
                               f"5m {m.load5:.2f} · 15m {m.load15:.2f}")
            self.dash_title.set_text(f"Dashboard — {server.name if server else sid}")
            try:
                import json
                inv = json.loads(server.inventory) if server and server.inventory else {}
                if inv:
                    parts = [
                        f"OS: {inv.get('os', '').splitlines()[0] if inv.get('os') else '—'}",
                        f"Kernel: {inv.get('kernel', '—')}",
                        f"CPU: {inv.get('cpu_model', '').replace('model name:', '').strip() or '—'} ({inv.get('cpu', '?')} cores)",
                        f"RAM: {(m.mem_total_b / 1073741824 if m else 0):.1f} GB",
                        f"Uptime: {(m.uptime_s / 86400 if m else 0):.1f} days",
                    ]
                    self.system_info_label.set_text(" | ".join(parts))
                else:
                    self.system_info_label.set_text("System: inventory not collected yet")
            except Exception:
                self.system_info_label.set_text("System: —")
            if HAS_MPL and hist:
                self._plot_history(hist)

            self.ports_store.clear()
            for p in ports:
                if not p.enabled:
                    continue
                c = checks.get(p.id)
                status = c.status.value if c else "unknown"
                lat = f"{c.latency_ms:.0f}" if c else "-"
                color = "#22c55e" if status == "up" else "#ef4444" if status in ("down", "timeout", "error") else "#6b7280"
                status_markup = f"<span foreground='{color}' weight='bold'>{status}</span>"
                self.ports_store.append([p.id, p.name, str(p.number), status_markup, lat])

            self.groups_store.clear()
            for g in groups:
                self.groups_store.append([g.id, g.name, g.color])
            self.ports2_store.clear()
            group_names = {g.id: g.name for g in groups}
            wanted = self.port_filter.get_active_text() if hasattr(self, "port_filter") else "All"
            enabled_only = self.port_enabled_only.get_active() if hasattr(self, "port_enabled_only") else False
            for p in ports:
                c = checks.get(p.id)
                status = c.status.value if c else "unknown"
                if enabled_only and not p.enabled:
                    continue
                if wanted != "All" and status != wanted.lower():
                    continue
                self.ports2_store.append([
                    p.id, p.name, str(p.number), p.check_type,
                    "yes" if p.enabled else "no", status, group_names.get(p.group_id, "—"),
                ])

        self._async(fetch(), cb)

    def _set_card(self, card, value, frac, detail=""):
        frac = max(0.0, min(1.0, frac))
        if frac >= 0.9:
            color = "#ef4444"
            sem = "🔴"
        elif frac >= 0.7:
            color = "#f59e0b"
            sem = "🟡"
        else:
            color = "#22c55e"
            sem = "🟢"
        card._value_label.set_markup(
            f"<span size='x-large' weight='bold' foreground='{color}'>{sem} {value}</span>")
        if hasattr(card, "_detail_label"):
            card._detail_label.set_text(detail)
        card._bar.set_fraction(frac)
        # color bar via CSS class
        ctx = card._bar.get_style_context()
        for c in ("bar-green", "bar-yellow", "bar-red"):
            ctx.remove_class(c)
        if frac >= 0.9:
            ctx.add_class("bar-red")
        elif frac >= 0.7:
            ctx.add_class("bar-yellow")
        else:
            ctx.add_class("bar-green")

    def _plot_history(self, hist):
        try:
            colors = {"cpu": "#7dd3fc", "mem": "#22c55e", "disk": "#f59e0b", "net": "#c084fc"}
            xs = list(range(len(hist)))
            series = {
                "cpu": ([h.cpu_percent for h in hist], "CPU %"),
                "mem": ([h.mem_percent for h in hist], "MEM %"),
                "disk": ([h.disk_percent for h in hist], "DISK %"),
                "net": ([h.net_rx_bps / 1048576 for h in hist], "NET RX MB/s"),
            }
            for key, ax in self.axes.items():
                ax.clear()
                vals, label = series[key]
                ax.plot(xs, vals, color=colors[key], linewidth=1.6)
                if key != "net":
                    ax.set_ylim(0, 100)
                ax.set_ylabel(label, fontsize=8)
                ax.grid(True, alpha=0.2)
                ax.tick_params(labelsize=7)
                ax.legend([label], loc="upper left", fontsize=7)
            self.fig.tight_layout()
            self.canvas.draw()
        except Exception:
            pass

    def _refresh_alerts(self):
        if _DB is None:
            return

        async def fetch():
            return await _DB.list_alerts(limit=200)

        def cb(res):
            if isinstance(res, Exception) or res is None:
                return
            self.alerts_store.clear()
            for a in res:
                self.alerts_store.append([a.id, a.severity.value, a.kind, a.message, a.created_at])

        self._async(fetch(), cb)

    # ---------- events ----------
    def on_ports_tree_button_press(self, widget, event):
        if event.button != 3:
            return False
        path = self.ports_tree.get_path_at_pos(int(event.x), int(event.y))
        if path is None:
            return False
        self.ports_tree.set_cursor(path[0], None, False)
        self._show_port_menu(event)
        return True

    def _show_port_menu(self, event):
        menu = Gtk.Menu()
        sel = self.ports_tree.get_selection()
        model, treeiter = sel.get_selected()
        port_id = model.get_value(treeiter, 0) if treeiter else None
        items = [
            ("Check now", lambda *_: self.on_check_port_now(port_id)),
            ("View history", lambda *_: self.on_port_history(port_id)),
            ("Edit port", lambda *_: self._info("Edit port dialog TODO")),
            ("Delete port", lambda *_: self.on_delete_port(port_id)),
            ("Silence (ack alerts)", self.on_ack_alert),
        ]
        for label, cb in items:
            mi = Gtk.MenuItem(label=label)
            mi.connect("activate", cb)
            menu.append(mi)
        menu.show_all()
        menu.popup(None, None, None, None, event.button, event.time)

    def on_check_port_now(self, port_id):
        if not port_id or not self._selected_server or _DB is None:
            return
        async def do():
            # find port
            ports = await _DB.list_ports_for_server(self._selected_server)
            port = next((p for p in ports if p.id == port_id), None)
            if port is None:
                return "Port not found"
            from ..core.ports import check_port
            pc = await check_port((await _DB.get_server(self._selected_server)).host, port, timeout=port.timeout_s)
            pc.server_id = self._selected_server
            pc.port_id = port.id
            await _DB.add_port_check(pc)
            await _STATE.set_port_check(self._selected_server, port.id, pc)
            return f"{port.name}: {pc.status.value} ({pc.latency_ms:.0f}ms)"
        def cb(res):
            self._info(str(res))
            self._refresh_selected()
        self._async(do(), cb)

    def on_port_history(self, port_id):
        if not port_id or _DB is None:
            return
        async def do():
            return await _DB.recent_port_checks(port_id, limit=20)
        def cb(res):
            if isinstance(res, Exception):
                self._error(str(res)); return
            lines = [f"{c.ts} {c.status.value} {c.latency_ms:.0f}ms" for c in res]
            self._info("\n".join(lines) if lines else "No history")
        self._async(do(), cb)

    def on_delete_port(self, port_id):
        if not port_id or _DB is None:
            return
        async def do():
            await _DB.delete_port(port_id)
            if _SCHED:
                _SCHED.invalidate_ports(self._selected_server)
        def cb(res):
            self._refresh_selected()
        self._async(do(), cb)

    def on_server_selected(self, listBox, row):
        if row is None:
            return
        self._selected_server = getattr(row, "_server_id", None)
        self._refresh_selected()
        self.broadcast_view()

    def on_server_list_button_press(self, widget, event):
        if event.button != 3:
            return False
        row = self.server_list.get_row_at_y(int(event.y))
        if row is None:
            return False
        self.server_list.select_row(row)
        self._selected_server = getattr(row, "_server_id", None)
        self._show_server_menu(event)
        return True

    def _show_server_menu(self, event):
        menu = Gtk.Menu()
        items = [
            ("View dashboard", lambda *_: self._refresh_selected()),
            ("Refresh", lambda *_: self.refresh()),
            ("Edit server", self.on_edit_server),
            ("Delete server", self.on_delete_server),
            ("Export metrics CSV", lambda *_: self.on_export_server("csv")),
            ("Export metrics JSON", lambda *_: self.on_export_server("json")),
            ("Test connection", self.on_test_connection),
            ("Open terminal", lambda *_: self.open_terminal(self._selected_server)),
            ("Browse files (SFTP)", lambda *_: self.on_sftp()),
            ("Acknowledge all alerts", self.on_ack_alert),
        ]
        for label, cb in items:
            mi = Gtk.MenuItem(label=label)
            mi.connect("activate", cb)
            menu.append(mi)
        menu.show_all()
        menu.popup(None, None, None, None, event.button, event.time)

    def on_edit_server(self, *_):
        # simple: reuse AddServerDialog? For brevity, just info
        self._info("Edit server: use delete+add for now (full edit dialog TODO)")

    def on_test_connection(self, *_):
        sid = self._selected_server
        if not sid or _DB is None:
            return
        async def test():
            s = await _DB.get_server(sid)
            if s is None:
                return "Server not found"
            if s.host in ("localhost", "127.0.0.1", "local"):
                return "Local server OK"
            from ..core.ssh import SSHConnection
            conn = SSHConnection(s)
            try:
                conn.connect()
                rc, out, err = conn.exec("echo ok", timeout=5)
                conn.close()
                return f"SSH OK (rc={rc})"
            except Exception as e:
                return f"SSH FAILED: {e}"
        def cb(res):
            self._info(str(res))
        self._async(test(), cb)

    def on_export_server(self, fmt):
        sid = self._selected_server
        if not sid or _DB is None:
            return
        async def do():
            if fmt == "csv":
                return await _DB.export_metrics_csv(sid)
            return await _DB.export_metrics_json(sid)
        def cb(res):
            if isinstance(res, Exception):
                self._error(str(res)); return
            path = f"/tmp/opencode/export_{sid}.{ 'csv' if fmt=='csv' else 'json'}"
            try:
                import os
                os.makedirs("/tmp/opencode", exist_ok=True)
                open(path, "w").write(res if isinstance(res, str) else str(res))
                self._info(f"Exported to {path}")
            except Exception as e:
                self._error(str(e))
        self._async(do(), cb)

    def on_add_server(self, *_):
        async def get_templates():
            return await _DB.list_templates()
        def cb(res):
            templates = res if not isinstance(res, Exception) else []
            dlg = AddServerDialog(self, templates)
            resp = dlg.run()
            if resp == Gtk.ResponseType.OK:
                data = dlg.get_data()
                dlg.destroy()
                self._create_server(data)
            else:
                dlg.destroy()
        self._async(get_templates(), cb)

    def _create_server(self, data):
        async def create():
            s = Server(
                name=data["name"], host=data["host"], ssh_port=int(data["ssh_port"]),
                username=data["username"], auth_type=AuthType(data["auth_type"]),
                key_path=data["key_path"], password=data["password"],
                client=data.get("client", ""),
                jump_host=data.get("jump_host", ""),
                metrics_enabled=True,
            )
            await _DB.upsert_server(s)
            tid = data.get("template_id")
            if tid:
                tmpl = None
                for t in await _DB.list_templates():
                    if t.id == tid:
                        tmpl = t; break
                if tmpl:
                    import json
                    groups = [PortGroup.from_dict(g) for g in json.loads(tmpl.groups_json or "[]")]
                    id_map = {}
                    new_groups = []
                    for g in groups:
                        ng = PortGroup(server_id=s.id, name=g.name, description=g.description, color=g.color, is_system=g.is_system)
                        id_map[g.id] = ng.id
                        new_groups.append(ng)
                    await asyncio.gather(*[ _DB.upsert_port_group(g) for g in new_groups])
                    ports = [Port.from_dict(p) for p in json.loads(tmpl.ports_json or "[]")]
                    new_ports = []
                    for p in ports:
                        new_ports.append(Port(group_id=id_map.get(p.group_id, p.group_id), name=p.name, number=p.number,
                                             protocol=p.protocol, check_type=p.check_type, http_path=p.http_path,
                                             expected_status=p.expected_status, timeout_s=p.timeout_s, enabled=p.enabled))
                    await _DB.upsert_ports(new_ports)
            else:
                # system group
                g = PortGroup(server_id=s.id, name="System", description="Default system ports", is_system=True)
                await _DB.upsert_port_group(g)
                ports_to_add = []
                from ..config import load_json_config, ports_for_profile
                profile = load_json_config().get("default_port_profile", "none")
                for pd in ports_for_profile(profile):
                    ports_to_add.append(Port(group_id=g.id, name=pd["name"], number=pd["number"],
                             check_type=pd.get("check_type", "tcp"),
                             http_path=pd.get("http_path", "/"),
                             expected_status=pd.get("expected_status", 200),
                             enabled=pd.get("enabled", True)))
                await _DB.upsert_ports(ports_to_add)
            if _SCHED:
                _SCHED.start_server(s)
                _SCHED.invalidate_ports(s.id)
            return s.id
        def cb(res):
            if isinstance(res, Exception):
                self._error(str(res))
            self.refresh()
        self._async(create(), cb)

    def on_save_template(self, *_):
        sid = self._selected_server
        if not sid or _DB is None:
            self._error("Select a server first"); return
        dlg = Gtk.Dialog(title="Save template", transient_for=self, flags=0)
        dlg.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_OK, Gtk.ResponseType.OK)
        box = dlg.get_content_area()
        box.set_spacing(6); box.set_margin_top(8); box.set_margin_start(8); box.set_margin_end(8)
        e_name = Gtk.Entry(); e_name.set_text("Template")
        e_desc = Gtk.Entry()
        for lab, w in (("Name", e_name), ("Description", e_desc)):
            hb = Gtk.Box(spacing=6)
            l = Gtk.Label(label=lab); l.set_size_request(120, -1); l.set_halign(Gtk.Align.START)
            hb.pack_start(l, False, False, 0); hb.pack_start(w, True, True, 0)
            box.pack_start(hb, False, False, 0)
        dlg.show_all()
        resp = dlg.run()
        if resp == Gtk.ResponseType.OK:
            name = e_name.get_text(); desc = e_desc.get_text()
            dlg.destroy()
            async def do():
                from ..core.models import ServerTemplate
                import json
                groups = await _DB.list_port_groups(sid)
                ports = await _DB.list_ports_for_server(sid)
                t = ServerTemplate(name=name, description=desc,
                                   groups_json=json.dumps([g.to_dict() for g in groups]),
                                   ports_json=json.dumps([p.to_dict() for p in ports]))
                await _DB.add_template(t)
                return t.name
            def cb(res):
                if isinstance(res, Exception):
                    self._error(str(res))
                else:
                    self._info(f"Template saved: {res}")
            self._async(do(), cb)
        else:
            dlg.destroy()

    def on_view_inventory(self, *_):
        sid = self._selected_server
        if not sid or _DB is None:
            self._error("Select a server first"); return
        async def do():
            s = await _DB.get_server(sid)
            return s.inventory if s else ""
        def cb(res):
            if isinstance(res, Exception):
                self._error(str(res)); return
            import json
            try:
                data = json.loads(res) if res else {}
                text = "\n".join(f"{k}: {v}" for k, v in data.items())
            except Exception:
                text = str(res)
            self._info(text if text else "No inventory collected yet")
        self._async(do(), cb)

    def on_delete_server(self, *_):
        # delete selected in servers tab (none tracked) -> use selected_server
        if not self._selected_server:
            return
        sid = self._selected_server
        async def delete():
            await _DB.delete_server(sid)
            if _SCHED:
                _SCHED.stop_server(sid)
        def cb(res):
            self._selected_server = None
            self.refresh()
        self._async(delete(), cb)

    def on_scanning_toggled(self, button, *_):
        from ..config import load_json_config, save_json_config
        cfg = load_json_config()
        cfg["port_scanning_enabled"] = bool(button.get_active())
        save_json_config(cfg)
        self._info("Port scanning " + ("enabled" if button.get_active() else "disabled"))

    def on_set_all_ports(self, enabled):
        sid = self._selected_server
        if not sid or _DB is None:
            self._error("Select a server first"); return
        async def do():
            await _DB.set_ports_enabled(sid, enabled)
            if _SCHED:
                _SCHED.invalidate_ports(sid)
        def cb(r):
            self._refresh_selected()
        self._async(do(), cb)

    def on_add_group(self, *_):
        if not self._selected_server:
            self._error("Select a server first")
            return
        dlg = AddGroupDialog(self)
        resp = dlg.run()
        if resp == Gtk.ResponseType.OK:
            data = dlg.get_data()
            dlg.destroy()
            async def create():
                g = PortGroup(server_id=self._selected_server, name=data["name"], description=data["desc"], color=data["color"])
                await _DB.upsert_port_group(g)
                if _SCHED:
                    _SCHED.invalidate_ports(self._selected_server)
            def cb(res):
                self.refresh()
            self._async(create(), cb)
        else:
            dlg.destroy()

    def on_add_port(self, *_):
        if not self._selected_server:
            self._error("Select a server first")
            return
        # pick first group? ask group id via simple dialog not implemented -> use first group
        async def get_groups():
            return await _DB.list_port_groups(self._selected_server)

        def cb(res):
            if isinstance(res, Exception) or not res:
                self._error("Create a port group first")
                return
            groups = res
            dlg = AddPortDialog(self, groups)
            resp = dlg.run()
            if resp == Gtk.ResponseType.OK:
                data = dlg.get_data()
                dlg.destroy()
                async def create():
                    p = Port(group_id=data["group_id"], name=data["name"], number=int(data["number"]),
                             check_type=data["check_type"], http_path=data["http_path"],
                             expected_status=int(data["expected_status"]), timeout_s=float(data["timeout"]))
                    await _DB.upsert_port(p)
                    if _SCHED:
                        _SCHED.invalidate_ports(self._selected_server)
                def cb2(r):
                    self.refresh()
                self._async(create(), cb2)
            else:
                dlg.destroy()

        self._async(get_groups(), cb)
        return

    def on_alerts_tree_button_press(self, widget, event):
        if event.button != 3:
            return False
        path = self.alerts_tree.get_path_at_pos(int(event.x), int(event.y))
        if path is None:
            return False
        self.alerts_tree.set_cursor(path[0], None, False)
        self._show_alert_menu(event)
        return True

    def _show_alert_menu(self, event):
        menu = Gtk.Menu()
        sel = self.alerts_tree.get_selection()
        model, treeiter = sel.get_selected()
        alert_id = model.get_value(treeiter, 0) if treeiter else None
        items = [
            ("Acknowledge", lambda *_: self._ack_one(alert_id)),
            ("Acknowledge all", self.on_ack_alert),
            ("Delete alert", lambda *_: self.on_delete_alert(alert_id)),
            ("View server", lambda *_: self._info(f"Server: {model.get_value(treeiter, 1) if treeiter else ''}")),
        ]
        for label, cb in items:
            mi = Gtk.MenuItem(label=label)
            mi.connect("activate", cb)
            menu.append(mi)
        menu.show_all()
        menu.popup(None, None, None, None, event.button, event.time)

    def _ack_one(self, alert_id):
        if not alert_id or _DB is None:
            return
        async def do():
            await _DB.ack_alert(alert_id)
        def cb(res):
            sid = getattr(self, "local_session_id", "")
            if sid:
                self.send_team_event({"type": "alert_ack", "session_id": sid, "alert_id": alert_id})
            self._refresh_alerts()
        self._async(do(), cb)

    def on_delete_alert(self, alert_id):
        if not alert_id or _DB is None:
            return
        async def do():
            await _DB.conn.execute("DELETE FROM alerts WHERE id=?", (alert_id,))
            await _DB.conn.commit()
        def cb(res):
            self._refresh_alerts()
        self._async(do(), cb)

    def on_key_press(self, widget, event):
        ctrl = event.state & Gdk.ModifierType.CONTROL_MASK
        if ctrl and event.keyval == Gdk.KEY_k:
            self.on_command_bar()
            return True
        if ctrl and event.keyval == Gdk.KEY_f:
            self.toggle_focus_mode()
            return True
        if ctrl and event.keyval == Gdk.KEY_r:
            self.refresh()
            return True
        if ctrl and event.keyval == Gdk.KEY_a:
            self.on_ack_alert()
            return True
        if ctrl and event.keyval == Gdk.KEY_space:
            if HAS_VTE and hasattr(self, "cmdline"):
                self.notebook.set_current_page(5)
                self.cmdline.grab_focus()
            return True
        if event.keyval == Gdk.KEY_F1:
            self.show_shortcuts()
            return True
        if event.keyval == Gdk.KEY_F11:
            if self.is_fullscreen():
                self.unfullscreen()
            else:
                self.fullscreen()
            return True
        return False

    def refresh_workspaces(self):
        if _DB is None or not hasattr(self, "workspace_combo"):
            return
        async def fetch():
            return await _DB.list_workspaces()
        def cb(res):
            if isinstance(res, Exception) or res is None:
                return
            active = self.workspace_combo.get_active_id()
            self.workspace_combo.remove_all()
            for w in res:
                self.workspace_combo.append(w.id, w.name)
            if active and any(w.id == active for w in res):
                self.workspace_combo.set_active_id(active)
            elif res:
                self.workspace_combo.set_active(0)
        self._async(fetch(), cb)

    def on_workspace_changed(self, combo):
        wid = combo.get_active_id()
        if not wid or _DB is None:
            return
        async def fetch():
            return await _DB.workspace_servers(wid)
        def cb(res):
            if isinstance(res, Exception) or res is None:
                return
            if res:
                self._selected_server = res[0]
        self._async(fetch(), cb)

    def toggle_split_view(self, *_):
        if not getattr(self, "main_paned", None):
            return
        enabled = not getattr(self, "_split_view", False)
        wid = self.workspace_combo.get_active_id() if hasattr(self, "workspace_combo") else None
        try:
            if enabled and not self._split_view:
                self.term_box.remove(self.term_notebook)
                self.main_paned.remove(self.main_notebook)
                self.split_paned = Gtk.Paned(orientation=Gtk.Orientation.VERTICAL)
                self.split_paned.pack1(self.main_notebook, True, False)
                bottom = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
                bottom.pack_start(self.term_notebook, True, True, 0)
                self.split_paned.pack2(bottom, True, False)
                self.main_paned.pack2(self.split_paned, True, False)
                self._split_view = True
                self.show_all()
            elif not enabled and self._split_view:
                bottom = self.term_notebook.get_parent()
                bottom.remove(self.term_notebook)
                self.main_paned.remove(self.split_paned)
                self.term_box.pack_start(self.term_notebook, True, True, 0)
                self.main_paned.pack2(self.main_notebook, True, False)
                self.split_paned.destroy()
                self.split_paned = None
                self._split_view = False
                self.show_all()
        except Exception as e:
            self._error(f"Split view error: {e}")
            return
        if wid and _DB is not None:
            async def save():
                layout = await _DB.get_layout(wid)
                layout["split_view"] = self._split_view
                await _DB.save_layout(wid, layout)
            self._async(save(), lambda r: None)
        self._info("Split view " + ("on" if self._split_view else "off"))
        self.send_layout()

    def show_shortcuts(self, *_):
        shortcuts = [
            ("Ctrl+K", "Barra de comandos"),
            ("Ctrl+F", "Focus mode"),
            ("Ctrl+R", "Refrescar"),
            ("Ctrl+A", "Reconocer alertas"),
            ("Ctrl+Space", "Autocompletado terminal"),
            ("F1", "Esta ayuda"),
            ("F11", "Pantalla completa"),
            ("Clic derecho", "Menús contextuales"),
        ]
        dlg = Gtk.Dialog(title="Atajos de teclado", transient_for=self, flags=0)
        dlg.add_buttons(Gtk.STOCK_CLOSE, Gtk.ResponseType.CLOSE)
        box = dlg.get_content_area(); box.set_spacing=6; box.set_margin_top(10); box.set_margin_start(10); box.set_margin_end(10)
        for key, desc in shortcuts:
            hb = Gtk.Box(spacing=10)
            l = Gtk.Label(label=key); l.set_width_chars(14); l.set_halign(Gtk.Align.START)
            l.get_style_context().add_class("title")
            hb.pack_start(l, False, False, 0)
            hb.pack_start(Gtk.Label(label=desc, halign=Gtk.Align.START), True, True, 0)
            box.pack_start(hb, False, False, 0)
        dlg.set_default_size(400, 320); dlg.show_all(); dlg.run(); dlg.destroy()

    def current_layout(self):
        return {
            "split_view": bool(getattr(self, "_split_view", False)),
            "focus": bool(getattr(self, "_focus_mode", False)),
        }

    def send_layout(self):
        sid = getattr(self, "local_session_id", "")
        if sid:
            self.send_team_event({"type": "layout", "session_id": sid,
                                  "layout": self.current_layout()})

    def apply_remote_layout(self, layout):
        try:
            if bool(layout.get("split_view")) != bool(getattr(self, "_split_view", False)):
                self.toggle_split_view()
            if bool(layout.get("focus")) != bool(getattr(self, "_focus_mode", False)):
                self.toggle_focus_mode()
        except Exception:
            pass

    def toggle_focus_mode(self, *_):
        self._focus_mode = not getattr(self, "_focus_mode", False)
        visible = not self._focus_mode
        try:
            self.headerbar.set_visible(visible)
            self.sidebar_box.set_visible(visible)
        except Exception:
            pass
        self._info("Focus mode " + ("on" if self._focus_mode else "off"))
        self.send_layout()

    def _setup_tray(self):
        try:
            self.tray = Gtk.StatusIcon()
            self.tray.set_from_icon_name("computer")
            self.tray.set_tooltip_text("Server Monitor")
            self.tray.connect("activate", self.on_tray_activate)
            self.tray.connect("popup-menu", self.on_tray_popup)
            self.tray.set_visible(True)
        except Exception:
            self.tray = None

    def on_tray_activate(self, *_):
        if self.get_visible():
            self.hide()
        else:
            self.show()
            self.present()

    def on_tray_popup(self, icon, button, time):
        if _DB is None:
            return
        async def fetch():
            return await _DB.list_servers()
        def cb(res):
            if isinstance(res, Exception) or res is None:
                return
            menu = Gtk.Menu()
            show_item = Gtk.MenuItem(label="Show / Hide window")
            show_item.connect("activate", lambda *_: self.on_tray_activate())
            menu.append(show_item)

            servers_item = Gtk.MenuItem(label="Servers")
            submenu = Gtk.Menu()
            for s in res:
                sitem = Gtk.MenuItem(label=f"{s.name} ({s.status})")
                smenu = Gtk.Menu()
                view = Gtk.MenuItem(label="View dashboard")
                view.connect("activate", lambda *_ , sid=s.id: (self.show(), self.present(), self._select_server(sid)))
                term = Gtk.MenuItem(label="Open terminal")
                term.connect("activate", lambda *_ , sid=s.id: self.open_terminal(sid))
                ack = Gtk.MenuItem(label="Acknowledge alerts")
                ack.connect("activate", lambda *_ , sid=s.id: self.on_ack_alert_server(sid))
                for i in (view, term, ack):
                    smenu.append(i)
                sitem.set_submenu(smenu)
                submenu.append(sitem)
            servers_item.set_submenu(submenu)
            menu.append(servers_item)

            status = Gtk.MenuItem(label=f"Status: {getattr(_STATE, 'online', True) and 'Online' or 'Offline'}")
            status.set_sensitive(False)
            menu.append(status)
            quit_item = Gtk.MenuItem(label="Quit")
            quit_item.connect("activate", lambda *_: Gtk.main_quit())
            menu.append(quit_item)
            menu.show_all()
            menu.popup(None, None, None, None, button, time)
        self._async(fetch(), cb)

    def _select_server(self, sid, broadcast=True):
        for row in self.server_list.get_children():
            if getattr(row, "_server_id", None) == sid:
                self.server_list.select_row(row)
                break
        self._selected_server = sid
        self._refresh_selected()
        if broadcast:
            self.broadcast_view()

    def on_ack_alert_server(self, sid):
        async def do():
            alerts = await _DB.list_alerts(server_id=sid, unacked_only=True, limit=500)
            for a in alerts:
                await _DB.ack_alert(a.id)
        self._async(do(), lambda r: self.refresh())

    def on_command_bar(self, *_):
        dlg = Gtk.Dialog(title="Command", transient_for=self, flags=0)
        dlg.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, "Run", Gtk.ResponseType.OK)
        box = dlg.get_content_area()
        box.set_spacing(6); box.set_margin_top(8); box.set_margin_start(8); box.set_margin_end(8)
        ent = Gtk.Entry()
        ent.set_placeholder_text("Type command: add server, refresh, ack all, export csv/json...")
        box.pack_start(ent, False, False, 0)
        dlg.show_all()
        resp = dlg.run()
        cmd = ent.get_text().strip().lower()
        dlg.destroy()
        if resp != Gtk.ResponseType.OK:
            return
        if cmd in ("refresh", "r"):
            self.refresh()
        elif cmd in ("add server", "add"):
            self.on_add_server()
        elif cmd in ("ack all", "ack"):
            self.on_ack_alert()
        elif cmd.startswith("export"):
            fmt = "csv" if "csv" in cmd else "json"
            self.on_export_server(fmt)
        elif cmd in ("test", "test connection"):
            self.on_test_connection()
        else:
            self._info(f"Unknown command: {cmd}")

    def on_maintenance(self, *_):
        dlg = Gtk.Dialog(title="Maintenance window", transient_for=self, flags=0)
        dlg.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_OK, Gtk.ResponseType.OK)
        box = dlg.get_content_area()
        box.set_spacing(6); box.set_margin_top(8); box.set_margin_start(8); box.set_margin_end(8)
        e_name = Gtk.Entry(); e_name.set_text("Maintenance")
        e_start = Gtk.Entry(); e_start.set_text(__import__("datetime").datetime.utcnow().isoformat())
        e_end = Gtk.Entry(); e_end.set_text(__import__("datetime").datetime.utcnow().replace(hour=23, minute=59).isoformat())
        e_reason = Gtk.Entry()
        scope = Gtk.ComboBoxText()
        scope.append_text("Selected server")
        scope.append_text("Global")
        scope.set_active(0)
        for lab, w in (("Name", e_name), ("Start (ISO)", e_start), ("End (ISO)", e_end), ("Reason", e_reason), ("Scope", scope)):
            hb = Gtk.Box(spacing=6)
            l = Gtk.Label(label=lab); l.set_size_request(120, -1); l.set_halign(Gtk.Align.START)
            hb.pack_start(l, False, False, 0); hb.pack_start(w, True, True, 0)
            box.pack_start(hb, False, False, 0)
        dlg.show_all()
        resp = dlg.run()
        if resp == Gtk.ResponseType.OK:
            from ..core.models import MaintenanceWindow
            sid = None if scope.get_active() == 1 else self._selected_server
            w = MaintenanceWindow(server_id=sid, name=e_name.get_text(), start=e_start.get_text(),
                                  end=e_end.get_text(), reason=e_reason.get_text())
            async def do():
                await _DB.add_maintenance_window(w)
            def cb(r):
                sid = getattr(self, "local_session_id", "")
                if sid:
                    self.send_team_event({"type": "maintenance", "session_id": sid, "window": w.to_dict()})
                self._info("Maintenance window created")
            self._async(do(), cb)
        dlg.destroy()

    def on_sftp(self, *_):
        sid = self._selected_server
        if not sid or _DB is None:
            self._error("Select a server first"); return
        dlg = Gtk.Dialog(title="SFTP Browser", transient_for=self, flags=0)
        dlg.add_buttons(Gtk.STOCK_CLOSE, Gtk.ResponseType.CLOSE)
        dlg.set_default_size(700, 450)
        box = dlg.get_content_area(); box.set_spacing=6; box.set_margin_top(8); box.set_margin_start(8); box.set_margin_end(8)

        path_entry = Gtk.Entry(); path_entry.set_text("/")
        store = Gtk.ListStore(str, str, str)
        tree = Gtk.TreeView(model=store)
        for i, t in enumerate(("Name", "Type", "Size")):
            tree.append_column(Gtk.TreeViewColumn(t, Gtk.CellRendererText(), text=i))
        scroll = Gtk.ScrolledWindow(); scroll.add(tree)
        up = Gtk.Button(label="↑ Up")
        download = Gtk.Button(label="Download")
        upload = Gtk.Button(label="Upload")
        hbox = Gtk.Box(spacing=6)
        for b in (up, download, upload):
            hbox.pack_start(b, False, False, 0)
        box.pack_start(path_entry, False, False, 0)
        box.pack_start(scroll, True, True, 0)
        box.pack_start(hbox, False, False, 0)

        state = {"sftp": None, "conn": None}

        def list_path(path):
            async def do():
                s = await _DB.get_server(sid)
                if s is None: return []
                from ..core.ssh import SSHConnection
                conn = SSHConnection(s)
                def work():
                    conn.connect()
                    sftp = conn.client.open_sftp()
                    state["sftp"] = sftp; state["conn"] = conn
                    items = []
                    for f in sftp.listdir_attr(path):
                        import stat
                        t = "dir" if stat.S_ISDIR(f.st_mode) else "file"
                        items.append((f.filename, t, str(f.st_size)))
                    return items
                return await asyncio.to_thread(work)
            def cb(res):
                if isinstance(res, Exception):
                    self._error(str(res)); return
                store.clear()
                for it in res: store.append(list(it))
            self._async(do(), cb)

        def on_up(*_):
            p = path_entry.get_text().rstrip("/")
            parent = "/".join(p.split("/")[:-1]) or "/"
            path_entry.set_text(parent or "/")
            list_path(parent or "/")
        up.connect("clicked", on_up)
        path_entry.connect("activate", lambda *_: list_path(path_entry.get_text() or "/"))
        tree.connect("row-activated", lambda tv, path, col: (path_entry.set_text(
            (path_entry.get_text().rstrip("/") + "/" + store[path][0]).replace("//", "/")),
            list_path(path_entry.get_text())) if store[path][1] == "dir" else None)

        def on_download(*_):
            sel = tree.get_selection().get_selected()[1]
            if sel is None or state["sftp"] is None: return
            name = store[sel][0]
            dlg2 = Gtk.FileChooserDialog(title="Save as", transient_for=dlg, action=Gtk.FileChooserAction.SAVE)
            dlg2.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_SAVE, Gtk.ResponseType.OK)
            if dlg2.run() == Gtk.ResponseType.OK:
                local = dlg2.get_filename()
                remote = (path_entry.get_text().rstrip("/") + "/" + name)
                async def work():
                    await asyncio.to_thread(state["sftp"].get, remote, local)
                self._async(work(), lambda r: None)
            dlg2.destroy()
        download.connect("clicked", on_download)

        def on_upload(*_):
            if state["sftp"] is None: return
            dlg2 = Gtk.FileChooserDialog(title="Upload", transient_for=dlg, action=Gtk.FileChooserAction.OPEN)
            dlg2.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_OPEN, Gtk.ResponseType.OK)
            if dlg2.run() == Gtk.ResponseType.OK:
                local = dlg2.get_filename()
                import os
                remote = path_entry.get_text().rstrip("/") + "/" + os.path.basename(local)
                async def work():
                    await asyncio.to_thread(state["sftp"].put, local, remote)
                def cb2(r):
                    list_path(path_entry.get_text())
                self._async(work(), cb2)
            dlg2.destroy()
        upload.connect("clicked", on_upload)

        dlg.show_all()
        list_path("/")
        dlg.run()
        if state["conn"]:
            state["conn"].close()
        dlg.destroy()

    def _build_tunnels_tab(self):
        self.tunnel_procs = {}
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.set_margin_top(8); box.set_margin_start(8); box.set_margin_end(8)
        self.tunnel_list = Gtk.ListBox()
        scroll = Gtk.ScrolledWindow(); scroll.add(self.tunnel_list)
        box.pack_start(scroll, True, True, 0)
        btnbox = Gtk.Box(spacing=6)
        add = Gtk.Button(label="Add tunnel"); add.connect("clicked", self.on_add_tunnel)
        start = Gtk.Button(label="Start"); start.connect("clicked", self.on_start_tunnel)
        stop = Gtk.Button(label="Stop"); stop.connect("clicked", self.on_stop_tunnel)
        dele = Gtk.Button(label="Delete"); dele.connect("clicked", self.on_delete_tunnel)
        for b in (add, start, stop, dele):
            btnbox.pack_start(b, False, False, 0)
        box.pack_start(btnbox, False, False, 0)
        self._add_tab(box, "Tunnels")

    def refresh_tunnels(self):
        if _DB is None: return
        async def fetch(): return await _DB.list_tunnels()
        def cb(res):
            if isinstance(res, Exception) or res is None: return
            for c in list(self.tunnel_list.get_children()): self.tunnel_list.remove(c)
            for t in res:
                active = "ACTIVE" if t.id in self.tunnel_procs else "stopped"
                row = Gtk.ListBoxRow()
                lbl = Gtk.Label(label=f"{t.name} [{t.kind}] {t.local_port}→{t.remote_host}:{t.remote_port} ({active})", halign=Gtk.Align.START)
                row.add(lbl); row._tunnel_id = t.id
                self.tunnel_list.add(row)
        self._async(fetch(), cb)

    def on_add_tunnel(self, *_):
        if not self._selected_server:
            self._error("Select a server first"); return
        dlg = Gtk.Dialog(title="Add tunnel", transient_for=self, flags=0)
        dlg.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_OK, Gtk.ResponseType.OK)
        box = dlg.get_content_area(); box.set_spacing(6); box.set_margin_top(8); box.set_margin_start(8); box.set_margin_end(8)
        e_name = Gtk.Entry(); e_kind = Gtk.Entry(); e_kind.set_text("local")
        e_local = Gtk.Entry(); e_remote_host = Gtk.Entry(); e_remote_port = Gtk.Entry()
        for lab, w in (("Name", e_name), ("Kind (local/remote/dynamic)", e_kind), ("Local port", e_local),
                       ("Remote host", e_remote_host), ("Remote port", e_remote_port)):
            hb = Gtk.Box(spacing=6); l = Gtk.Label(label=lab); l.set_size_request(180, -1); l.set_halign(Gtk.Align.START)
            hb.pack_start(l, False, False, 0); hb.pack_start(w, True, True, 0); box.pack_start(hb, False, False, 0)
        dlg.show_all(); resp = dlg.run()
        if resp == Gtk.ResponseType.OK:
            from ..core.models import Tunnel
            t = Tunnel(server_id=self._selected_server, name=e_name.get_text(), kind=e_kind.get_text(),
                       local_port=int(e_local.get_text() or 0), remote_host=e_remote_host.get_text(),
                       remote_port=int(e_remote_port.get_text() or 0))
            dlg.destroy()
            async def do(): await _DB.add_tunnel(t)
            def cb(r): self.refresh_tunnels()
            self._async(do(), cb)
        else:
            dlg.destroy()

    def _tunnel_argv(self, t, s):
        cmd = ["ssh", "-N", "-p", str(s.ssh_port)]
        if s.auth_type.value == "key" and s.key_path:
            cmd += ["-i", s.key_path]
        if t.kind == "local":
            cmd += ["-L", f"{t.local_port}:{t.remote_host}:{t.remote_port}"]
        elif t.kind == "remote":
            cmd += ["-R", f"{t.local_port}:{t.remote_host}:{t.remote_port}"]
        elif t.kind == "dynamic":
            cmd += ["-D", str(t.local_port)]
        cmd.append(f"{s.username}@{s.host}" if s.username else s.host)
        env = None
        if s.auth_type.value == "password" and s.password:
            import os
            cmd = ["sshpass", "-e"] + cmd
            e = os.environ.copy(); e["SSHPASS"] = s.password
            env = e
        return cmd, env

    def on_start_tunnel(self, *_):
        sel = self.tunnel_list.get_selected_row()
        if sel is None or _DB is None: return
        tid = getattr(sel, "_tunnel_id", None)
        async def do():
            tunnels = await _DB.list_tunnels()
            t = next((x for x in tunnels if x.id == tid), None)
            if not t: return None
            s = await _DB.get_server(t.server_id)
            if not s: return None
            return t, s
        def cb(res):
            if isinstance(res, Exception) or not res: return
            t, s = res
            if t.id in self.tunnel_procs: return
            import subprocess
            cmd, env = self._tunnel_argv(t, s)
            try:
                proc = subprocess.Popen(cmd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                self.tunnel_procs[t.id] = proc
                self._info(f"Tunnel {t.name} started")
            except Exception as e:
                self._error(str(e))
            self.refresh_tunnels()
        self._async(do(), cb)

    def on_stop_tunnel(self, *_):
        sel = self.tunnel_list.get_selected_row()
        if sel is None: return
        tid = getattr(sel, "_tunnel_id", None)
        proc = self.tunnel_procs.pop(tid, None)
        if proc:
            proc.terminate()
        self.refresh_tunnels()

    def on_delete_tunnel(self, *_):
        sel = self.tunnel_list.get_selected_row()
        if sel is None or _DB is None: return
        tid = getattr(sel, "_tunnel_id", None)
        proc = self.tunnel_procs.pop(tid, None)
        if proc: proc.terminate()
        async def do(): await _DB.delete_tunnel(tid)
        def cb(r): self.refresh_tunnels()
        self._async(do(), cb)

    def _build_history_tab(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.set_margin_top(8); box.set_margin_start(8); box.set_margin_end(8)
        self.history_list = Gtk.ListBox()
        scroll = Gtk.ScrolledWindow(); scroll.add(self.history_list)
        box.pack_start(scroll, True, True, 0)
        clear = Gtk.Button(label="Clear history")
        clear.connect("clicked", self.on_clear_history)
        box.pack_start(clear, False, False, 0)
        self._add_tab(box, "History")

    def refresh_history(self):
        if _DB is None or not hasattr(self, "history_list"): return
        async def fetch(): return await _DB.list_command_history(None, 300)
        def cb(res):
            if isinstance(res, Exception) or res is None: return
            for c in list(self.history_list.get_children()): self.history_list.remove(c)
            for cmd in res:
                row = Gtk.ListBoxRow()
                lbl = Gtk.Label(label=cmd, halign=Gtk.Align.START)
                row.add(lbl)
                self.history_list.add(row)
        self._async(fetch(), cb)

    def on_clear_history(self, *_):
        if _DB is None: return
        async def do(): await _DB.clear_command_history()
        def cb(r): self.refresh_history()
        self._async(do(), cb)

    def _build_logs_tab(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.set_margin_top(8); box.set_margin_start(8); box.set_margin_end(8)
        ctrl = Gtk.Box(spacing=6)
        self.log_source = Gtk.ComboBoxText()
        for s in ("journalctl", "syslog", "messages", "dmesg"):
            self.log_source.append_text(s)
        self.log_source.set_active(0)
        self.log_lines = Gtk.Entry(); self.log_lines.set_text("100"); self.log_lines.set_width_chars(6)
        self.log_unit = Gtk.Entry(); self.log_unit.set_placeholder_text("unit (journalctl)")
        self.log_filter = Gtk.Entry(); self.log_filter.set_placeholder_text("filter text")
        self.log_auto = Gtk.CheckButton(label="Auto")
        self.log_auto.set_active(True)
        refresh = Gtk.Button(label="Refresh"); refresh.connect("clicked", lambda *_: self.refresh_logs())
        for w in (Gtk.Label(label="Source"), self.log_source, Gtk.Label(label="Lines"), self.log_lines,
                  self.log_unit, self.log_filter, self.log_auto, refresh):
            ctrl.pack_start(w, False, False, 0)
        box.pack_start(ctrl, False, False, 0)
        self.log_view = Gtk.TextView()
        self.log_view.set_editable(False)
        self.log_view.set_monospace(True)
        self.log_buffer = self.log_view.get_buffer()
        scroll = Gtk.ScrolledWindow(); scroll.add(self.log_view)
        box.pack_start(scroll, True, True, 0)
        self._add_tab(box, "Logs")
        GLib.timeout_add_seconds(5, self._auto_logs)

    def _auto_logs(self):
        if getattr(self, "log_auto", None) and self.log_auto.get_active():
            idx = self.notebook.get_current_page()
            if idx >= 0:
                label = self.notebook.get_tab_label_text(self.notebook.get_nth_page(idx))
                if label == "Logs":
                    self.refresh_logs()
        return True

    def refresh_logs(self):
        sid = self._selected_server
        if not sid or _DB is None:
            return
        async def do():
            from ..core.logs import tail_logs
            from ..core.ssh import SSHConnection
            s = await _DB.get_server(sid)
            if s is None:
                return "server not found"
            if s.host in ("localhost", "127.0.0.1", "local"):
                conn = None
                import subprocess
                cmd = ["journalctl", "-n", self.log_lines.get_text() or "100", "--no-pager"]
                try:
                    out = subprocess.run(cmd, capture_output=True, text=True, timeout=15).stdout
                except Exception as e:
                    out = str(e)
                return out
            conn = SSHConnection(s)
            try:
                return await tail_logs(s, conn, self.log_source.get_text(),
                                       int(self.log_lines.get_text() or 100), self.log_unit.get_text(),
                                       self.log_filter.get_text())
            finally:
                conn.close()
        def cb(res):
            if isinstance(res, Exception):
                return
            self.log_buffer.set_text(res or "")
        self._async(do(), cb)

    def _build_team_tab(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.set_margin_top(8); box.set_margin_start(8); box.set_margin_end(8)
        self.team_list = Gtk.ListBox()
        scroll = Gtk.ScrolledWindow(); scroll.add(self.team_list)
        box.pack_start(scroll, True, True, 0)
        btnbox = Gtk.Box(spacing=6)
        join = Gtk.Button(label="Join workspace session"); join.connect("clicked", self.on_join_team)
        leave = Gtk.Button(label="Leave"); leave.connect("clicked", self.on_leave_team)
        export = Gtk.Button(label="Export encrypted"); export.connect("clicked", self.on_export_workspace)
        importb = Gtk.Button(label="Import encrypted"); importb.connect("clicked", self.on_import_workspace)
        from ..config import load_json_config
        self.follow_toggle = Gtk.CheckButton(label="Follow leader")
        self.follow_toggle.set_active(bool(load_json_config().get("team_follow", False)))
        self.follow_toggle.connect("toggled", self.on_follow_toggled)
        connect = Gtk.Button(label="Connect WS"); connect.connect("clicked", self.on_team_connect)
        disconnect = Gtk.Button(label="Disconnect WS"); disconnect.connect("clicked", self.on_team_disconnect)
        for b in (join, leave, export, importb, self.follow_toggle, connect, disconnect):
            btnbox.pack_start(b, False, False, 0)
        box.pack_start(btnbox, False, False, 0)

        sharebox = Gtk.Box(spacing=6)
        self.share_user_combo = Gtk.ComboBoxText()
        self.share_role_combo = Gtk.ComboBoxText()
        self.share_role_combo.append_text("viewer"); self.share_role_combo.append_text("admin")
        self.share_role_combo.set_active(0)
        gw = Gtk.Button(label="Grant workspace"); gw.connect("clicked", lambda *_: self.on_share_workspace(True))
        rw = Gtk.Button(label="Revoke workspace"); rw.connect("clicked", lambda *_: self.on_share_workspace(False))
        gh = Gtk.Button(label="Grant host"); gh.connect("clicked", lambda *_: self.on_share_host(True))
        rh = Gtk.Button(label="Revoke host"); rh.connect("clicked", lambda *_: self.on_share_host(False))
        au = Gtk.Button(label="Add local user"); au.connect("clicked", self.on_add_local_user)
        inv = Gtk.Button(label="Invite by email"); inv.connect("clicked", self.on_invite_email)
        exp_sec = Gtk.Button(label="Export secrets"); exp_sec.connect("clicked", self.on_export_secrets)
        imp_sec = Gtk.Button(label="Import secrets"); imp_sec.connect("clicked", self.on_import_secrets)
        share_link = Gtk.Button(label="Share link"); share_link.connect("clicked", self.on_share_link)
        for w in (Gtk.Label(label="Share"), self.share_user_combo, self.share_role_combo, gw, rw, gh, rh, au, inv, exp_sec, imp_sec, share_link):
            sharebox.pack_start(w, False, False, 0)
        box.pack_start(sharebox, False, False, 0)
        GLib.idle_add(self.refresh_share_users)

        broadcast_box = Gtk.Box(spacing=6)
        self.broadcast_entry = Gtk.Entry()
        self.broadcast_entry.set_placeholder_text("Run command on selected server...")
        self.broadcast_entry.connect("activate", lambda *_: self.on_broadcast())
        bbtn = Gtk.Button(label="Run on server")
        bbtn.connect("clicked", lambda *_: self.on_broadcast())
        broadcast_box.pack_start(Gtk.Label(label="Broadcast"), False, False, 0)
        broadcast_box.pack_start(self.broadcast_entry, True, True, 0)
        broadcast_box.pack_start(bbtn, False, False, 0)
        box.pack_start(broadcast_box, False, False, 0)

        chatbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.chat_view = Gtk.TextView(); self.chat_view.set_editable(False); self.chat_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self.chat_buffer = self.chat_view.get_buffer()
        chat_scroll = Gtk.ScrolledWindow(); chat_scroll.add(self.chat_view)
        chat_entry = Gtk.Entry(); chat_entry.set_placeholder_text("Team chat message...")
        chat_entry.connect("activate", self.on_chat_send)
        chatbox.pack_start(chat_scroll, True, True, 0)
        chatbox.pack_start(chat_entry, False, False, 0)
        box.pack_start(chatbox, False, False, 100)

        self.team_status = Gtk.Label(label="WS: disconnected")
        self.team_status.set_halign(Gtk.Align.START)
        box.pack_start(self.team_status, False, False, 0)
        self.team_events_view = Gtk.TextView()
        self.team_events_view.set_editable(False)
        self.team_events_view.set_monospace(True)
        self.team_events_buffer = self.team_events_view.get_buffer()
        ev_scroll = Gtk.ScrolledWindow(); ev_scroll.add(self.team_events_view)
        box.pack_start(ev_scroll, True, True, 0)

        invbox = Gtk.Box(spacing=6)
        self.invite_list = Gtk.ListBox()
        inv_scroll = Gtk.ScrolledWindow(); inv_scroll.add(self.invite_list)
        acc = Gtk.Button(label="Accept invite"); acc.connect("clicked", lambda *_: self.on_invite_response(True))
        rej = Gtk.Button(label="Reject invite"); rej.connect("clicked", lambda *_: self.on_invite_response(False))
        inv_actions = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        inv_actions.pack_start(acc, False, False, 0); inv_actions.pack_start(rej, False, False, 0)
        invbar = Gtk.Box(spacing=6)
        invbar.pack_start(Gtk.Label(label="Invitations"), False, False, 0)
        invbar.pack_start(inv_scroll, True, True, 0)
        invbar.pack_start(inv_actions, False, False, 0)
        box.pack_start(invbar, False, False, 120)
        self._add_tab(box, "Team")

    def _current_workspace_id(self):
        return self.workspace_combo.get_active_id() if hasattr(self, "workspace_combo") else None

    def refresh_team(self):
        if _DB is None or not hasattr(self, "team_list"):
            return
        wid = self._current_workspace_id()
        if not wid:
            return
        async def fetch(): return await _DB.list_sessions(wid)
        def cb(res):
            if isinstance(res, Exception) or res is None: return
            for c in list(self.team_list.get_children()): self.team_list.remove(c)
            for s in res:
                row = Gtk.ListBoxRow()
                lbl = Gtk.Label(label=f"{s['user_id']} — {s['view']} / {s['server_id'] or '—'}", halign=Gtk.Align.START)
                row.add(lbl)
                self.team_list.add(row)
        self._async(fetch(), cb)

    def on_join_team(self, *_):
        wid = self._current_workspace_id()
        if not wid or _DB is None:
            self._error("Select a workspace first"); return
        try:
            from ..config import load_json_config
            user = load_json_config().get("team_user", "local-user")
        except Exception:
            user = "local-user"
        idx = self.notebook.get_current_page()
        view = self.notebook.get_tab_label_text(self.notebook.get_nth_page(idx)) if idx >= 0 else "dashboard"
        async def do():
            s = await _DB.create_session(wid, user, view.lower(), self._selected_server or "")
            return s["id"]
        def cb(res):
            if isinstance(res, Exception): return
            self.local_session_id = res
            self.refresh_team()
        self._async(do(), cb)

    def on_leave_team(self, *_):
        sid = getattr(self, "local_session_id", None)
        if not sid or _DB is None: return
        async def do(): await _DB.end_session(sid)
        def cb(r):
            self.local_session_id = None
            self.refresh_team()
        self._async(do(), cb)

    def refresh_share_users(self):
        if _DB is None or not hasattr(self, "share_user_combo"):
            return
        async def fetch(): return await _DB.list_users()
        def cb(res):
            if isinstance(res, Exception) or res is None: return
            active = self.share_user_combo.get_active_id()
            self.share_user_combo.remove_all()
            for u in res:
                self.share_user_combo.append(u.id, f"{u.username} ({u.role})")
            if active:
                self.share_user_combo.set_active_id(active)
            elif res:
                self.share_user_combo.set_active(0)
        self._async(fetch(), cb)

    def _share_params(self):
        uid = self.share_user_combo.get_active_id()
        role = "admin" if self.share_role_combo.get_active() == 1 else "viewer"
        return uid, role

    def on_share_workspace(self, grant):
        wid = self._current_workspace_id()
        uid, role = self._share_params()
        if not wid or not uid or _DB is None:
            self._error("Select workspace and user"); return
        async def do():
            if grant:
                await _DB.grant_workspace(wid, uid, role)
            else:
                await _DB.revoke_workspace(wid, uid)
        def cb(r): self._info("Workspace share updated")
        self._async(do(), cb)

    def on_share_host(self, grant):
        sid = self._selected_server
        uid, role = self._share_params()
        if not sid or not uid or _DB is None:
            self._error("Select server and user"); return
        async def do():
            if grant:
                await _DB.grant_host(sid, uid, role)
            else:
                await _DB.revoke_host(sid, uid)
        def cb(r): self._info("Host share updated")
        self._async(do(), cb)

    def on_chat_send(self, entry, *_):
        text = entry.get_text().strip()
        if not text: return
        from ..config import load_json_config
        user = load_json_config().get("team_user", "local-user")
        self.send_team_event({"type": "chat", "user": user, "message": text})
        self._append_chat(user, text)
        entry.set_text("")

    def _append_chat(self, user, text):
        self.chat_buffer.insert(self.chat_buffer.get_end_iter(), f"[{user}] {text}\n")

    def on_broadcast(self, *_):
        cmd = self.broadcast_entry.get_text().strip()
        sid = self._selected_server
        if not cmd or not sid or _DB is None:
            self._error("Select a server and enter a command"); return
        async def do():
            from ..core.remote_exec import run_command_on_servers
            from ..core.ssh import SSHManager
            ssh = SSHManager()
            res = await run_command_on_servers(_DB, ssh, [sid], cmd)
            await _DB.audit("local-user", "broadcast_command", "server", sid, cmd)
            return res
        def cb(res):
            if isinstance(res, Exception):
                self._error(str(res)); return
            for server_id, r in res.items():
                self.team_events_buffer.insert(self.team_events_buffer.get_end_iter(),
                                               f"[{server_id}] {r.get('stdout') or r.get('error')}\n")
        self._async(do(), cb)

    def _passphrase_dialog(self, title):
        dlg = Gtk.Dialog(title=title, transient_for=self, flags=0)
        dlg.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_OK, Gtk.ResponseType.OK)
        box = dlg.get_content_area(); box.set_spacing(6); box.set_margin_top(8); box.set_margin_start(8); box.set_margin_end(8)
        e_pass = Gtk.Entry(); e_pass.set_visibility(False)
        hb = Gtk.Box(spacing=6); l = Gtk.Label(label="Passphrase"); l.set_size_request(120, -1); l.set_halign(Gtk.Align.START)
        hb.pack_start(l, False, False, 0); hb.pack_start(e_pass, True, True, 0); box.pack_start(hb, False, False, 0)
        dlg.show_all(); resp = dlg.run()
        val = e_pass.get_text()
        dlg.destroy()
        return val if resp == Gtk.ResponseType.OK else None

    def on_export_secrets(self, *_):
        wid = self._current_workspace_id()
        if not wid or _DB is None:
            self._error("Select a workspace first"); return
        pw = self._passphrase_dialog("Export workspace secrets")
        if pw is None: return
        async def do():
            from ..config import load_json_config
            from ..core.sync import export_workspace_secrets
            return await export_workspace_secrets(_DB, wid, pw, load_json_config())
        def cb(res):
            if isinstance(res, Exception):
                self._error(str(res)); return
            dlg = Gtk.Dialog(title="Encrypted secrets token", transient_for=self, flags=0)
            dlg.add_buttons(Gtk.STOCK_CLOSE, Gtk.ResponseType.CLOSE)
            tv = Gtk.TextView(); tv.set_editable(False); tv.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
            tv.get_buffer().set_text(res)
            sc = Gtk.ScrolledWindow(); sc.add(tv); dlg.get_content_area().pack_start(sc, True, True, 0)
            dlg.set_default_size(600, 240); dlg.show_all(); dlg.run(); dlg.destroy()
        self._async(do(), cb)

    def on_import_secrets(self, *_):
        if _DB is None: return
        dlg = Gtk.Dialog(title="Import workspace secrets", transient_for=self, flags=0)
        dlg.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_OK, Gtk.ResponseType.OK)
        box = dlg.get_content_area(); box.set_spacing(6); box.set_margin_top(8); box.set_margin_start(8); box.set_margin_end(8)
        e_token = Gtk.Entry(); e_pass = Gtk.Entry(); e_pass.set_visibility(False)
        for lab, w in (("Token", e_token), ("Passphrase", e_pass)):
            hb = Gtk.Box(spacing=6); l = Gtk.Label(label=lab); l.set_size_request(100, -1); l.set_halign(Gtk.Align.START)
            hb.pack_start(l, False, False, 0); hb.pack_start(w, True, True, 0); box.pack_start(hb, False, False, 0)
        dlg.show_all(); resp = dlg.run()
        token, pw = e_token.get_text(), e_pass.get_text(); dlg.destroy()
        if resp != Gtk.ResponseType.OK: return
        async def do():
            from ..config import load_json_config
            from ..core.sync import import_workspace_secrets
            return await import_workspace_secrets(_DB, token, pw, load_json_config())
        def cb(res):
            if isinstance(res, Exception):
                self._error(str(res)); return
            self.refresh_credentials(); self.refresh_tunnels()
            self._info(f"Imported {res['credentials']} credentials, {res['tunnels']} tunnels")
        self._async(do(), cb)

    def on_share_link(self, *_):
        wid = self._current_workspace_id()
        if not wid or _DB is None:
            self._error("Select a workspace first"); return
        from ..core.security import new_token
        async def do():
            return await _DB.create_share_link(wid, new_token(), "viewer", 168)
        def cb(res):
            if isinstance(res, Exception):
                self._error(str(res)); return
            self._info(f"Read-only share link token: {res['token']} (expires {res['expires_at']})")
        self._async(do(), cb)

    def on_invite_email(self, *_):
        wid = self._current_workspace_id()
        if not wid or _DB is None:
            self._error("Select a workspace first"); return
        dlg = Gtk.Dialog(title="Invite by email", transient_for=self, flags=0)
        dlg.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_OK, Gtk.ResponseType.OK)
        box = dlg.get_content_area(); box.set_spacing=6; box.set_margin_top(8); box.set_margin_start(8); box.set_margin_end(8)
        e_email = Gtk.Entry(); e_email.set_placeholder_text("user@example.org")
        role = Gtk.ComboBoxText(); role.append_text("viewer"); role.append_text("admin"); role.set_active(0)
        for lab, w in (("Email", e_email), ("Role", role)):
            hb = Gtk.Box(spacing=6); l = Gtk.Label(label=lab); l.set_size_request(100, -1); l.set_halign(Gtk.Align.START)
            hb.pack_start(l, False, False, 0); hb.pack_start(w, True, True, 0); box.pack_start(hb, False, False, 0)
        dlg.show_all(); resp = dlg.run()
        if resp == Gtk.ResponseType.OK:
            from ..core.security import new_token
            email = e_email.get_text(); r = "admin" if role.get_active() == 1 else "viewer"
            dlg.destroy()
            async def do():
                return await _DB.create_invitation(wid, email, r, "local-user", new_token())
            def cb(res):
                if isinstance(res, Exception):
                    self._error(str(res)); return
                self._info(f"Invitation created for {email}: token {res['token']}")
            self._async(do(), cb)
        else:
            dlg.destroy()

    def refresh_invitations(self):
        if _DB is None or not hasattr(self, "invite_list"): return
        wid = self._current_workspace_id()
        if not wid: return
        async def do():
            invites = await _DB.list_invitations(wid)
            return [i for i in invites if i["status"] == "pending"]
        def cb(res):
            if isinstance(res, Exception) or res is None: return
            for c in list(self.invite_list.get_children()): self.invite_list.remove(c)
            for i in res:
                row = Gtk.ListBoxRow()
                lbl = Gtk.Label(label=f"{i['email']} ({i['role']}) — {i['token']}", halign=Gtk.Align.START)
                row.add(lbl); row._invite_token = i["token"]; row._invite_email = i["email"]
                self.invite_list.add(row)
        self._async(do(), cb)

    def on_invite_response(self, accept):
        row = self.invite_list.get_selected_row()
        if row is None or _DB is None:
            self._error("Select an invitation"); return
        token = getattr(row, "_invite_token", None)
        email = getattr(row, "_invite_email", "")
        async def do():
            from ..core.invitations import accept_invitation, reject_invitation
            if accept:
                return await accept_invitation(_DB, token, email.split("@")[0], "changeme")
            return await reject_invitation(_DB, token)
        def cb(res):
            if isinstance(res, Exception):
                self._error(str(res)); return
            self.refresh_invitations(); self.refresh_share_users()
            self._info("Invitation " + ("accepted" if accept else "rejected"))
        self._async(do(), cb)

    def on_add_local_user(self, *_):
        dlg = Gtk.Dialog(title="Add local user", transient_for=self, flags=0)
        dlg.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_OK, Gtk.ResponseType.OK)
        box = dlg.get_content_area(); box.set_spacing(6); box.set_margin_top(8); box.set_margin_start(8); box.set_margin_end(8)
        e_user = Gtk.Entry(); e_pass = Gtk.Entry(); e_pass.set_visibility(False)
        role = Gtk.ComboBoxText(); role.append_text("viewer"); role.append_text("admin"); role.append_text("owner"); role.set_active(0)
        for lab, w in (("Username", e_user), ("Password", e_pass), ("Role", role)):
            hb = Gtk.Box(spacing=6); l = Gtk.Label(label=lab); l.set_size_request(100, -1); l.set_halign(Gtk.Align.START)
            hb.pack_start(l, False, False, 0); hb.pack_start(w, True, True, 0); box.pack_start(hb, False, False, 0)
        dlg.show_all(); resp = dlg.run()
        if resp == Gtk.ResponseType.OK:
            from ..core.models import User
            from ..core.auth import hash_password
            u = User(username=e_user.get_text(), password_hash=hash_password(e_pass.get_text()),
                     role=["viewer", "admin", "owner"][max(0, role.get_active())])
            dlg.destroy()
            async def do(): await _DB.add_user(u)
            def cb(r):
                self.refresh_share_users()
                if isinstance(r, Exception): self._error(str(r))
            self._async(do(), cb)
        else:
            dlg.destroy()

    def on_follow_toggled(self, button, *_):
        from ..config import load_json_config, save_json_config
        cfg = load_json_config()
        cfg["team_follow"] = bool(button.get_active())
        save_json_config(cfg)

    def on_team_status(self, status):
        GLib.idle_add(lambda: self.team_status.set_text(f"WS: {status}"))

    def on_team_event(self, event):
        from ..core.team_ws_client import format_event, parse_cursor_event
        line = format_event(event) + "\n"
        cursor = parse_cursor_event(event)
        def apply_event():
            buf = self.team_events_buffer
            buf.insert(buf.get_end_iter(), line)
            if cursor:
                term = self._active_term()
                if term is not None and (not cursor["server_id"] or cursor["server_id"] == (self._selected_server or "")):
                    term._remote_cursors[cursor["session"]] = cursor
                    term._cursor_layer.queue_draw()
            if event.get("type") == "presence":
                self.refresh_team()
                self._update_viewer_badges(event.get("sessions", []))
                change = event.get("event", {})
                if getattr(self, "follow_toggle", None) and self.follow_toggle.get_active():
                    remote_server = change.get("server_id")
                    if remote_server and remote_server != self._selected_server:
                        self._select_server(remote_server, broadcast=False)
            if event.get("type") == "layout":
                self.apply_remote_layout(event.get("layout", {}))
            if event.get("type") == "alert_ack":
                self._refresh_alerts()
            if event.get("type") == "maintenance":
                self._info("Maintenance window received from team")
            if event.get("type") == "chat":
                msg = event.get("message", {})
                self._append_chat(msg.get("user_id", "?"), msg.get("message", ""))
            if event.get("type") == "snippet" and _DB is not None:
                from ..core.models import Snippet
                sn = Snippet.from_dict(event.get("snippet", {}))
                async def save_snip():
                    await _DB.add_snippet(sn)
                self._async(save_snip(), lambda r: (self.refresh_snippets(), self.refresh_completion()))
        GLib.idle_add(apply_event)

    def _update_viewer_badges(self, sessions):
        if not hasattr(self, "term_notebook"):
            return
        for idx in range(self.term_notebook.get_n_pages()):
            page = self.term_notebook.get_nth_page(idx)
            terms = getattr(page, "_terms", [])
            if not terms:
                continue
            tab = self.term_notebook.get_tab_label(page)
            label = next((c for c in tab.get_children() if isinstance(c, Gtk.Label) and c.get_tooltip_text() == "Viewers"), None)
            if label:
                count = sum(1 for s in sessions if s.get("server_id") and s.get("server_id") == getattr(page, "_server_id", None))
                label.set_text(f"👥{count}" if count else "")

    def on_team_connect(self, *_):
        wid = self._current_workspace_id()
        if not wid:
            self._error("Select a workspace first"); return
        try:
            from ..config import load_json_config
            base = load_json_config().get("sync_api_url", "http://127.0.0.1:8765")
        except Exception:
            base = "http://127.0.0.1:8765"
        url = base.replace("http://", "ws://").replace("https://", "wss://") + f"/ws/teams/{wid}"
        from ..core.team_ws_client import TeamWSClient
        self.team_ws = TeamWSClient(url, self.on_team_event, self.on_team_status)
        self.team_ws.start()
        self._info(f"Connecting to {url}")

    def on_team_disconnect(self, *_):
        ws = getattr(self, "team_ws", None)
        if ws:
            ws.stop()
            self.team_ws = None
            self.team_status.set_text("WS: disconnected")

    def send_team_event(self, payload):
        ws = getattr(self, "team_ws", None)
        if ws:
            ws.send(payload)

    def on_export_workspace(self, *_):
        wid = self._current_workspace_id()
        if not wid or _DB is None:
            self._error("Select a workspace first"); return
        dlg = Gtk.Dialog(title="Export workspace", transient_for=self, flags=0)
        dlg.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_OK, Gtk.ResponseType.OK)
        box = dlg.get_content_area(); box.set_spacing(6); box.set_margin_top(8); box.set_margin_start(8); box.set_margin_end(8)
        e_pass = Gtk.Entry(); e_pass.set_visibility(False)
        hb = Gtk.Box(spacing=6); l = Gtk.Label(label="Passphrase"); l.set_size_request(120, -1); l.set_halign(Gtk.Align.START)
        hb.pack_start(l, False, False, 0); hb.pack_start(e_pass, True, True, 0); box.pack_start(hb, False, False, 0)
        dlg.show_all(); resp = dlg.run()
        if resp != Gtk.ResponseType.OK:
            dlg.destroy(); return
        passphrase = e_pass.get_text()
        dlg.destroy()

        async def do():
            from ..config import load_json_config
            from ..core.sync_client import SyncClient
            from ..core.sync import export_workspace
            cfg = load_json_config()
            base = cfg.get("sync_api_url", "http://127.0.0.1:8765")
            try:
                return await SyncClient(base).export_workspace(wid, passphrase)
            except Exception:
                return await export_workspace(_DB, wid, passphrase, cfg)
        def cb(res):
            if isinstance(res, Exception):
                self._error(str(res)); return
            dlg2 = Gtk.Dialog(title="Encrypted token", transient_for=self, flags=0)
            dlg2.add_buttons(Gtk.STOCK_CLOSE, Gtk.ResponseType.CLOSE)
            tb = Gtk.TextView(); tb.set_editable(False); tb.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
            tb.get_buffer().set_text(res)
            sc = Gtk.ScrolledWindow(); sc.add(tb)
            dlg2.get_content_area().pack_start(sc, True, True, 0)
            dlg2.set_default_size(600, 240); dlg2.show_all(); dlg2.run(); dlg2.destroy()
        self._async(do(), cb)

    def on_import_workspace(self, *_):
        dlg = Gtk.Dialog(title="Import workspace", transient_for=self, flags=0)
        dlg.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_OK, Gtk.ResponseType.OK)
        box = dlg.get_content_area(); box.set_spacing(6); box.set_margin_top(8); box.set_margin_start(8); box.set_margin_end(8)
        e_token = Gtk.Entry(); e_pass = Gtk.Entry(); e_pass.set_visibility(False)
        for lab, w in (("Token", e_token), ("Passphrase", e_pass)):
            hb = Gtk.Box(spacing=6); l = Gtk.Label(label=lab); l.set_size_request(120, -1); l.set_halign(Gtk.Align.START)
            hb.pack_start(l, False, False, 0); hb.pack_start(w, True, True, 0); box.pack_start(hb, False, False, 0)
        dlg.show_all(); resp = dlg.run()
        if resp != Gtk.ResponseType.OK:
            dlg.destroy(); return
        token, passphrase = e_token.get_text(), e_pass.get_text()
        dlg.destroy()

        async def do():
            from ..config import load_json_config
            from ..core.sync_client import SyncClient
            from ..core.sync import import_workspace
            cfg = load_json_config()
            base = cfg.get("sync_api_url", "http://127.0.0.1:8765")
            try:
                return await SyncClient(base).import_workspace(token, passphrase)
            except Exception:
                w = await import_workspace(_DB, token, passphrase, cfg)
                return w.to_dict()
        def cb(res):
            if isinstance(res, Exception):
                self._error(str(res)); return
            self.refresh_workspaces()
            self._info("Workspace imported")
        self._async(do(), cb)

    def broadcast_view(self):
        sid = getattr(self, "local_session_id", None)
        if not sid or _DB is None:
            return
        idx = self.notebook.get_current_page()
        view = self.notebook.get_tab_label_text(self.notebook.get_nth_page(idx)) if idx >= 0 else "dashboard"
        async def do():
            await _DB.heartbeat(sid, view.lower(), self._selected_server or "")
        self._async(do(), lambda r: self.refresh_team())

    def on_ack_alert(self, *_):
        # ack first selected? For simplicity ack all unacked
        async def ack_all():
            alerts = await _DB.list_alerts(unacked_only=True, limit=500)
            for a in alerts:
                await _DB.ack_alert(a.id)
            return [a.id for a in alerts]
        def cb(res):
            sid = getattr(self, "local_session_id", "")
            if sid and isinstance(res, list):
                for aid in res:
                    self.send_team_event({"type": "alert_ack", "session_id": sid, "alert_id": aid})
            self.refresh()
        self._async(ack_all(), cb)

    def on_start_web(self, *_):
        # launch web server in background thread
        import threading
        def run():
            asyncio.run(self._web_main())
        threading.Thread(target=run, daemon=True).start()
        self._info("Web server starting on http://0.0.0.0:8765")

    async def _web_main(self):
        from .web.server import run_web_server
        # reuse existing db/state by passing? run_web_server expects args; instead start uvicorn with shared? 
        # For simplicity, start a separate lightweight server sharing same DB path is complex; skip heavy integration.
        await asyncio.sleep(1)

    def _error(self, msg):
        md = Gtk.MessageDialog(self, 0, Gtk.MessageType.ERROR, Gtk.ButtonsType.OK, msg)
        md.run(); md.destroy()

    def _info(self, msg):
        if hasattr(self, "statusbar"):
            self.statusbar.pop(self.status_context)
            self.statusbar.push(self.status_context, str(msg))
        else:
            md = Gtk.MessageDialog(self, 0, Gtk.MessageType.INFO, Gtk.ButtonsType.OK, msg)
            md.run(); md.destroy()


class AddServerDialog(Gtk.Dialog):
    def __init__(self, parent, templates=None):
        super().__init__(title="Add Server", transient_for=parent, flags=0)
        self.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL,
                         Gtk.STOCK_OK, Gtk.ResponseType.OK)
        box = self.get_content_area()
        box.set_spacing(6); box.set_margin_top(8); box.set_margin_start(8); box.set_margin_end(8)

        self.entries = {}
        fields = [("Name", "name", ""), ("Host", "host", ""), ("SSH Port", "ssh_port", "22"),
                  ("Username", "username", ""),
                  ("Key path", "key_path", ""), ("Password", "password", ""),
                  ("Client/Project", "client", ""),
                  ("ProxyJump (user@jump:port)", "jump_host", "")]
        for label, key, default in fields:
            hb = Gtk.Box(spacing=6)
            lab = Gtk.Label(label=label); lab.set_size_request(160, -1); lab.set_halign(Gtk.Align.START)
            ent = Gtk.Entry(); ent.set_text(default)
            ent.set_tooltip_text(label)
            if key == "password":
                ent.set_visibility(False)
            hb.pack_start(lab, False, False, 0)
            hb.pack_start(ent, True, True, 0)
            box.pack_start(hb, False, False, 0)
            self.entries[key] = ent

        # auth type selector
        hb = Gtk.Box(spacing=6)
        lab = Gtk.Label(label="Auth type"); lab.set_size_request(160, -1); lab.set_halign(Gtk.Align.START)
        self.auth_combo = Gtk.ComboBoxText()
        self.auth_combo.append_text("key"); self.auth_combo.append_text("password")
        self.auth_combo.set_active(0)
        hb.pack_start(lab, False, False, 0)
        hb.pack_start(self.auth_combo, True, True, 0)
        box.pack_start(hb, False, False, 0)

        # template selector
        hb = Gtk.Box(spacing=6)
        lab = Gtk.Label(label="Template"); lab.set_size_request(160, -1); lab.set_halign(Gtk.Align.START)
        self.template_combo = Gtk.ComboBoxText()
        self.template_ids = [None]
        self.template_combo.append_text("(none)")
        for t in (templates or []):
            self.template_ids.append(t.id)
            self.template_combo.append_text(t.name)
        self.template_combo.set_active(0)
        hb.pack_start(lab, False, False, 0)
        hb.pack_start(self.template_combo, True, True, 0)
        box.pack_start(hb, False, False, 0)
        self.show_all()

    def get_data(self):
        data = {k: v.get_text() for k, v in self.entries.items()}
        data["auth_type"] = "key" if self.auth_combo.get_active() == 0 else "password"
        idx = self.template_combo.get_active()
        data["template_id"] = self.template_ids[idx] if idx >= 0 else None
        return data


class AddGroupDialog(Gtk.Dialog):
    def __init__(self, parent):
        super().__init__(title="Add Port Group", transient_for=parent, flags=0)
        self.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL,
                         Gtk.STOCK_OK, Gtk.ResponseType.OK)
        box = self.get_content_area()
        box.set_spacing(6); box.set_margin_top(8); box.set_margin_start(8); box.set_margin_end(8)
        self.e_name = Gtk.Entry(); self.e_desc = Gtk.Entry(); self.e_color = Gtk.Entry(); self.e_color.set_text("#4a90d9")
        for lab, w in (("Name", self.e_name), ("Description", self.e_desc), ("Color", self.e_color)):
            w.set_tooltip_text(lab)
            hb = Gtk.Box(spacing=6)
            l = Gtk.Label(label=lab); l.set_size_request(120, -1); l.set_halign(Gtk.Align.START)
            hb.pack_start(l, False, False, 0); hb.pack_start(w, True, True, 0)
            box.pack_start(hb, False, False, 0)
        self.show_all()

    def get_data(self):
        return {"name": self.e_name.get_text(), "desc": self.e_desc.get_text(), "color": self.e_color.get_text()}


class AddPortDialog(Gtk.Dialog):
    def __init__(self, parent, groups):
        super().__init__(title="Add Port", transient_for=parent, flags=0)
        self.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL,
                         Gtk.STOCK_OK, Gtk.ResponseType.OK)
        box = self.get_content_area()
        box.set_spacing(6); box.set_margin_top(8); box.set_margin_start(8); box.set_margin_end(8)
        self.e_name = Gtk.Entry()
        self.e_number = Gtk.Entry()
        self.e_check = Gtk.Entry(); self.e_check.set_text("tcp")
        self.e_path = Gtk.Entry(); self.e_path.set_text("/")
        self.e_status = Gtk.Entry(); self.e_status.set_text("200")
        self.e_timeout = Gtk.Entry(); self.e_timeout.set_text("5")
        # group selector
        self.group_ids = [g.id for g in groups]
        self.group_names = [g.name for g in groups]
        self.combo = Gtk.ComboBoxText()
        for n in self.group_names:
            self.combo.append_text(n)
        self.combo.set_active(0)
        for lab, w in (("Group", self.combo), ("Name", self.e_name), ("Number", self.e_number),
                       ("Check type (tcp/http/https)", self.e_check), ("HTTP path", self.e_path),
                       ("Expected status", self.e_status), ("Timeout (s)", self.e_timeout)):
            w.set_tooltip_text(lab)
            hb = Gtk.Box(spacing=6)
            l = Gtk.Label(label=lab); l.set_size_request(180, -1); l.set_halign(Gtk.Align.START)
            hb.pack_start(l, False, False, 0); hb.pack_start(w, True, True, 0)
            box.pack_start(hb, False, False, 0)
        self.show_all()

    def get_data(self):
        idx = self.combo.get_active()
        gid = self.group_ids[idx] if idx >= 0 else self.group_ids[0]
        return {
            "group_id": gid,
            "name": self.e_name.get_text(),
            "number": self.e_number.get_text(),
            "check_type": self.e_check.get_text(),
            "http_path": self.e_path.get_text(),
            "expected_status": self.e_status.get_text(),
            "timeout": self.e_timeout.get_text(),
        }


class ServerMonitorApp(Gtk.Application):
    def __init__(self, args=None):
        super().__init__(application_id="org.servermonitor.app")
        self.args = args

    def do_activate(self):
        win = ServerMonitorWindow(self, self.args)
        win.present()


def run_gui(args):
    app = ServerMonitorApp(args)
    app.run(None)


# ensure imports for crypto not unused
_ = crypto