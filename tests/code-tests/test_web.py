import json
from uuid import uuid4

import bcrypt
import pytest
from fastapi.testclient import TestClient

from chatserve.fleet import Fleet, Refused
from chatserve.web import create_app

ORIGIN = "https://panel.example.org"


@pytest.fixture
def setup(tmp_path):
    calls = []
    states = {"one": "stopped", "two": "stopped"}
    def transport(directory, node, request):
        calls.append((node.host, request))
        state = states[node.host]
        if state == "offline":
            raise Refused("offline")
        if request["action"] == "list":
            return {"ok": True, "services": [{"id":"worker", "state":state,"actions":["start","logs"]}]}
        if request["action"] == "logs":
            return {"ok":True,"logs":"ready"}
        return {"ok":True,"message":"accepted"}

    registry = {"nodes":{k:dict(host=k,user="service",port=22,key=k) for k in states},
                "tasks":{"inference":dict(name="Inference", actions=["start","logs"], default="one",
                        targets={k:dict(node=k, id="worker") for k in states})}}
    directory = tmp_path / "chatserve"
    fleet = Fleet(directory,registry,transport)
    app = create_app(home=tmp_path, origins=[ORIGIN,"https://other.example.org"],
                     username="operator", password_hash=bcrypt.hashpw(b"example",bcrypt.gensalt(4)).decode(),
                     fleet=fleet)
    with TestClient(app,base_url=ORIGIN,follow_redirects=False) as client:
        yield client, calls, states, fleet, registry


def login(c):
    c.headers["Origin"] = ORIGIN
    r = c.post("/auth/login",json={"username":"operator","password":"example"})
    assert r.status_code == 200
    c.headers["X-CSRF-Token"]=r.json()["csrf_token"]


def test_access(setup):
    c,calls,*_ = setup
    for path in ["/","/servers"]:
        assert c.get(path).status_code == 303
    for path in ["/api/services","/api/servers","/api/services/inference/logs"]:
        assert c.get(path).status_code == 401
    assert c.post("/api/services/inference/start",headers={"Origin":ORIGIN}).status_code == 401
    assert c.get("https://bad.example.org/").status_code == 404
    login(c)
    p="/api/services/inference/start"
    payload={"expected_host":"one","request_id":str(uuid4())}
    assert c.post(p,json=payload,headers={"X-CSRF-Token":"bad"}).status_code == 403
    assert c.post(p,json=payload,headers={"Origin":"https://other.example.org"}).status_code == 403
    assert c.post(p,json={**payload,"args":"extra"}).status_code == 400
    assert c.post(p,json={**payload,"expected_host":"two"}).status_code == 409
    assert c.post(p.replace("start","stop"),json=payload).status_code == 409
    assert c.post(p.replace("inference","other"),json=payload).status_code == 409
    assert c.post(p.replace("start","exec"),json=payload).status_code == 404
    assert not calls
    assert c.post(p,json=payload).status_code == 200
    assert c.post(p,json=payload).status_code == 409
    assert sum(r["action"]=="start" for _,r in calls)==1
    assert c.get("/api/services/inference/logs").json()["logs"]=="ready"
    assert c.get("/api/servers").status_code==503
    assert c.post("/auth/logout").status_code==200
    assert c.get("/api/services").status_code==401


def test_target_switch(setup):
    c,calls,states,fleet,registry=setup
    login(c)
    p="/api/services/inference/target"
    def move():
        return c.post(p,json={"expected_host":"one","host":"two","request_id":str(uuid4())})
    for a,b in [("running","stopped"),("stopped","running"),("offline","stopped"),("stopped","offline")]:
        states.update(one=a,two=b)
        assert move().status_code==409
    states.update(one="stopped",two="stopped")
    assert move().status_code==200
    assert move().status_code==409
    assert Fleet(fleet.directory,registry).current("inference")=="two"
    assert c.get("/api/services").json()["services"][0]["host"]=="two"
    assert all(r["action"]=="list" for _,r in calls)
    assert c.post(p.replace("target","start"), json={"expected_host":"two","request_id":str(uuid4())}).status_code==200
    assert calls[-1][0]=="two"
    states["one"]="running"
    assert c.post(p.replace("target","start"), json={"expected_host":"two","request_id":str(uuid4())}).status_code==409


def test_unreachable(setup):
    c,calls,states,fleet,_=setup
    states["one"]="offline"
    d=fleet.statuses()
    assert d["errors"] and d["services"][0]["state"]=="unknown"
    assert d["services"][0]["actions"]==[]


def test_invalid_node(setup):
    c,calls,states,fleet,registry=setup
    registry["nodes"]["one"]["host"]="-oProxyCommand=x"
    with pytest.raises(ValueError):
        Fleet(fleet.directory,registry)


