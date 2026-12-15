"""Node preflight tests never launch a service, run a registered binary or probe a real GPU."""
import json
from types import SimpleNamespace
from uuid import uuid4

import pytest

from chatserve import node


@pytest.fixture
def unit():
    return dict(id="job", name="Job", manager="systemd-user", unit="job.service",
                actions=["start", "stop", "restart", "logs"])


def registry(tmp_path, unit):
    path = tmp_path / "services.json"
    path.write_text(json.dumps({"services": [unit]}))
    return path


def checks(row):
    return {c["key"]: c["ok"] for c in row["checks"]}


@pytest.mark.parametrize("invalid", [
    None, [], {"script": "anything"}, {"executables": "/bin/false"},
    {"files": [7]}, {"directories": ["relative"]}, {"files": ["/private/../file"]},
    {"files": ["/a\x00b"]}, {"files": ["/" + "a" * 4095]}, {"files": ["/a"] * 129},
    {"min_gpu_memory_mib": True}, {"min_gpu_memory_mib": 0}, {"min_gpu_memory_mib": -1},
    {"min_gpu_memory_mib": 1.5}, {"min_gpu_memory_mib": 2**31},
])
def test_only_bounded_local_requirements(tmp_path, unit, invalid):
    with pytest.raises(node.Refused):
        node.load_registry(registry(tmp_path, dict(unit, gpus=[0], requirements=invalid)))


def test_capacity_needs_registered_cards_and_cannot_be_supplied_by_client(tmp_path, unit):
    unit["requirements"] = {"min_gpu_memory_mib": 8192}
    path = registry(tmp_path, unit)
    with pytest.raises(node.Refused):
        node.load_registry(path)
    with pytest.raises(node.Refused, match="请求格式"):
        node.dispatch({"action": "list", "requirements": {}}, path)


def test_optional_requirements_and_port_conflict(tmp_path, unit, monkeypatch):
    monkeypatch.setattr(node, "systemd", lambda _: ("stopped", {}))
    monkeypatch.setattr(node, "listener", lambda _: "")
    unit["port"] = 8012
    path = registry(tmp_path, unit)
    row, = node.dispatch({"action": "list"}, path)["services"]
    assert row["can_start"] and checks(row) == {"service": True, "port": True}
    assert row["declared_actions"] == row["actions"] == sorted(unit["actions"])
    assert "gpu_free_mib" not in row
    monkeypatch.setattr(node, "listener", lambda _: "pid=99")
    row, = node.dispatch({"action": "list"}, path)["services"]
    assert not row["can_start"] and not checks(row)["port"] and row["actions"] == ["logs"]


@pytest.mark.parametrize("key", ["executables", "files", "directories"])
def test_runtime_prerequisites_rechecked_on_start_and_restart(tmp_path, unit, monkeypatch, key):
    secret = tmp_path / "not-disclosed"
    if key == "directories":
        secret.mkdir()
    else:
        secret.write_text("private text")
        secret.chmod(0o700)
    unit["requirements"] = {key: [str(secret)]}
    path = registry(tmp_path, unit)
    monkeypatch.setattr(node, "run", lambda *_: pytest.fail("unexpected execution"))
    monkeypatch.setattr(node, "inspect", lambda _: ("stopped", {}))
    row, = node.dispatch({"action": "list"}, path)["services"]
    assert row["can_start"] and checks(row)["runtime"] and "not-disclosed" not in json.dumps(row)
    if key == "executables":
        secret.chmod(0o600)
    else:
        secret.rename(tmp_path / "moved")
    request = dict(action="start", id="job", request_id=str(uuid4()))
    with pytest.raises(node.Refused) as exc:
        node.dispatch(request, path)
    assert "not-disclosed" not in str(exc.value)
    row, = node.dispatch({"action": "list"}, path)["services"]
    assert not row["can_start"] and not checks(row)["runtime"]
    assert row["actions"] == ["logs", "stop"] and row["declared_actions"] == sorted(unit["actions"])
    assert "not-disclosed" not in json.dumps(row)

    monkeypatch.setattr(node, "inspect", lambda _: ("running", {}))
    stopped = []
    monkeypatch.setattr(node, "stop", lambda *args: stopped.append(args))
    with pytest.raises(node.Refused):
        node.change(unit, "restart")
    assert not stopped
    assert node.change(unit, "stop") == "已确认停止" and len(stopped) == 1


