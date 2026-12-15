# ChatServe

## Registered tasks

A task card shows the selected host, assigned devices, recent logs and allowed actions. Changing a target checks that every registered deployment has stopped, then saves a new selection. Start it separately. Install each runtime and configure network routes on the target even when model weights share a filesystem.

## Servers

The read-only server view at `/servers` projects selected fields from a local ChatGlance snapshot at `glance/data/server-status.json`. It preserves the last successful observation for unreachable servers. Operations use fresh node checks. The tasks page still works if the snapshot is missing.

Select the disk count to see models, buses, sizes, power-on time, logical volumes and mount points. Search by model, device name or path. Raw capacity counts each unique disk name with type `disk` in `lsblk` once. This excludes partitions, logical volumes and network mounts. Check the mounts view for filesystem usage, available space and the local device or NFS source. The block device view includes unmounted disks and partitions.

A matching block device supplies the byte size even if `getdevices` omitted it. A dash indicates a missing reading. Historical hardware information includes the time of the last successful observation.

## Setup

Use Python 3.10+ and OpenSSH. Run `pip install chatserve` for the PyPI release or `pip install .` from a checkout. Paths below are relative to each host's own `$CHATARCH_HOME`, which defaults to `~/.chatarch`.

1. Install the matching `chatserve/node.py` from the wheel on a Linux service account. This adapter only needs the standard library. Create an owner-controlled `chatserve/services.json` as shown below.
2. Keep each dedicated private key under the controller's `chatserve/keys/` with owner-only permissions. Pin host keys. On the node restrict the public key by source with `restrict` and a forced command running `/usr/bin/python3 -I -B /absolute/path/to/node.py`. Disable shells and forwarding.
3. Write the controller's `chatserve/nodes.json`. Start with logs only. Test an isolated unit before granting start, stop or restart in both files.
4. Configure ChatServe in ChatEnv with `CHATSERVE_USERNAME`, a bcrypt `CHATSERVE_PASSWORD_HASH` and comma-separated trusted HTTPS origins in `CHATSERVE_ORIGINS`. To reuse one existing ChatGlance operator, run `pip install "chatserve[glance]"`, select `CHATSERVE_AUTH=glance` and set the unique account username. The default mode is `bcrypt`. Process variables override the active profile in the selected home. Restart the controller after credential changes.
5. Run a single controller process behind an HTTPS reverse proxy preserving the browser Host. The console binds to loopback. Keep secrets out of logs. The node masks common sensitive patterns and bounds output. Only grant log access to trusted operators.

Node example

```json
{"services":[{"id":"worker","name":"Demo","manager":"systemd-user","unit":"demo.service","actions":["logs"]}]}
```

Controller example

```json
{
  "nodes":{"edge":{"host":"node.example.org","user":"operator","port":22,"key":"edge"}},
  "tasks":{"example":{"name":"Demo","default":"edge","actions":["logs"],
    "targets":{"edge":{"node":"edge","id":"worker"}}}}
}
```

```bash
chatserve --tree
chatserve --tree-brief
chatserve status
chatserve web --port 8765
```

## Integration

- The user service adapter uses systemctl and journalctl. The tmux adapter requires session, pane_command, launcher, arg, log, port and optional cleanup. Use absolute script and log paths. Only single-pane sessions with a verified owner are eligible for a graceful interrupt.
- For GPU workloads declare numeric `gpus`. A `vllm` probe requires a port and model. A `voice` probe needs a port and provider. Generic process state cannot guarantee application readiness or request draining.
- A custom forced command accepts one JSON line with action (list, logs, start, stop, restart), service id and a request_id for mutations. Reply with ok plus services, logs, message or error. Enforce limits, permissions, redaction, busy checks and deduplication at the node.
- Selections and operation receipts live in `chatserve/operations.sqlite3`. Session data lives under `tokens/ChatServe/`. Keep both private. Check the resulting state after any submission or timeout.

## Glance workbench

