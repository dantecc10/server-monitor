"""WebSocket client for multiplayer Team sessions (open-source websocket-client)."""

from __future__ import annotations

import json
import threading
import time

import websocket


def parse_cursor_event(event: dict) -> dict | None:
    """Normalize a cursor event into {session, user, row, col, server_id}."""
    if event.get("type") != "cursor":
        return None
    try:
        return {
            "session": event.get("session_id", ""),
            "user": event.get("user", "guest"),
            "row": max(0, int(event.get("row", 0))),
            "col": max(0, int(event.get("col", 0))),
            "server_id": event.get("server_id", ""),
        }
    except Exception:
        return None


def format_event(event: dict) -> str:
    """Render a multiplayer event as a short human-readable line."""
    kind = event.get("type", "?")
    sid = event.get("session_id", event.get("from", "?"))
    if kind == "input":
        return f"[{sid}] typed: {event.get('data', '')}"
    if kind == "cursor":
        return f"[{sid}] cursor: {event.get('data', '')}"
    if kind == "presence":
        sessions = event.get("sessions", [])
        return f"[presence] {len(sessions)} participant(s)"
    return f"[{sid}] {kind}"


class TeamWSClient:
    def __init__(self, url: str, on_event, on_status=None):
        self.url = url
        self.on_event = on_event
        self.on_status = on_status
        self._ws = None
        self._running = False
        self._thread = None

    def start(self):
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self):
        self._running = False
        try:
            if self._ws:
                self._ws.close()
        except Exception:
            pass

    def send(self, payload: dict):
        if not self._ws:
            return
        try:
            self._ws.send(json.dumps(payload))
        except Exception:
            pass

    def _run(self):
        while self._running:
            try:
                self._ws = websocket.create_connection(self.url, timeout=5)
                if self.on_status:
                    self.on_status("connected")
                while self._running:
                    raw = self._ws.recv()
                    if not raw:
                        break
                    event = json.loads(raw)
                    if self.on_event:
                        self.on_event(event)
            except Exception as e:
                if self.on_status:
                    self.on_status(f"error: {e}")
            finally:
                try:
                    if self._ws:
                        self._ws.close()
                except Exception:
                    pass
                self._ws = None
            if self._running:
                time.sleep(2)
