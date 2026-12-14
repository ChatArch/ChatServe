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


@pytest.mark.parametrize("status", ["online", "unreachable"])
def test_storage_includes_unmounted_drives_and_mounted_filesystems(tmp_path, status):
    stamp = "2026-01-01T12:34:56+08:00"
    path = tmp_path / "snapshot.json"
    path.write_text(json.dumps({"servers": [{
        "status": status, "last_success_at": stamp,
        "data_state": "fresh" if status == "online" else "last-good",
        "last_reboot": stamp, "kernel": "Linux 6.8.0-1-generic x86_64 GNU/Linux",
        "disks": [
            {"filesystem": "/dev/mapper/vg0-root", "mountpoint": "/", "type": "ext4",
             "size_bytes": 4096, "used_bytes": 0, "available_bytes": 4096, "used_percent": 0},
            {"filesystem": "storage.example:/pool/models", "mountpoint": "/models", "type": "nfs4"},
        ],
        "devices": [
            {"name": "nvme0n1", "type": "disk", "model": "Demo SSD", "tran": "nvme",
             "size_bytes": 2000000000000, "rotational": "0", "removable": "0", "serial": "PRIVATE"},
            {"name": "nvme0n1p1", "type": "part", "fstype": "LVM2_member", "uuid": "PRIVATE"},
            {"name": "vg0-root", "type": "lvm", "mountpoint": "/", "fstype": "ext4"},
            {"name": "sda", "type": "disk", "rotational": "1", "size_bytes": 8000000000000},
        ],
        "getdevices": [
            {"device": "/dev/nvme0n1", "drive_type": "固态", "size": "1.8T",
             "power_on": "9000 h (1.03 年)", "logical_volume": "vg0-root", "mountpoints": "/",
             "raw": "PRIVATE"},
            {"device": "/dev/sda", "drive_type": "机械", "size": "", "power_on": "—",
             "logical_volume": "None", "mountpoints": "None"},
        ]
    }]}))
    row, = snapshot.load_servers(path)["servers"]
    assert "PRIVATE" not in json.dumps(row)
    assert row["last_reboot"] == stamp
    assert row["kernel"] == "Linux 6.8.0-1-generic x86_64 GNU/Linux"
    assert row["disks"][0]["filesystem"] == "/dev/mapper/vg0-root"
    assert row["disks"][0]["used_bytes"] == 0
    assert row["disks"][1]["filesystem"] == "storage.example:/pool/models"
    assert [d["name"] for d in row["devices"]] == ["nvme0n1", "nvme0n1p1", "vg0-root", "sda"]
    first, partition, volume, unmounted = row["devices"]
    assert first["model"] == "Demo SSD" and first["tran"] == "nvme"
    assert first["removable"] == first["rotational"] == "0"
    assert partition["fstype"] == "LVM2_member" and volume["mountpoint"] == "/"
    assert unmounted["size_bytes"] == 8000000000000 and not unmounted["mountpoint"]
    assert row["getdevices"][0] == {
        "device": "/dev/nvme0n1", "drive_type": "固态", "size": "1.8T",
        "power_on": "9000 h (1.03 年)", "logical_volume": "vg0-root", "mountpoints": "/",
    }
    assert row["getdevices"][1]["size"] == ""


def test_storage_excludes_unsafe_sources_and_unconfirmed_history(tmp_path):
    path = tmp_path / "snapshot.json"
    unsafe = {
        "kernel": "Linux PRIVATE 6.0 (uname -a output)",
        "disks": [{"filesystem": x} for x in [
            "//user:PRIVATE@host/share", "user@host:/PRIVATE", "/dev/disk/by-id/PRIVATE",
            "server:/path?token=PRIVATE", "https://host/PRIVATE", "/dev/sda\nPRIVATE",
        ]],
        "devices": [None, {"name": "sda", "model": ["PRIVATE"], "size_bytes": -1,
                           "removable": "PRIVATE", "rotational": "PRIVATE"}],
        "getdevices": [{"device": "/dev/disk/by-id/PRIVATE", "power_on": "PRIVATE" * 50}],
    }
    path.write_text(json.dumps({"servers": [
        dict(unsafe, status="online"),
        dict(unsafe, status="unreachable", data_state="last-good"),
        {"status": "online", "devices": "PRIVATE", "getdevices": {"device": "/dev/sda"}},
    ]}))
    result = snapshot.load_servers(path)
    assert "PRIVATE" not in json.dumps(result)
    online, unavailable, malformed = result["servers"]
    assert "size_bytes" not in online["devices"][0]
    assert unavailable["data_state"] == "unavailable"
    assert unavailable["devices"] == unavailable["getdevices"] == unavailable["disks"] == []
    assert malformed["devices"] == malformed["getdevices"] == []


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
