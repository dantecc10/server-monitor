"""Team invitation acceptance logic shared by API and GUI."""

from __future__ import annotations

import uuid

from .auth import hash_password
from .models import User


async def accept_invitation(db, token: str, username: str = "", password: str = "") -> dict | None:
    inv = await db.get_invitation(token)
    if not inv or inv["status"] != "pending":
        return None
    email = inv["email"]
    u = await db.get_user(email)
    if not u:
        username = username or email.split("@")[0]
        if await db.get_user(username):
            raise ValueError("username exists")
        u = User(id=uuid.uuid4().hex[:12], username=username, email=email,
                 password_hash=hash_password(password), role=inv["role"])
        await db.add_user(u)
    await db.grant_workspace(inv["workspace_id"], u.id, inv["role"])
    await db.respond_invitation(token, True)
    return {"ok": True, "user": u.to_dict()}


async def reject_invitation(db, token: str) -> dict | None:
    inv = await db.respond_invitation(token, False)
    if not inv:
        return None
    return {"ok": True}
