import { createChatLoginClient } from "/auth/assets/client.js";
import { diskSummary, driveRows, field } from "./storage.js";

const auth = createChatLoginClient({ timeoutMs: 20000 });
const mutations = createChatLoginClient({ timeoutMs: 115000 });
const $ = selector => document.querySelector(selector);
const base = document.body.dataset.module;
const servers = base ? base + "/" : "/servers";
const tasks = base ? base + "/tasks" : "/";
const inventory = location.pathname.replace(/\/$/, "") === (base || servers);
const dialog = $("dialog");
const grid = $("#grid");
const login = "/auth/?next=" + (inventory ? servers : tasks);
const labels = {
  start: "启动", stop: "停止", restart: "重启", logs: "日志", target: "切换服务器",
  running: "运行中", stopped: "已停止", starting: "启动中", stopping: "停止中",
  unknown: "状态未知", failed: "异常"
};
const pageTitle = inventory ? "服务器状态" : "服务任务";
const categories = inventory ? ["全部", "在线", "待核实", "有 GPU"] : ["全部", "运行中", "已停止", "其他"];
let rows = [], selected = 0, observed, loading = false, busy = false, stale = false;
let loaded = false, lastErrors = [], poll;
let snapshot = null;

function node(tag, cls, ...children) {
  const el = document.createElement(tag);
  if (cls) el.className = cls;
  el.append(...children);
  return el;
}

function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  const use = document.createElementNS(svg.namespaceURI, "use");
  use.setAttribute("href", "#i-" + name);
  svg.append(use);
  svg.classList.add("icon");
  svg.setAttribute("aria-hidden", "true");
  return svg;
}

function button(text, act, cls = "", symbol = "") {
  const el = node("button", cls, text);
  if (symbol) el.prepend(icon(symbol));
  el.addEventListener("click", act);
  return el;
}

function info(el, value) {
  el.textContent = value || "";
  el.hidden = !value;
}

function stamp(value) {
  const date = new Date(value);
  if (!value || !Number.isFinite(+date)) return "时间未知";
  return date.toLocaleString("zh-CN", { hour12: false });
}

function errorMessage(e) {
  if (e.status === 401) location.replace(login);
  return e.name === "OperatorError" ? e.message : "请求失败或超时，请检查连接后刷新。";
}

async function api(url, body) {
  const client = body ? mutations : auth;
  const response = await client.request(base + url, body ? {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body)
  } : {});
  if (response.status === 401) {
    location.replace(login);
    throw new Error();
  }
  const value = await response.json();
  if (!response.ok || value.ok === false) {
    const error = new Error(typeof value.error === "string" ? value.error :
      (typeof value.detail === "string" ? value.detail : "操作失败，HTTP " + response.status));
    error.name = "OperatorError";
    throw error;
  }
  return value;
}

function endpoint(row, action) {
  return "/api/services/" + encodeURIComponent(row.id) + "/" + action;
}

function openDialog(title, cls = "") {
  $("#dialog-title").textContent = title;
  dialog.className = cls;
  $("#body").replaceChildren();
  $("#buttons").replaceChildren();
  dialog.showModal();
}

function readLogs(row) {
  openDialog(row.name + " · 日志", "wide");
  const pre = node("pre");
  pre.tabIndex = 0;
  const time = node("span", "muted");
  const refresh = button("刷新日志", read, "", "refresh");
  $("#body").append(pre);
  $("#buttons").append(time, refresh);

  async function read() {
    if (refresh.disabled) return;
    refresh.disabled = true;
    pre.textContent = "正在读取日志…";
    time.textContent = "";
    try {
      const data = await api(endpoint(row, "logs"));
      pre.textContent = data.logs || "暂无日志";
      pre.scrollTop = pre.scrollHeight;
      time.textContent = "读取于 " + stamp(Date.now());
    } catch (e) {
      pre.textContent = errorMessage(e);
    } finally {
      refresh.disabled = false;
    }
  }
  read();
}

