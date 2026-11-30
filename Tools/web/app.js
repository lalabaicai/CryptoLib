"use strict";

const byId = id => document.getElementById(id);
const svgNS = "http://www.w3.org/2000/svg";
const ui = Object.fromEntries([
  "snapshot", "lean-version", "stat-declarations", "stat-modules", "stat-edges",
  "kinds", "modes", "search", "search-results", "depth", "relation", "relation-wrap",
  "external", "export", "viewport", "world", "edges", "node-layer", "graph-message",
  "graph-count", "legend", "inspector", "zoom-value", "zoom-in", "zoom-out", "fit",
  "source-dialog", "source-path", "source-content", "toast",
].map(id => [id, byId(id)]));

const state = {
  snapshots: [], snapshot: "", overview: null, kind: "declaration", mode: "context",
  focus: "", selection: "", data: null, version: 0, searchVersion: 0, sourceVersion: 0,
  view: {x: 0, y: 0, scale: 1}, size: null,
};
const names = new Intl.NumberFormat("zh-CN");
const snapshotLabels = {before: "基础快照", demo: "演示快照"};
const roleData = {
  bridge: ["桥接定理", "edge"],
  claim: ["安全结论", "focus"],
  assumption: ["形式化假设", "layers"],
  theorem: ["Lean 定理", "code"],
  definition: ["定义", "code"],
  opaque: ["不透明定义", "code"],
  quotient: ["商类型", "code"],
  inductive: ["归纳类型", "code"],
  constructor: ["构造子", "code"],
  recursor: ["递归子", "code"],
  axiom: ["公理", "layers"],
  module: ["Lean 模块", "file"],
};
const edgeLabels = {value: "正文引用", type: "类型引用", import: "模块导入"};
const edgeColors = {value: "#a58cde", type: "#8299bd", import: "#6d9d9b"};
const compactWidth = 640;
const staticProvider = document.documentElement.dataset.graphSource === "static"
  ? import("./pages-data.js") : null;

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function vector(tag, attrs) {
  const node = document.createElementNS(svgNS, tag);
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
  return node;
}

function icon(name) {
  const node = vector("svg", {class: "icon", "aria-hidden": "true"});
  node.append(vector("use", {href: "#i-" + name}));
  return node;
}

function role(node) {
  if (node.record === "module") return "module";
  return ["claim", "bridge", "assumption"].find(tag => node.roles?.includes(tag)) || node.kind || "definition";
}

function roleLabel(node) {
  const category = role(node);
  if (category === "theorem" && (node.module?.includes(".Math.") || node.module?.startsWith("Mathlib."))) {
    return "数学定理";
  }
  return roleData[category][0];
}

function roleIcon(node, className = "role-icon") {
  const category = role(node);
  const item = element("span", className);
  item.dataset.role = category;
  item.append(icon(roleData[category][1]));
  return item;
}

function shortName(node) {
  const parts = node.name.split(".");
  return parts.slice(node.record === "module" && parts.length > 2 ? -2 : -1).join(".");
}

function button(text, symbol, className) {
  const item = element("button", className);
  item.type = "button";
  item.append(icon(symbol), text);
  return item;
}

async function api(path, query = {}) {
  if (staticProvider) return (await staticProvider).request(path, query);
  const url = new URL("./api/" + path, location.href);
  for (const [key, value] of Object.entries(query)) url.searchParams.set(key, value);
  const response = await fetch(url);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "无法读取图数据。");
  return data;
}

function nodeQuery() {
  return {snapshot: state.snapshot, kind: state.kind, external: ui.external.checked ? "1" : "0"};
}

function indicators() {
  for (const key of ["declarations", "modules", "edges"]) {
    ui["stat-" + key].textContent = state.overview ? names.format(state.overview[key]) : "—";
  }
  const snapshot = state.snapshots.find(item => item.id === state.snapshot);
  ui["lean-version"].textContent = snapshot ? "Lean " + snapshot.lean : "Lean 4";
}

function updateControls() {
  for (const key of ["kind", "mode"]) {
    for (const item of ui[key + "s"].querySelectorAll("button")) {
      item.setAttribute("aria-pressed", item.dataset[key] === state[key]);
    }
  }
  ui["relation-wrap"].hidden = state.kind === "module";
  ui.search.placeholder = state.kind === "module" ? "搜索 Lean 模块" : "搜索 Lean 声明";
}

