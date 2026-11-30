# Persistencia PostgreSQL (opcional)

El proyecto usa SQLite por defecto. Para equipos grandes se puede usar PostgreSQL sin cambiar el código de la UI ni del scheduler.

## Activación

```bash
export SERVER_MONITOR_DB_URL='postgresql://user:password@host:5432/server_monitor'
python -m server_monitor --web
```

También se puede pasar un DSN como argumento a `create_database(dsn)`.

## Arquitectura

- `core/db.py::create_database()` decide el backend: `postgresql://` → `PostgresDatabase`, otherwise `Database` (SQLite).
- `core/db_postgres.py` implementa el subconjunto de la interfaz `Database` que usa la aplicación: servidores, métricas, usuarios, workspaces, sesiones, alertas e historial de comandos.
- Las sentencias usan `?` y se traducen a `$n` automáticamente.
- El esquema se crea de forma idempotente en `connect()`.

## Esquema

Tablas principales: `servers`, `port_groups`, `ports`, `metrics`, `alerts`, `users`, `workspaces`, `workspace_servers`, `sessions`, `email_tokens`, `snippets`, `command_history`.

## Tests

```bash
SERVER_MONITOR_TEST_PG_DSN='postgresql://...' pytest tests/test_postgres_adapter.py -q
```

Sin DSN, los tests de CRUD se omiten y solo se verifica el factory.

CRUD real verificado con PostgreSQL 16 local:

```bash
SERVER_MONITOR_TEST_PG_DSN='postgresql://darkseid@/sm_test?host=/tmp/opencode&port=55432' \
  .venv/bin/python -m pytest tests/test_postgres_adapter.py -q
# 3 passed
```

## Limitaciones

- El adaptador PostgreSQL cubre las operaciones usadas por la app; operaciones SQLite-específicas (`PRAGMA`, export CSV/JSON) permanecen en `Database`.
- Para un despliegue de producción, proteger la conexión con TLS y usar un pool (roadmap).