function hostLink(host) {
  const link = node("a", "host", host, icon("link"));
  link.href = servers + "#" + encodeURIComponent(host);
  link.title = "查看 " + host + " 服务器状态";
  return link;
}

function gpuLabel(ids) {
  return ids?.length ? "GPU " + ids.map(x => "#" + x).join(" · ") : "未指定 GPU";
}

// Placement hints are read-only. Only the worker can allow an operation.
function gpuHint(host, ids) {
  const line = node("small", "gpu-hint");
  const machine = snapshot?.servers.find(s => s.display_name.toLowerCase() === host.toLowerCase());
  if (!machine || !ids?.length) {
    line.hidden = true;
    return line;
  }
  if (!fresh(machine, snapshot.generated_at)) {
    line.classList.add("caution");
    line.textContent = "缺少近期显存快照 · " + observation(machine, snapshot.generated_at);
    return line;
  }
  const values = ids.map(index => {
    const gpu = machine.gpus[index];
    if (!gpu || !Number.isFinite(gpu.memory_used_mib) || !gpu.memory_total_mib) return null;
    return Math.max(0, gpu.memory_total_mib - gpu.memory_used_mib);
  });
  if (values.includes(null)) {
    line.textContent = "快照未提供该卡位的显存数据";
    return line;
  }
  const label = values.length > 1 ? "单卡最少剩余" : "显存剩余";
  line.textContent = label + " " + (Math.min(...values) / 1024).toFixed(1) + " GiB · 快照 " +
    stamp(machine.last_success_at || snapshot.generated_at);
  return line;
}

function placement(row, confirm) {
  const targets = row.targets || [];
  const switchable = row.state === "stopped";
  const select = node("select");
  const description = node("p", "muted");
  select.setAttribute("aria-label", "目标服务器");
  select.add(new Option("请选择目标服务器", ""));
  const list = node("div", "choices");
  for (const item of targets) {
    const current = item.host === row.host;
    const option = new Option(item.host + (current ? "（当前）" : ""), item.host);
    option.disabled = current || !item.available;
    select.add(option);
    const choice = node("div", "choice", hostLink(item.host),
      node("span", "muted", gpuLabel(item.gpus)),
      node("span", current || item.available ? "reason" : "reason caution",
        current ? "当前部署" : item.reason || (item.available ? "可切换" : "暂不可用")));
    choice.append(gpuHint(item.host, item.gpus));
    list.append(choice);
  }
  select.disabled = !switchable || !targets.some(t => t.host !== row.host && t.available);
  confirm.disabled = true;
  confirm.hidden = select.disabled;
  select.onchange = () => {
    confirm.disabled = !select.value;
    description.textContent = select.value ?
      row.host + " → " + select.value + "，切换后需手动启动任务。" : "";
  };
  $("#body").append(node("p", "", !switchable ? "请先确认任务已停止，再切换部署服务器。" :
    select.disabled ? "当前没有其他可用的部署服务器。" : "切换只会修改任务的部署目标。"),
    list, select, description);
  return select;
}

