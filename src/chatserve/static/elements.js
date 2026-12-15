export const labels = {
  start: "启动", stop: "停止", restart: "重启", logs: "日志", target: "切换服务器",
  running: "运行中", stopped: "已停止", starting: "启动中", stopping: "停止中",
  unknown: "状态未知", failed: "异常", unavailable: "未部署"
};

export function node(tag, cls, ...children) {
  const el = document.createElement(tag);
  if (cls) el.className = cls;
  el.append(...children);
  return el;
}

export function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  const use = document.createElementNS(svg.namespaceURI, "use");
  use.setAttribute("href", "#i-" + name);
  svg.append(use);
  svg.classList.add("icon");
  svg.setAttribute("aria-hidden", "true");
  return svg;
}

export function button(text, act, cls = "", symbol = "") {
  const el = node("button", cls, text);
  if (symbol) el.prepend(icon(symbol));
  el.addEventListener("click", act);
  return el;
}

export function gpuLabel(ids) {
  return ids?.length ? "GPU " + ids.map(x => "#" + x).join(" · ") : "未指定 GPU";
}

export function pill(text, tone) {
  return node("span", "pill " + tone, text);
}
