"""Mount a real host session with an isolated fake fleet, no external connections."""
import json
import sys
from types import SimpleNamespace
from uuid import uuid4

import pytest
from chatlogin import CallbackBackend, Principal, Role, SQLiteSessionStore, SessionManager
from chatlogin.fastapi import FastAPIAuth
from chatlogin.ui import LoginUI
from fastapi import FastAPI
from fastapi.testclient import TestClient

from chatserve import config, integration
from chatserve.fleet import Fleet, Refused

ORIGIN = "https://glance.local.example.org"


@pytest.fixture
def profile(tmp_path, monkeypatch):
    fields = {
        "CHATSERVE_AUTH": "glance", "CHATSERVE_USERNAME": "operator",
        "CHATSERVE_ORIGINS": "https://server.public.example.org,https://server.local.example.org",
    }
    for name in fields:
        monkeypatch.delenv(name, raising=False)
    accounts = {"test": {"username": "operator", "password_hash": "not-for-display"}}
    monkeypatch.setitem(sys.modules, "chatglance.config", SimpleNamespace(ChatGlanceConfig=object))
    monkeypatch.setattr(config.EnvStore, "load_active", lambda self, cls: (
        fields if cls is config.ChatServeConfig else {"CHATGLANCE_LOGIN_ACCOUNTS": json.dumps(accounts)}
    ))
    return fields, accounts


@pytest.fixture
def workbench(tmp_path, profile, monkeypatch):
    calls = []

    def transport(directory, node, request):
        calls.append(request)
        if request["action"] == "list":
            return {"services": [{"id": "job", "state": "stopped", "actions": ["start", "logs"]}]}
        assert request == {"action": "logs", "id": "job"}
        return {"logs": "test log"}

    registry = {
        "nodes": {"edge": dict(host="edge", user="service", port=22, key="edge")},
        "tasks": {"worker": dict(name="Test", actions=["logs", "start"], default="edge",
                                 targets={"edge": dict(node="edge", id="job")})},
    }
    directory = tmp_path / "chatserve"
    Fleet(directory, registry, transport)
    (directory / "nodes.json").write_text(json.dumps(registry))
    path = tmp_path / "glance/data/server-status.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"servers": [{"display_name": "edge", "alias": "private-alias"}]}))
    fleet = Fleet.load(tmp_path, read_only=True)
    fleet.transport = transport

    def load(home, *, read_only):
        assert home == tmp_path and read_only
        return fleet

    monkeypatch.setattr(Fleet, "load", load)
    def authenticate(user, password):
        if user == "viewer":
            return Principal("operator", "operator", Role.USER)
        return Principal(user, "operator", Role.ADMIN)

    auth = FastAPIAuth(
        CallbackBackend(authenticate),
        SessionManager(SQLiteSessionStore(tmp_path / "sessions.sqlite3"), instance="host"),
        origin=ORIGIN, ui=LoginUI(title="Glance"),
    )
    host = FastAPI()
    host.include_router(auth.router)
    host.mount("/server", integration.create_module(home=tmp_path, auth=auth))
    with TestClient(host, base_url=ORIGIN, follow_redirects=False) as client:
        client.headers["Origin"] = ORIGIN
        yield client, fleet, calls


def login(client, user):
    reply = client.post("/auth/login", json={"username": user, "password": "example"})
    assert reply.status_code == 200
    client.headers["X-CSRF-Token"] = reply.json()["csrf_token"]


def test_mounted_session_and_read_only_surface(workbench, tmp_path):
    client, fleet, calls = workbench
    assert integration.operator_for(tmp_path) == "operator"
    assert client.get("/server").headers["location"] == ORIGIN + "/server/"
    for page in ["/server/", "/server/tasks"]:
        response = client.get(page)
        assert response.status_code == 303
        assert response.headers["location"] == "/auth/?next=" + page
    assert client.get("/server/api/services").status_code == 401
    assert client.get("/server/auth/session").status_code == 404
    assert not calls
    login(client, "operator")
    for page in ["/server/", "/server/tasks"]:
        response = client.get(page)
        assert response.status_code == 200
        assert response.headers["Cache-Control"] == "no-store"
        assert "frame-ancestors 'none'" in response.headers["Content-Security-Policy"]
        assert 'class="glance-back" href="/"' in response.text
        assert 'href="/server/tasks"' in response.text
        assert 'href="/server/"' in response.text
        assert 'href="https://server.local.example.org/"' in response.text
        assert "server.public" not in response.text and "not-for-display" not in response.text
        assert 'src="/server/static/app.js"' in response.text
    for path in ["/server/static/app.js", "/server/static/storage.js", "/server/static/app.css",
                 "/auth/assets/client.js"]:
        assert client.get(path).status_code == 200
    response = client.get("/server/api/servers")
    assert response.status_code == 200 and "private-alias" not in response.text
    assert not calls
    service, = client.get("/server/api/services").json()["services"]
    assert service["actions"] == ["logs"] and service["targets"] == []
    assert client.get("/server/api/services/worker/logs").json() == {"logs": "test log"}
    for action in ["start", "restart", "stop", "target"]:
        data = {"request_id": str(uuid4()), "expected_host": "edge"}
        assert client.post("/server/api/services/worker/" + action, json=data).status_code == 404
        with pytest.raises(Refused, match="独立管理站"):
            fleet.invoke("worker", action, actor="operator", **data)
    assert calls == [{"action": "list"}, {"action": "logs", "id": "job"}]
    assert client.post("/auth/logout").status_code == 200
    assert client.get("/server/api/servers").status_code == 401


@pytest.mark.parametrize("user", ["another-admin", "viewer"])
def test_mounted_access_requires_both_role_and_user_id(workbench, user):
    client, _, calls = workbench
    login(client, user)
    for path in ["/", "/tasks", "/api/servers", "/api/services", "/api/services/worker/logs"]:
        assert client.get("/server" + path).status_code == 403
    assert not calls


def test_only_explicit_unique_shared_glance_operator(tmp_path, profile):
    fields, accounts = profile
    fields["CHATSERVE_AUTH"] = "bcrypt"
    with pytest.raises(ValueError, match="shared"):
        integration.operator_for(tmp_path)
    fields["CHATSERVE_AUTH"] = "glance"
    accounts["duplicate"] = accounts["test"]
    with pytest.raises(ValueError, match="ambiguous"):
        integration.operator_for(tmp_path)


def test_no_inferred_or_ambiguous_management_links():
    pick = integration._management_url
    assert pick(ORIGIN, ["https://server.public.example.org"]) == ""
    assert pick(ORIGIN, ["https://server.local.example.org", "https://other.local.example.org"]) == ""
    assert pick(ORIGIN, ["https://user@server.local.example.org"]) == ""
    assert pick(ORIGIN, ["http://server.local.example.org"]) == ""


def test_read_only_fleet_never_creates_missing_state(workbench):
    client, fleet, calls = workbench
    fleet.db.rename(fleet.db.with_suffix(".offline"))
    login(client, "operator")
    assert client.get("/server/api/services/worker/logs").status_code == 409
    assert not fleet.db.exists()
    assert not calls
