"""COSMIC DE UI for Server Monitor.

Currently uses GTK4/libadwaita with a COSMIC-inspired stylesheet.
Native libcosmic bindings are not yet available in Python; this layer keeps
feature parity while we wait for stable bindings.
"""

from __future__ import annotations

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Gtk, Adw

from .compat import COSMIC_NATIVE, COSMIC_TOKENS, toolkit_name, get_backend
_Backend = get_backend()
GnomeApp = _Backend.application_class()
GnomeWindow = _Backend.window_class()

COSMIC_CSS = """
window {
  background: #111827;
  color: #f3f4f6;
  border-radius: 12px;
}
headerbar {
  background: #1f2937;
  border-bottom: 1px solid #374151;
}
button {
  border-radius: 6px;
  background: #2563eb;
  color: white;
}
.title-1 { color: #60a5fa; }
.title-2 { color: #93c5fd; }
"""


class CosmicWindow(GnomeWindow):
    def __init__(self, app):
        super().__init__(app)
        suffix = "COSMIC native" if COSMIC_NATIVE else f"COSMIC-inspired ({toolkit_name()})"
        self.set_title(f"Server Monitor — {suffix}")
        provider = Gtk.CssProvider()
        provider.load_from_data(COSMIC_CSS.encode())
        Gtk.StyleContext.add_provider_for_display(
            self.get_display(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)


class CosmicApp(GnomeApp):
    def do_activate(self):
        win = CosmicWindow(self)
        win.present()


def run_cosmic(args):
    Adw.init()
    app = CosmicApp()
    app.run(None)