function confirmAction(row, action) {
  if (busy || stale) return;
  openDialog(labels[action] + " · " + row.name);
  const target = action === "target";
  const confirm = button("确认" + labels[action], submit, action === "stop" ? "danger" : "primary");
  const select = target ? placement(row, confirm) : null;
  if (!target) {
    $("#body").append(node("p", "", "将在 " + row.host + " 上" + labels[action] + "此任务。"),
      node("p", "muted", [row.manager, gpuLabel(row.gpus)].join("  ·  ")));
    if (action !== "start") $("#body").append(node("p", "caution", "操作可能中断正在处理的请求，请先确认任务已空闲。"));
  }
  const ack = row.requires_ack && ["stop", "restart"].includes(action);
  if (ack) {
    const box = node("input");
    box.type = "checkbox";
    confirm.disabled = true;
    box.onchange = () => { confirm.disabled = !box.checked; };
    $("#body").append(node("label", "risk-check", box,
      "此后端没有可靠的请求计数。我已核对业务，确认可以中断尚未完成的请求。"));
  }
  const cancel = button(confirm.hidden ? "关闭" : "取消", () => dialog.close());
  $("#buttons").append(cancel, confirm);

  async function submit() {
    if (busy || confirm.disabled) return;
    if (stale || !rows.includes(row)) {
      dialog.close();
      $("#notice").className = "message warn";
      info($("#notice"), "任务状态已更新，请重新选择操作。");
      $("#notice").scrollIntoView({ block: "nearest" });
      return;
    }
    busy = true;
    grid.inert = true;
    confirm.disabled = true;
    cancel.disabled = true;
    $("#close").disabled = true;
    $("#refresh").disabled = true;
    $("#logout").disabled = true;
    if (select) select.disabled = true;
    confirm.textContent = "正在提交…";
    const message = $("#notice");
    const prefix = row.name + " · " + labels[action] + "　";
    try {
      const body = { request_id: crypto.randomUUID(), expected_host: row.host };
      if (select) body.host = select.value;
      if (ack) body.acknowledge_interruption = true;
      const result = await api(endpoint(row, action), body);
      message.className = "message ok";
      info(message, prefix + (result.message || "请求已提交，正在重新读取状态。"));
    } catch (e) {
      message.className = "message warn";
      info(message, prefix + errorMessage(e) +
        (e.name === "OperatorError" ? "" : " 操作结果未知，请先核对状态，勿重复提交。"));
    } finally {
      busy = false;
      $("#close").disabled = false;
      $("#logout").disabled = false;
      dialog.close();
      message.scrollIntoView({ block: "nearest" });
      await load();
      grid.inert = false;
    }
  }
}

function pill(text, tone) {
  return node("span", "pill " + tone, text);
}

function taskCard(r) {
  const card = node("article", "task");
  const tone = { running: "ok", stopped: "idle", failed: "red", starting: "blue", stopping: "blue" };
  const actions = r.actions || [];
  const state = stale ? "unknown" : r.state;
  const identity = node("div", "identity", node("h2", "", r.name), node("small", "mono", r.id));
  card.append(node("div", "head", identity, pill(labels[state] || labels.unknown, tone[state] || "warn")));
  const resource = node("div", "resource", icon("node"), hostLink(r.host));
  if (r.gpus?.length) resource.append(node("span", "gpu", gpuLabel(r.gpus)));
  if (!base) {
    const move = button("切换", () => confirmAction(r, "target"), "switch", "move");
    move.disabled = stale || !r.targets?.length;
    move.setAttribute("aria-label", "切换部署服务器");
    resource.append(move);
  }
  resource.append(gpuHint(r.host, r.gpus));
  card.append(resource);
  if (r.checkpoint) {
    const path = node("span", "path", r.checkpoint);
    path.title = r.checkpoint;
    card.append(node("div", "checkpoint", "模型", path));
  }
  const detail = stale ? "上次读取失败，请刷新后再操作。" : r.detail || (actions.length ? "" : "无可用操作");
  card.append(node("p", "details", node("span", "tag", r.manager), detail));
  const buttons = node("div", "actions");
  for (const act of base ? ["logs"] : ["start", "stop", "restart", "logs"]) {
    const enabled = actions.includes(act) && (act === "logs" || (!stale && (
      (act === "start" && ["stopped", "failed"].includes(state)) ||
      (["stop", "restart"].includes(act) && state === "running"))));
    const el = button(labels[act], () => act === "logs" ? readLogs(r) : confirmAction(r, act),
      act === "start" && enabled ? "primary" : act, act === "restart" ? "refresh" : act);
    el.disabled = !enabled;
    if (!enabled) el.title = actions.includes(act) ? "当前状态不允许" + labels[act] : "该操作暂不可用";
    buttons.append(el);
  }
  card.append(buttons);
  return card;
}