async function chooseSnapshot(id) {
  const revision = ++state.version;
  closeSearch();
  ui.search.value = "";
  state.snapshot = id;
  state.overview = null;
  state.focus = "";
  clearGraph("正在读取快照…");
  indicators();
  try {
    const overview = await api("overview", {snapshot: id});
    if (revision !== state.version) return;
    state.overview = overview;
    indicators();
    state.focus = overview.focus[state.kind] || "";
    await refreshGraph();
  } catch (error) {
    if (revision === state.version) clearGraph(error.message);
  }
}

function clearGraph(message) {
  state.data = null;
  state.selection = "";
  state.size = null;
  ui.edges.replaceChildren();
  ui["node-layer"].replaceChildren();
  ui["graph-message"].textContent = message;
  ui["graph-count"].textContent = "";
  ui.export.disabled = true;
  renderLegend();
  renderInspector();
}

async function refreshGraph() {
  const revision = ++state.version;
  if (!state.focus) {
    clearGraph("此快照暂无已索引声明。可以切换到模块图，或开启范围外节点后搜索。");
    return;
  }
  ui["graph-message"].textContent = "正在载入依赖…";
  ui.export.disabled = true;
  try {
    const data = await api("graph", {
      ...nodeQuery(), name: state.focus, mode: state.mode, relation: ui.relation.value, depth: ui.depth.value,
    });
    if (revision !== state.version) return;
    state.data = data;
    state.selection = data.focus;
    renderGraph();
  } catch (error) {
    if (revision === state.version) clearGraph(error.message);
  }
}

function focusNode(node) {
  closeSearch();
  ui.search.value = "";
  state.focus = node.name;
  refreshGraph();
}

function selectNode(id) {
  if (!state.data?.nodes.some(node => node.id === id)) return;
  state.selection = id;
  for (const item of ui["node-layer"].children) item.setAttribute("aria-pressed", item.dataset.id === id);
  for (const path of ui.edges.querySelectorAll(".edge")) {
    path.classList.toggle("subtle", path.dataset.left !== id && path.dataset.right !== id);
  }
  renderInspector();
}

function mapPositions(nodes) {
  const nodeWidth = 217;
  const nodeHeight = 59;
  const rowGap = 14;
  const columnGap = 79;
  const groups = new Map();
  for (const node of nodes) {
    if (!groups.has(node.level)) groups.set(node.level, []);
    groups.get(node.level).push(node);
  }
  const columns = [...groups].sort(([left], [right]) => left - right);
  if (ui.viewport.clientWidth <= compactWidth) return compactPositions(columns);
  const width = columns.length * (nodeWidth + columnGap) - columnGap + 16;
  const rows = Math.max(...columns.map(([, group]) => group.length));
  const height = rows * (nodeHeight + rowGap) - rowGap + 12;
  const positions = new Map();
  columns.forEach(([, group], columnIndex) => {
    const span = group.length * (nodeHeight + rowGap) - rowGap;
    group.forEach((node, rowIndex) => positions.set(node.id, {
      x: 8 + columnIndex * (nodeWidth + columnGap),
      y: (height - span) / 2 + rowIndex * (nodeHeight + rowGap),
      width: nodeWidth, height: nodeHeight,
    }));
  });
  return {positions, width, height, vertical: false};
}

function compactPositions(groups) {
  const width = Math.max(260, Math.min(460, ui.viewport.clientWidth - 28));
  const cardWidth = Math.min(205, (width - 13) / 2);
  const positions = new Map();
  let y = 5;
  for (const [, group] of groups) {
    for (let start = 0; start < group.length; start += 2) {
      const row = group.slice(start, start + 2);
      const widthForRow = row.length === 1 ? Math.min(219, width) : cardWidth;
      const total = row.length * widthForRow + (row.length - 1) * 13;
      row.forEach((node, index) => positions.set(node.id, {
        x: (width - total) / 2 + index * (widthForRow + 13),
        y, width: widthForRow, height: 49,
      }));
      y += 55;
    }
    y += 15;
  }
  return {positions, width, height: y - 15, vertical: true};
}

