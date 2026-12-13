import json
import os

import pytest

from chatserve import snapshot


def test_projection(tmp_path):
    path = tmp_path / "snapshot.json"
    now = "2024-11-01T19:11:00Z"
    earlier = "2024-11-01T16:00:00Z"
    hidden = "SECRET"
    path.write_text(json.dumps({"generated_at": now, "secrets": hidden, "servers": [
        {"display_name": "demo", "ip": "192.0.2.1", "status": "online", "uptime_seconds": "123",
         "alias": hidden, "hostname": hidden, "user": hidden, "note": hidden, "collected_at": now,
         "cpu": {"cores": 8, "usage_percent": float("inf"), "load1": True, "load5": hidden},
         "memory": {"total_bytes": 512, "used_percent": 0, "private": hidden},
         "disks": [{"mountpoint": "/", "filesystem": hidden, "used_percent": 24}],
         "gpus": [{"name": "GPU", "utilization_percent": 0, "temperature_c": -1, "id": hidden}]},
        {"status": "unreachable", "data_state": "last-good", "last_attempt_at": now,
         "last_success_at": earlier, "error": hidden, "cpu": {"cores": 2}},
        {"status": "error", "data_state": "fresh", "memory": {"total_bytes": 1}, "ip": hidden},
        {"status": hidden, "last_attempt_at": hidden, "data_state": hidden, "disks": hidden},
    ]}))
    response = snapshot.load_servers(path)
    assert hidden not in json.dumps(response, allow_nan=False)
    assert response["generated_at"] == now
    live, last, unavailable, unknown = response["servers"]
    assert live["uptime_seconds"] == 123
    assert live["last_success_at"] == now
    assert live["cpu"] == {"cores": 8}
    assert live["memory"] == {"total_bytes": 512, "used_percent": 0}
    assert live["disks"][0]["mountpoint"] == "/"
    assert live["gpus"] == [{"name": "GPU", "utilization_percent": 0}]
    assert last["status"] == "unreachable" and last["data_state"] == "last-good"
    assert last["last_success_at"] == earlier and last["last_attempt_at"] == now
    assert last["cpu"] == {"cores": 2}
    assert unavailable["memory"] == {} and unavailable["data_state"] == "unavailable"
    assert unknown["status"] == "unknown" and unknown["disks"] == []


@pytest.mark.parametrize("data", ["null", "[]", "{", '{"servers":{}}', '{"servers":[1]}'])
def test_invalid_input(data, tmp_path):
    path = tmp_path / "snapshot.json"
    path.write_text(data)
    with pytest.raises(ValueError):
        snapshot.load_servers(path)


def test_bounded_regular_file(tmp_path, monkeypatch):
    path = tmp_path / "snapshot.json"
    path.write_text('{"servers":[]}')
    monkeypatch.setattr(snapshot, "_MAX_BYTES", 2)
    with pytest.raises(ValueError, match="too large"):
        snapshot.load_servers(path)
    if hasattr(os, "O_NOFOLLOW"):
        link = tmp_path / "link"
        link.symlink_to(path)
        with pytest.raises(OSError):
            snapshot.load_servers(link)