// ChatGlance reports cached measurements separately from the latest probe.
const expired = value => !value || !Number.isFinite(Date.parse(value)) ||
  Date.now() - Date.parse(value) > 75 * 60000;
const fresh = (r, source = observed) => !stale && !expired(source) && r.status === "online" &&
  r.data_state === "fresh" && !expired(r.last_success_at || source);
const pct = val => Number.isFinite(val) ? (val > 0 && val < 0.05 ? "<0.1%" : +val.toFixed(1) + "%") : "—";
const bytes = val => {
  if (!Number.isFinite(val)) return "—";
  const unit = Math.max(0, Math.min(5, Math.floor(Math.log2(val || 1) / 10)));
  return +(val / 1024 ** unit).toFixed(1) + " " + ["B","KiB","MiB","GiB","TiB","PiB"][unit];
};
function uptime(seconds) {
  if (!Number.isFinite(seconds)) return "—";
  const hours = Math.floor(seconds / 3600);
  return Math.floor(hours / 24) + " 天 " + hours % 24 + " 小时";
}

function observation(r, source = observed) {
  if (fresh(r, source)) return "采集于 " + stamp(r.last_success_at || source);
  if (r.data_state === "unavailable" || !r.last_success_at) return "无可用快照";
  return "历史数据 · 最后成功 " + stamp(r.last_success_at);
}

function metric(title, percent, caption) {
  const bar = node("progress", Number.isFinite(percent) ? percent >= 90 ? "high" : "" : "missing");
  bar.max = 100;
  bar.value = Number.isFinite(percent) ? percent : 0;
  bar.setAttribute("aria-label", title);
  return node("div", "metric reading", node("span", "", title), node("span", "caption", caption),
    node("strong", "", pct(percent)), bar);
}

function capacityLabel(r) {
  const { count, total } = diskSummary(r.devices);
  if (!count) return "硬盘数量未知";
  return count + " 块硬盘" + (total === null ? "" : " · " + bytes(total));
}

function serverCard(r) {
  const current = fresh(r);
  const card = node("article", "machine" + (current ? "" : " old"));
  const root = r.disks.find(d => d.mountpoint === "/");
  const primary = root || r.disks[0];
  const title = node("div", "identity", node("h2", "", r.display_name), node("small", "mono", r.ip || "—"));
  const status = current ? "在线" : r.status === "unreachable" ? "不可达" : "待核实";
  card.append(node("div", "head", title, pill(status, current ? "ok" : "warn")),
    node("p", current ? "muted" : "caution", observation(r)),
    metric("CPU", r.cpu.usage_percent, (r.cpu.cores ?? "—") + " 核 · 负载 " + (r.cpu.load1 ?? "—")),
    metric("内存", r.memory.used_percent, bytes(r.memory.available_bytes) + " 可用 / " + bytes(r.memory.total_bytes)),
    metric(root ? "根目录" : primary?.mountpoint || "挂载点", primary?.used_percent,
      primary ? bytes(primary.available_bytes) + " 可用 / " + bytes(primary.size_bytes) : "无挂载数据"));
  const storage = button(capacityLabel(r), () => machineDetails(r, "drives"), "storage", "drive");
  storage.title = "查看硬盘原始容量、挂载目录与块设备";
  storage.append(node("span", "", r.disks.length ? r.disks.length + " 个挂载点" : "无挂载数据"), icon("next"));
  card.append(storage);
  if (r.gpus.length) {
    const groups = node("div", "gpu-bars");
    for (const [index, g] of r.gpus.entries()) {
      const usage = g.memory_total_mib && Number.isFinite(g.memory_used_mib) ?
        g.memory_used_mib / g.memory_total_mib * 100 : null;
      const bar = node("progress", usage >= 90 ? "high" : "");
      bar.max = 100;
      bar.value = usage ?? 0;
      const label = "#" + index;
      const cell = node("div", "", label, usage === null ? node("span", "no-vram", "—") : bar);
      cell.title = "GPU " + label + " · 显存 " + pct(usage);
      bar.setAttribute("aria-label", cell.title);
      groups.append(cell);
    }
    const hasMemory = r.gpus.some(g => g.memory_total_mib && Number.isFinite(g.memory_used_mib));
    card.append(node("div", "metric gpu-chart", node("span", "", "显存"),
      hasMemory ? groups : node("span", "caption", "未采集显存用量")));
  }
  const gpus = node("span", "gpu", r.gpus.length ? r.gpus.length + " 张 GPU" : "无 GPU 数据");
  const detail = button("资源详情", () => machineDetails(r, "system"), "link");
  detail.append(icon("next"));
  card.append(node("div", "machine-foot", gpus, detail));
  return card;
}

