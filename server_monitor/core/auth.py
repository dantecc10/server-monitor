"""Offline-first local accounts and role helpers (no external services)."""

from __future__ import annotations

import hashlib
import hmac
import os

ROLES = ("owner", "admin", "viewer")


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 120000)
    return f"pbkdf2_sha256${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, salt_hex, digest_hex = stored.split("$")
        expected = hash_password(password, bytes.fromhex(salt_hex)).split("$")[2]
        return hmac.compare_digest(expected, digest_hex)
    except Exception:
        return False


def can(role: str, action: str) -> bool:
    if action in ("view",):
        return role in ROLES
    if action in ("edit", "terminal", "snippets", "share", "manage_workspaces"):
        return role in ("owner", "admin")
    if action in ("manage_users", "manage_workspaces", "delete"):
        return role == "owner"
    return False
