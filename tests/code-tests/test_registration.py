"""Registration only queries list and writes to an isolated controller."""
import fcntl
import json
import sqlite3
import stat
from contextlib import closing

import pytest

from chatserve import registration
from chatserve.fleet import Fleet, Refused
from chatserve.registration import discover, loads_unique, register


def test_decode_requires_unique_keys_at_every_level():
    assert loads_unique(b'{"id":1,"inner":{"id":2}}') == {"id": 1, "inner": {"id": 2}}
    for invalid in ['{"targets":{"a":{},"a":{}}}', '{"id":1,"id":2}', '[]', '{"x":NaN}', '[[[' * 999]:
        with pytest.raises(ValueError):
            loads_unique(invalid)


@pytest.fixture
def controller(tmp_path):
    registry = dict(
        nodes={n: dict(host=n, user="svc", port=22, key="private-ssh") for n in ("one", "two")},
        tasks={"legacy": dict(
            name="现有服务", default="one", actions=["logs"], note="原配置",
            targets={"one": {"node": "one", "id": "old"}},
            unavailable={"two": "尚未准备", "three": "离线"}, checkpoint="previous",
        )},
    )
    rows = dict(
        one=[dict(id="old", actions=["logs"]), dict(
            id="worker", name="推理", manager="systemd-user", state="stopped", gpus=[0],
            actions=["logs"], declared_actions=["start", "logs"], detail="private-detail",
            launcher="/private/path", env={"secret": "private-value"},
        )],
        two=[dict(id="worker", actions=["start", "logs"], state="stopped")],
    )

    def transport(directory, node, request):
        assert request == {"action": "list"}
        if node.host not in rows:
            raise Refused("private failure")
        return {"ok": True, "services": rows[node.host]}

    directory = tmp_path / "chatserve"
    directory.mkdir()
    path = directory / "nodes.json"
    path.write_text(json.dumps(registry))
    fleet = Fleet(directory, registry, transport)
    spec = dict(id="demo", name="演示", actions=["start", "logs"], default="primary", targets={
        "primary": dict(node="one", id="worker", priority=0, route="verified"),
        "backup": dict(node="two", id="worker"),
    })
    return fleet, path, rows, spec


def audit(fleet):
    with closing(sqlite3.connect(fleet.db)) as db:
        return db.execute("SELECT actor,task,action,host,outcome FROM audit").fetchall()


def test_discover_and_dry_run_never_write_or_leak(controller):
    fleet, path, rows, spec = controller
    before = {p.name: p.read_bytes() for p in path.parent.iterdir()}
    data = discover(fleet)
    assert data["errors"] == []
    assert data["entries"][0]["assigned"] == "legacy"
    assert data["entries"][1] == dict(node="one", id="worker", name="推理", manager="systemd-user",
                                      state="stopped", gpus=[0], actions=["start", "logs"], assigned="")
    assert "private" not in str(data)
    result = register(fleet, spec)
    assert result["ok"] and not result["applied"]
    assert result["targets"] == ["primary", "backup"]
    assert "demo" not in fleet.tasks
    assert before == {p.name: p.read_bytes() for p in path.parent.iterdir()}
    del rows["two"]
    data = discover(fleet)
    assert len(data["entries"]) == 2 and len(data["errors"]) == 1 and "private" not in str(data)
    with pytest.raises(Refused):
        register(fleet, spec)


def test_register_first_task_with_backup_and_audit(controller):
    fleet, path, _, spec = controller
    fleet.tasks.clear()
    original = json.dumps(fleet.registry).encode()
    path.write_bytes(original)
    fresh = Fleet.load(path.parent.parent)
    fresh.transport = fleet.transport
    assert fresh.tasks == {}
    result = register(fresh, spec, apply=True, actor="operator")
    assert result["applied"] and result["id"] == "demo"
    backup, = path.parent.glob("nodes.json.*.bak")
    assert backup.read_bytes() == original
    assert all(stat.S_IMODE(f.stat().st_mode) == 0o600 for f in [backup, path])
    assert audit(fleet) == [("operator", "demo", "register", "primary,backup", "accepted")]
    loaded = Fleet.load(path.parent.parent, read_only=True)
    assert loaded.nodes == fleet.nodes and loaded.current("demo") == "primary"
    assert loaded.tasks["demo"]["targets"] == {
        "primary": spec["targets"]["primary"],
        "backup": {"node": "two", "id": "worker", "priority": 50, "route": "unknown"},
    }
    with pytest.raises(Refused):
        register(loaded, spec, apply=True)
    with pytest.raises(Refused):
        register(fresh, spec, apply=True)
    assert fresh.refreshed().tasks == loaded.tasks
    assert len(audit(fleet)) == 1


def test_extension_only_adds_bindings(controller):
    fleet, path, _, _ = controller
    with closing(sqlite3.connect(fleet.db)) as db, db:
        db.execute("INSERT INTO placement VALUES ('legacy','one')")
    spec = dict(id="legacy", targets={"two": dict(node="two", id="worker", route="local")})
    with pytest.raises(Refused):
        register(fleet, spec)
    spec["extend"] = True
    for change in [dict(actions=["start"]), dict(default="two"), dict(name="new"), dict(note="x")]:
        with pytest.raises(Refused):
            register(fleet, {**spec, **change})
    register(fleet, spec, apply=True)
    task = json.loads(path.read_text())["tasks"]["legacy"]
    assert task["unavailable"] == {"three": "离线"}
    assert task["targets"].pop("two") == dict(node="two", id="worker", route="local", priority=50)
    assert task == {**fleet.tasks["legacy"], "unavailable": {"three": "离线"}}
    assert audit(fleet) == [("cli", "legacy", "extend", "two", "accepted")]


