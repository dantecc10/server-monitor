# API centralizada desplegada: cuentas, email, tokens y equipos

Este documento describe el funcionamiento previsto y ya implementado en el núcleo para un despliegue centralizado de Server Monitor con cuentas, autenticación por tokens, equipos, workspaces compartidos y presencia multijugador.

## 1. Modelo de identidad

### Usuario
- `id`: identificador opaco.
- `username`: único.
- `email`: único lógico (se usa también para login).
- `password_hash`: PBKDF2-SHA256 con salt aleatorio (120000 iteraciones). Nunca se almacena en claro.
- `role`: `owner`, `admin`, `viewer`.

### Roles y permisos
| Acción | viewer | admin | owner |
|---|---|---|---|
| `view` | ✅ | ✅ | ✅ |
| `edit`, `terminal`, `snippets`, `share`, `manage_workspaces` | ❌ | ✅ | ✅ |
| `manage_users`, `delete` | ❌ | ❌ | ✅ |

## 2. Autenticación

### Registro
`POST /api/auth/register`

```json
{"username": "alice", "email": "alice@example.org", "password": "s3cret", "role": "viewer"}
```

Respuesta: datos del usuario sin `password_hash`.

### Login
`POST /api/auth/login`

```json
{"username": "alice@example.org", "password": "s3cret"}
```

Respuesta:

```json
{"token": "...", "expires_in": 86400, "user": {...}}
```

- El token se envía como `Authorization: Bearer <token>`.
- TTL configurable con `token_ttl_seconds` en `config.json` (default 86400).
- `POST /api/auth/logout` invalida el token.

### Verificación de permisos
`GET /api/me/can?action=manage_users` devuelve `{"allowed": bool}`.

## 3. Workspaces compartidos

- `GET/POST /api/workspaces`
- `GET/POST /api/workspaces/{id}/layout`
- `GET/POST /api/workspaces/{id}/servers`
- `GET /api/workspaces/{id}/shares`
- `POST /api/workspaces/{id}/share` `{user_id, role}`
- `DELETE /api/workspaces/{id}/shares/{user_id}`

El propietario y los admins pueden compartir; los viewers solo pueden ver.

## 4.hosts compartidos

- `GET /api/servers/{id}/shares`
- `POST /api/servers/{id}/share` `{user_id, role}`
- `DELETE /api/servers/{id}/shares/{user_id}`

Permite dar acceso a un servidor concreto sin compartir todo el workspace.

## 5. Presencia y sesiones

- `POST /api/workspaces/{id}/sessions` crea una sesión con `user_id`, `view`, `server_id`.
- `GET /api/workspaces/{id}/sessions` lista participantes.
- `POST /api/sessions/{id}/heartbeat` actualiza vista y `last_seen`.
- `DELETE /api/sessions/{id}` cierra la sesión.
- WebSocket `/ws/teams/{id}` emite y recibe eventos `view`, `input`, `cursor`.

## 6. Sincronización cifrada de workspaces

- `GET /api/workspaces/{id}/export?passphrase=...` → token cifrado (Fernet, clave derivada de passphrase PBKDF2-SHA256).
- `POST /api/workspaces/import` `{token, passphrase}` → nuevo workspace importado.
- Las contraseñas de hosts **nunca** se exportan.

## 7. Despliegue centralizado recomendado

```bash
uvicorn server_monitor.ui.web.server:create_app --factory --host 0.0.0.0 --port 8765
```

> Nota: para producción usar `create_app(db, state, ssh, sched)` desde un bootstrap que

cree la base de datos y el scheduler. El factory directo es solo ilustrativo.

### Proxy inverso
- TLS obligatorio (Let's Encrypt).
- `ProxyHeaders` / `X-Forwarded-For`.
- Limitar WebSocket y rate limiting en el proxy.

### Base de datos
- SQLite para instalaciones pequeñas; para equipos grandes migrar a PostgreSQL manteniendo la interfaz `Database`.
- Backups cifrados de `monitor.db`.

### Email
- El registro puede validar email por token (roadmap).
- Reportes por SMTP configurables (`smtp_host`, `smtp_port`, `smtp_user`, `smtp_password`).

## 8. Seguridad operativa

- Tokens con expiración y logout.
- Passwords hasheados con PBKDF2.
- Secretos de credenciales en keyring local, nunca en DB ni exports.
- Política de host keys SSH configurable (`auto`/`reject`).
- Auditoría de cambios (roadmap).
