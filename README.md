# Server Monitor

Real-time multi-server monitoring panel in Python with GTK GUI, web dashboard, and Textual TUI.

**[Documentación completa](docs/index.md)** · [API centralizada](docs/CENTRAL_API.md) · [Guía de usuario](docs/USER_GUIDE.md) · [Entrega constante](docs/DEPLOYMENT.md#entrega-constante-cicd)

Tribute to free software and its communities.

## License

This project is licensed under the **GNU General Public License v3.0** (GPL-3.0). See [LICENSE](LICENSE).

## Features

- Multi-server SSH monitoring (CPU, RAM, disk, load, processes, uptime, inventory).
- Port groups and projects per server; default system ports.
- TCP/HTTP/HTTPS port checks with latency and SLO availability tracking.
- Alerts with desktop notifications, sound, webhooks, and escalation.
- Anomaly detection (z-score) and capacity prediction.
- Maintenance windows, templates, multi-tenant/client grouping.
- CSV/JSON export and scheduled reports (webhook/email).
- GTK GUI, GNOME/libadwaita UI, COSMIC-inspired UI, web dashboard, Textual TUI.
- Embedded SSH terminal (VTE) with multi-tab, themes (Dracula, Nord, Solarized, Gruvbox, One Dark).
- Snippets ejecutables en terminal y explorador SFTP (subir/descargar/navegar).
- Autocompletado estilo IDE en terminal (snippets, historial, comandos comunes; Ctrl+Space).
- Kiosk mode, command bar (Ctrl+K), filters, themes (dark/light/high-contrast).
- Docker support and AppImage packaging (GitHub Actions).

## Install

On Debian/Ubuntu the GTK stack needs system headers and typelibs:

```bash
sudo apt-get install -y python3-venv python3-dev libgtk-3-0 gir1.2-gtk-3.0 \
  gir1.2-vte-2.91 libgirepository1.0-dev libcairo2-dev pkg-config
python3 -m venv --system-site-packages .venv
source .venv/bin/activate
pip install -r requirements.txt
```

`--system-site-packages` lets the venv reuse the distribution's PyGObject and
pycairo, which are hard to build from source. SSH passwords are encrypted at
rest with a key stored in `~/.config/server-monitor/secret.key` (`0600`); set
`SERVER_MONITOR_KEY` to override it. Keep that key file private: losing it
makes stored passwords unrecoverable.

## Run

```bash
python -m server_monitor --gui          # GTK GUI
python -m server_monitor --web          # Web dashboard (http://0.0.0.0:8765)
python -m server_monitor --tui          # TUI
python -m server_monitor --headless     # Scheduler only
python -m server_monitor --gui --kiosk  # Kiosk mode
python -m server_monitor --gnome        # GNOME native UI (GTK4/libadwaita)
python -m server_monitor --gui --debug  # Verbose DEBUG logging to stdout + file
python -m server_monitor --cosmic       # COSMIC-inspired UI
```

## Configuration

- Config dir: `~/.config/server-monitor/` (or `$SERVER_MONITOR_CONFIG`)
- Data dir: `~/.local/share/server-monitor/` (or `$SERVER_MONITOR_DATA`)
- Environment: `SERVER_MONITOR_KEY` (passphrase for secret encryption)

## Development

```bash
pip install -r requirements-dev.txt
python -m compileall server_monitor
python -m pytest tests/ -q        # UI widget/accessibility audit (needs DISPLAY)
python tests/visual_audit.py --baseline
python tests/visual_audit.py --check
```

UI audit covers dialog field presence, visibility/dimensions, accessibility
tooltips, and theme rendering. Visual regression uses ImageMagick + Pillow.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). This project follows the [Code of Conduct](CODE_OF_CONDUCT.md).

## Changelog

See [CHANGELOG.md](CHANGELOG.md).

## Desktop-specific editions

- `--gnome`: native GNOME UI using GTK4 and libadwaita.
- `--cosmic`: COSMIC-inspired UI using GTK4/libadwaita with COSMIC styling.
  Native `libcosmic` Python bindings are pending; this edition keeps feature
  parity in the meantime.

These editions are a tribute to free software and its desktop communities.

## AppImage build

```bash
bash packaging/appimage/build.sh
```

Produces `ServerMonitor-x86_64.AppImage` (~160 MB) and `checksums.txt`. Requires
`curl`, `libgtk-3-0`, `gir1.2-gtk-3.0`, `libfuse2`, and PyInstaller. Validated
locally: the AppImage starts and serves `--help`/`--headless` correctly.

The GitHub Actions workflow `.github/workflows/release.yml` automates this on tags.

> Note: AppImages require FUSE on the host. In restricted environments, extract
> with `--appimage-extract`.

## Troubleshooting

### Notifications keep playing after closing the app
A stale sound player may remain. Check and kill it:

```bash
ps aux | grep ffplay
pkill -f ffplay
```

The app now rate-limits notifications, keeps only one sound process, and terminates it at exit.

## Roadmap

See `~/.opencode/plan/server-monitor.md` (local) for the full roadmap, including native COSMIC DE and GNOME editions as a tribute to free software.