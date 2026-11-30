# API local y WebSocket

Servidor: `python -m server_monitor --web` (por defecto `0.0.0.0:8765`).

## Recursos

| Método | Ruta | Descripción |
|---|---|---|
| GET | `/api/servers` | Lista servidores |
| POST | `/api/servers` | Crea servidor + grupo System + puertos del perfil |
| DELETE | `/api/servers/{id}` | Elimina servidor |
| GET | `/api/servers/{id}/metrics` | Última métrica + histórico |
| GET | `/api/servers/{id}/ports` | Grupos, puertos y checks |
| GET | `/api/servers/{id}/inventory` | Inventario del sistema |
| GET | `/api/alerts` | Alertas |
| POST | `/api/alerts/{id}/ack` | Reconoce alerta |
| GET/POST | `/api/workspaces` | Workspaces |
| GET/POST | `/api/templates` | Plantillas |
| GET/POST/DELETE | `/api/snippets` | Snippets |
| GET/POST | `/api/maintenance` | Ventanas de mantenimiento |
| POST | `/api/servers/from_template` | Crea servidor desde plantilla |
| GET | `/api/export/{id}/csv` | Export CSV |
| GET | `/api/export/{id}/json` | Export JSON |
| GET | `/api/status` | Estado Online/Offline |

## Autenticación y equipos

Ver [CENTRAL_API.md](CENTRAL_API.md).

## WebSocket

- `/ws`: telemetría general (servidores, métricas, checks) cada 2 s.
- `/ws/teams/{wid}`: presencia multijugador; mensajes `view`, `input`, `cursor`.

Ejemplo:

```json
{"type": "view", "session_id": "abc", "view": "terminal", "server_id": "srv1"}
```