function edgeGeometry(home, destination, offset, vertical) {
  if (vertical && home.y !== destination.y) {
    const forward = home.y < destination.y;
    const startX = home.x + home.width / 2 + offset;
    const endX = destination.x + destination.width / 2 + offset;
    const startY = forward ? home.y + home.height : home.y;
    const endY = forward ? destination.y - 3 : destination.y + destination.height + 3;
    const bend = (startY + endY) / 2;
    return "M " + startX + " " + startY + " C " + startX + " " + bend +
      ", " + endX + " " + bend + ", " + endX + " " + endY;
  }
  const startY = home.y + home.height / 2 + offset;
  const endY = destination.y + destination.height / 2 + offset;
  if (home.x === destination.x) {
    const startX = home.x + home.width;
    const bend = startX + Math.min(36, 15 + Math.abs(startY - endY) / 5);
    return "M " + startX + " " + startY + " C " + bend + " " + startY +
      ", " + bend + " " + endY + ", " + (startX + 4) + " " + endY;
  }
  const forward = home.x < destination.x;
  const startX = forward ? home.x + home.width : home.x;
  const endX = forward ? destination.x - 4 : destination.x + destination.width + 4;
  const bend = (startX + endX) / 2;
  return "M " + startX + " " + startY + " C " + bend + " " + startY +
    ", " + bend + " " + endY + ", " + endX + " " + endY;
}

function renderEdges(data, layout) {
  const defs = vector("defs", {});
  for (const [relation, color] of Object.entries(edgeColors)) {
    const marker = vector("marker", {
      id: "arrow-" + relation, viewBox: "0 0 10 10", refX: 8, refY: 5,
      markerWidth: 5, markerHeight: 5, orient: "auto",
    });
    marker.append(vector("path", {d: "M 0 0 L 10 5 L 0 10 Z", fill: color}));
    defs.append(marker);
  }
  const multiplicity = new Map();
  for (const edge of data.edges) {
    const pair = edge.dependency + "\n" + edge.dependent;
    multiplicity.set(pair, (multiplicity.get(pair) || 0) + 1);
  }
  const paths = data.edges.map(edge => {
    const pair = edge.dependency + "\n" + edge.dependent;
    const paired = multiplicity.get(pair) > 1;
    const offset = paired ? (edge.relation === "type" ? -4 : 4) : 0;
    const path = vector("path", {
      d: edgeGeometry(layout.positions.get(edge.dependency), layout.positions.get(edge.dependent),
        offset, layout.vertical),
      class: "edge edge-" + edge.relation, "marker-end": "url(#arrow-" + edge.relation + ")",
    });
    path.dataset.left = edge.dependency;
    path.dataset.right = edge.dependent;
    return path;
  });
  ui.edges.setAttribute("width", layout.width);
  ui.edges.setAttribute("height", layout.height);
  ui.edges.replaceChildren(defs, ...paths);
}

function renderGraph() {
  const data = state.data;
  const layout = mapPositions(data.nodes);
  state.size = {width: layout.width, height: layout.height, vertical: layout.vertical,
    viewportWidth: ui.viewport.clientWidth};
  ui.world.style.width = layout.width + "px";
  ui.world.style.height = layout.height + "px";
  renderEdges(data, layout);
  const buttons = data.nodes.map(node => {
    const placement = layout.positions.get(node.id);
    const item = element("button", "graph-node");
    item.type = "button";
    item.dataset.id = node.id;
    item.dataset.role = role(node);
    item.dataset.boundary = node.indexed === false;
    item.classList.toggle("compact-node", layout.vertical);
    item.title = node.name;
    item.setAttribute("aria-label", roleLabel(node) + "，" + node.name);
    Object.assign(item.style, {
      left: placement.x + "px", top: placement.y + "px",
      width: placement.width + "px", height: placement.height + "px",
    });
    const label = element("span", "node-text");
    label.append(element("span", "node-title", shortName(node)),
      element("span", "node-role", roleLabel(node)));
    item.append(roleIcon(node), label);
    item.addEventListener("click", () => selectNode(node.id));
    item.addEventListener("dblclick", () => focusNode(node));
    return item;
  });
  ui["node-layer"].replaceChildren(...buttons);
  ui["graph-count"].textContent = data.nodes.length + " 个节点 · " + data.edges.length + " 条边";
  ui["graph-message"].textContent = data.truncated ? "视图已截取部分节点。可用搜索切换起点。" :
    data.nodes.length === 1 ? "当前筛选条件下没有相邻节点。" : "";
  ui.export.disabled = false;
  renderLegend();
  selectNode(state.selection);
  fit();
}

