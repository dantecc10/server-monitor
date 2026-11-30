"""Tests for multiplayer event rendering."""

from server_monitor.core.team_ws_client import format_event, parse_cursor_event


def test_format_event():
    assert "typed: ls" in format_event({"type": "input", "session_id": "s1", "data": "ls"})
    assert "cursor" in format_event({"type": "cursor", "session_id": "s2", "data": "cd /"})
    assert "2 participant" in format_event({"type": "presence", "sessions": [{}, {}]})


def test_parse_cursor_event():
    cur = parse_cursor_event({"type": "cursor", "session_id": "s1", "user": "alice",
                              "row": 3, "col": 12, "server_id": "srv1"})
    assert cur["user"] == "alice" and cur["row"] == 3 and cur["col"] == 12
    assert parse_cursor_event({"type": "input"}) is None
