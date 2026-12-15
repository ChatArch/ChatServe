"""Single-request Linux node adapter for a forced SSH command (stdlib only).

Deploy this file and a private services.json on each worker. The request selects
a registered ID and action only. No command line, environment or paths come from
the client. The adapter never forwards SSH_ORIGINAL_COMMAND to a shell.
"""
from __future__ import annotations

import argparse
import fcntl
import http.client
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import subprocess
import sys
import time
import uuid
from contextlib import closing

WRITE = {"start", "stop", "restart"}
ACTIONS = WRITE | {"logs"}
PATH_REQUIREMENTS = {
    "files": (Path.is_file, os.R_OK, "所需文件不可读"),
    "executables": (Path.is_file, os.X_OK, "所需程序不可执行"),
    "directories": (Path.is_dir, os.R_OK | os.X_OK, "所需目录不可访问"),
}
ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,95}")
UNIT = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._@-]{0,200}\.service")
ERRORS = (ValueError, KeyError, TypeError, OSError, http.client.HTTPException,
          sqlite3.Error, subprocess.SubprocessError)


class Refused(Exception):
    """Operator-safe diagnostic, without subprocess output or credentials."""


def check(condition, message="节点登记信息无效"):
    if not condition:
        raise Refused(message)


def validate_requirements(requirements, gpus):
    check(isinstance(requirements, dict)
          and requirements.keys() <= PATH_REQUIREMENTS.keys() | {"min_gpu_memory_mib"})
    for key in PATH_REQUIREMENTS:
        paths = requirements.get(key, [])
        check(isinstance(paths, list) and len(paths) <= 128)
        for path in paths:
            check(isinstance(path, str) and path.isprintable() and Path(path).is_absolute()
                  and ".." not in Path(path).parts and len(path.encode("utf-8")) < 4096)
    if "min_gpu_memory_mib" in requirements:
        memory = requirements["min_gpu_memory_mib"]
        check(gpus and type(memory) is int and 0 < memory < 2**31)


def runtime_block(item):
    """Check registered prerequisites as the service user, without reading or executing them."""
    requirements = item.get("requirements", {})
    for key, (matches, mode, message) in PATH_REQUIREMENTS.items():
        for path in requirements.get(key, []):
            try:
                if not matches(Path(path)) or not os.access(path, mode):
                    return message
            except OSError:
                return message
    return ""


def load_registry(path):
    info = path.lstat()
    check(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
          and not info.st_mode & 0o022 and info.st_size <= 256 * 1024)
    items = json.loads(path.read_text())["services"]
    check(isinstance(items, list) and 0 < len(items) <= 128)
    registry, targets = {}, set()
    for item in items:
        key = item["id"]
        check(ID.fullmatch(key) and key not in registry)
        check(isinstance(item["name"], str) and 0 < len(item["name"]) <= 128)
        check(isinstance(item.get("actions", []), list) and set(item.get("actions", [])) <= ACTIONS)
        gpus = item.get("gpus", [])
        check(isinstance(gpus, list) and all(type(i) is int and 0 <= i < 1024 for i in gpus))
        validate_requirements(item.get("requirements", {}), gpus)
        if "port" in item:
            check(type(item["port"]) is int and 0 < item["port"] < 65536)
        if "probe" in item:
            check("port" in item and item["probe"] in ("voice", "vllm"))
            check(item["model" if item["probe"] == "vllm" else "provider"])
        if item["manager"] == "systemd-user":
            target = item["unit"]
            check(UNIT.fullmatch(target))
        else:
            check(item["manager"] == "tmux" and "port" in item)
            target = item["session"]
            check(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}", target))
            check(item["pane_command"] and ID.fullmatch(item["arg"]))
            for field in ("launcher", "log", "cleanup"):
                if field in item or field != "cleanup":
                    check(Path(item[field]).is_absolute())
        check(target not in targets)
        targets.add(target)
        registry[key] = item
    return registry