function renderLegend() {
  const types = state.kind === "module" ? ["import"] :
    ui.relation.value === "all" ? ["value", "type"] : [ui.relation.value];
  const items = types.map(type => {
    const legend = element("span");
    legend.append(element("i", "legend-" + type), edgeLabels[type]);
    return legend;
  });
  if (state.data) items.push(element("span", "legend-direction", "箭头指向使用方"));
  ui.legend.replaceChildren(...items);
}

function detailProperty(label, value, copyable = false) {
  const prop = element("div");
  const detail = element("dd", copyable ? "copy-line" : "");
  detail.append(element("span", "", value));
  if (copyable) {
    const copy = button("", "copy", "icon-button");
    copy.setAttribute("aria-label", "复制完整名称");
    copy.title = "复制完整名称";
    copy.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(value);
        toast("已复制完整名称。");
      } catch {
        toast("无法访问剪贴板，可直接选中文字复制。");
      }
    });
    detail.append(copy);
  }
  prop.append(element("dt", "", label), detail);
  return prop;
}

function renderInspector() {
  const node = state.data?.nodes.find(item => item.id === state.selection);
  if (!node) {
    ui.inspector.replaceChildren(element("p", "empty", "选择一个节点查看详情。"));
    return;
  }
  const heading = element("div", "detail-heading");
  const badge = element("span", "role-badge", roleLabel(node));
  badge.dataset.role = role(node);
  heading.append(roleIcon(node, "detail-icon"), element("h3", "detail-name", shortName(node)), badge);

  const props = element("dl", "detail-props");
  props.append(detailProperty(node.record === "module" ? "模块全名" : "声明全名", node.name, true));
  if (node.sourceHint) props.append(detailProperty("源码路径", node.sourceHint));
  if (node.module) props.append(detailProperty("所属模块", node.module));
  const actions = element("div", "detail-actions");
  const focus = button("设为起点", "focus", "button primary");
  focus.disabled = node.id === state.data.focus;
  focus.addEventListener("click", () => focusNode(node));
  const source = button("查看源码", "code", "button secondary");
  source.addEventListener("click", () => showSource(node));
  actions.append(focus, source);

  const adjacent = new Set();
  for (const edge of state.data.edges) {
    if (edge.dependent === node.id) adjacent.add(edge.dependency);
    if (edge.dependency === node.id) adjacent.add(edge.dependent);
  }
  adjacent.delete(node.id);
  const related = element("div", "related");
  related.append(element("h4", "inspector-subtitle", "图中相邻节点 · " + adjacent.size));
  const list = element("div", "related-list");
  for (const item of state.data.nodes.filter(candidate => adjacent.has(candidate.id))) {
    const link = element("button");
    link.type = "button";
    link.title = item.name;
    const dot = element("span", "role-dot");
    dot.dataset.role = role(item);
    link.append(dot, element("span", "", shortName(item)));
    link.addEventListener("click", () => selectNode(item.id));
    list.append(link);
  }
  related.append(adjacent.size ? list : element("p", "empty", "当前视图没有直接连接。"));
  ui.inspector.replaceChildren(heading, props, actions, related);
  if (node.indexed === false) {
    ui.inspector.append(element("p", "boundary-note", "此声明属于索引边界，快照保留其引用但未提取它的正文。"));
  }
}

async function showSource(node) {
  const dialog = ui["source-dialog"];
  const revision = ++state.sourceVersion;
  ui["source-path"].textContent = node.module || node.name;
  ui["source-content"].textContent = "正在读取源码…";
  dialog.showModal();
  try {
    const source = await api("source", {...nodeQuery(), name: node.name});
    if (!dialog.open || revision !== state.sourceVersion) return;
    ui["source-path"].textContent = source.path;
    ui["source-content"].textContent = source.content + (source.truncated ? "\n\n… 文件其余部分已截取" : "");
  } catch (error) {
    if (dialog.open && revision === state.sourceVersion) ui["source-content"].textContent = error.message;
  }
}

