"""COSMIC DE UI for Server Monitor (GTK4/libadwaita styled)."""


def run_cosmic(args):
    # Lazy import to avoid loading GTK4 during unrelated test collection.
    from .app import run_cosmic as _run
    _run(args)


__all__ = ["run_cosmic"]