@pytest.mark.parametrize("old_host", ["retired", "backup", "primary"])
def test_reused_task_id_does_not_inherit_or_remove_an_old_placement(controller, old_host):
    fleet, path, _, spec = controller
    original = path.read_bytes()
    assert register(fleet, spec)["ok"]
    with closing(sqlite3.connect(fleet.db)) as db, db:
        db.execute("INSERT INTO placement VALUES ('demo', ?)", (old_host,))
    for apply in (False, True):
        with pytest.raises(Refused, match="旧部署"):
            register(fleet, spec, apply=apply)
    assert path.read_bytes() == original and not audit(fleet)
    with closing(sqlite3.connect(fleet.db)) as db:
        assert db.execute("SELECT host FROM placement WHERE task='demo'").fetchone() == (old_host,)


def test_running_service_must_be_the_new_default(controller):
    fleet, path, rows, spec = controller
    rows["one"][1]["state"] = "running"
    assert register(fleet, spec)["ok"]
    rows["two"][0]["state"] = "running"
    with pytest.raises(Refused):
        register(fleet, spec, apply=True)
    with pytest.raises(Refused):
        register(fleet, dict(id="legacy", extend=True, targets={"two": spec["targets"]["backup"]}), apply=True)
    assert not audit(fleet)
    rows["one"][1]["state"] = "stopped"
    with pytest.raises(Refused):
        register(fleet, spec)
    register(fleet, {**spec, "default": "backup"}, apply=True)
    assert Fleet.load(path.parent.parent, read_only=True).current("demo") == "backup"


@pytest.mark.parametrize("state", [None, "starting", "stopping", "unknown", "failed"])
def test_new_binding_requires_confirmed_state(controller, state):
    fleet, _, rows, spec = controller
    rows["one"][1]["state"] = state
    with pytest.raises(Refused):
        register(fleet, spec)
    rows["one"][1]["state"] = "stopped"
    rows["two"][0]["state"] = state
    with pytest.raises(Refused):
        register(fleet, spec)


@pytest.mark.parametrize("bad", [
    dict(id="../new"), dict(id="legacy"), dict(extend=True), dict(extend=1), dict(targets={}),
    dict(name=""), dict(name="x\n"), dict(note="token=private"), dict(note="https://example.org"),
    dict(command="private"), dict(env={}), dict(ssh_key="private"), dict(default="third"),
    dict(actions=["stop"]), dict(actions=[{}]), dict(actions=[]), dict(actions=["logs", "logs"]),
])
def test_unsafe_or_unauthorized_spec_is_rejected(controller, bad):
    fleet, path, _, spec = controller
    before = path.read_bytes()
    with pytest.raises(Refused) as exc:
        register(fleet, {**spec, **bad}, apply=True)
    assert "private" not in str(exc.value)
    assert not audit(fleet) and path.read_bytes() == before


@pytest.mark.parametrize("bad", [
    dict(id="old"), dict(id="missing"), dict(node="third"), dict(node="two"), dict(launcher="cmd"),
    dict(priority=-1), dict(priority=101), dict(priority=False), dict(priority="1"), dict(route="public"),
])
def test_bad_target_is_rejected(controller, bad):
    fleet, _, _, spec = controller
    spec["targets"]["primary"].update(bad)
    with pytest.raises(Refused):
        register(fleet, spec)


def test_old_adapter_and_conflicting_actions_fail_closed(controller):
    fleet, _, rows, spec = controller
    row = rows["one"][1]
    row.pop("declared_actions")
    with pytest.raises(Refused):
        register(fleet, spec)
    row["declared_actions"] = ["start"]
    with pytest.raises(Refused):
        register(fleet, spec)


def test_lock_read_only_and_external_change(controller):
    fleet, path, _, spec = controller
    readonly = Fleet.load(path.parent.parent, read_only=True)
    readonly.transport = fleet.transport
    with pytest.raises(Refused):
        register(readonly, spec, apply=True)
    with (fleet.directory / "operations.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with pytest.raises(Refused):
            register(fleet, spec, apply=True)
    path.write_text(json.dumps({**fleet.registry, "other": "change"}))
    with pytest.raises(Refused):
        register(fleet, spec, apply=True)
    assert "demo" not in json.loads(path.read_text())["tasks"] and not audit(fleet)


def test_symlink_is_not_followed(controller):
    fleet, path, _, spec = controller
    source = path.rename(path.parent / "other.json")
    original = source.read_bytes()
    path.symlink_to(source)
    with pytest.raises(Refused):
        register(fleet, spec, apply=True)
    assert source.read_bytes() == original and not audit(fleet)


def test_ambiguous_or_malformed_node_inventory_is_not_trusted(controller):
    fleet, _, rows, spec = controller
    rows["two"].append(dict(rows["two"][0]))
    with pytest.raises(Refused):
        register(fleet, spec)
    rows["two"] = [dict(id="worker", actions=["logs", "shell"])]
    assert discover(fleet)["errors"]
    with pytest.raises(Refused):
        register(fleet, spec)


def test_replace_failure_preserves_original_and_audits(controller, monkeypatch):
    fleet, path, _, spec = controller
    original = path.read_bytes()

    def fail(stage, target):
        assert stage.parent == path.parent and target == path
        assert stat.S_IMODE(stage.stat().st_mode) == 0o600
        raise OSError("private failure")

    monkeypatch.setattr(registration.os, "replace", fail)
    with pytest.raises(Refused) as exc:
        register(fleet, spec, apply=True)
    assert "private" not in str(exc.value)
    assert path.read_bytes() == original and not list(path.parent.glob("*.tmp"))
    assert audit(fleet)[0][-1] == "unconfirmed"
