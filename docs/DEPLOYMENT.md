# Despliegue

## Local

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m server_monitor --gui
```

## Entrega constante (CI/CD)

El workflow `.github/workflows/release.yml` produce artefactos continuamente:

| Evento | Versión | Release |
|---|---|---|
| tag `vX.Y.Z` | `X.Y.Z` | Sí (notas automáticas) |
| push a `main` | `dev-<sha>` | No (artefacto) |
| schedule diario 03:00 UTC | `nightly-YYYYMMDD` | No (artefacto) |
| `workflow_dispatch` | `dev-<sha>` | No (artefacto) |

Artefactos:
- Linux: `ServerMonitor-<version>-x86_64.AppImage` + `checksums.txt`.
- Windows: `ServerMonitor-<version>-windows-x64.exe`.
- Retención: 30 días.

El AppImage se genera con `appimagetool --appimage-extract-and-run`, sin depender de FUSE en el runner, siguiendo el patrón del workflow `audit-merge`.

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
