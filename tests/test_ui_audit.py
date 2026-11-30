"""UI audit tests for GTK dialogs (dimensions, visibility, accessibility hints)."""

import os

import pytest

os.environ.setdefault("GDK_BACKEND", "x11")

gi = pytest.importorskip("gi")
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk  # noqa: E402

from server_monitor.ui.gui_gtk import (  # noqa: E402
    AddServerDialog, AddGroupDialog, AddPortDialog, build_css,
)
from server_monitor.core.models import PortGroup  # noqa: E402


def pump():
    while Gtk.events_pending():
        Gtk.main_iteration()


@pytest.fixture(scope="module", autouse=True)
def display_available():
    if not os.environ.get("DISPLAY"):
        pytest.skip("No DISPLAY available")


def _children(widget):
    return widget.get_children()


def test_add_server_dialog_fields():
    parent = Gtk.Window()
    dlg = AddServerDialog(parent, [])
    area = dlg.get_content_area()
    children = _children(area)
    # 8 entries + template combo
    assert len(children) >= 9
    assert set(dlg.entries.keys()) >= {"name", "host", "ssh_port", "username", "client"}
    dlg.destroy()
    parent.destroy()


def test_add_server_dialog_visibility_and_dimensions():
    parent = Gtk.Window()
    dlg = AddServerDialog(parent, [])
    dlg.show_all()
    pump()
    area = dlg.get_content_area()
    for child in _children(area):
        alloc = child.get_allocation()
        assert alloc.width > 0, f"{child} has zero width"
        assert alloc.height > 0, f"{child} has zero height"
        assert child.get_visible()
    dlg.destroy()
    parent.destroy()


def test_entries_have_accessibility_tooltips():
    parent = Gtk.Window()
    dlg = AddServerDialog(parent, [])
    for key, entry in dlg.entries.items():
        assert entry.get_tooltip_text(), f"entry {key} has no tooltip/accessible hint"
    dlg.destroy()
    parent.destroy()


def test_group_and_port_dialogs():
    parent = Gtk.Window()
    g = AddGroupDialog(parent)
    assert g.e_name.get_tooltip_text() == "Name"
    g.destroy()
    groups = [PortGroup(name="System")]
    p = AddPortDialog(parent, groups)
    assert p.e_number.get_tooltip_text() == "Number"
    assert len(p.group_ids) == 1
    p.destroy()
    parent.destroy()


def test_themes_render_different_css():
    dark = build_css("dark")
    light = build_css("light")
    hc = build_css("high-contrast", 14)
    assert dark != light != hc
    assert "14pt" in hc
    assert "#000000" in hc