def run(*args, timeout=5, allow_failure=False):
    proc = subprocess.run(
        args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        timeout=timeout, text=True, encoding="utf-8", errors="replace",
        env={"HOME": str(Path.home()), "LANG": "C.UTF-8", "PATH": "/usr/local/bin:/usr/bin:/bin",
             "XDG_RUNTIME_DIR": f"/run/user/{os.getuid()}"})
    check(not proc.returncode or allow_failure, "节点命令未完成，请查看服务日志")
    return proc


def gpu_usage():
    """Map physical index to (used MiB, compute PIDs, total MiB, free MiB)."""
    rows = run("nvidia-smi", "--query-gpu=index,uuid,memory.used,memory.total,memory.free",
               "--format=csv,noheader,nounits")
    stats, index = {}, {}
    for row in rows.stdout.splitlines():
        number, device, memory, *capacity = (part.strip() for part in row.split(","))
        card, used = int(number), int(memory)
        check(card >= 0 and card not in stats and device and device not in index and used >= 0,
              "GPU 状态未确认")
        # A legacy three-column reading can block a busy card but cannot prove capacity.
        total, free = map(int, capacity) if capacity else (None, None)
        if total is not None:
            check(total > 0 and used <= total and 0 <= free <= total, "GPU 显存状态未确认")
        index[device] = card
        stats[card] = (used, [], total, free)
    pids = run("nvidia-smi", "--query-compute-apps=gpu_uuid,pid", "--format=csv,noheader,nounits")
    for row in pids.stdout.splitlines():
        device, pid = (part.strip() for part in row.split(","))
        stats[index[device]][1].append(int(pid))
    return stats


def gpu_block(item, stats, owned=None):
    minimum = item.get("requirements", {}).get("min_gpu_memory_mib")
    for i in item.get("gpus", []):
        if i not in stats:
            return f"GPU {i} 状态未确认"
        memory, pids = stats[i][:2]
        if len(stats[i]) >= 4 and stats[i][3] == 0 and not owned:
            return f"GPU {i} 无可用显存"
        if minimum:
            if len(stats[i]) < 3 or stats[i][2] is None:
                return f"GPU {i} 总显存未确认"
            if stats[i][2] < minimum:
                return f"GPU {i} 总显存不足 {minimum} MiB"
        if (pids and not (owned and all(owned(p) for p in pids))) or (not pids and memory > 256):
            return f"GPU {i} 已占用 {memory} MiB"
    return ""


def listener(port):
    return run("ss", "-H", "-lntp", f"sport = :{port}").stdout.strip()


def systemd(item):
    data = run("systemctl", "--user", "show", "--no-pager", "-p",
               "Id,LoadState,ActiveState,MainPID,SubState,ControlGroup", item["unit"]).stdout
    s = dict(line.split("=", 1) for line in data.splitlines() if "=" in line)
    check(s["Id"] == item["unit"] and s["LoadState"] == "loaded", "未找到已登记的单元")
    state = {"activating": "starting", "deactivating": "stopping", "failed": "failed",
             "reloading": "starting"}.get(s["ActiveState"], "unknown")
    if s["ActiveState"] == "active" and s["SubState"] == "running" and int(s["MainPID"]) > 0:
        state = "running"
    if s["ActiveState"] == "inactive" and s["SubState"] == "dead" and s["MainPID"] == "0":
        state = "stopped"
    return state, s


def pane(item):
    """Use an exact session and a single pane with its original launch command."""
    proc = run("tmux", "list-panes", "-s", "-t", "="+item["session"]+":", "-F",
               "#{session_name}\t#{pane_id}\t#{pane_pid}\t#{pane_start_command}", allow_failure=True)
    if proc.returncode:
        # A host may have no tmux server while its models are stopped.
        listing = run("tmux", "list-sessions", "-F", "#{session_name}", allow_failure=True)
        check(item["session"] not in listing.stdout.splitlines(), "会话信息不完整")
        return None
    check(len(proc.stdout.splitlines()) == 1, "会话含额外窗口或面板")
    session, target, pid, command = proc.stdout.rstrip("\n").split("\t", 3)
    # Some tmux releases quote the single shell-command argument in this format.
    registered = item["pane_command"]
    check(session == item["session"] and re.fullmatch(r"%\d+", target) and
          command in (registered, f'"{registered}"'), "会话与登记的启动脚本不匹配")
    return target, int(pid)


