# Seguridad

## Credenciales

- Claves SSH preferidas. Passwords almacenados en keyring del sistema (`keyring` service `server-monitor`).
- Los exports cifrados de workspace nunca incluyen passwords.
- Hash de passwords de usuario: PBKDF2-SHA256, salt aleatorio, 120000 iteraciones.

## Tokens

- Tokens opacos de 32 hex chars con TTL (`token_ttl_seconds`).
- `Authorization: Bearer <token>`.
- Logout invalida el token.

## SSH

- `ssh_host_key_policy`: `auto` (AutoAddPolicy) o `reject` (RejectPolicy).
- Carga de `known_hosts` del sistema.
- `sshpass -e` usa variable de entorno, no argv, para password auth en terminal.

## Superficie de red

- API local por defecto en `0.0.0.0:8765`. Usar TLS/proxy inverso en producción.
- WebSocket de equipos requiere workspace válido.
- Los comandos remotos son fijos (scripts internos), no arbitrarios del usuario.

## Recomendaciones

- No exponer la API sin autenticación.
- Rotar tokens y claves SSH periódicamente.
- Usar perfiles de puertos mínimos para reducir ruido y superficie.
