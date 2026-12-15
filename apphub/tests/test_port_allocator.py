from src.services import port_allocator


def test_suggest_ports_honors_protocol_and_exclusions(monkeypatch):
    monkeypatch.setattr(port_allocator, "read_port_range", lambda: (9001, 9003))
    monkeypatch.setattr(port_allocator, "_container_port_sources", lambda: {(9001, "tcp"): "container"})
    monkeypatch.setattr(port_allocator, "_installing_port_sources", lambda: {})

    results = port_allocator.suggest_ports(["media", "web", "extra"], [["udp"], ["tcp"], ["tcp"]], [9002])

    assert [result["port"] for result in results] == [9001, 9003, None]


def test_check_ports_accepts_legacy_install_claims(monkeypatch):
    monkeypatch.setattr(port_allocator, "_container_port_sources", lambda: {(9001, "tcp"): "container"})
    monkeypatch.setattr(port_allocator, "list_install_tasks_readonly", lambda _: [("app", {"reserved_ports": {9002}})])

    assert [result["available"] for result in port_allocator.check_ports([9001, 9002])] == [False, False]
    assert [result["available"] for result in port_allocator.check_ports([9001, 9002], "udp")] == [True, False]


def test_same_port_can_be_suggested_for_two_protocols(monkeypatch):
    monkeypatch.setattr(port_allocator, "read_port_range", lambda: (5140, 5140))
    monkeypatch.setattr(port_allocator, "_container_port_sources", lambda: {})
    monkeypatch.setattr(port_allocator, "list_install_tasks_readonly", lambda _: [])
    results = port_allocator.suggest_ports(["tcp", "udp", "duplicate"], [["tcp"], ["udp"], ["tcp"]])
    assert [item["port"] for item in results] == [5140, 5140, None]

    monkeypatch.setattr(port_allocator, "list_install_tasks_readonly", lambda _: [("app", {"reserved_ports": {"5140/tcp"}})])
    assert not port_allocator.check_ports([5140], "tcp")[0]["available"]
    assert port_allocator.check_ports([5140], "udp")[0]["available"]