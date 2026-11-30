"""Tests for embedded terminal theming."""

import pytest

gi = pytest.importorskip("gi")
gi.require_version("Gtk", "3.0")
gi.require_version("Vte", "2.91")
from gi.repository import Vte  # noqa: E402

from server_monitor.ui.terminal_themes import THEMES, apply_theme, theme_names  # noqa: E402


def test_open_source_themes_available():
    names = theme_names()
    assert "Dracula" in names
    assert "Nord" in names
    assert "Solarized Dark" in names
    assert "Gruvbox" in names
    assert "One Dark" in names
    for name in names:
        assert len(THEMES[name]["palette"]) == 16


def test_apply_theme():
    term = Vte.Terminal()
    for name in theme_names():
        apply_theme(term, name)
