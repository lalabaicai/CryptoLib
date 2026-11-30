"""Serve the CryptoLib dependency browser and its read-only SQLite API."""

import argparse
from collections import deque
from contextlib import closing
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlsplit

import graph


ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "Tools" / "web"
DEFAULT_DB = ROOT / ".graph" / "dependencies.sqlite3"
ASSETS = {
    "/": ("index.html", "text/html"),
    "/app.js": ("app.js", "text/javascript"),
    "/styles.css": ("styles.css", "text/css"),
}
DEMO = {"before": "CryptoLib.Bridges.BinaryExperiment", "demo": "CryptoLib.Demo"}
SIDE_LIMIT = 12


class Missing(ValueError):
    """The requested resource has no corresponding graph record or source file."""


def snapshots(connection):
    return [
        {**json.loads(metadata)["export"], "id": name}
        for name, metadata in connection.execute(
            "SELECT name, metadata FROM snapshots ORDER BY name COLLATE NOCASE"
        )
    ]


def scope_filter(kind, scope, external):
    if external or (kind == graph.MODULE and scope == "*"):
        return "", ()
    if kind == graph.DECLARATION:
        return " AND json_extract(n.data, '$.indexed') = 1", ()
    prefixes = [prefix.strip() for prefix in scope.split(",") if prefix.strip()]
    if not prefixes:
        return " AND 0", ()
    conditions = " OR ".join("n.id = ? OR instr(n.id, ?) = 1" for _ in prefixes)
    params = tuple(item for prefix in prefixes
                   for item in (graph.node_id(kind, prefix), graph.node_id(kind, prefix) + "."))
    return f" AND ({conditions})", params


def find_nodes(connection, snapshot, kind, scope, external, query=""):
    clause, filters = scope_filter(kind, scope, external)
    prefix = kind + ":"
    rows = connection.execute(f"""
        SELECT n.data FROM nodes n
        WHERE n.snapshot = ? AND n.id >= ? AND n.id < ?
          AND instr(lower(json_extract(n.data, '$.name')), lower(?)) > 0 {clause}
        ORDER BY
          CASE WHEN lower(json_extract(n.data, '$.name')) = lower(?) THEN 0 ELSE 1 END,
          CASE
            WHEN instr(n.data, '"bridge"') > 0 THEN 0
            WHEN instr(n.data, '"claim"') > 0 THEN 1
            WHEN json_extract(n.data, '$.indexed') = 0 THEN 3
            ELSE 2
          END,
          length(n.id), n.id
        LIMIT 18
        """, (snapshot, prefix, kind + ";", query, *filters, query))
    return [json.loads(row[0]) for row in rows]


def overview(connection, snapshot, header):
    modules, declarations, boundary = connection.execute("""
        SELECT count(*) FILTER (WHERE id >= 'module:' AND id < 'module;'),
               count(*) FILTER (WHERE json_extract(data, '$.indexed') = 1),
               count(*) FILTER (WHERE json_extract(data, '$.indexed') = 0)
        FROM nodes WHERE snapshot = ?
    """, (snapshot,)).fetchone()
    edges = connection.execute("""
        SELECT count(*) FROM edges WHERE snapshot = ? AND relation != 'declaredIn'
    """, (snapshot,)).fetchone()[0]
    declarations_found = find_nodes(connection, snapshot, graph.DECLARATION, header["scope"], False)
    return {
        "modules": modules, "declarations": declarations, "boundary": boundary, "edges": edges,
        "focus": {graph.MODULE: header["roots"][0],
                  graph.DECLARATION: declarations_found[0]["name"] if declarations_found else None},
    }


