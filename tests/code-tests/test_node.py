"""Node operations only use mocked service executors or local test files."""
import json
import subprocess
import sys
import uuid
from types import SimpleNamespace

import pytest

from chatserve import node


@pytest.fixture
def unit():
    return {"id": "sample", "name": "Sample", "unit": "sample.service",
            "manager": "systemd-user", "actions": ["start", "stop", "restart", "logs"]}


@pytest.fixture
def path(tmp_path, unit):
    p = tmp_path / "services.json"
    p.write_text(json.dumps({"services": [unit]}))
    return p


def proc(text="", code=0):
    return SimpleNamespace(stdout=text, returncode=code)


def systemd(state):
    active, sub, pid = {"running": ("active", "running", 2020),
                        "stopped": ("inactive", "dead", 0)}[state]
    return proc(f"Id=sample.service\nLoadState=loaded\nActiveState={active}\nSubState={sub}\n"
                f"MainPID={pid}\nControlGroup=/user.slice/sample.service\n")


def test_single_request_cli(path):
    proc = subprocess.run([sys.executable, "-I", str(node.__file__), "--registry", str(path)],
                          input='{"action":"start","id":"bad"}\n', capture_output=True, text=True)
    assert json.loads(proc.stdout)["ok"] is False
    assert not proc.stderr


def test_client_cannot_choose_commands(path, monkeypatch):
    monkeypatch.setattr(node, "run", lambda *a: pytest.fail("executed"))
    for data in ({"action": "start", "id": "sample", "unit": "arbitrary.service"},
                 {"action": "logs", "id": "sample", "path": "/etc/passwd"},
                 {"action": "logs", "id": "../sample"}, {"action": "shell"}):
        with pytest.raises(node.Refused):
            node.dispatch(data, path)


def test_logs_only_by_default_and_invalid_registration(unit, path, monkeypatch):
    monkeypatch.setattr(node, "run", lambda *a: pytest.fail("executed"))
    unit["actions"] = ["logs"]
    path.write_text(json.dumps({"services": [unit]}))
    with pytest.raises(node.Refused):
        node.dispatch({"action": "restart", "id": "sample"}, path)
    for invalid in ["--all", "*.service", "example.timer", "../sample.service"]:
        path.write_text(json.dumps({"services": [dict(unit, unit=invalid)]}))
        with pytest.raises(node.Refused):
            node.load_registry(path)


def test_gpu_contention_blocks_launch(unit, monkeypatch):
    states = [systemd("stopped"), systemd("stopped"), proc("0, GPU-x, 1024"), proc("GPU-x, 102")]
    unit["gpus"] = [0]
    commands = []

    def run(*args):
        commands.append(args)
        return states.pop(0)

    monkeypatch.setattr(node, "run", run)
    with pytest.raises(node.Refused, match="GPU 0"):
        node.change(unit, "start")
    assert not states
    assert all("start" not in command for command in commands)


def test_failed_gpu_probe_surfaces_in_status(path, unit, monkeypatch):
    path.write_text(json.dumps({"services": [dict(unit, gpus=[0])]}))
    monkeypatch.setattr(node, "run", lambda *args: systemd("stopped"))
    row, = node.dispatch({"action": "list"}, path)["services"]
    assert row["state"] == "stopped"
    assert not row["can_start"] and "start" not in row["actions"]
    assert "GPU 0" in row["detail"]


def test_read_and_restart_with_replay_protection(path, monkeypatch):
    changes = []
    current = ["running"]

    def run(*args):
        assert args[:2] == ("systemctl", "--user")
        assert args[-1] == "sample.service"
        if "show" in args:
            return systemd(current[0])
        changes.append(args[-2])
        current[0] = {"stop": "stopped", "start": "running"}[args[-2]]
        return proc()

    monkeypatch.setattr(node, "run", run)
    monkeypatch.setattr(node.time, "sleep", lambda _: None)
    request = {"action": "restart", "id": "sample", "request_id": str(uuid.uuid4())}
    assert node.dispatch({"action": "list"}, path)["services"][0]["state"] == "running"
    assert node.dispatch(request, path)["ok"]
    with pytest.raises(node.Refused, match="已处理"):
        node.dispatch(request, path)
    assert changes == ["stop", "start"]


@pytest.mark.parametrize("busy,missing,wrong", [(True, False, False), (False, True, False),
                                               (False, False, True), (False, False, False)])
def test_vllm_requests_and_identity(monkeypatch, busy, missing, wrong):
    model = "other" if wrong else "example"
    text = f'vllm:num_requests_running{{engine="0",model_name="{model}"}} {float(busy)}\n'
    if not missing:
        text += f'vllm:num_requests_waiting{{model_name="{model}"}} 0\n'
    monkeypatch.setattr(node, "http_get", lambda *_: text)
    monkeypatch.setattr(node, "run", lambda *_: proc())
    item = {"probe": "vllm", "port": 8080, "model": "example"}
    if busy or missing or wrong:
        with pytest.raises(node.Refused):
            node.ensure_idle(item)
    else:
        node.ensure_idle(item)


def test_voice_busy_or_active_connections(monkeypatch):
    item = {"probe": "voice", "port": 8090, "provider": "voice"}
    info = dict(provider="voice", status="ready", busy=True)
    monkeypatch.setattr(node, "http_get", lambda *_: json.dumps(info))
    with pytest.raises(node.Refused, match="语音请求"):
        node.ensure_idle(item)
    del info["busy"]
    monkeypatch.setattr(node, "run", lambda *_: proc("estab"))
    with pytest.raises(node.Refused, match="仍有连接"):
        node.ensure_idle(item)