def belongs(owner, pid):
    """Verify cgroup membership or ancestry, not merely a command name."""
    if isinstance(owner, dict):
        group = owner.get("ControlGroup", "")
        if not group or group == "/":
            return False
        groups = Path(f"/proc/{pid}/cgroup").read_text().splitlines()
        return any(g.split(":", 2)[-1] == group for g in groups)
    for _ in range(30):
        if pid == owner[1]:
            return True
        if pid <= 1:
            break
        pid = int(Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[1])
    return False


def inspect(item):
    if item["manager"] == "systemd-user":
        state, owner = systemd(item)
    else:
        owner = pane(item)
        state = "running" if owner else "stopped"
    if "port" in item:
        sockets = listener(item["port"])
        if not sockets and state == "running":
            state = "starting"
        if sockets:
            for row in sockets.splitlines():
                pids = re.findall(r"pid=(\d+)", row)
                check(state not in ("stopped", "failed") and pids and
                      all(belongs(owner, int(p)) for p in pids), "端口归属未确认")
            if state == "running" and item.get("probe"):
                try:
                    probe(item, idle=False)
                except (OSError, http.client.HTTPException):
                    state = "starting"
    return state, owner


def describe(item, stats):
    result = {k: item[k] for k in ("id", "name", "manager")}
    cards = item.get("gpus", [])
    actions = set(item.get("actions", []))
    result["declared_actions"] = sorted(actions)
    try:
        state, owner = inspect(item)
        detail = "尚未确认服务就绪" if state == "starting" else ""
    except (Refused, *ERRORS) as exc:
        state = "unknown"
        detail = str(exc) if isinstance(exc, Refused) else "未能确认服务状态"
    confirmed = state in ("running", "stopped", "failed")
    checks = [dict(key="service", ok=confirmed, detail="服务状态已确认" if confirmed else detail or "状态未确认")]
    if "port" in item:
        checks.append(dict(key="port", ok=confirmed, detail=(
            "端口归属已确认" if state == "running" else "端口空闲" if confirmed else "端口状态未确认")))
    block = runtime_block(item)
    if any(item.get("requirements", {}).get(key) for key in PATH_REQUIREMENTS):
        checks.append(dict(key="runtime", ok=not block, detail=block or "文件、程序及目录检查通过"))
    if cards:
        try:
            owned = (lambda pid: belongs(owner, pid)) if state == "running" else None
            gpu_error = gpu_block(item, stats, owned)
        except (Refused, *ERRORS):
            gpu_error = "GPU 进程归属未确认"
        checks.append(dict(key="gpu", ok=not gpu_error, detail=gpu_error or "GPU 检查通过"))
        if all(n in stats and len(stats[n]) == 4 and stats[n][3] is not None for n in cards):
            result["gpu_free_mib"] = min(stats[n][3] for n in cards)
        block = block or gpu_error
    if block:
        detail = detail or block
        actions -= {"start", "restart"}
    elif not detail and cards:
        detail = " · ".join(f"GPU {n} {stats[n][0]} MiB" if n in stats
                            else f"GPU {n} 未知" for n in cards)
    if not confirmed:
        actions -= WRITE
    result.update(state=state, detail=detail, gpus=cards, checks=checks, actions=sorted(actions),
                  can_start=not block and state in ("stopped", "failed") and "start" in actions)
    return result


def http_get(port, path):
    """Only local, registered endpoints; no proxy environment or redirects."""
    with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=1)) as conn:
        conn.request("GET", path, headers={"Connection": "close"})
        res = conn.getresponse()
        check(res.status == 200, "未能验证服务健康状态")
        body = res.read(2_097_153)
        check(len(body) <= 2_097_152, "状态响应过大")
        return body.decode("utf-8")


