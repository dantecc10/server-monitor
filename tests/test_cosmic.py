"""Tests for the COSMIC compatibility layer."""

from server_monitor.ui.cosmic.compat import (
    COSMIC_NATIVE, COSMIC_TOKENS, toolkit_name,
)


def test_tokens():
    assert COSMIC_TOKENS["accent"].startswith("#")
    assert COSMIC_TOKENS["radius"] > 0
    assert COSMIC_TOKENS["spacing"] > 0


def test_toolkit_name():
    name = toolkit_name()
    assert name in ("libcosmic", "gtk4-libadwaita-fallback")
    assert isinstance(COSMIC_NATIVE, bool)
