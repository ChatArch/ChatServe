import json

from click.testing import CliRunner

from chatserve.cli import main
from chatserve.fleet import Fleet


def test_cli_registration_selection_and_no_dispatch(tmp_path, monkeypatch):
    tasks = tmp_path / "chatserve/nodes.json"
    tasks.parent.mkdir()
    data = dict(nodes={k: dict(host=k, port=22, key=k, user="test") for k in ("one", "two")}, tasks={})
    tasks.write_text(json.dumps(data))
    spec = json.dumps(dict(id="demo", name="Demo", default="one", actions=["start"],
                           targets={k: dict(node=k, id="task") for k in data["nodes"]}))
    load = Fleet.load

    def transport(directory, node, request):
        assert request == {"action": "list"}
        return {"services": [dict(id="task", state="stopped", actions=["start"], can_start=node.host == "two")]}

    def fake(*a, **kw):
        fleet = load(*a, **kw)
        fleet.transport = transport
        return fleet

    monkeypatch.setattr(Fleet, "load", staticmethod(fake))

    def run(args, text=None, ok=True):
        res = CliRunner().invoke(main, args + ["--home", str(tmp_path)], input=text)
        assert (res.exit_code == 0) == ok, res.output
        return json.loads(res.output) if ok else res.output

    assert len(run(["discover"])["entries"]) == 2
    assert not run(["register", "-"], spec)["applied"]
    assert list(tasks.parent.iterdir()) == [tasks]
    run(["register", "-"], '{"id":"a","id":"b"}', ok=False)
    assert run(["register", "-", "--apply"], spec)["applied"]
    assert run(["preflight", "demo"])["recommended"] == "two"
    run(["select", "demo", "--target", "two", "--expected-host", "wrong"], ok=False)
    assert run(["select", "demo", "--target", "two", "--expected-host", "one"])["ok"]
    assert run(["preflight", "demo"])["current"] == "two"