def probe(item, *, idle):
    port = item.get("port")
    if item.get("probe") == "vllm":
        http_get(port, "/health")
        metrics = http_get(port, "/metrics")
        found = set()
        for line in metrics.splitlines():
            m = re.fullmatch(r'vllm:num_requests_(running|waiting)\{(.*)\}\s+(\S+)(?:\s+.*)?', line)
            if m:
                labels = m.group(2)
                check(re.search(r'(?:^|,)\s*model_name="'+re.escape(item["model"])+r'"(?:,|$)', labels),
                      "模型身份不匹配")
                if idle:
                    check(float(m.group(3)) == 0, "仍有推理请求运行或排队")
                found.add(m.group(1))
        check(len(found) == 2, "推理队列状态未确认")
    if item.get("probe") == "voice":
        info = json.loads(http_get(port, "/healthz"))
        check(info.get("provider") == item["provider"] and info.get("status") == "ready",
              "语音服务身份或就绪状态未确认")
        if idle:
            check(info.get("busy", False) is False, "仍有语音请求正在处理")


def ensure_idle(item):
    probe(item, idle=True)
    check(not run("ss", "-Htn", "state", "established", f"sport = :{item['port']}").stdout.strip(),
          "服务仍有连接，请稍后再试")


def require_startable(item, owned=None):
    block = runtime_block(item)
    check(not block, block)
    if item.get("gpus"):
        block = gpu_block(item, gpu_usage(), owned)
        check(not block, block)


def start(item):
    state, _ = inspect(item)
    check(state in ("stopped", "failed"), "启动前未确认服务已停止")
    require_startable(item)
    if item["manager"] == "systemd-user":
        run("systemctl", "--user", "--no-block", "start", item["unit"])
    else:
        run("/bin/bash", item["launcher"], item["arg"])
        check(pane(item), "没有确认新会话，请查看日志")
    return "启动请求已提交，请刷新状态并确认就绪"


def stop(item, owner):
    if item.get("probe"):
        ensure_idle(item)
        time.sleep(1)
        ensure_idle(item)
    current, actual = inspect(item)
    check(current == "running" and owner == actual, "服务进程已变化，请刷新后重试")
    if item["manager"] == "systemd-user":
        run("systemctl", "--user", "--no-block", "stop", item["unit"])
    else:
        run("tmux", "send-keys", "-t", owner[0], "C-c")
    deadline = time.monotonic() + 42
    while time.monotonic() < deadline:
        time.sleep(0.7)
        # A listener may briefly outlive its parent during graceful shutdown.
        if "port" in item and listener(item["port"]):
            continue
        if inspect(item)[0] == "stopped":
            if item["manager"] == "tmux" and "cleanup" in item:
                run("/bin/bash", item["cleanup"], str(item["port"]))
            return
    raise Refused("尚未确认停止，已中止后续操作，请复查")


def change(item, action):
    state, owner = inspect(item)
    if action == "start":
        return start(item)
    check(state == "running", "仅可停止或重启已确认运行的服务")
    if action == "restart":
        require_startable(item, lambda pid: belongs(owner, pid))
    stop(item, owner)
    if action == "restart":
        try:
            return start(item)
        except (Refused, *ERRORS) as exc:
            raise Refused("服务已停止，重新启动未确认，请查看卡位与日志") from exc
    return "已确认停止"


# Drop sensitive lines as a whole, including request payloads and generated text.
PRIVATE = re.compile(
    r"(?i)token|password|passwd|authorization|bearer|cookie|secret|api[._ -]?key|sk-[\w-]+|"
    r"private key|prompt(?! throughput)|completion[s]?['\"]?\s*[:=]|input[_ -]?text|transcript|"
    r"['\"](?:text|content|messages|audio|voice|instruction|user)['\"]\s*:|"
    r"\b(?:text|message|input|payload|output|key)\s*[:=]|https?://|[a-zA-Z0-9+/=_-]{40,}")
ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")


