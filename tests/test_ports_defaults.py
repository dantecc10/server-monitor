"""Default port profile tests: scanning must be opt-in."""

from server_monitor.config import ports_for_profile


def test_none_profile_disables_all():
    ports = ports_for_profile("none")
    assert ports
    assert all(not p["enabled"] for p in ports)


def test_minimal_profile_only_core():
    ports = ports_for_profile("minimal")
    enabled = {p["number"] for p in ports if p["enabled"]}
    assert enabled == {22, 80, 443}


def test_all_profile_enables_all():
    ports = ports_for_profile("all")
    assert all(p["enabled"] for p in ports)