function table(columns, values) {
  const el = node("table");
  el.createTHead().append(node("tr", "", ...columns.map(v => node("th", "", v))));
  const body = el.createTBody();
  for (const row of values) {
    body.append(node("tr", "", ...row.map((v, i) => {
      const cell = node("td", "", v === "" || v == null ? "—" : v);
      cell.dataset.label = columns[i];
      return cell;
    })));
  }
  return node("div", "scroll", el);
}

function drivePanel(r, panel) {
  const drives = driveRows(r.devices, r.getdevices);
  // Keep mapped volumes below the whole disks included in the total.
  drives.sort((a, b) => Number(a.type === "逻辑卷") - Number(b.type === "逻辑卷"));
  panel.append(node("h3", "", capacityLabel(r)), node("p", "muted",
    "容量按整盘统计。查看可用空间请切换到「挂载目录」。"));
  panel.append(drives.length ?
    table(["设备 / 型号","类型","容量","通电时间","逻辑卷","挂载目录"], drives.map(d => [
      node("span", "device", d.device || "—", node("small", "", d.model || "")),
      [d.type, d.bus === "NVME" ? "NVMe" : d.bus].filter(Boolean).join(" · "),
      Number.isFinite(d.capacity) ? bytes(d.capacity) : d.size, d.power, d.volume, d.mounts
    ])) : node("p", "muted", "暂无硬盘摘要"));
}

function mountPanel(r, panel) {
  panel.append(node("h3", "", "挂载目录容量"), r.disks.length ?
    table(["挂载点","设备 / 来源","类型","总量","已用","可用","占用"], r.disks.map(d => [
      d.mountpoint, d.filesystem, d.type, bytes(d.size_bytes), bytes(d.used_bytes),
      bytes(d.available_bytes), pct(d.used_percent)
    ])) : node("p", "muted", "暂无挂载目录数据"));
}

function blockPanel(r, panel) {
  panel.append(node("h3", "", "块设备与分区 · lsblk"), r.devices?.length ?
    table(["名称","类型","容量","挂载点","文件系统","型号","总线"], r.devices.map(d => [
      d.name, d.type, bytes(d.size_bytes), field(d.mountpoint), d.fstype, d.model, d.tran
    ])) : node("p", "muted", "暂无块设备数据"));
}

function systemPanel(r, body) {
  const list = node("dl");
  for (const [label, value] of [
    ["IP 地址", r.ip], ["内核", r.kernel], ["运行时间", uptime(r.uptime_seconds)], ["上次启动", stamp(r.last_reboot)],
    ["CPU", (r.cpu.cores ?? "—") + " 核 · " + pct(r.cpu.usage_percent)],
    ["负载 1 / 5 / 15 分钟", [r.cpu.load1, r.cpu.load5, r.cpu.load15].map(v => v ?? "—").join(" / ")],
    ["内存可用 / 总量", bytes(r.memory.available_bytes) + " / " + bytes(r.memory.total_bytes)],
    ["交换空间已用 / 总量", bytes(r.memory.swap_used_bytes) + " / " + bytes(r.memory.swap_total_bytes)]
  ]) list.append(node("dt", "", label), node("dd", "", value || "—"));
  body.append(list, node("h3", "", "GPU 详情"));
  const mib = v => Number.isFinite(v) ? bytes(v * 1024 ** 2) : "—";
  body.append(r.gpus.length ? table(["序号","型号","显存已用 / 总量","利用率","温度"], r.gpus.map((g,i) => [
    "#" + i, g.name, mib(g.memory_used_mib) + " / " + mib(g.memory_total_mib),
    pct(g.utilization_percent), Number.isFinite(g.temperature_c) ? g.temperature_c + " °C" : "—"
  ])) : node("p", "muted", "无 GPU 数据"));
}