def walk(connection, snapshot, focus, relations, scope, kind, external, depth, direction):
    source, target = ("dependency", "dependent") if direction > 0 else ("dependent", "dependency")
    clause, filters = scope_filter(kind, scope, external)
    placeholders = ",".join("?" for _ in relations)
    sql = f"""
        SELECT n.id, min(n.data)
        FROM edges e JOIN nodes n ON n.snapshot = e.snapshot AND n.id = e.{target}
        WHERE e.snapshot = ? AND e.{source} = ? AND e.relation IN ({placeholders})
          {clause}
        GROUP BY n.id
        ORDER BY
          CASE WHEN instr(min(n.data), '"claim"') > 0 THEN 0
               WHEN instr(min(n.data), '"bridge"') > 0 THEN 1
               WHEN instr(min(n.data), '"assumption"') > 0 THEN 2
               WHEN json_extract(min(n.data), '$.kind') = 'theorem' THEN 3
               ELSE 4 END,
          length(n.id), n.id
        LIMIT ?
    """
    levels = {focus: 0}
    found = {}
    queue = deque([focus])
    truncated = False
    while queue:
        current = queue.popleft()
        level = levels[current]
        if abs(level) == depth:
            continue
        rows = connection.execute(
            sql, (snapshot, current, *relations, *filters, SIDE_LIMIT + 1)
        ).fetchall()
        for identifier, data in rows:
            if identifier in levels:
                continue
            if len(found) >= SIDE_LIMIT:
                truncated = True
                break
            levels[identifier] = level + direction
            found[identifier] = {**json.loads(data), "id": identifier, "level": levels[identifier]}
            queue.append(identifier)
    return found, truncated


def view_graph(connection, snapshot, header, kind, name, mode, relation, external, depth):
    focus = graph.node_id(kind, name)
    root = graph.lookup(connection, snapshot, focus)
    if root is None:
        raise Missing(f"快照中没有这个节点：{name}")
    relations = ("import",) if kind == graph.MODULE else ("type", "value")
    if kind == graph.DECLARATION and relation != "all":
        relations = (relation,)
    nodes = {focus: {**root, "id": focus, "level": 0}}
    truncated = False
    for direction in {"context": (-1, 1), "deps": (-1,), "impact": (1,)}[mode]:
        found, limited = walk(connection, snapshot, focus, relations, header["scope"],
                              kind, external, depth, direction)
        for identifier, node in found.items():
            nodes.setdefault(identifier, node)
        truncated = truncated or limited

    node_slots = ",".join("?" for _ in nodes)
    rel_slots = ",".join("?" for _ in relations)
    rows = connection.execute(f"""
        SELECT dependent, dependency, relation FROM edges
        WHERE snapshot = ? AND dependent IN ({node_slots})
          AND dependency IN ({node_slots}) AND relation IN ({rel_slots})
        ORDER BY dependent, dependency, relation
    """, (snapshot, *nodes, *nodes, *relations))
    return {
        "focus": focus, "nodes": list(nodes.values()), "truncated": truncated,
        "edges": [{"dependent": a, "dependency": b, "relation": r} for a, b, r in rows],
    }


def local_source(connection, snapshot, kind, name):
    record = graph.lookup(connection, snapshot, graph.node_id(kind, name))
    if record is not None and kind == graph.DECLARATION:
        record = graph.lookup(connection, snapshot, graph.node_id(graph.MODULE, record.get("module")))
    hint = Path(record["sourceHint"]) if record and record.get("sourceHint") else None
    if hint is not None and not hint.anchor and hint.suffix == ".lean" and not any(
        part.startswith(".") for part in hint.parts
    ):
        for folder in (ROOT, ROOT / "profiles" / "mathlib"):
            source = (folder / hint).resolve()
            if source.is_relative_to(ROOT) and source.is_relative_to(folder.resolve()) and source.is_file():
                with source.open(encoding="utf-8-sig") as stream:
                    content = stream.read(65537)
                return {"path": source.relative_to(ROOT).as_posix(), "content": content[:65536],
                        "truncated": len(content) > 65536}
    raise Missing("此模块在当前工作区没有可读的 Lean 源码。")


