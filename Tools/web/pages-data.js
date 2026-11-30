const sideLimit = 12;
const loaded = new Map();

async function readJSON(file) {
  const response = await fetch(new URL(file, import.meta.url));
  if (!response.ok) throw new Error("无法读取已发布的 Lean 快照。");
  return response.json();
}

let index;
function catalog() {
  index ??= readJSON("./data/index.json").catch(error => {
    index = undefined;
    throw error;
  });
  return index;
}

function addEdge(map, key, edge) {
  if (!map.has(key)) map.set(key, []);
  map.get(key).push(edge);
}

function openSnapshot(entry) {
  if (!loaded.has(entry.snapshot.id)) {
    loaded.set(entry.snapshot.id, readJSON(entry.file).then(data => {
      const byId = new Map(data.nodes);
      const dependencies = new Map();
      const dependents = new Map();
      for (const [dependent, dependency, relation] of data.edges) {
        const edge = {dependent, dependency, relation};
        addEdge(dependencies, dependent, edge);
        addEdge(dependents, dependency, edge);
      }
      return {byId, dependencies, dependents, sources: data.sources};
    }).catch(error => {
      loaded.delete(entry.snapshot.id);
      throw error;
    }));
  }
  return loaded.get(entry.snapshot.id);
}

function inScope(node, scope) {
  if (node.record === "declaration") return node.indexed === true;
  return scope === "*" || scope.split(",").some(value => {
    const prefix = value.trim();
    return prefix && (node.name === prefix || node.name.startsWith(prefix + "."));
  });
}

function compareNodes(left, right, rank) {
  return rank(left) - rank(right) || left.name.length - right.name.length ||
    (left.name < right.name ? -1 : left.name > right.name ? 1 : 0);
}

function hasRole(node, role) {
  return node.roles?.includes(role);
}

function search(data, scope, {kind, external, q = ""}) {
  const query = q.trim().toLowerCase();
  const rank = node => hasRole(node, "bridge") ? 0 :
    hasRole(node, "claim") ? 1 : node.indexed === false ? 3 : 2;
  return [...data.byId.values()].filter(node => node.record === kind &&
    (external === "1" || inScope(node, scope)) && node.name.toLowerCase().includes(query)
  ).sort((left, right) =>
    Number(right.name.toLowerCase() === query) - Number(left.name.toLowerCase() === query) ||
    compareNodes(left, right, rank)
  ).slice(0, 18);
}

function adjacent(data, id, relations, axis, scope, external) {
  const incoming = axis < 0 ? data.dependencies : data.dependents;
  const target = axis < 0 ? "dependency" : "dependent";
  const rank = node => hasRole(node, "claim") ? 0 : hasRole(node, "bridge") ? 1 :
    hasRole(node, "assumption") ? 2 : node.kind === "theorem" ? 3 : 4;
  const ids = new Set();
  for (const edge of incoming.get(id) || []) {
    if (!relations.includes(edge.relation)) continue;
    const node = data.byId.get(edge[target]);
    if (external === "1" || inScope(node, scope)) ids.add(edge[target]);
  }
  return [...ids].sort((left, right) => compareNodes(data.byId.get(left), data.byId.get(right), rank));
}

function view(data, scope, {kind, name, mode, relation, external, depth}) {
  const focus = kind + ":" + name;
  const root = data.byId.get(focus);
  if (!root) throw new Error("快照中没有这个节点：" + name);
  const relations = kind === "module" ? ["import"] :
    relation === "all" ? ["type", "value"] : [relation];
  const nodes = new Map([[focus, {...root, id: focus, level: 0}]]);
  let truncated = false;
  for (const axis of ({context: [-1, 1], deps: [-1], impact: [1]})[mode]) {
    const queue = [[focus, 0]];
    const seen = new Set([focus]);
    for (let index = 0; index < queue.length; index++) {
      const [id, level] = queue[index];
      if (Math.abs(level) >= Number(depth)) continue;
      for (const next of adjacent(data, id, relations, axis, scope, external)) {
        if (seen.has(next)) continue;
        if (seen.size > sideLimit) {
          truncated = true;
          break;
        }
        seen.add(next);
        queue.push([next, level + axis]);
        if (!nodes.has(next)) nodes.set(next, {...data.byId.get(next), id: next, level: level + axis});
      }
    }
  }
  const edges = [...nodes.keys()].flatMap(id => (data.dependencies.get(id) || []).filter(
    edge => nodes.has(edge.dependency) && relations.includes(edge.relation)
  ));
  return {focus, nodes: [...nodes.values()], edges, truncated};
}

export async function request(path, params) {
  const entries = await catalog();
  if (path === "snapshots") return {snapshots: entries.map(entry => entry.snapshot)};
  const entry = entries.find(item => item.snapshot.id === params.snapshot);
  if (!entry) throw new Error("该快照不存在。");
  if (path === "overview") return entry.overview;
  const data = await openSnapshot(entry);
  if (path === "search") return {nodes: search(data, entry.snapshot.scope, params)};
  if (path === "graph") return view(data, entry.snapshot.scope, params);
  if (path === "source") {
    const node = data.byId.get(params.kind + ":" + params.name);
    const module = params.kind === "module" ? params.name : node?.module;
    if (module && Object.hasOwn(data.sources, module)) return data.sources[module];
    throw new Error("这个模块的源码未包含在已发布的快照中。");
  }
  throw new Error("未找到请求的接口。");
}
