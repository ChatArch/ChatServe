import json
from uuid import uuid4

import pytest

from chatserve.fleet import Fleet, Refused


@pytest.fixture
def deployment(tmp_path):
    rows = {k: dict(id="job", state="stopped", gpus=[1], actions=["start"], can_start=True)
            for k in ("alpha", "beta")}
    calls = []

    def transport(directory, node, request):
        assert request == {"action": "list"}
        calls.append(node.host)
        if rows[node.host] is None:
            raise Refused("offline")
        return {"services": [rows[node.host]]}

    registry = {"nodes": {k: dict(host=k, user="worker", port=22, key=k) for k in rows},
                "tasks": {"job": dict(name="demo", default="alpha", actions=["start"],
                                      unavailable={"later": "not installed"},
                                      targets={k: dict(node=k, id="job") for k in rows})}}
    return Fleet(tmp_path / "chatserve", registry, transport), rows, calls


def test_placement_without_side_effects(deployment):
    f, rows, calls = deployment
    rows["alpha"].update(can_start=False, detail="occupied")
    result = f.preflight("job")
    assert result["can_switch"] and result["recommended"] == "beta"
    assert not result["targets"][0]["eligible"]
    assert result["targets"][0]["reason"] == "occupied"
    assert not result["targets"][-1]["eligible"]
    assert sorted(calls) == ["alpha", "beta"] and f.current("job") == "alpha"
    assert f.statuses()["services"][0]["targets"][0]["available"] is False
    assert not (f.directory / "operations.lock").exists()


@pytest.mark.parametrize("patch", [None, {"state": "running"}, {"state": "failed"},
                                   {"state": "starting"}, {"state": "unknown"}, {"state": "stopping"}])
def test_unknown_or_active_copy_blocks_any_move(deployment, patch):
    f, rows, _ = deployment
    if patch:
        rows["alpha"].update(patch)
    else:
        rows["alpha"] = None
    result = f.preflight("job")
    assert result["recommended"] is None and not result["can_switch"]
    with pytest.raises(Refused):
        f.invoke("job", "target", host="beta", expected_host="alpha", request_id=str(uuid4()), actor="test")
    assert f.current("job") == "alpha"


@pytest.mark.parametrize("patch", [
    {"can_start": 1}, {"can_start": False}, {"actions": []},
    {"checks": [{"key": "runtime", "ok": False, "detail": "absent"}]},
    {"checks": [{"ok": "true"}]}, {"checks": None}, {"gpus": [-1]}, {"gpu_free_mib": 0},
])
def test_rechecks_before_saving_and_fails_closed(deployment, patch):
    f, rows, _ = deployment
    rows["beta"]["gpu_free_mib"] = 12345
    assert f.preflight("job")["recommended"] == "beta"
    rows["beta"].update(patch)
    with pytest.raises(Refused):
        f.invoke("job", "target", host="beta", expected_host="alpha", request_id=str(uuid4()), actor="test")
    assert f.current("job") == "alpha"


def test_order_legacy_node_and_routing_details(deployment):
    f, rows, _ = deployment
    del rows["beta"]["can_start"]
    choices = f.tasks["job"]["targets"]
    assert f.preflight("job")["recommended"] == "alpha"
    rows["beta"]["gpu_free_mib"] = 100
    assert f.preflight("job")["recommended"] == "alpha"
    rows["beta"]["checks"] = [dict(key="gpu", ok=True, detail="ok")]
    assert f.preflight("job")["recommended"] == "beta"
    choices["alpha"]["priority"] = 0
    assert f.preflight("job")["recommended"] == "alpha"
    choices["beta"]["route"] = "verified"
    plan = f.preflight("job")
    assert plan["recommended"] == "beta"
    assert any(c["ok"] is None for c in plan["targets"][1]["checks"] if c["key"] == "runtime")
    rows["beta"]["gpus"] = []
    rows["alpha"]["can_start"] = False
    assert f.preflight("job")["recommended"] is None


def test_changed_registry_never_writes_old_placement(deployment):
    f, _, _ = deployment
    path = f.directory / "nodes.json"
    path.write_text(json.dumps(f.registry))
    live = Fleet.load(f.directory.parent)
    live.transport = f.transport
    f.registry["tasks"]["job"]["name"] = "changed"
    path.write_text(json.dumps(f.registry))
    assert live.refreshed().preflight("job")["name"] == "changed"
    with pytest.raises(Refused, match="登记表"):
        live.invoke("job", "target", host="beta", expected_host="alpha", request_id=str(uuid4()), actor="t")


@pytest.mark.parametrize("action", ["start", "target"])
def test_external_edit_during_inspection_blocks_stale_writes(deployment, action):
    f, _, _ = deployment
    path = f.directory / "nodes.json"
    path.write_text(json.dumps(f.registry))
    live = Fleet.load(f.directory.parent)

    def changed(directory, node, request):
        path.write_text("{}")
        return f.transport(directory, node, request)

    live.transport = changed
    with pytest.raises(Refused, match="登记表"):
        live.invoke("job", action, host="beta", expected_host="alpha", request_id=str(uuid4()), actor="test")
    assert f.current("job") == "alpha"


def test_invalid_action_list_is_never_used_as_substring(deployment):
    f, rows, _ = deployment
    for value in (None, "restart"):
        rows["alpha"]["actions"] = value
        assert f.statuses()["services"][0]["actions"] == []
        assert f.preflight("job")["recommended"] == "beta"