let toastTimer;
function toast(message) {
  clearTimeout(toastTimer);
  ui.toast.textContent = message;
  ui.toast.hidden = false;
  toastTimer = setTimeout(() => { ui.toast.hidden = true; }, 2700);
}

function transform() {
  const {x, y, scale} = state.view;
  ui.world.style.transform = "translate(" + x + "px," + y + "px) scale(" + scale + ")";
  ui["zoom-value"].textContent = Math.round(scale * 100) + "%";
}

function fit() {
  if (!state.size) return;
  const {width, height} = state.size;
  const viewportWidth = ui.viewport.clientWidth;
  const viewportHeight = ui.viewport.clientHeight;
  const inset = state.size.vertical ? 15 : 35;
  const scale = Math.max(.3, Math.min(1, (viewportWidth - inset) / width, (viewportHeight - 46) / height));
  state.view = {
    x: (viewportWidth - width * scale) / 2, y: (viewportHeight - height * scale) / 2 - 7, scale,
  };
  transform();
}

function zoom(factor, x = ui.viewport.clientWidth / 2, y = ui.viewport.clientHeight / 2) {
  if (!state.size) return;
  const previous = state.view;
  const scale = Math.min(3, Math.max(.3, previous.scale * factor));
  const ratio = scale / previous.scale;
  state.view = {x: x - (x - previous.x) * ratio, y: y - (y - previous.y) * ratio, scale};
  transform();
}

function installViewportControls() {
  let drag;
  ui.viewport.addEventListener("pointerdown", event => {
    if (!state.size || event.button !== 0 || event.target.closest("button, .zoom-controls")) return;
    drag = {clientX: event.clientX, clientY: event.clientY, x: state.view.x, y: state.view.y};
    ui.viewport.setPointerCapture(event.pointerId);
    ui.viewport.classList.add("dragging");
  });
  ui.viewport.addEventListener("pointermove", event => {
    if (!drag) return;
    state.view.x = drag.x + event.clientX - drag.clientX;
    state.view.y = drag.y + event.clientY - drag.clientY;
    transform();
  });
  for (const type of ["pointerup", "pointercancel", "lostpointercapture"]) {
    ui.viewport.addEventListener(type, () => {
      drag = null;
      ui.viewport.classList.remove("dragging");
    });
  }
  ui.viewport.addEventListener("wheel", event => {
    if (!event.ctrlKey && !event.metaKey) return;
    event.preventDefault();
    const bounds = ui.viewport.getBoundingClientRect();
    zoom(event.deltaY < 0 ? 1.12 : 1 / 1.12, event.clientX - bounds.left, event.clientY - bounds.top);
  }, {passive: false});
  ui["zoom-in"].addEventListener("click", () => zoom(1.22));
  ui["zoom-out"].addEventListener("click", () => zoom(1 / 1.22));
  ui.fit.addEventListener("click", fit);
  new ResizeObserver(() => {
    if (!state.size) return;
    const width = ui.viewport.clientWidth;
    if ((width <= compactWidth) !== state.size.vertical ||
        (state.size.vertical && width !== state.size.viewportWidth)) {
      renderGraph();
    } else {
      fit();
    }
  }).observe(ui.viewport);
}

function closeSearch() {
  state.searchVersion++;
  ui["search-results"].hidden = true;
  ui.search.setAttribute("aria-expanded", "false");
}

async function search() {
  if (!state.snapshot) return;
  const revision = ++state.searchVersion;
  try {
    const result = await api("search", {...nodeQuery(), q: ui.search.value});
    if (revision !== state.searchVersion) return;
    const buttons = result.nodes.map(node => {
      const resultItem = element("button");
      resultItem.type = "button";
      const labels = element("span", "result-names");
      labels.append(element("strong", "", shortName(node)), element("small", "", node.name));
      resultItem.append(roleIcon(node), labels);
      resultItem.addEventListener("click", () => focusNode(node));
      resultItem.addEventListener("keydown", event => {
        if (event.key === "ArrowDown" || event.key === "ArrowUp") {
          event.preventDefault();
          if (event.key === "ArrowDown") resultItem.nextElementSibling?.focus();
          else (resultItem.previousElementSibling || ui.search).focus();
        }
      });
      return resultItem;
    });
    ui["search-results"].replaceChildren(...(buttons.length ? buttons : [
      element("p", "empty", "没有匹配的节点。"),
    ]));
  } catch (error) {
    if (revision !== state.searchVersion) return;
    ui["search-results"].replaceChildren(element("p", "empty", error.message));
  }
  ui["search-results"].hidden = false;
  ui.search.setAttribute("aria-expanded", "true");
}

