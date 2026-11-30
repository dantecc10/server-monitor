# Arquitectura

## Capas

```
UI (GTK3 / GNOME / COSMIC / Web / TUI)
        ↓ (asyncio + GLib / HTTP / WebSocket)
Core (Scheduler, Metrics, Ports, Alerts, Auth, Sync, Sessions, Logs)
        ↓
Storage (SQLite + aiosqlite, WAL, keyring)
        ↓
SSH / HTTP / WebSocket (paramiko, httpx, websocket-client)
```

## Componentes principales

- `core/models.py`: dataclasses del dominio (Server, PortGroup, Port, MetricSample, Alert, Workspace, User, Tunnel, Snippet, Credential, Session...).
- `core/db.py`: persistencia SQLite asíncrona con migraciones idempotentes.
- `core/scheduler.py`: loops de métricas, puertos, alertas, reportes, escalado, conectividad, sesiones.
- `core/ssh.py`: pool de conexiones paramiko, política de host keys.
- `core/alerts.py`: umbrales, anomalías z-score, predicción de capacidad, SLO, notificaciones.
- `core/sync.py`: export/import cifrado de workspaces (Fernet).
- `core/auth.py`: hashing PBKDF2 y roles.
- `core/team_ws_client.py`: cliente WebSocket para presencia multijugador.

## Concurrencia

- La GUI GTK3 no bloquea: usa `asyncio.run_coroutine_threadsafe` hacia un loop de backend y `GLib.idle_add` para actualizar widgets.
- El scheduler usa `asyncio` y `asyncio.to_thread` para operaciones bloqueantes (SSH).
- SQLite usa WAL y `busy_timeout` para evitar `database is locked`.

## Persistencia

- Base de datos: `~/.local/share/server-monitor/monitor.db`.
- Config: `~/.config/server-monitor/config.json`.
- Secretos de credenciales: keyring del sistema (`server-monitor` service).
- Retención: métricas y port checks se podan periódicamente.