def handle_api(connection, path, params):
    if path == "/api/snapshots":
        return {"snapshots": snapshots(connection)}
    if path not in {"/api/overview", "/api/search", "/api/graph", "/api/source"}:
        raise Missing("未找到请求的接口。")

    def param(name, default=None):
        value = params.get(name, [default])[0]
        if not isinstance(value, str) or len(value) > 512:
            raise ValueError(f"参数无效：{name}")
        return value

    def option(name, default, allowed):
        value = param(name, default)
        if value not in allowed:
            raise ValueError(f"参数无效：{name}")
        return value

    snapshot = param("snapshot")
    try:
        header = graph.metadata(connection, snapshot)["export"]
    except ValueError as error:
        raise Missing("该快照不存在。") from error
    if path == "/api/overview":
        return overview(connection, snapshot, header)
    kind = option("kind", graph.DECLARATION, (graph.DECLARATION, graph.MODULE))
    external = option("external", "0", ("0", "1")) == "1"
    if path == "/api/search":
        return {"nodes": find_nodes(connection, snapshot, kind, header["scope"],
                                    external, param("q", "").strip())}
    name = param("name")
    if path == "/api/source":
        return local_source(connection, snapshot, kind, name)
    mode = option("mode", "context", ("context", "deps", "impact"))
    relation = option("relation", "all", ("all", "type", "value"))
    depth = int(option("depth", "1", ("1", "2", "3", "4")))
    return view_graph(connection, snapshot, header, kind, name, mode, relation, external, depth)


def demo_snapshots(database):
    database.parent.mkdir(parents=True, exist_ok=True)
    existing = set()
    if database.is_file():
        with closing(graph.open_index(database)) as connection:
            table = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE name = 'snapshots'"
            ).fetchone()
            if table:
                existing = {row["id"] for row in snapshots(connection)}
    pending = DEMO.keys() - existing
    if not pending:
        return
    lake = shutil.which("lake")
    if lake is None:
        raise ValueError("生成演示快照需要 Lean 和 Lake。")
    print("正在使用 Lean 生成演示快照…", flush=True)
    subprocess.run([lake, "build"], cwd=ROOT, check=True)
    with TemporaryDirectory(dir=database.parent) as temporary:
        for snapshot, module in DEMO.items():
            if snapshot not in pending:
                continue
            export = Path(temporary) / f"{snapshot}.ndjson"
            subprocess.run(
                [lake, "env", "lean", "--run", "Tools/Export.lean", str(export),
                 "local-v4.33.1", "CryptoLib", module], cwd=ROOT, check=True,
            )
            graph.load(database, snapshot, export, ROOT / "lake-manifest.json")


class Handler(BaseHTTPRequestHandler):
    def respond(self, status, content_type, content):
        self.send_response(status)
        self.send_header("Content-Type", f"{content_type}; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'none'")
        self.end_headers()
        try:
            self.wfile.write(content)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def json_response(self, status, value):
        self.respond(status, "application/json", json.dumps(value, ensure_ascii=False).encode("utf-8"))

    def do_GET(self):
        url = urlsplit(self.path)
        if url.path in ASSETS:
            filename, content_type = ASSETS[url.path]
            self.respond(HTTPStatus.OK, content_type, (WEB / filename).read_bytes())
            return
        if not url.path.startswith("/api/"):
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        try:
            params = parse_qs(url.query, max_num_fields=12, keep_blank_values=True)
            with closing(graph.open_index(self.server.database)) as connection:
                result = handle_api(connection, url.path, params)
        except Missing as error:
            self.json_response(HTTPStatus.NOT_FOUND, {"error": str(error)})
        except (ValueError, OverflowError) as error:
            self.json_response(HTTPStatus.BAD_REQUEST, {"error": str(error)})
        except (sqlite3.Error, OSError):
            self.json_response(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "无法读取图数据库或源码。"})
        else:
            self.json_response(HTTPStatus.OK, result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB, help="CryptoLib SQLite graph index")
    parser.add_argument("--port", type=int, default=8765, help="Local HTTP port")
    parser.add_argument("--demo", action="store_true", help="Build and index the bundled Lean examples")
    args = parser.parse_args()
    try:
        database = args.db.resolve()
        if args.demo:
            demo_snapshots(database)
        if not database.is_file():
            parser.error("找不到图数据库。首次启动请使用 --demo，也可用 --db 指定已有索引。")
        with closing(graph.open_index(database)) as connection:
            if not snapshots(connection):
                parser.error("图数据库没有快照。请先用 graph.py load 录入，或使用 --demo。")
        with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
            server.database = database
            print(f"Local: http://127.0.0.1:{server.server_port}/", flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        return 0
    except (ValueError, OSError, sqlite3.Error, subprocess.CalledProcessError) as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    sys.exit(main())