def test_runtime_rechecked_after_restart_stop(tmp_path, unit, monkeypatch):
    required = tmp_path / "resource"
    required.touch()
    unit["requirements"] = {"files": [str(required)]}
    monkeypatch.setattr(node, "inspect", lambda _: ("running" if required.exists() else "stopped", {}))
    monkeypatch.setattr(node, "stop", lambda *_: required.rename(tmp_path / "moved"))
    monkeypatch.setattr(node, "run", lambda *_: pytest.fail("started without prerequisite"))
    with pytest.raises(node.Refused, match="重新启动未确认"):
        node.change(unit, "restart")


def test_gpu_capacity_and_free_memory_are_per_card(tmp_path, unit, monkeypatch):
    unit.update(gpus=[0, 2], requirements={"min_gpu_memory_mib": 16384})
    path = registry(tmp_path, unit)
    monkeypatch.setattr(node, "inspect", lambda _: ("stopped", {}))
    samples = {"--query-gpu=index,uuid,memory.used,memory.total,memory.free":
               "0,GPU-a,100,16384,16100\n2,GPU-b,0,24576,24400",
               "--query-compute-apps=gpu_uuid,pid": ""}

    def run(command, query, fmt):
        assert command == "nvidia-smi" and fmt == "--format=csv,noheader,nounits"
        return SimpleNamespace(stdout=samples[query])

    monkeypatch.setattr(node, "run", run)
    row, = node.dispatch({"action": "list"}, path)["services"]
    assert row["can_start"] and checks(row)["gpu"] and row["gpu_free_mib"] == 16100
    samples[next(iter(samples))] = "0,GPU-a,100,16384,16100\n2,GPU-b,0,16383,16383"
    row, = node.dispatch({"action": "list"}, path)["services"]
    assert not row["can_start"] and not checks(row)["gpu"]
    assert "GPU 2 总显存不足" in row["detail"] and "start" not in row["actions"]
    with pytest.raises(node.Refused, match="总显存不足"):
        node.change(unit, "start")
    monkeypatch.setattr(node, "inspect", lambda _: ("running", {}))
    monkeypatch.setattr(node, "stop", lambda *_: pytest.fail("stopped without capacity"))
    with pytest.raises(node.Refused, match="总显存不足"):
        node.change(unit, "restart")


@pytest.mark.parametrize("stats", [
    {}, {0: (0, [], None, None)}, {0: (0, [1000], 8192, 8192)}, {0: (257, [], 8192, 7900)},
])
def test_unconfirmed_capacity_or_contention_never_allows_launch(unit, monkeypatch, stats):
    unit.update(gpus=[0], requirements={"min_gpu_memory_mib": 4096})
    monkeypatch.setattr(node, "inspect", lambda _: ("stopped", {}))
    row = node.describe(unit, stats)
    assert not row["can_start"] and not checks(row)["gpu"]
    if not stats or stats[0][3] is None:
        assert "gpu_free_mib" not in row


def test_running_gpu_ownership_preserves_stop_action(unit, monkeypatch):
    unit["gpus"] = [1]
    monkeypatch.setattr(node, "inspect", lambda _: ("running", {"MainPID": "42"}))
    monkeypatch.setattr(node, "belongs", lambda owner, pid: str(pid) == owner["MainPID"])
    row = node.describe(unit, {1: (1200, [42], 8192, 6800)})
    assert checks(row)["gpu"] and "restart" in row["actions"]
    row = node.describe(unit, {1: (1200, [42, 43], 8192, 6800)})
    assert not checks(row)["gpu"] and row["actions"] == ["logs", "stop"]
