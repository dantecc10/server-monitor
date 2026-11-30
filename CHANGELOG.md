# Changelog

## [Unreleased]

### Added
- GTK GUI with dashboard, ports, alerts, settings, context menus, sparklines.
- Web dashboard (FastAPI + WebSocket).
- Textual TUI.
- Multi-server SSH monitoring, port checks, alerts, maintenance, templates, inventory.
- Anomaly detection, capacity prediction, SLO tracking.
- Webhooks, escalation, scheduled reports.
- AppImage/GitHub Actions scaffolding.
- COSMIC DE and GNOME native UI stubs.

### Changed
- Non-blocking GUI updates.
- Batch DB inserts for performance.

### Added
- GNOME native UI (GTK4/libadwaita) via `--gnome`.
- COSMIC-inspired UI via `--cosmic` (native libcosmic bindings pending).
- Working AppImage build script and GitHub Actions workflow (validated locally, 160 MB).

### Fixed
- AppImage entry point and runtime hooks (setuptools/pkg_resources).
- Database locking and SSH timeouts.
- Sound playback (ffplay for Ogg).
- Orphaned notification sound processes: rate limiting, single sound process, atexit cleanup.

### Known issues
- `ffplay` is preferred for Ogg sounds; ensure `ffmpeg` is installed.
- Kill any stale `ffplay` process if notifications persist after closing the app.