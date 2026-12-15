"""Bind tasks to existing node entries. Registration never installs or launches code."""
from __future__ import annotations

import json
import os
import re
import sqlite3
import stat
import uuid
from contextlib import closing

from .fleet import ACTIONS, NAME, Refused
from .preflight import ROUTES


_PRIVATE = re.compile(
    r"(?i)://|[<>]|(?:^|[^a-z0-9])(?:authorization|bearer|cookie|password|passwd|"
    r"token|secret|api[._ -]?key|private[._ -]?key)(?![a-z0-9])|\bsk-[\w-]{8,}"
)


def loads_unique(s):
    """Decode a JSON object without silently replacing duplicate keys."""
    def unique(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError("JSON 包含重复字段")
        return obj

    def invalid_constant(_):
        raise ValueError("JSON 数值无效")

    try:
        data = json.loads(s, object_pairs_hook=unique, parse_constant=invalid_constant)
    except (RecursionError, TypeError) as exc:
        raise ValueError("JSON 结构无效") from exc
    if not isinstance(data, dict):
        raise ValueError("请提供 JSON 对象")
    return data


def _check(ok, message):
    if not ok:
        raise Refused(message)


def _label(value, limit):
    return (isinstance(value, str) and 0 < len(value) <= limit and bool(value.strip())
            and value.isprintable() and not _PRIVATE.search(value))


def _identifier(value):
    _check(_label(value, 96) and NAME.fullmatch(value), "任务、目标或节点标识无效")
    return value


def _actions(value):
    _check(isinstance(value, list) and all(isinstance(a, str) and a in ACTIONS for a in value)
           and len(set(value)) == len(value), "服务动作无效或重复")
    return value


def _allowed(row):
    # A busy GPU can remove start/restart from actions. Only a node may declare
    # a broader allowlist. On older adapters fail closed to the current actions.
    current = _actions(row.get("actions", []))
    allowed = _actions(row.get("declared_actions", current))
    _check(set(current) <= set(allowed), "节点的动作声明不一致")
    return allowed


def _owners(fleet):
    return {(fleet.nodes[b["node"]], b["id"]): key
            for key, task in fleet.tasks.items() for b in task["targets"].values()}


def discover(fleet):
    """Expose only the fields needed to select a pre-authorized service."""
    entries, errors = [], []
    owners = _owners(fleet)
    for node, rows in fleet.inspect(fleet.nodes).items():
        try:
            _identifier(node)
            _check(rows is not None, "节点不可用")
            for key, row in rows.items():
                _identifier(key)
                name, manager = row.get("name"), row.get("manager")
                gpus = row.get("gpus", [])
                _check(isinstance(gpus, list) and all(type(g) is int and 0 <= g < 1024 for g in gpus),
                       "节点显卡清单无效")
                state = row.get("state")
                entries.append(dict(
                    node=node, id=key, name=name if _label(name, 128) else key,
                    manager=manager if _label(manager, 48) else "—",
                    state=state if state in ("running", "stopped", "starting", "stopping", "failed") else "unknown",
                    gpus=gpus, actions=_allowed(row), assigned=owners.get((fleet.nodes[node], key), ""),
                ))
        except Refused:
            errors.append(f"{node} · 节点不可达或清单无效" if _label(node, 96) else "节点标识无效")
    return {"entries": entries, "errors": errors}


def _plan(fleet, spec):
    _check(isinstance(spec, dict) and spec.keys() <= {
        "id", "name", "actions", "default", "note", "targets", "extend"
    }, "只接受任务登记字段，不能设置命令、凭据或连接参数")
    key = _identifier(spec.get("id"))
    extend = spec.get("extend", False)
    _check(type(extend) is bool, "extend 必须为布尔值")
    targets = spec.get("targets")
    _check(isinstance(targets, dict) and 1 <= len(targets) <= 128, "请指定 1 到 128 个新目标")
    if extend:
        _check(key in fleet.tasks, "要追加目标的任务未登记")
        task = dict(fleet.tasks[key])
        for field in ("name", "actions", "default", "note"):
            _check(field not in spec or spec[field] == task.get(field, ""), "追加目标不能修改已有任务配置")
    else:
        _check(key not in fleet.tasks, "任务已登记，如需追加目标请显式使用 extend")
        _check(_label(spec.get("name"), 128), "名称必须为 1 到 128 个可显示字符，不能含敏感信息")
        actions = _actions(spec.get("actions"))
        _check(actions, "请至少选择一个动作")
        default = _identifier(spec.get("default"))
        _check(default in targets, "默认目标必须是已指定的目标")
        task = dict(name=spec["name"].strip(), default=default, actions=list(actions), targets={})
        if "note" in spec:
            _check(spec["note"] == "" or _label(spec["note"], 500), "备注过长或包含敏感信息")
            task["note"] = spec["note"].strip()

    owners = _owners(fleet)
    additions = {}
    for alias, binding in targets.items():
        _identifier(alias)
        _check(alias not in task["targets"], "不能覆盖已有目标")
        _check(isinstance(binding, dict) and binding.keys() <= {"node", "id", "priority", "route"},
               "目标只允许节点、服务标识、优先级与路由状态")
        node = _identifier(binding.get("node"))
        sid = _identifier(binding.get("id"))
        _check(node in fleet.nodes, "目标节点不在受信清单中")
        pair = (fleet.nodes[node], sid)
        _check(pair not in owners, "节点服务已绑定，不能重复登记")
        owners[pair] = key
        priority, route = binding.get("priority", 50), binding.get("route", "unknown")
        _check(type(priority) is int and 0 <= priority <= 100, "优先级应为 0 到 100 的整数")
        _check(isinstance(route, str) and route in ROUTES, "路由状态无效")
        additions[alias] = dict(node=node, id=sid, priority=priority, route=route)

    values = fleet.inspect({b["node"] for b in additions.values()})
    for alias, binding in additions.items():
        row = fleet.entry(values, binding)
        _check(row, f"{alias} · 节点不可达或服务未在节点登记")
        if not extend and alias == task["default"]:
            _check(row.get("state") in ("stopped", "running"), f"{alias} · 默认目标必须已停止或正在运行")
        else:
            _check(row.get("state") == "stopped", f"{alias} · 备用和追加目标必须已停止")
        _check(set(task["actions"]) <= set(_allowed(row)),
               f"{alias} · 操作超出节点声明的权限，旧节点繁忙时请稍后重试")
    task["targets"] = {**task["targets"], **additions}
    if "unavailable" in task:
        task["unavailable"] = {k: v for k, v in task["unavailable"].items() if k not in additions}
    return key, task, list(additions)


def _write_new(path, content):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as stream:
        try:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        except OSError:
            path.unlink(missing_ok=True)
            raise


def _check_no_placement(db, key):
    # A manual removal from nodes.json can leave a placement overriding the new default.
    previous = db.execute("SELECT 1 FROM placement WHERE task=?", (key,)).fetchone()
    _check(previous is None, "此任务 ID 仍有旧部署记录，请改用新 ID 或由管理员核实")


def _apply(fleet, key, task, aliases, actor):
    path = fleet.directory / "nodes.json"
    _check(stat.S_ISREG(path.lstat().st_mode) and stat.S_ISREG(fleet.db.lstat().st_mode),
           "登记文件或审计库无效")
    original = path.read_bytes()
    registry = loads_unique(original)
    _check(registry == fleet.registry, "登记表已变化，请刷新后重试")
    action = "extend" if key in registry["tasks"] else "register"
    registry["tasks"][key] = task
    content = (json.dumps(registry, ensure_ascii=False, indent=2) + "\n").encode()
    nonce = str(uuid.uuid4())
    backup = path.with_name(f"nodes.json.{nonce}.bak")
    stage = path.with_name(f".nodes.{nonce}.tmp")
    with closing(sqlite3.connect(fleet.db.resolve().as_uri() + "?mode=rw", uri=True)) as db:
        with db:
            if action == "register":
                db.execute("BEGIN IMMEDIATE")
                _check_no_placement(db, key)
            db.execute("INSERT INTO audit(request,actor,task,action,host,outcome) VALUES(?,?,?,?,?,?)",
                       (nonce, actor, key, action, ",".join(aliases), "pending"))
        outcome = "unconfirmed"
        try:
            _write_new(backup, original)
            _write_new(stage, content)
            try:
                _check(path.read_bytes() == original, "登记表已变化，请刷新后重试")
                os.replace(stage, path)
            finally:
                stage.unlink(missing_ok=True)
            outcome = "accepted"
        finally:
            with db:
                db.execute("UPDATE audit SET outcome=? WHERE request=?", (outcome, nonce))


def register(fleet, spec, *, apply=False, actor="cli"):
    """Validate or append one task. Reload Fleet after applying the change."""
    _check(type(apply) is bool, "apply 必须为布尔值")
    if apply:
        _check(not fleet.read_only, "请前往独立管理站登记服务")
        _check(_label(actor, 256), "操作员标识无效")
        try:
            with fleet.operation_lock():
                key, task, aliases = _plan(fleet, spec)
                _apply(fleet, key, task, aliases, actor)
        except (OSError, ValueError, sqlite3.Error):
            raise Refused("无法确认登记表与审计记录，请刷新后核对") from None
    else:
        key, _, aliases = _plan(fleet, spec)
        if key not in fleet.tasks and fleet.db.exists():
            try:
                _check(stat.S_ISREG(fleet.db.lstat().st_mode), "审计库无效")
                with closing(sqlite3.connect(fleet.db.resolve().as_uri() + "?mode=ro", uri=True)) as db:
                    _check_no_placement(db, key)
            except (OSError, sqlite3.Error):
                raise Refused("无法核实已有部署记录，请检查审计库") from None
    return dict(ok=True, applied=apply, id=key, targets=aliases,
                message="登记已保存，未启动服务" if apply else "登记预检通过，未写入任何配置")
