# Guía de usuario

## Interfaces

- `--gui`: GTK3 clásica (dashboard, puertos, alertas, terminal, snippets, credenciales, túneles, history, logs, team).
- `--gnome`: GTK4/libadwaita nativa.
- `--cosmic`: estilo COSMIC sobre GTK4.
- `--web`: dashboard web.
- `--tui`: Textual.
- `--headless`: solo scheduler.
- `--debug`: logs DEBUG en stdout y archivo.
- `--kiosk`: pantalla completa.

## Añadir servidor

1. Botón "+ Server".
2. Nombre, host, puerto SSH, usuario.
3. Auth type: `key` o `password` (select).
4. Cliente/proyecto y ProxyJump opcional.
5. Seleccionar plantilla opcional o perfil de puertos (minimal/standard/all).

## Dashboard

- Tarjetas con semáforo y cantidades (GB usados/totales, procesos,负载).
- Gráficas separadas: CPU, MEM, DISCO y RED; selector de rango.
- Info de sistema: distro, kernel, CPU, cores, RAM, uptime.

## Puertos

- Filtro por estado y toggle "Enabled only".
- Enable all / Disable all.
- Grupos por proyecto dentro de cada servidor.

## Terminal

- Multi-pestaña, Split ↔/↕, botón × para cerrar.
- Temas: Dracula, Nord, Solarized Dark, Gruvbox, One Dark.
- Autocompletado IDE (`Ctrl+Space`) desde snippets, historial y comandos comunes.
- Keepalive SSH configurable.

## Equipos

- Pestaña Team: sesiones, presencia, cursor/input multijugador, compartir workspace/host con roles.
- Export/import cifrado de workspace con passphrase.

## Atajos

| Tecla | Acción |
|---|---|
| `Ctrl+K` | Barra de comandos |
| `Ctrl+F` | Focus mode |
| `Ctrl+R` | Refresh |
| `Ctrl+A` | Ack alerts |
| `Ctrl+Space` | Autocompletado terminal |
| `F11` | Pantalla completa |