function installSearch() {
  let delay;
  ui.search.addEventListener("focus", search);
  ui.search.addEventListener("input", () => {
    clearTimeout(delay);
    closeSearch();
    delay = setTimeout(() => {
      if (document.activeElement === ui.search) search();
    }, 150);
  });
  ui.search.addEventListener("keydown", event => {
    if (ui["search-results"].hidden) return;
    const first = ui["search-results"].querySelector("button");
    if (event.key === "Enter") first?.click();
    if (event.key === "ArrowDown" && first) {
      event.preventDefault();
      first.focus();
    }
  });
  document.addEventListener("pointerdown", event => {
    if (!event.target.closest(".search-panel")) closeSearch();
  });
  document.addEventListener("keydown", event => {
    if (event.key === "Escape" && !ui["search-results"].hidden) {
      ui.search.focus();
      closeSearch();
    }
    if (event.key === "/" && !ui["source-dialog"].open &&
        !event.target.closest("input, textarea, select, [contenteditable]")) {
      event.preventDefault();
      ui.search.focus();
    }
  });
}

function exportDot() {
  if (!state.data) return;
  const quote = value => JSON.stringify(value);
  const lines = ["digraph LeanDependencies {", "  rankdir=LR;"];
  for (const node of state.data.nodes) {
    const attrs = ["label=" + quote(node.name)];
    if (node.id === state.data.focus) attrs.push("shape=box");
    lines.push("  " + quote(node.id) + " [" + attrs.join(", ") + "];");
  }
  for (const edge of state.data.edges) {
    lines.push("  " + quote(edge.dependency) + " -> " + quote(edge.dependent) +
      " [label=" + quote(edgeLabels[edge.relation]) + "];");
  }
  lines.push("}");
  const url = URL.createObjectURL(new Blob([lines.join("\n")], {type: "text/vnd.graphviz;charset=utf-8"}));
  const download = element("a");
  download.href = url;
  download.download = "cryptolib-" + state.snapshot.replace(/[^\w.-]+/g, "-") + ".dot";
  download.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  toast("已导出当前视图。");
}

async function initialize() {
  if (staticProvider) byId("source-title").textContent = "发布版本源码";
  installViewportControls();
  installSearch();
  ui.kinds.addEventListener("click", event => {
    const item = event.target.closest("[data-kind]");
    if (!item || item.dataset.kind === state.kind) return;
    state.kind = item.dataset.kind;
    closeSearch();
    ui.search.value = "";
    updateControls();
    if (!state.overview) return;
    clearGraph("正在切换图类型…");
    state.focus = state.overview.focus[state.kind] || "";
    refreshGraph();
  });
  ui.modes.addEventListener("click", event => {
    const item = event.target.closest("[data-mode]");
    if (!item || item.dataset.mode === state.mode) return;
    state.mode = item.dataset.mode;
    updateControls();
    if (state.overview) refreshGraph();
  });
  for (const filter of ["depth", "relation", "external"]) {
    ui[filter].addEventListener("change", () => {
      closeSearch();
      if (state.overview) refreshGraph();
    });
  }
  ui.export.addEventListener("click", exportDot);
  ui.snapshot.addEventListener("change", () => chooseSnapshot(ui.snapshot.value));
  try {
    ({snapshots: state.snapshots} = await api("snapshots"));
    if (!state.snapshots.length) {
      clearGraph("图数据库暂无可浏览的快照。");
      return;
    }
    ui.snapshot.replaceChildren(...state.snapshots.map(item => {
      const label = Object.hasOwn(snapshotLabels, item.id) ? snapshotLabels[item.id] + " · " : "";
      const option = element("option", "", label + item.id);
      option.value = item.id;
      return option;
    }));
    ui.snapshot.value = state.snapshots.find(item => item.id === "demo")?.id || state.snapshots[0].id;
    ui.snapshot.disabled = false;
    await chooseSnapshot(ui.snapshot.value);
  } catch (error) {
    clearGraph(error.message);
  }
}

initialize();
