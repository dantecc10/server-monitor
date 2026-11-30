"""HTTP client for encrypted workspace sync API."""

from __future__ import annotations

import httpx


class SyncClient:
    def __init__(self, base_url: str = "http://127.0.0.1:8765", token: str = "", timeout: float = 10.0):
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.timeout = timeout

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"} if self.token else {}

    async def export_workspace(self, wid: str, passphrase: str) -> str:
        async with httpx.AsyncClient(timeout=self.timeout) as c:
            r = await c.get(f"{self.base_url}/api/workspaces/{wid}/export",
                            params={"passphrase": passphrase}, headers=self._headers())
            r.raise_for_status()
            return r.json()["token"]

    async def import_workspace(self, token: str, passphrase: str) -> dict:
        async with httpx.AsyncClient(timeout=self.timeout) as c:
            r = await c.post(f"{self.base_url}/api/workspaces/import",
                             json={"token": token, "passphrase": passphrase}, headers=self._headers())
            r.raise_for_status()
            return r.json()
