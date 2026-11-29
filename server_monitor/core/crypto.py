"""Optional secret encryption helpers."""

from __future__ import annotations

import os
import base64
import hashlib

try:
    from cryptography.fernet import Fernet
    HAS_CRYPTO = True
except Exception:
    HAS_CRYPTO = False


def _key_from_passphrase(passphrase: str) -> bytes:
    return base64.urlsafe_b64encode(hashlib.sha256(passphrase.encode()).digest())


def encrypt(text: str, passphrase: str) -> str:
    if not text:
        return ""
    if not HAS_CRYPTO:
        return text
    f = Fernet(_key_from_passphrase(passphrase))
    return f.encrypt(text.encode()).decode()


def decrypt(token: str, passphrase: str) -> str:
    if not token:
        return ""
    if not HAS_CRYPTO:
        return token
    try:
        f = Fernet(_key_from_passphrase(passphrase))
        return f.decrypt(token.encode()).decode()
    except Exception:
        return ""


def get_passphrase() -> str:
    return os.environ.get("SERVER_MONITOR_KEY", "")