function machineDetails(r, initial) {
  openDialog(r.display_name + " · 资源详情", "wide hardware");
  const controls = node("div", "sections");
  controls.setAttribute("role", "group");
  controls.setAttribute("aria-label", "资源分类");
  const panel = node("section", "panel");
  const body = $("#body");
  body.append(node("p", fresh(r) ? "muted" : "caution",
    observation(r) + (r.last_attempt_at && r.last_attempt_at !== r.last_success_at ?
      " · 最近尝试 " + stamp(r.last_attempt_at) : "")), controls, panel);
  const views = [
    ["drives", "硬盘", drivePanel], ["mounts", "挂载目录", mountPanel],
    ["blocks", "块设备", blockPanel], ["system", "GPU 与系统", systemPanel]
  ];
  function select(key) {
    for (const item of controls.children) item.setAttribute("aria-pressed", item.dataset.view === key);
    panel.dataset.view = key;
    panel.replaceChildren();
    const [, , draw] = views.find(([id]) => id === key);
    draw(r, panel);
    panel.scrollTop = 0;
  }
  for (const [key, text] of views) {
    const item = button(text, () => select(key));
    item.dataset.view = key;
    controls.append(item);
  }
  select(initial);
}

function render() {
  const host = $("#host").value;
  const query = $("#query").value.trim().toLowerCase();
  const filtered = rows.filter(r => {
    const fields = inventory ? [r.display_name, r.ip, ...r.gpus.map(g => g.name),
      ...r.disks.flatMap(d => [d.mountpoint, d.filesystem, d.type]),
      ...(r.devices || []).flatMap(d => [d.name, d.model, d.fstype, d.tran, d.mountpoint]),
      ...(r.getdevices || []).flatMap(d => [d.device, d.logical_volume, d.drive_type])] :
      [r.name, r.id, r.host, r.manager, r.checkpoint];
    return (!host || host === r.host) && fields.join(" ").toLowerCase().includes(query);
  });
  const predicates = inventory ? [() => true, r => fresh(r), r => !fresh(r), r => r.gpus.length > 0] :
    [() => true, r => !stale && r.state === "running", r => !stale && r.state === "stopped",
      r => stale || !["running", "stopped"].includes(r.state)];
  const visible = filtered.filter(predicates[selected]);
  [...$("#tabs").children].forEach((tab, index) => {
    tab.setAttribute("aria-pressed", selected === index);
    tab.lastChild.textContent = filtered.filter(predicates[index]).length;
  });
  grid.replaceChildren(...visible.map(inventory ? serverCard : taskCard));
  info($("#empty"), visible.length ? "" : rows.length ? "没有符合筛选条件的记录" :
    (stale ? "暂时无法读取数据，请稍后刷新。" : inventory ? "暂无服务器快照" : "暂无已登记任务"));
  const warnings = [...lastErrors];
  if (inventory && loaded && expired(observed)) {
    warnings.push("ChatGlance 快照已超过 75 分钟或缺少时间，以下为历史记录。");
  }
  info($("#warning"), warnings.join(" · "));
  if (inventory && location.hash) {
    const i = visible.findIndex(r => "#" + encodeURIComponent(r.display_name).toLowerCase() === location.hash.toLowerCase());
    grid.children[i]?.classList.add("target");
  }
}

