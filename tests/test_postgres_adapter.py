"""Optional PostgreSQL adapter tests (skipped without SERVER_MONITOR_TEST_PG_DSN)."""

import os

import pytest

from server_monitor.core.db import Database, create_database


def test_factory_sqlite():
    db = create_database("/tmp/sm-test.db")
    assert isinstance(db, Database)


def test_factory_postgres():
    import server_monitor.core.db as mod
    old = os.environ.get("SERVER_MONITOR_DB_URL")
    os.environ["SERVER_MONITOR_DB_URL"] = "postgresql://user@localhost/db"
    try:
        db = mod.create_database("ignored.db")
        assert db.__class__.__name__ == "PostgresDatabase"
    finally:
        if old is None:
            os.environ.pop("SERVER_MONITOR_DB_URL", None)
        else:
            os.environ["SERVER_MONITOR_DB_URL"] = old


@pytest.mark.asyncio
async def test_postgres_crud_if_available():
    dsn = os.environ.get("SERVER_MONITOR_TEST_PG_DSN")
    if not dsn:
        pytest.skip("no PostgreSQL DSN configured")
    db = create_database(dsn)
    await db.connect()
    from server_monitor.core.models import Server, MetricSample
    s = Server(name="pg", host="10.0.0.9")
    await db.upsert_server(s)
    assert (await db.get_server(s.id)).host == "10.0.0.9"
    await db.add_metric(MetricSample(server_id=s.id, cpu_percent=12.5))
    assert (await db.recent_metrics(s.id))[0].cpu_percent == 12.5
    await db.delete_server(s.id)
    await db.close()
