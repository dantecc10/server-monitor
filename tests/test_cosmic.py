"""Tests for the COSMIC compatibility layer."""

from server_monitor.ui.cosmic.compat import (
    COSMIC_NATIVE, COSMIC_TOKENS, toolkit_name, get_backend, register_native_backend, CosmicBackend,
)


def test_tokens():
    assert COSMIC_TOKENS["accent"].startswith("#")
    assert COSMIC_TOKENS["radius"] > 0
    assert COSMIC_TOKENS["spacing"] > 0


def test_toolkit_name():
    name = toolkit_name()
    assert name in ("libcosmic", "gtk4-libadwaita-fallback")
    assert isinstance(COSMIC_NATIVE, bool)


def test_backend_registration():
    native = get_backend()
    assert native.name in ("gtk4-libadwaita-fallback", "libcosmic")

    class FakeBackend(CosmicBackend):
        name = "libcosmic"

    register_native_backend(FakeBackend())
    assert get_backend().name == "libcosmic"
    register_native_backend(type(native)())
