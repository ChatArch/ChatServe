// The browser only combines entries returned by the trusted node inventory.
import { node, button, labels, gpuLabel, pill } from "./elements.js";

const routes = { unknown: "入口未确认", local: "仅限本机", verified: "入口已核实" };

export function routeLabel(route) {
  return Object.hasOwn(routes, route) ? routes[route] : routes.unknown;
}

export function preflightView(plan, choose) {
  const summary = node("div", "plan-summary",
    node("strong", "", plan.summary),
    node("small", "", "优先考虑已核实的入口，再比较优先级和单卡可用显存。预检不占卡，选址不启动服务或切换流量。"));
  if (!choose) summary.append(node("p", "caution", "部署目标已变更，请关闭并刷新任务列表。"));
  const view = node("section", "", summary);
  const ranked = [...plan.targets].sort((a, b) =>
    Number(b.host === plan.recommended) - Number(a.host === plan.recommended));
  for (const item of ranked) {
    const current = item.host === plan.current;
    const recommended = item.host === plan.recommended;
    const header = node("div", "plan-row", node("strong", "", item.host));
    if (current) header.append(pill("当前", "idle"));
    if (recommended) header.append(pill("推荐", "ok"));
    const canChoose = choose && plan.can_switch && item.eligible && !current;
    if (canChoose) header.append(button("选用 " + item.host, () => choose(item), recommended ? "primary" : ""));
    const detail = [item.node !== item.host && item.node, labels[item.state] || labels.unknown, gpuLabel(item.gpus)];
    if (Number.isFinite(item.priority)) detail.push("优先级 " + item.priority);
    if (Number.isFinite(item.gpu_free_mib)) {
      detail.push("单卡最少可用 " + (item.gpu_free_mib / 1024).toFixed(1) + " GiB");
    }
    const card = node("div", "plan-target", header,
      node("p", "muted", detail.filter(Boolean).join(" · "), " · ",
        node("span", item.route === "verified" ? "ok" : "caution", routeLabel(item.route))),
      node("p", item.eligible ? "" : "caution", item.reason));
    const runtime = item.checks.find(check => check.key === "runtime");
    if (runtime && runtime.ok === null) card.append(node("p", "caution", runtime.detail));
    if (item.checks.length) {
      const checks = node("details", "", node("summary", "", "检查明细 · " + item.checks.length + " 项"));
      for (const check of item.checks) {
        const status = check.ok === null ? ["待核实", "idle"] : check.ok ? ["通过", "ok"] : ["未通过", "warn"];
        checks.append(node("div", "plan-row", pill(...status), node("span", "", check.detail)));
      }
      card.append(checks);
    }
    view.append(card);
  }
  return view;
}

const input = (type, props) => Object.assign(node("input"), { type }, props);
const text = (props = {}) => input("text", { required: true, maxLength: 96,
  pattern: "[A-Za-z0-9][A-Za-z0-9._\\-]{0,95}", title: "以字母或数字开头，可包含点、下划线和短横线。", ...props });
const field = (label, el) => node("label", "plan-field", label, el);
const toggle = (el, label) => node("label", "plan-toggle", el, label);

function registrationTarget(entry, view) {
  const enabled = input("checkbox");
  const alias = text({ value: entry.node });
  const priority = input("number", { value: "50", min: 0, max: 100, required: true });
  const route = node("select");
  for (const [value, label] of Object.entries(routes)) route.add(new Option(label, value));
  const primary = input("radio", { name: "default" });
  const fields = node("fieldset", "plan-fields", field("目标别名", alias), field("优先级", priority),
    field("调用入口", route), toggle(primary, "默认目标"));
  view.append(node("div", "plan-target",
    toggle(enabled, node("strong", "", entry.node + " / " + entry.name)),
    node("p", "muted", [entry.id, entry.manager, labels[entry.state] || labels.unknown, gpuLabel(entry.gpus)].join(" · ")),
    fields));
  return { entry, enabled, alias, priority, route, primary, fields };
}

