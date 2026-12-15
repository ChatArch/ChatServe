"""Map stable task IDs to registered node entries. No browser-supplied commands."""
from __future__ import annotations

import fcntl
import json
import re
import sqlite3
import subprocess
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from .preflight import ROUTES, plan

NAME = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,95}")
ACTIONS = {"start", "stop", "restart", "logs"}


class Refused(Exception):
    """A bounded error suitable for an authenticated operator."""


@dataclass(frozen=True)
class Node:
    host: str
    user: str
    port: int
    key: str

    def __post_init__(self):
        if (not NAME.fullmatch(self.host) or not NAME.fullmatch(self.user)
                or type(self.port) is not int or not 0 < self.port < 65536
                or not NAME.fullmatch(self.key)):
            raise ValueError("Invalid node registration")


def remote(directory, node: Node, payload):
    args = ["ssh", "-F", "/dev/null", "-T", "-o", "BatchMode=yes", "-o", "IdentitiesOnly=yes",
            "-o", "IdentityAgent=none", "-o", "ConnectTimeout=5", "-o", "StrictHostKeyChecking=yes",
            "-o", "ClearAllForwardings=yes", "-i", str(directory / "keys" / node.key),
            "-p", str(node.port), "-l", node.user, node.host, "chatserve"]
    try:
        run = subprocess.run(args, input=(json.dumps(payload) + "\n").encode(),
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             timeout=14 if payload["action"] in ("list", "logs") else 95)
        if len(run.stdout) > 512 * 1024:
            raise Refused("节点响应过大")
        reply = json.loads(run.stdout)
        if not isinstance(reply, dict) or not isinstance(reply.get("ok"), bool):
            raise ValueError
        if not reply["ok"]:
            raise Refused(str(reply.get("error", "节点拒绝该操作"))[:500])
        if run.returncode:
            raise ValueError
        return reply
    except (OSError, ValueError, subprocess.TimeoutExpired):
        raise Refused("未收到节点的有效响应，请刷新状态再决定是否重试") from None


