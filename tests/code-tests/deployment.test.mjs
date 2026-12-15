import test from "node:test";
import assert from "node:assert/strict";
import { preflightView, registrationForm, registrationReview } from "../../src/chatserve/static/deployment.js";

// Exercise the generated controls and payloads without a network or DOM dependency.
class Element {
  children = [];
  value = "";
  constructor(tag) { this.tag = tag; }
  get valueAsNumber() { return Number(this.value); }
  append(...items) {
    for (const item of items) if (item instanceof Element) item.parentElement = this;
    this.children.push(...items);
  }
  add(option) { if (!this.children.length) this.value = option.value; this.append(option); }
  addEventListener(event, listener) { this[event] = listener; }
  setCustomValidity(message) { this.error = message; }
  reportValidity() { return !this.all("input").some(input => input.error); }
  get text() { return this.children.map(c => c.text ?? c).join(" "); }
  all(tag) {
    return this.children.flatMap(c => c instanceof Element ? [...(c.tag === tag ? [c] : []), ...c.all(tag)] : []);
  }
}
globalThis.document = { createElement: tag => new Element(tag) };
globalThis.Option = class { constructor(text, value) { Object.assign(this, { text, value }); } };

test("only an eligible alternate target can enter confirmation", () => {
  const item = { eligible: true, state: "stopped", reason: "idle", priority: 0,
    gpu_free_mib: 8192, checks: [{key: "runtime", ok: null, detail: "missing checks"}] };
  const plan = { current: "one", recommended: "two", summary: "ready", can_switch: true,
    targets: [{ ...item, host: "one" }, { ...item, host: "two" }, { ...item, host: "three", eligible: false }] };
  let selected;
  const view = preflightView(plan, choice => { selected = choice.host; });
  assert.match(view.text, /8.0 GiB/);
  assert.match(view.text, /入口未确认/);
  assert.match(view.text, /missing checks/);
  assert.equal(selected, undefined);
  assert.equal(view.all("button").length, 1);
  view.all("button")[0].click();
  assert.equal(selected, "two");
  assert.equal(preflightView(plan, null).all("button").length, 0);
  assert.equal(preflightView({ ...plan, can_switch: false }, () => {}).all("button").length, 0);
});

test("registration uses only free entries and common permissions; extension preserves task settings", () => {
  const service = { name: "worker", id: "model", state: "stopped", actions: ["start", "logs"] };
  const entries = [{ ...service, node: "one" }, { ...service, node: "two", actions: ["logs"] },
    { ...service, node: "three", assigned: "bound" }];
  const form = registrationForm({ entries, errors: [] }, [{ id: "bound", name: "other" }]);
  const [one, two, start, stop, restart, logs] = form.view.all("input").filter(i => i.type === "checkbox");
  one.checked = true;
  one.onchange();
  start.checked = true;
  assert.deepEqual(form.read().actions, ["start", "logs"]);
  two.checked = true;
  two.onchange();
  assert.ok([start, stop, restart].every(b => b.disabled));
  assert.equal(logs.disabled, false);
  const spec = form.read();
  assert.deepEqual(spec.actions, ["logs"]);
  assert.equal(spec.default, "one");
  assert.deepEqual(Object.keys(spec.targets), ["one", "two"]);
  assert.deepEqual(spec.targets.two, { node: "two", id: "model", priority: 50, route: "unknown" });
  assert.match(registrationReview(spec, { message: "preview" }).text, /默认目标/);
  const mode = form.view.all("select")[0];
  mode.value = "bound";
  mode.onchange();
  assert.deepEqual(form.read(), { id: "bound", extend: true, targets: spec.targets });
  assert.equal(registrationForm({ entries: [entries[2]], errors: [] }, []).read, undefined);
});

test("a running instance must be primary and cannot be appended", () => {
  const service = { name: "worker", id: "model", state: "running", actions: ["logs"] };
  const entries = [{ ...service, node: "one", state: "stopped" }, { ...service, node: "two" }];
  const form = registrationForm({ entries, errors: [] }, [{ id: "task", name: "other" }]);
  const [one, two] = form.view.all("input").filter(i => i.type === "checkbox");
  for (const item of [one, two]) {
    item.checked = true;
    item.onchange();
  }
  assert.equal(form.read().default, "two");
  const mode = form.view.all("select")[0];
  mode.value = "task";
  mode.onchange();
  assert.deepEqual(Object.keys(form.read().targets), ["one"]);
});
