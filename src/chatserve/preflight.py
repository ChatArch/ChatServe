"""Pure placement decisions from one fresh, per-task inventory. Never start a service."""
from __future__ import annotations

from datetime import datetime, timezone

ROUTES = {
    "verified": "登记时已核实调用入口，本次未测试流量",
    "local": "仅限目标机本地调用，跨机访问需另接入口",
    "unknown": "调用入口未确认，选机不会改变流量",
}


def _candidate(name, binding, row, task):
    state = row.get("state", "unknown")
    if state not in ("running", "starting", "stopping", "failed", "stopped"):
        state = "unknown"
    cards = row.get("gpus", [])
    free = row.get("gpu_free_mib")
    detail = str(row.get("detail") or "")[:400]
    route = binding.get("route", "unknown")
    checks = []
    malformed = not isinstance(cards, list) or any(type(c) is not int or not 0 <= c < 1024 for c in cards)
    reports = row.get("checks", [])
    if not isinstance(reports, list):
        malformed = True
    else:
        for check in reports:
            if (not isinstance(check, dict) or type(check.get("ok")) is not bool
                    or not isinstance(check.get("key"), str) or not isinstance(check.get("detail"), str)):
                malformed = True
                break
            checks.append(dict(key=check["key"][:32], ok=check["ok"], detail=check["detail"][:300]))
    if not any(c["key"] == "service" for c in checks):
        checks.append(dict(key="service", ok=state != "unknown",
                           detail="节点状态已返回" if state != "unknown" else "节点不可达或服务未登记"))
    if not any(c["key"] == "runtime" for c in checks):
        checks.append(dict(key="runtime", ok=None, detail="节点未提供环境检查结果，请核实运行依赖"))
    if cards and not any(c["key"] == "gpu" for c in checks):
        checks.append(dict(key="gpu", ok=None, detail=detail or "节点未提供独立 GPU 检查结果"))
    actions = row.get("actions")
    allowed = (isinstance(actions, list) and "start" in actions and "start" in task["actions"]
               and row.get("can_start", True) is True)
    failed = next((c for c in checks if c["ok"] is False), None)
    if free is not None and (type(free) is not int or free < 0):
        malformed = True
    if malformed:
        reason = "节点检查数据无效"
    elif state != "stopped":
        reason = {"running": "任务已在运行", "starting": "正在启动", "stopping": "正在停止",
                  "failed": "服务异常，请先核实"}.get(state, detail or "节点不可达或服务未登记")
    elif failed:
        reason = failed["detail"] or "节点预检未通过"
    elif cards and free == 0:
        reason = "指定 GPU 无可用显存"
    elif not allowed:
        reason = detail if "start" in task["actions"] and detail else "当前没有启动权限或资源不可用"
    else:
        reason = ""
    checks.append(dict(key="route", ok=True if route == "verified" else None, detail=ROUTES[route]))
    return dict(host=name, node=binding["node"], state=state, gpus=[] if malformed else cards,
                gpu_free_mib=free if type(free) is int and free >= 0 else None, checks=checks,
                gpu_confirmed=bool(cards) and (row.get("can_start") is True or
                                              any(c["key"] == "gpu" and c["ok"] is True for c in checks)),
                priority=binding.get("priority", 50), route=route, eligible=not reason,
                reason=reason or "节点允许启动")


def plan(key, task, current, values):
    targets = []
    for name, binding in task["targets"].items():
        row = (values.get(binding["node"]) or {}).get(binding["id"], {})
        targets.append(_candidate(name, binding, row, task))
    stopped = all(t["state"] == "stopped" for t in targets)
    for name, reason in task.get("unavailable", {}).items():
        if name not in task["targets"]:
            targets.append(dict(host=name, node=name, state="unavailable", gpus=[], checks=[],
                                eligible=False, gpu_free_mib=None, route="unknown", reason=reason))

    gpu_task = any(t["gpus"] for t in targets)

    def rank(t):
        # Prefer a confirmed caller path, then policy, measured headroom and stability.
        free = t["gpu_free_mib"]
        return (t["route"] != "verified", t["priority"], -(free if free is not None else -1),
                t["host"] != current, t["host"])

    eligible = [t for t in targets if t["eligible"]]
    candidates = (t for t in eligible if not gpu_task or t["gpu_confirmed"])
    best = min(candidates, key=rank, default=None) if stopped else None
    if not stopped:
        summary = "部分实例未停止或状态未知，暂不推荐切换。"
    elif eligible and not best:
        summary = "其余目标缺少 GPU 检查结果，请手动核实卡位。"
    elif not best:
        summary = "没有满足启动条件的目标，请检查下面的阻塞原因。"
    else:
        summary = f"推荐 {best['host']}。{ROUTES[best['route']]}。"
    return dict(id=key, name=task["name"], current=current, targets=targets, summary=summary,
                recommended=best["host"] if best else None, observed_at=datetime.now(timezone.utc).isoformat(),
                can_switch=stopped and any(t["host"] != current for t in eligible))