class Fleet:
    def __init__(self, directory: Path, registry: dict, transport=remote, *, read_only=False):
        self.directory = directory
        self.registry = registry
        self._source = None
        self.read_only = read_only
        self.transport = transport
        self.nodes = {host: Node(**data) for host, data in registry["nodes"].items()}
        self.tasks = registry["tasks"]
        if not 1 <= len(self.nodes) <= 16 or not isinstance(self.tasks, dict):
            raise ValueError("Register 1–16 nodes and a task mapping")
        assigned = set()
        for key, task in self.tasks.items():
            targets = task["targets"]
            if not NAME.fullmatch(key) or task["default"] not in targets or not task["name"]:
                raise ValueError("Invalid task")
            if not set(task["actions"]) <= ACTIONS:
                raise ValueError("Invalid actions")
            for host, binding in targets.items():
                priority = binding.get("priority", 50)
                if (type(priority) is not int or not 0 <= priority <= 100
                        or binding.get("route", "unknown") not in ROUTES):
                    raise ValueError("Invalid placement policy")
                pair = (binding["node"], binding["id"])
                if (pair[0] not in self.nodes or not NAME.fullmatch(pair[1])
                        or not NAME.fullmatch(host) or pair in assigned):
                    raise ValueError("Invalid or duplicate target")
                assigned.add(pair)
        self.db = self.directory / "operations.sqlite3"
        if self.read_only:
            return
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.db)) as con:
            con.executescript("""
                CREATE TABLE IF NOT EXISTS placement(task TEXT PRIMARY KEY, host TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS audit(request TEXT PRIMARY KEY, ts TEXT DEFAULT CURRENT_TIMESTAMP,
                  actor TEXT, task TEXT, action TEXT, host TEXT, outcome TEXT);
            """)
        self.db.chmod(0o600)

    @classmethod
    def load(cls, home, *, read_only=False):
        directory = Path(home) / "chatserve"
        from .registration import loads_unique
        source = (directory / "nodes.json").read_bytes()
        fleet = cls(directory, loads_unique(source), read_only=read_only)
        fleet._source = source
        return fleet

    def refreshed(self):
        """Keep each request on one immutable registry snapshot, across Web workers."""
        try:
            if self._source is None or (self.directory / "nodes.json").read_bytes() == self._source:
                return self
            fresh = type(self).load(self.directory.parent, read_only=self.read_only)
            fresh.transport = self.transport
            return fresh
        except (KeyError, TypeError, OSError, ValueError, sqlite3.Error):
            raise Refused("无法重新加载服务登记表") from None

    def ensure_current_registry(self):
        if self._source is None:
            return
        try:
            if (self.directory / "nodes.json").read_bytes() == self._source:
                return
        except OSError:
            pass
        raise Refused("登记表已变化，请刷新后重试")

    @contextmanager
    def operation_lock(self):
        if self.read_only:
            raise Refused("请前往独立管理站执行操作")
        with (self.directory / "operations.lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise Refused("另一项操作正在处理中，请稍后刷新") from None
            self.ensure_current_registry()
            yield

    def preflight(self, key):
        if key not in self.tasks:
            raise Refused("服务未登记")
        task = self.tasks[key]
        values = self.inspect({b["node"] for b in task["targets"].values()})
        return plan(key, task, self.current(key), values)

    def current(self, task_id):
        try:
            with closing(sqlite3.connect(self.db.resolve().as_uri() + "?mode=ro", uri=True)) as con:
                row = con.execute("SELECT host FROM placement WHERE task=?", (task_id,)).fetchone()
        except sqlite3.Error:
            raise Refused("暂时无法读取部署目标，请检查独立管理站") from None
        task = self.tasks[task_id]
        host = row[0] if row else task["default"]
        if host not in task["targets"]:
            raise Refused("已选的部署目标不再登记，请核对清单")
        return host

    def inspect(self, nodes):
        def fetch(key):
            try:
                rows = self.transport(self.directory, self.nodes[key], {"action": "list"})["services"]
                found = {r["id"]: r for r in rows}
                if len(found) == len(rows):
                    return key, found
            except (Refused, KeyError, TypeError, ValueError):
                pass
            return key, None
        with ThreadPoolExecutor(max_workers=8) as pool:
            return dict(pool.map(fetch, nodes))

    @staticmethod
    def entry(values, binding):
        return (values.get(binding["node"]) or {}).get(binding["id"], {})

    def statuses(self):
        values = self.inspect(self.nodes)
        errors = [f"{node} · 采集失败" for node, result in values.items() if result is None]
        services = []
        for key, task in self.tasks.items():
            host = self.current(key)
            row = self.entry(values, task["targets"][host])
            report = plan(key, task, host, values)
            targets = [dict(host=t["host"], node=t["node"], route=t["route"],
                            available=report["can_switch"] and t["eligible"],
                            reason=t["reason"], gpus=t["gpus"]) for t in report["targets"]]
            advertised = row.get("actions")
            actions = [a for a in task["actions"] if isinstance(advertised, list) and a in advertised]
            if self.read_only:
                actions = [a for a in actions if a == "logs"]
                targets = []
            detail = row.get("detail", "节点不可达或未登记")
            if task.get("note"):
                detail = f"{detail} · {task['note']}" if detail else task["note"]
            services.append(dict(id=key, name=task["name"], host=host, targets=targets,
                                 checkpoint=task.get("checkpoint",""), state=row.get("state","unknown"),
                                 manager=row.get("manager","—"), gpus=row.get("gpus",[]),
                                 detail=detail, actions=actions, requires_ack=row.get("requires_ack") is True))
        return dict(services=services, errors=errors, observed_at=datetime.now(timezone.utc).isoformat())

    def invoke(self, task_id, action, *, actor, request_id=None, host=None, expected_host=None, acknowledge_interruption=False):
        if self.read_only and action != "logs":
            raise Refused("请前往独立管理站执行操作")
        if task_id not in self.tasks:
            raise Refused("服务未登记")
        task = self.tasks[task_id]
        if action != "target" and (action not in ACTIONS or action not in task["actions"]):
            raise Refused("操作未授权")
        if action == "logs":
            binding = task["targets"][self.current(task_id)]
            result = self.transport(self.directory, self.nodes[binding["node"]],
                                    {"action": "logs", "id": binding["id"]})
            return {"logs": str(result.get("logs", ""))[-60000:]}
        try:
            nonce = str(uuid.UUID(str(request_id)))
        except ValueError:
            raise Refused("请求编号无效") from None
        # Protect placement checks through dispatch and audit across local workers.
        with self.operation_lock():
            current = self.current(task_id)
            if expected_host != current:
                raise Refused("部署目标已变化，请先刷新")
            if action == "target" and (host not in task["targets"] or host == current):
                raise Refused("目标未登记或与当前相同")
            with closing(sqlite3.connect(self.db)) as con:
                try:
                    with con:
                        con.execute("INSERT INTO audit(request,actor,task,action,host,outcome) VALUES(?,?,?,?,?,?)",
                                    (nonce, actor, task_id, action, host or current, "pending"))
                except sqlite3.IntegrityError:
                    raise Refused("请求已处理，请刷新状态") from None
                outcome = "unconfirmed"
                try:
                    if action == "target":
                        report = self.preflight(task_id)
                        choice = next(t for t in report["targets"] if t["host"] == host)
                        if not choice["eligible"]:
                            raise Refused(choice["reason"])
                        if not report["can_switch"]:
                            raise Refused("切换前需确认此任务在所有已登记节点上均已停止")
                        self.ensure_current_registry()
                        with con:
                            con.execute("INSERT OR REPLACE INTO placement VALUES(?,?)", (task_id, host))
                            con.execute("UPDATE audit SET outcome='accepted' WHERE request=?", (nonce,))
                        outcome = "accepted"
                        return dict(ok=True, message="部署目标已切换，任务仍处于停止状态")
                    else:
                        binding = task["targets"][current]
                        if action in ("start","restart") and len(task["targets"]) > 1:
                            others = [b for h,b in task["targets"].items() if h != current]
                            values = self.inspect({b["node"] for b in others})
                            if any(self.entry(values, b).get("state") != "stopped" for b in others):
                                raise Refused("其他部署目标上有同名任务或状态未知")
                        payload = {"action": action, "id": binding["id"], "request_id": nonce}
                        if acknowledge_interruption:
                            payload["acknowledge_interruption"] = True
                        self.ensure_current_registry()
                        result = self.transport(self.directory, self.nodes[binding["node"]], payload)
                        message = str(result.get("message", "请求已提交"))[:500]
                    outcome = "accepted"
                    return dict(ok=True, message=message)
                finally:
                    with con:
                        con.execute("UPDATE audit SET outcome=? WHERE request=?", (outcome,nonce))
