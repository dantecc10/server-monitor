"""libcosmic compatibility layer.

COSMIC DE's native toolkit (libcosmic) does not yet ship stable Python GObject
introspection bindings on most distributions. This module detects availability
and provides a documented, feature-parity fallback based on GTK4/libadwaita
with COSMIC design tokens. When bindings become available, ``COSMIC_NATIVE``
will be True and the UI can be migrated without changing the core.

Additional detection methods (environment variables, desktop session) can be
added here as libcosmic matures. The ``register_native_backend`` hook allows
injecting a real backend when bindings land.
"""

from __future__ import annotations

import glob
import os

import gi

COSMIC_NATIVE = False
COSMIC_VERSION = ""


def _detect_fs() -> tuple[bool, str]:
    """Detect libcosmic via GI type libraries (original filesystem check)."""
    dirs = ["/usr/lib/x86_64-linux-gnu/girepository-1.0",
            "/usr/lib/girepository-1.0",
            "/usr/local/lib/girepository-1.0"]
    dirs += [p for p in os.environ.get("GI_TYPELIB_PATH", "").split(":") if p]
    for namespace in ("Cosmic", "Cosmic1", "CosmicApp"):
        for d in dirs:
            found = glob.glob(os.path.join(d, f"{namespace}-*.typelib"))
            if found:
                return True, os.path.basename(found[0]).split("-")[1].replace(".typelib", "")
    return False, ""


def _detect_env() -> tuple[bool, str]:
    """Detect libcosmic via desktop environment environment variables.

    Some distributions set DESKTOP_SESSION or XDG_CURRENT_DESKTOP to
    "cosmic" or "COSMIC" when the COSMIC DE is active.
    """
    vars_ = [
        "DESKTOP_SESSION",
        "XDG_CURRENT_DESKTOP",
        "GDM_SESSION",
    ]
    for var in vars_:
        val = os.environ.get(var, "")
        if val and "cosmic" in str(val).lower():
            return True, val
    return False, ""


def detect() -> tuple[bool, str]:
    """Try filesystem detection first, then environment-based detection."""
    found, ver = _detect_fs()
    if found:
        return found, ver
    return _detect_env()


COSMIC_NATIVE, COSMIC_VERSION = detect()

# COSMIC-inspired design tokens (palette, spacing, radii).
COSMIC_TOKENS = {
    "accent": "#7dd3fc",
    "background": "#111827",
    "surface": "#1f2937",
    "text": "#f3f4f6",
    "muted": "#94a3b8",
    "radius": 12,
    "spacing": 8,
}


def toolkit_name() -> str:
    return "libcosmic" if COSMIC_NATIVE else "gtk4-libadwaita-fallback"


class CosmicBackend:
    """Abstract UI backend. Native libcosmic can subclass this when available."""

    name = "abstract"

    def window_class(self):
        raise NotImplementedError

    def application_class(self):
        raise NotImplementedError


class FallbackBackend(CosmicBackend):
    """GTK4/libadwaita fallback with COSMIC tokens."""

    name = "gtk4-libadwaita-fallback"

    def window_class(self):
        from ..gnome.app import GnomeWindow
        return GnomeWindow

    def application_class(self):
        from ..gnome.app import GnomeApp
        return GnomeApp


_BACKEND = None


def register_native_backend(backend: CosmicBackend) -> None:
    """Register a real libcosmic backend once bindings are available."""
    global _BACKEND, COSMIC_NATIVE
    _BACKEND = backend
    COSMIC_NATIVE = True


def get_backend() -> CosmicBackend:
    global _BACKEND
    if _BACKEND is None:
        _BACKEND = FallbackBackend()
    return _BACKEND
