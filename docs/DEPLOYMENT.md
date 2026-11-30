# Despliegue

## Local

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m server_monitor --gui
```

## Docker

```bash
docker compose up -d
```

## AppImage

```bash
bash packaging/appimage/build.sh
./ServerMonitor-x86_64.AppImage --gui
```

El workflow `.github/workflows/release.yml` genera el AppImage en tags `v*`.

## Servidor centralizado

```bash
.venv/bin/python -m server_monitor --web --web-host 0.0.0.0 --web-port 8765
```

- Usar TLS con proxy inverso (nginx/Caddy).
- Configurar `token_ttl_seconds`, `smtp_*`, `sync_passphrase`.
- Para equipos grandes, sustituir SQLite por PostgreSQL implementando la interfaz `Database`.

## Variables de entorno

| Variable | Uso |
|---|---|
| `SERVER_MONITOR_CONFIG` | Directorio de configuración |
| `SERVER_MONITOR_DATA` | Directorio de datos |
| `SERVER_MONITOR_KEY` | Passphrase de cifrado |
| `SERVER_MONITOR_SYNC_KEY` | Passphrase de sync |