def logs(item):
    if item["manager"] == "systemd-user":
        text = run("journalctl", "--user", "-u", item["unit"], "-n", "100",
                   "--no-pager", "-o", "short-iso").stdout
    else:
        fd = os.open(item["log"], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(fd)
            check(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid(), "日志文件不可读")
            stream.seek(max(0, info.st_size - 131072))
            if stream.tell():
                stream.readline(131072)
            text = stream.read(131072).decode("utf-8", errors="replace")
    safe = []
    for raw in text.splitlines()[-100:]:
        line = "".join(c for c in ANSI.sub("", raw) if c.isprintable())
        if PRIVATE.search(line) or len(line) > 1000:
            line = "[敏感或过长内容已隐藏]"
        else:
            line = re.sub(r"\b(?:\d{1,3}\.){3}\d{1,3}\b", "[IP]", line)
            line = re.sub(r"/(?:home|Users)/[^/ ]+", "~", line)
            line = re.sub(r"\?[^\s]+", "?…", line)
        safe.append(line)
    return "\n".join(safe)[-24000:]


def check_peers(item, registry):
    """A submitted unit may be starting before memory usage becomes visible."""
    for peer in registry.values():
        if peer["id"] == item["id"] or not set(item.get("gpus", ())).intersection(peer.get("gpus", ())):
            continue
        # Check the unit or session directly. Port ownership may legitimately
        # point to the current service when a peer uses the same listener.
        if peer["manager"] == "systemd-user":
            idle = systemd(peer)[0] in ("stopped", "failed")
        else:
            idle = pane(peer) is None
        check(idle, "同卡任务尚未停止，请稍后重试")


def dispatch(request, path):
    check(isinstance(request, dict) and set(request) <= {"action", "id", "request_id"}, "请求格式无效")
    action = request.get("action")
    check(action in ACTIONS | {"list"}, "未授权的操作")
    registry = load_registry(path)
    if action == "list":
        stats = {}
        if any(item.get("gpus") for item in registry.values()):
            try:
                stats = gpu_usage()
            except (Refused, *ERRORS):
                pass  # Missing card status must never enable a GPU start.
        rows = [describe(item, stats) for item in registry.values()]
        claimed = {i for row in rows if row["state"] in ("running", "starting", "stopping")
                   for i in row["gpus"]}
        for row in rows:
            if row["can_start"] and claimed.intersection(row["gpus"]):
                row.update(can_start=False, detail="同卡任务尚未停止")
                row["actions"] = [a for a in row["actions"] if a not in ("start", "restart")]
                row["checks"].append(dict(key="peer", ok=False, detail=row["detail"]))
        return {"ok": True, "services": rows}
    item = registry.get(request.get("id"))
    check(item and action in item.get("actions", []), "未登记的服务或操作")
    if action == "logs":
        return {"ok": True, "logs": logs(item)}
    nonce = str(uuid.UUID(request["request_id"]))
    with (path.parent / "node.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Refused("节点正在执行其他操作，请稍后重试") from None
        with closing(sqlite3.connect(path.parent / "node.sqlite3")) as db:
            db.execute("CREATE TABLE IF NOT EXISTS requests(id TEXT PRIMARY KEY, "
                       "service TEXT, action TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP)")
            try:
                with db:
                    db.execute("INSERT INTO requests(id,service,action) VALUES (?,?,?)",
                               (nonce, item["id"], action))
            except sqlite3.IntegrityError:
                raise Refused("请求已处理，请刷新后核对") from None
        if action in ("start", "restart"):
            check_peers(item, registry)
        return {"ok": True, "message": change(item, action)}


def main():
    os.umask(0o077)
    root = Path(os.environ.get("CHATARCH_HOME", Path.home() / ".chatarch"))
    parser = argparse.ArgumentParser(description="Process one registered service request on stdin.")
    parser.add_argument("--registry", type=Path, default=root / "chatserve" / "services.json")
    args = parser.parse_args()
    try:
        data = sys.stdin.buffer.readline(4097)
        check(len(data) <= 4096, "请求过大")
        result = dispatch(json.loads(data), args.registry)
    except Refused as exc:
        result = {"ok": False, "error": str(exc)}
    except Exception:
        result = {"ok": False, "error": "无法确认请求或节点状态，请检查登记信息与日志"}
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