def test_changed_owner_or_extra_pane_blocks_interrupt(monkeypatch):
    item = dict(session="sample", pane_command="expected")
    text = "sample\t%3\t123\tother\n"
    monkeypatch.setattr(node, "run", lambda *a, **k: proc(text))
    with pytest.raises(node.Refused, match="脚本不匹配"):
        node.pane(item)
    text = "sample\t%3\t123\texpected\n" * 2
    with pytest.raises(node.Refused, match="额外"):
        node.pane(item)
    text = 'sample\t%3\t123\t"expected"\n'
    assert node.pane(item) == ("%3", 123)


def test_tmux_normal_stop_targets_only_owned_pane(monkeypatch):
    item = dict(manager="tmux", session="sample", port=9090,
                pane_command="expected", cleanup="/example/cleanup")
    calls = []

    def run(*args, **kwargs):
        calls.append(args)
        if "list-panes" in args:
            if any("send-keys" in call for call in calls):
                return proc(code=1)
            return proc("sample\t%3\t123\texpected\n")
        return proc()

    monkeypatch.setattr(node, "run", run)
    monkeypatch.setattr(node, "belongs", lambda *args: True)
    monkeypatch.setattr(node, "listener", lambda _: "pid=123" if len(calls) < 2 else "")
    monkeypatch.setattr(node.time, "sleep", lambda _: None)
    node.stop(item, ("%3", 123))
    assert ("tmux", "send-keys", "-t", "%3", "C-c") in calls
    assert calls[-1] == ("/bin/bash", "/example/cleanup", "9090")


def test_recheck_before_stop(monkeypatch):
    monkeypatch.setattr(node, "inspect", lambda _: ("running", ("%4", 124)))
    monkeypatch.setattr(node, "run", lambda *a: pytest.fail("signalled a different process"))
    with pytest.raises(node.Refused, match="进程已变化"):
        node.stop({"manager": "tmux"}, ("%3", 123))


def test_running_requires_owned_port_and_model_health(unit, monkeypatch):
    unit.update(port=8000, probe="voice", provider="demo")
    monkeypatch.setattr(node, "systemd", lambda _: ("running", {"MainPID": "2345"}))
    monkeypatch.setattr(node, "belongs", lambda owner, pid: pid == 2345)
    monkeypatch.setattr(node, "http_get", lambda *_: '{"provider":"demo","status":"ready"}')
    for address, state in [("", "starting"), ("pid=3456", "unknown"), ("pid=2345", "running"),
                           ("pid=2345\nunidentified", "unknown")]:
        monkeypatch.setattr(node, "listener", lambda _: address)
        assert node.describe(unit, {})["state"] == state
    monkeypatch.setattr(node, "listener", lambda _: "pid=2345")
    monkeypatch.setattr(node, "http_get", lambda *_: '{"provider":"demo","status":"loading"}')
    result = node.describe(unit, {})
    assert result["state"] == "unknown" and result["actions"] == ["logs"]
    monkeypatch.setattr(node, "http_get", lambda *_: '{"provider":"wrong","status":"ready"}')
    assert node.describe(unit, {})["state"] == "unknown"


def test_vllm_busy_is_running_but_never_safe_to_stop(unit, monkeypatch):
    unit.update(port=8900, probe="vllm", model="model")
    monkeypatch.setattr(node, "systemd", lambda _: ("running", {"MainPID": "111"}))
    monkeypatch.setattr(node, "belongs", lambda owner, pid: True)
    monkeypatch.setattr(node, "listener", lambda _: "pid=111")
    calls = []

    def http_get(port, path):
        calls.append(path)
        return ('vllm:num_requests_running{model_name="model"} 1.0\n'
                'vllm:num_requests_waiting{model_name="model"} 0.0')

    monkeypatch.setattr(node, "http_get", http_get)
    assert node.describe(unit, {})["state"] == "running" and calls == ["/health", "/metrics"]
    with pytest.raises(node.Refused, match="运行或排队"):
        node.change(unit, "stop")


def test_logs_bounded_and_redacted(tmp_path):
    path = tmp_path / "model.log"
    private = ["Bearer sample-value", "Authorization: x", "input_text=private",
               "prompt: private", '{"text":"speech"}', "api-key=private"]
    path.write_text("earliest\n"+"status ok\n"*120+"\n".join(private)+"\n192.0.2.3 /v1?password=private")
    logs = node.logs({"manager": "tmux", "log": str(path)})
    assert len(logs.splitlines()) == 100
    assert all(s not in logs for s in private) and "earliest" not in logs and "private" not in logs
    assert "status ok" in logs


def test_pending_unit_sharing_a_gpu_blocks_start_before_memory_is_allocated(path, unit, monkeypatch):
    unit["gpus"] = [0]
    peer = dict(unit, id="peer", unit="peer.service")
    path.write_text(json.dumps({"services": [unit, peer]}))
    monkeypatch.setattr(node, "gpu_usage", lambda: {0: (1, [], 10000, 9999)})
    monkeypatch.setattr(node, "systemd", lambda s: ("starting" if s["id"] == "peer" else "stopped", {}))
    row, _ = node.dispatch({"action": "list"}, path)["services"]
    assert not row["can_start"] and "start" not in row["actions"]
    assert any(c["key"] == "peer" for c in row["checks"])
    monkeypatch.setattr(node, "change", lambda *a: pytest.fail("two starts on one GPU"))
    for action in ("start", "restart"):
        with pytest.raises(node.Refused, match="同卡"):
            node.dispatch({"action": action, "id": "sample", "request_id": str(uuid.uuid4())}, path)
    assert node.gpu_block(unit, {0: (0, [], 1000, 0)})
