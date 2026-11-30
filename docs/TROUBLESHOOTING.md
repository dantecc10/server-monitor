# Solución de problemas

## Notificaciones siguen sonando

```bash
ps aux | grep ffplay
pkill -f ffplay
```

La app limita notificaciones y termina el reproductor al salir.

## Diálogos vacíos

Los diálogos llaman a `show_all()`. Si usas una build antigua, reconstruye la AppImage.

## `No module named server_monitor.ui.core`

Corregido: imports relativos `..core.*`. Actualiza a la última versión.

## Muchas alertas de puertos

Configura `default_port_profile=minimal` y usa "Disable all" en la pestaña Ports.

## `database is locked`

SQLite usa WAL y `busy_timeout`. Evita múltiples instancias sobre la misma DB.

## SSH se desconecta

Configura `ssh_keepalive_interval` y `ssh_keepalive_count`.

## AppImage requiere FUSE

```bash
./ServerMonitor-x86_64.AppImage --appimage-extract
```