function locate() {
  if (!inventory || !location.hash) return;
  selected = 0;
  $("#query").value = "";
  render();
  const card = $(".target");
  if (card) card.scrollIntoView({ block: "center" });
  info($("#notice"), card ? "" : "本次快照未找到该服务器，已展示全部记录。");
}

async function load() {
  if (loading || busy || dialog.open) return;
  loading = true;
  clearTimeout(poll);
  $("#refresh").disabled = true;
  grid.setAttribute("aria-busy", "true");
  try {
    const session = await auth.session();
    if (!session.authenticated) return location.replace(login);
    $("#user").textContent = session.user.display_name || session.user.user_id;
    const [data, hints] = await Promise.all([
      api(inventory ? "/api/servers" : "/api/services"),
      inventory ? null : api("/api/servers").catch(() => null)
    ]);
    snapshot = hints;
    rows = inventory ? data.servers : data.services;
    observed = inventory ? data.generated_at : data.observed_at;
    lastErrors = data.errors || [];
    stale = false;
    $("#updated").textContent = (inventory ? "ChatGlance 快照 · " : "状态更新于 ") + stamp(observed);
    $(".filters").hidden = false;
    if (!inventory) {
      const select = $("#host");
      const old = select.value;
      const hosts = [...new Set(rows.map(r => r.host))];
      select.replaceChildren(new Option("全部服务器", ""), ...hosts.map(h => new Option(h, h)));
      if (hosts.includes(old)) select.value = old;
      select.hidden = hosts.length < 2;
    }
  } catch (e) {
    stale = true;
    lastErrors = [errorMessage(e)];
    if (!loaded) $("#updated").textContent = "数据读取失败";
  } finally {
    loading = false;
    $("#refresh").disabled = busy;
    grid.setAttribute("aria-busy", "false");
    render();
    if (!loaded && !stale) locate();
    if (!stale) loaded = true;
    schedule();
  }
}

function schedule() {
  clearTimeout(poll);
  poll = setTimeout(() => {
    if (document.hidden || dialog.open || busy || grid.contains(document.activeElement)) return schedule();
    load();
  }, inventory ? 300000 : 60000);
}

document.title = pageTitle + (base ? " · Glance" : " · ChatServe");
if (base) {
  $(".management").hidden = inventory;
  const nav = $("header nav");
  nav.prepend(nav.lastElementChild);
}
$("main h1").textContent = pageTitle;
$('header nav a[href="' + (inventory ? servers : tasks) + '"]').setAttribute("aria-current", "page");
grid.classList.toggle("machines", inventory);
$("#hint").textContent = inventory ?
  "刷新会重新读取 ChatGlance 快照。显卡利用率仅代表采集时的状态，启动前仍需核验资源。" :
  base ? "点击主机名称可查看资源快照。任务状态每分钟自动更新。" :
  "点击主机名称可查看 ChatGlance 快照。剩余显存仅供参考，启动前由节点核验。切换前需停止任务，切换后可手动启动。";
$("#query").placeholder = inventory ? "搜索主机、GPU、硬盘或挂载点" : "搜索任务或服务器";
categories.forEach((label, i) => {
  const tab = button(label, () => { selected = i; render(); });
  tab.append(node("span"));
  $("#tabs").append(tab);
});
$("#host").onchange = render;
$("#query").oninput = render;
$("#refresh").onclick = load;
$("#close").onclick = () => dialog.close();
dialog.oncancel = e => { if (busy) e.preventDefault(); };
dialog.onclose = () => { $("#body").replaceChildren(); $("#buttons").replaceChildren(); };
$("#logout").onclick = async () => {
  $("#logout").disabled = true;
  try {
    await auth.logout();
    location.replace(login);
  } catch (e) {
    info($("#warning"), "未能退出登录，请重试。");
    $("#logout").disabled = false;
  }
};
window.addEventListener("hashchange", locate);
window.addEventListener("pageshow", event => { if (event.persisted) location.reload(); });
load();
