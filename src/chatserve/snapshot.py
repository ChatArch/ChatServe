"""Read ChatGlance's published snapshot without running collectors or exposing raw probes."""
from __future__ import annotations

from datetime import datetime
import ipaddress
import json
import math
import os
from pathlib import Path
import re
import stat

_MAX_BYTES = 8 * 1024 * 1024
_CPU = ("cores", "load1", "load5", "load15", "usage_percent")
_MEMORY = ("total_bytes", "available_bytes", "used_percent", "swap_total_bytes", "swap_used_bytes")
_DISK = ("size_bytes", "used_bytes", "available_bytes", "used_percent")
_GPU = ("memory_total_mib", "memory_used_mib", "temperature_c", "utilization_percent")
_BLOCK_LABELS = ("name", "type", "mountpoint", "fstype", "model", "tran", "rotational", "removable")
_DRIVE_LABELS = ("device", "drive_type", "size", "power_on", "logical_volume", "mountpoints")


def _text(value: object) -> str:
    if isinstance(value, str) and value.isprintable() and len(value) <= 256:
        return value
    return ""


def _timestamp(value: object) -> str | None:
    stamp = _text(value)
    try:
        datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        return None
    return stamp


def _metrics(row: object, fields: tuple[str, ...]) -> dict:
    if not isinstance(row, dict):
        return {}
    result = {}
    for key in fields:
        value = row.get(key)
        if type(value) in (int, float) and 0 <= value <= 2**63 and math.isfinite(value):
            result[key] = value
    return result


def _device_label(name: str, value: object) -> str:
    text = _text(value)
    if name in ("removable", "rotational"):
        return text if text in ("0", "1") else ""
    if name in ("filesystem", "device"):
        # A mount source may include credentials or a persistent disk serial.
        # Keep ordinary block devices and plain network exports only.
        if re.fullmatch(r"/dev/(?:(?:mapper|md)/)?[\w.+-]+", text):
            return text
        if name == "filesystem" and re.fullmatch(r"(?:[\w.-]+|\[[0-9A-Fa-f:]+\]):/(?!/)[\w./+-]*", text):
            return text
        return ""
    return text


def _devices(row: dict, key: str, fields: tuple[str, ...], labels: tuple[str, ...]) -> list:
    items = row.get(key)
    if not isinstance(items, list):
        return []
    return [
        {**_metrics(item, fields), **{name: _device_label(name, item.get(name)) for name in labels}}
        for item in items if isinstance(item, dict)
    ]


def _project(row: dict) -> dict:
    status = row.get("status")
    if status not in ("online", "unreachable", "error"):
        status = "unknown"
    attempt = _timestamp(row.get("last_attempt_at") or row.get("collected_at"))
    success = _timestamp(row.get("last_success_at"))
    if status == "online":
        state = "fresh"
        success = success or attempt
    elif row.get("data_state") == "last-good" and success:
        state = "last-good"
    else:
        state = "unavailable"
    hardware = row if state != "unavailable" else {}
    # Accept uname -srmo, never the uname -a fallback containing the hostname.
    kernel = _text(hardware.get("kernel"))
    if not re.fullmatch(r"Linux [0-9][\w.+-]* [\w.-]+ (?:GNU/)?Linux", kernel):
        kernel = ""
    up = hardware.get("uptime_seconds")
    if isinstance(up, str) and up.isdecimal() and len(up) <= 12:
        up = int(up)
    try:
        ip = str(ipaddress.ip_address(_text(row.get("ip")).split("%", 1)[0]))
    except ValueError:
        ip = ""
    return {
        "display_name": _text(row.get("display_name")) or "—",
        "status": status, "data_state": state, "ip": ip,
        "last_attempt_at": attempt, "last_success_at": success,
        "last_reboot": _timestamp(hardware.get("last_reboot")),
        "kernel": kernel,
        "uptime_seconds": up if type(up) is int and 0 <= up < 10**12 else None,
        "cpu": _metrics(hardware.get("cpu"), _CPU),
        "memory": _metrics(hardware.get("memory"), _MEMORY),
        "disks": _devices(hardware, "disks", _DISK, ("mountpoint", "filesystem", "type")),
        "devices": _devices(hardware, "devices", ("size_bytes",), _BLOCK_LABELS),
        "getdevices": _devices(hardware, "getdevices", (), _DRIVE_LABELS),
        "gpus": _devices(hardware, "gpus", _GPU, ("name",)),
    }


def load_servers(path: Path) -> dict:
    """Return display-only data from a configured local file. Never use this for control."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError("Expected a regular snapshot file")
        data = stream.read(_MAX_BYTES + 1)
    if len(data) > _MAX_BYTES:
        raise ValueError("Snapshot too large")
    try:
        source = json.loads(data)
    except RecursionError:
        raise ValueError("Invalid snapshot") from None
    if not isinstance(source, dict) or not isinstance(source.get("servers"), list):
        raise ValueError("Invalid snapshot format")
    if not all(isinstance(row, dict) for row in source["servers"]):
        raise ValueError("Invalid server record")
    return {
        "generated_at": _timestamp(source.get("generated_at")),
        "servers": [_project(row) for row in source["servers"]],
    }
