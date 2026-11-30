"""Entry point: python -m server_monitor"""

import asyncio
import argparse
import logging
import sys

from .config import ensure_dirs, LOG_DIR
from .core.db import create_database
from .core.state import StateStore
from .core.ssh import SSHManager
from .core.scheduler import Scheduler


def setup_logging(level=logging.INFO):
    ensure_dirs()
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=[
            logging.FileHandler(LOG_DIR / "monitor.log"),
            logging.StreamHandler(sys.stdout),
        ],
    )


async def bootstrap():
    ensure_dirs()
    from .config import DB_PATH
    db = create_database(str(DB_PATH))
    await db.connect()
    state = StateStore()
    ssh = SSHManager()
    sched = Scheduler(db, state, ssh)
    await sched.start()
    return db, state, ssh, sched


def main():
    parser = argparse.ArgumentParser(prog="server-monitor", description="Server Monitor")
    parser.add_argument("--gui", action="store_true", help="Launch GTK GUI")
    parser.add_argument("--web", action="store_true", help="Launch web dashboard")
    parser.add_argument("--tui", action="store_true", help="Launch Textual TUI")
    parser.add_argument("--headless", action="store_true", help="Run scheduler only")
    parser.add_argument("--kiosk", action="store_true", help="Fullscreen kiosk mode for GUI")
    parser.add_argument("--gnome", action="store_true", help="Launch GNOME (libadwaita) UI")
    parser.add_argument("--cosmic", action="store_true", help="Launch COSMIC DE UI")
    parser.add_argument("--debug", action="store_true", help="Enable DEBUG logging")
    parser.add_argument("--web-host", default="0.0.0.0")
    parser.add_argument("--web-port", type=int, default=8765)
    args = parser.parse_args()

    setup_logging(logging.DEBUG if args.debug else logging.INFO)

    if args.gnome:
        from .ui.gnome import run_gnome
        run_gnome(args)
        return
    if args.cosmic:
        from .ui.cosmic import run_cosmic
        run_cosmic(args)
        return
    if args.gui:
        from .ui.gui_gtk import run_gui
        run_gui(args)
        return
    if args.web and not args.gui and not args.tui:
        # web only
        asyncio.run(run_web(args))
        return
    if args.tui:
        from .ui.tui import run_tui
        run_tui(args)
        return
    if args.headless or (not args.gui and not args.web and not args.tui):
        asyncio.run(run_headless(args))
        return
    # default: gui + web
    from .ui.gui_gtk import run_gui
    run_gui(args)


async def run_headless(args):
    db, state, ssh, sched = await bootstrap()
    try:
        while True:
            await asyncio.sleep(3600)
    except (KeyboardInterrupt, asyncio.CancelledError):
        pass
    finally:
        sched.stop()
        ssh.close_all()
        await db.close()


async def run_web(args):
    db, state, ssh, sched = await bootstrap()
    from .ui.web.server import run_web_server
    await run_web_server(args, db, state, ssh, sched)


if __name__ == "__main__":
    main()