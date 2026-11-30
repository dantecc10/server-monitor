"""Tests for offline collaboration groundwork: accounts, roles, workspaces."""

import pytest

from server_monitor.core.auth import hash_password, verify_password, can
from server_monitor.core.models import User, Workspace
from server_monitor.core.db import Database


def test_password_hashing():
    h = hash_password("secret")
    assert verify_password("secret", h)
    assert not verify_password("wrong", h)


def test_roles():
    assert can("viewer", "view")
    assert not can("viewer", "edit")
    assert can("admin", "edit")
    assert can("owner", "manage_users")
    assert not can("admin", "manage_users")


@pytest.mark.asyncio
async def test_users_and_workspaces(tmp_path):
    db = Database(str(tmp_path / "collab.db"))
    await db.connect()
    await db.add_user(User(username="owner", password_hash=hash_password("pw"), role="owner"))
    u = await db.get_user("owner")
    assert u and verify_password("pw", u.password_hash)
    assert len(await db.list_users()) == 1

    w = Workspace(name="NOC", owner_id=u.id, layout_json='{"focus": false}')
    await db.add_workspace(w)
    ws = await db.list_workspaces()
    assert ws[0].name == "NOC"
    await db.set_workspace_servers(w.id, ["srv1", "srv2"])
    assert set(await db.workspace_servers(w.id)) == {"srv1", "srv2"}
    await db.close()