The standalone controller keeps tasks at `/` and inventory at `/servers`. Install ChatServe alongside ChatGlance. Use the same ChatArch home and set `CHATSERVE_AUTH=glance`. Initialize `chatserve/operations.sqlite3` on the controller first. The mount opens it read-only. Task status and logs use the registered SSH keys and verified host keys.

For each trusted origin, register the host ChatLogin `FastAPIAuth` router and login UI at `/auth`, then mount the module.

```python
from chatserve.integration import create_module

app.mount("/server", create_module(home=home, auth=auth))
```

Visit `/server/` for inventory and `/server/tasks` for status and logs. Pages and data APIs require a host session with `Role.ADMIN` and the configured operator ID. Apply both checks before showing host summaries too. Use `operator_for(home)` to resolve the operator ID. The tasks page links to the standalone controller when exactly one HTTPS sibling origin in `CHATSERVE_ORIGINS` shares all but the first hostname label. The mount registers no mutation routes. Standalone controller writes use a local `chatserve/operations.lock` file.

## Python API

```python
from chatenv import get_paths
from chatserve.fleet import Fleet
from chatserve.snapshot import load_servers

home = get_paths().home_dir
services = Fleet.load(home).statuses()
servers = load_servers(home / "glance/data/server-status.json")
```

See the [CLI tree](cli-tree.en.md).

## Registration and placement

Configure restricted SSH, the service unit and `services.json` on each node first. A trusted `nodes` mapping with `"tasks": {}` is sufficient to get started. Use **Register service** in the standalone console to preview and confirm a new task or extend its targets. The controller saves a sibling `nodes.json.<UUID>.bak` and an audit event and reloads the registry. These endpoints are absent from the read-only workbench.

Suppose both nodes authorize start, stop and logs for `worker`. Store the example below as a private `worker.json`. Each target key is a deployment alias, so one node can host several distinct targets.

```json
{
  "id": "inference", "name": "Inference", "default": "east",
  "actions": ["start", "stop", "logs"],
  "targets": {
    "east": {"node": "east", "id": "worker", "priority": 20, "route": "verified"},
    "west": {"node": "west", "id": "worker", "priority": 40, "route": "local"}
  }
}
```

```bash
chatserve discover
chatserve register worker.json
chatserve register worker.json --apply
chatserve preflight inference
chatserve select inference --expected-host east --target west
```

- To append a stopped target, pass `{"id":"inference","extend":true,"targets":{"north":{"node":"north","id":"worker"}}}`. Existing bindings cannot be overwritten. The form accepts no commands, secrets or connection settings. The node's declared actions bound registration permissions. Legacy nodes use currently advertised actions.
- Preflight queries every registered deployment. Active, transitioning, failed or unavailable copies block recommendations. Candidates must be stopped and permit start. For GPU tasks the planner skips targets without declared devices or GPU readiness evidence. It prefers verified routes, then lower priority numbers (0–100, default 50), higher minimum free memory across assigned cards, the current target and finally alias order.
- `route` is an operator declaration. Use `verified` for a verified caller path, `local` for local-only access or `unknown` (default) when unverified. Preflight sends no application requests and reserves no resources. A null `recommended` means no recommendation. Selection rechecks before saving placement. Start separately and verify the caller path. Running workloads and traffic stay in place.
- With the 0.3.0 Linux adapter, add these optional fields to an individual service entry. Use absolute paths to readable files, executable programs and readable, searchable directories. The memory floor applies to total capacity on each assigned card. Start and restart recheck prerequisites. The adapter does not install dependencies, execute probes from the manifest or read file contents. Verify undeclared prerequisites and missing reports from legacy nodes separately.

```json
{
  "gpus": [0],
  "requirements": {
    "files": ["/srv/models/example/config.json"],
    "executables": ["/home/operator/.chatarch/venvs/example/bin/python"],
    "directories": ["/srv/models/example"],
    "min_gpu_memory_mib": 16384
  }
}
```