export function registrationForm(data, rows) {
  const view = node("form");
  view.onsubmit = event => event.preventDefault();
  if (data.errors.length) view.append(node("p", "message warn", data.errors.join(" · ")));
  const free = data.entries.filter(entry => !entry.assigned);
  const entries = free.filter(entry => ["stopped", "running"].includes(entry.state));
  if (entries.length < free.length) {
    view.append(node("p", "caution", (free.length - entries.length) + " 项服务状态异常或未稳定，暂时无法注册。"));
  }
  if (!entries.length) {
    view.append(node("p", "", "没有可注册的节点服务。请先在目标节点登记服务，再重新检查。"));
    return { view };
  }

  const mode = node("select");
  mode.add(new Option("新建任务", ""));
  for (const row of rows) mode.add(new Option("追加目标 · " + row.name + " (" + row.id + ")", row.id));
  const id = text({ placeholder: "例如 inference-1" });
  const name = input("text", { maxLength: 128, required: true });
  const identity = node("fieldset", "plan-fields", field("任务 ID", id), field("显示名称", name));
  const actions = node("fieldset", "plan-actions", node("legend", "", "操作权限"));
  const permissions = ["start", "stop", "restart", "logs"].map(action => {
    const box = input("checkbox", { value: action, checked: action === "logs" });
    actions.append(toggle(box, labels[action]));
    return box;
  });
  const extension = node("p", "muted", "追加目标沿用原任务的权限，不改变当前部署位置。");
  view.append(field("注册方式", mode), identity, extension, node("h3", "", "选择节点服务"),
    node("p", "muted", "同一任务只能有一个运行中的实例，并须设为默认目标。备用和追加目标须已停止。"),
    node("p", "muted", "优先级为 0–100，数字越小越优先。请按实际验证结果填写调用入口。"));
  const choices = entries.map(entry => registrationTarget(entry, view));
  view.append(actions);
  const selected = () => choices.filter(c => c.enabled.checked);

  function update() {
    const extend = !!mode.value;
    const active = !extend && selected().find(c => c.entry.state === "running");
    identity.hidden = identity.disabled = actions.hidden = actions.disabled = extend;
    extension.hidden = !extend;
    for (const c of choices) {
      c.enabled.disabled = c.entry.state === "running" && (extend || !!active && c !== active);
      if (c.enabled.disabled) c.enabled.checked = false;
      c.primary.disabled = !!active && c !== active;
      if (active) c.primary.checked = c === active;
      c.fields.hidden = c.fields.disabled = !c.enabled.checked;
      c.primary.parentElement.hidden = extend;
      if (!c.enabled.checked) c.primary.checked = false;
    }
    const chosen = selected();
    if (chosen.length) {
      if (!chosen.some(c => c.primary.checked)) chosen[0].primary.checked = true;
      if (!id.value) id.value = chosen[0].entry.id;
      if (!name.value) name.value = chosen[0].entry.name;
    }
    for (const box of permissions) {
      box.disabled = !chosen.length || !chosen.every(c => c.entry.actions.includes(box.value));
      if (box.disabled && chosen.length) box.checked = false;
    }
  }
  for (const choice of choices) choice.enabled.onchange = update;
  mode.onchange = update;
  view.oninput = e => e.target.setCustomValidity("");
  update();

  function read() {
    const chosen = selected();
    if (!chosen.length) {
      const focus = choices.find(c => !c.enabled.disabled)?.enabled || mode;
      focus.setCustomValidity(focus === mode ? "没有可追加的已停止目标。" : "请至少选择一个节点服务。");
      focus.reportValidity();
      focus.setCustomValidity("");
      return;
    }
    const allowed = permissions.filter(p => p.checked && !p.disabled);
    const targets = Object.create(null);
    for (const { alias, entry, priority, route } of chosen) {
      alias.setCustomValidity(targets[alias.value] ? "同一任务下的目标别名必须唯一。" : "");
      targets[alias.value] = { node: entry.node, id: entry.id, priority: priority.valueAsNumber, route: route.value };
    }
    if (!view.reportValidity()) return;
    if (mode.value) return { id: mode.value, extend: true, targets };
    if (!allowed.length) {
      const focus = permissions.find(p => !p.disabled) || chosen[0].enabled;
      focus.setCustomValidity("请确保所选目标有共同权限，并勾选至少一项。");
      focus.reportValidity();
      focus.setCustomValidity("");
      return;
    }
    return { id: id.value, name: name.value.trim(), targets, actions: allowed.map(p => p.value),
      default: chosen.find(c => c.primary.checked).alias.value };
  }
  return { view, read };
}

export function registrationReview(spec, result) {
  const view = node("section", "", node("div", "plan-summary",
    node("strong", "", spec.extend ? "追加目标 · " + spec.id : spec.name + " · " + spec.id),
    node("p", "", result.message),
    node("small", "", "确认后只更新服务登记，不启动服务或切换流量。")));
  if (spec.actions) view.append(node("p", "", "操作权限　" + spec.actions.map(a => labels[a]).join("、")));
  for (const [alias, entry] of Object.entries(spec.targets)) {
    view.append(node("div", "plan-target",
      node("strong", "", alias + (alias === spec.default ? " · 默认目标" : "")),
      node("p", "muted", entry.node + " / " + entry.id + " · 优先级 " + entry.priority + " · " + routeLabel(entry.route))));
  }
  return view;
}
