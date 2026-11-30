"""Tests for multiplayer event rendering."""

from server_monitor.core.team_ws_client import format_event


def test_format_event():
    assert "typed: ls" in format_event({"type": "input", "session_id": "s1", "data": "ls"})
    assert "cursor" in format_event({"type": "cursor", "session_id": "s2", "data": "cd /"})
    assert "2 participant" in format_event({"type": "presence", "sessions": [{}, {}]})