def test_snapshot_is_read_only(setup, tmp_path):
    c, calls, *_ = setup
    login(c)
    path = tmp_path / "glance/data/server-status.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"servers": [{
        "display_name": "host", "alias": "private-alias", "status": "online",
        "devices": [{"name": "sda", "type": "disk", "serial": "private-serial"}],
        "getdevices": [{"device": "/dev/sda", "power_on": "83 h"}],
        "disks": [{"mountpoint": "/", "filesystem": "/dev/sda1"}]
    }]}))
    response = c.get("/api/servers")
    assert response.status_code == 200
    assert "private-alias" not in response.text and "private-serial" not in response.text
    row, = response.json()["servers"]
    assert row["devices"][0]["name"] == "sda"
    assert row["getdevices"][0]["device"] == "/dev/sda"
    assert row["disks"][0]["filesystem"] == "/dev/sda1"
    assert not calls
    assert response.headers["cache-control"] == "no-store"


def test_explicit_ack_scope(setup):
    c, calls, states, fleet, registry = setup
    login(c)
    data = {"request_id":str(uuid4()), "expected_host":"one", "acknowledge_interruption":True}
    assert c.post("/api/services/inference/start",json=data).status_code == 400
    fleet.tasks["inference"]["actions"].append("stop")
    assert c.post("/api/services/inference/stop",json={**data,"acknowledge_interruption":"true"}).status_code == 400
    assert c.post("/api/services/inference/stop",json=data).status_code == 200
    assert calls[-1][1]["acknowledge_interruption"] is True


def test_standalone_routes_and_local_write_lock(setup):
    c, calls, states, fleet, registry = setup
    login(c)
    for path in ("/", "/servers"):
        page = c.get(path)
        assert page.status_code == 200
        assert 'href="/servers"' in page.text and 'src="/static/app.js"' in page.text
        assert "返回 Glance" not in page.text
    assert c.get("/tasks").status_code == 404
    other = Fleet(fleet.directory, registry, fleet.transport)
    first_transport = fleet.transport
    def while_busy(directory, node, request):
        with pytest.raises(Refused, match="正在处理中"):
            other.invoke("inference", "start", actor="test", expected_host="one", request_id=str(uuid4()))
        return first_transport(directory, node, request)
    fleet.transport = while_busy
    fleet.invoke("inference", "start", actor="test", expected_host="one", request_id=str(uuid4()))
    assert sum(request["action"] == "start" for _, request in calls) == 1
    other.invoke("inference", "start", actor="test", expected_host="one", request_id=str(uuid4()))


def test_registration_api_auth_preview_refresh_and_preflight(tmp_path, monkeypatch):
    registry = {"nodes": {"one": dict(host="one", user="test", port=22, key="key")}, "tasks": {}}
    path = tmp_path / "chatserve/nodes.json"
    path.parent.mkdir()
    path.write_text(json.dumps(registry))

    def fake(directory, node, request):
        assert request == {"action": "list"}
        return {"services": [dict(id="worker", state="stopped", actions=["start", "logs"])]}

    fleet = Fleet.load(tmp_path)
    fleet.transport = fake
    app = create_app(home=tmp_path, origins=[ORIGIN], username="operator", fleet=fleet,
                     password_hash=bcrypt.hashpw(b"example", bcrypt.gensalt(4)).decode())
    api = "/api/registration"
    preflight = "/api/services/test/preflight"
    spec = dict(id="test", name="Test", targets={"one": dict(node="one", id="worker")},
                default="one", actions=["start"])
    with TestClient(app, base_url=ORIGIN) as client:
        assert client.get(api).status_code == client.get(preflight).status_code == 401
        login(client)
        assert client.get(api).json()["entries"][0]["assigned"] == ""
        preview = dict(spec=spec, apply=False)
        assert client.post(api, json=preview, headers={"X-CSRF-Token": "bad"}).status_code == 403
        assert client.post(api, json=preview, headers={"Origin": "https://else.example.org"}).status_code == 403
        assert client.post(api, json=dict(preview, apply="false")).status_code == 400
        assert client.post(api, content=b'{"apply":false,"apply":true,"spec":{}}',
                           headers={"Content-Type": "application/json"}).status_code == 400
        assert client.post(api, json=dict(preview, more="." * 65536)).status_code == 413
        assert client.post(api, json=preview).json()["applied"] is False
        assert json.loads(path.read_text()) == registry
        assert client.post(api, json=dict(preview, apply=True)).json()["applied"] is True
        assert client.get(api).json()["entries"][0]["assigned"] == "test"
        assert client.get(preflight).json()["recommended"] == "one"
        assert client.get("/api/services").json()["services"][0]["id"] == "test"
        assert client.post(api, json=dict(preview, apply=True)).status_code == 409
