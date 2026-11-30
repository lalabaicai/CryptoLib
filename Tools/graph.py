"""Index and query Lean dependency snapshots. Requires Python 3.11+."""

import argparse
from collections import Counter, deque
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import sys


SCHEMA = """
CREATE TABLE IF NOT EXISTS snapshots (
    name TEXT PRIMARY KEY,
    metadata TEXT NOT NULL,
    digest TEXT
);
CREATE TABLE IF NOT EXISTS nodes (
    snapshot TEXT NOT NULL REFERENCES snapshots(name),
    id TEXT NOT NULL,
    data TEXT NOT NULL,
    PRIMARY KEY (snapshot, id)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS edges (
    snapshot TEXT NOT NULL,
    dependent TEXT NOT NULL,
    dependency TEXT NOT NULL,
    relation TEXT NOT NULL CHECK (relation IN ('type', 'value', 'import', 'declaredIn')),
    PRIMARY KEY (snapshot, dependent, relation, dependency),
    FOREIGN KEY (snapshot, dependent) REFERENCES nodes(snapshot, id) DEFERRABLE INITIALLY DEFERRED,
    FOREIGN KEY (snapshot, dependency) REFERENCES nodes(snapshot, id) DEFERRABLE INITIALLY DEFERRED
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS edges_reverse ON edges(snapshot, dependency, relation, dependent);
"""

MODULE = "module"
DECLARATION = "declaration"
ROLES = {"assumption", "bridge", "claim"}
DECL_KINDS = {"axiom", "theorem", "definition", "opaque", "quotient",
              "inductive", "constructor", "recursor"}


def text(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be nonempty text")
    return value


def names(value, label):
    if not isinstance(value, list):
        raise ValueError(f"{label} must be an array")
    return [text(item, label) for item in value]


def node_id(kind, name):
    return f"{kind}:{name}"


def open_index(path, writable=False):
    mode = "rwc" if writable else "ro"
    connection = sqlite3.connect(f"{path.resolve().as_uri()}?mode={mode}", uri=True)
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def add_node(connection, snapshot, row):
    kind = row["record"]
    name = text(row.get("name"), f"{kind} name")
    source = node_id(kind, name)
    if kind == MODULE:
        text(row.get("sourceHint"), "sourceHint")
        outgoing = [(MODULE, "import", names(row.pop("imports"), "imports"))]
    else:
        module = row.get("module")
        if module is not None:
            text(module, "owning module")
        if type(row.get("indexed")) is not bool:
            raise ValueError("indexed must be boolean")
        if row.get("unsafe") is not None and type(row["unsafe"]) is not bool:
            raise ValueError("unsafe must be boolean or null")
        if row.get("kind") is not None and row["kind"] not in DECL_KINDS:
            raise ValueError("Invalid declaration kind")
        if not set(names(row.get("roles"), "roles")) <= ROLES:
            raise ValueError("Invalid declaration role")
        type_deps = names(row.pop("typeDeps"), "typeDeps")
        value_deps = names(row.pop("valueDeps"), "valueDeps")
        if row["indexed"] and (module is None or row.get("kind") is None):
            raise ValueError("An indexed declaration requires an owning module and kind")
        if not row["indexed"] and (type_deps or value_deps):
            raise ValueError("A boundary declaration cannot contain proof or type edges")
        outgoing = [(DECLARATION, "type", type_deps), (DECLARATION, "value", value_deps)]
        if module is not None:
            outgoing.append((MODULE, "declaredIn", [module]))
    connection.execute("INSERT INTO nodes VALUES (?, ?, ?)",
                       (snapshot, source, json.dumps(row, ensure_ascii=False)))
    connection.executemany(
        "INSERT INTO edges VALUES (?, ?, ?, ?)",
        ((snapshot, source, node_id(target_kind, target), relation)
         for target_kind, relation, targets in outgoing for target in dict.fromkeys(targets)),
    )


def ingest(connection, snapshot, source, manifest):
    digest = sha256()
    counts = Counter()
    metadata = None
    ended = False
    for number, line in enumerate(source, 1):
        digest.update(line)
        try:
            row = json.loads(line.removeprefix(b"\xef\xbb\xbf") if number == 1 else line)
            if not isinstance(row, dict):
                raise ValueError("Expected a JSON object")
            kind = row.get("record")
            if ended:
                raise ValueError("Unexpected record after end")
            if metadata is None:
                if kind != "header" or type(row.get("schema")) is not int or row["schema"] != 1:
                    raise ValueError("Expected a schema 1 header")
                for field in ("lean", "leanCommit", "profile", "scope"):
                    text(row.get(field), field)
                if not names(row.get("roots"), "roots"):
                    raise ValueError("At least one root module is required")
                metadata = {"export": row}
                if manifest is not None:
                    metadata["lakeManifest"] = manifest
                connection.execute("INSERT INTO snapshots VALUES (?, ?, NULL)",
                                   (snapshot, json.dumps(metadata, ensure_ascii=False)))
            elif kind == "end":
                if (row.get("modules") != counts[MODULE] or
                        row.get("declarations") != counts[DECLARATION]):
                    raise ValueError("Record counts do not match end marker")
                ended = True
            elif kind in (MODULE, DECLARATION):
                add_node(connection, snapshot, row)
                counts[kind] += 1
            else:
                raise ValueError(f"Unknown record type: {kind!r}")
        except (ValueError, KeyError, TypeError, sqlite3.IntegrityError) as error:
            raise ValueError(f"Export line {number}: {error}") from error
    if not ended:
        raise ValueError("Missing end marker")
    for root in metadata["export"]["roots"]:
        if lookup(connection, snapshot, node_id(MODULE, root)) is None:
            raise ValueError(f"Root module missing from export: {root}")
    connection.execute("UPDATE snapshots SET digest = ? WHERE name = ?", (digest.hexdigest(), snapshot))
    return {"snapshot": snapshot, "digest": digest.hexdigest(), "nodes": dict(counts)}


def load(path, snapshot, source_path, manifest_path):
    manifest = None
    if manifest_path is not None:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
        if not isinstance(manifest, dict) or not isinstance(manifest.get("packages"), list):
            raise ValueError("Invalid Lake manifest")
    with closing(open_index(path, writable=True)) as connection, source_path.open("rb") as source:
        connection.executescript(SCHEMA)
        with connection:
            connection.execute("BEGIN IMMEDIATE")
            if connection.execute("SELECT 1 FROM snapshots WHERE name = ?", (snapshot,)).fetchone():
                raise ValueError(f"Snapshot already exists: {snapshot}")
            return ingest(connection, text(snapshot, "snapshot name"), source, manifest)


def lookup(connection, snapshot, identifier):
    row = connection.execute("SELECT data FROM nodes WHERE snapshot = ? AND id = ?",
                             (snapshot, identifier)).fetchone()
    return json.loads(row[0]) if row else None


def metadata(connection, snapshot):
    row = connection.execute("SELECT metadata, digest FROM snapshots WHERE name = ?",
                             (snapshot,)).fetchone()
    if row is None:
        raise ValueError(f"Unknown snapshot: {snapshot}")
    return {**json.loads(row[0]), "digest": row[1]}


def traverse(connection, snapshot, origin, root, direction, depth, relations):
    if direction == "impact":
        source, target = "dependency", "dependent"
    else:
        source, target = "dependent", "dependency"
    slots = ",".join("?" for _ in relations)
    sql = f"""
        SELECT e.{target}, e.relation, n.data
        FROM edges e JOIN nodes n ON n.snapshot = e.snapshot AND n.id = e.{target}
        WHERE e.snapshot = ? AND e.{source} = ? AND e.relation IN ({slots})
        ORDER BY e.{target}, e.relation
    """
    reached = {origin: (root, None, None, 0)}
    queue = deque([origin])
    while queue:
        current = queue.popleft()
        distance = reached[current][3]
        if depth is not None and distance >= depth:
            continue
        for adjacent, relation, data in connection.execute(sql, (snapshot, current, *relations)):
            if adjacent not in reached:
                reached[adjacent] = (json.loads(data), current, relation, distance + 1)
                queue.append(adjacent)
    return reached


def route(identifier, reached, direction):
    steps = []
    while reached[identifier][1] is not None:
        _, parent, relation, _ = reached[identifier]
        dependent, dependency = (identifier, parent) if direction == "impact" else (parent, identifier)
        steps.append({"dependent": dependent, "dependency": dependency, "relation": relation})
        identifier = parent
    return list(reversed(steps))


def query(connection, args):
    if args.claims_only and args.kind != DECLARATION:
        raise ValueError("Claim filtering is available for declaration queries")
    possible = ("import",) if args.kind == MODULE else ("type", "value")
    if args.relation is not None and args.relation not in possible:
        raise ValueError(f"Invalid relation for {args.kind} query")
    relations = (args.relation,) if args.relation else possible
    details = metadata(connection, args.snapshot)
    origin = node_id(args.kind, args.name)
    root = lookup(connection, args.snapshot, origin)
    if root is None:
        raise ValueError(f"Node not in snapshot {args.snapshot}: {origin}")
    reached = traverse(connection, args.snapshot, origin, root, args.command, args.depth, relations)
    matches = [
        (identifier, data, distance)
        for identifier, (data, _, _, distance) in reached.items()
        if identifier != origin and (not args.claims_only or "claim" in data.get("roles", []))
    ]
    return {
        "snapshot": args.snapshot, "export": details["export"], "root": root,
        "direction": args.command, "relations": relations, "maxDepth": args.depth,
        "matches": len(matches),
        "boundaryDeclarationsVisited": sum(item[0].get("indexed") is False for item in reached.values()),
        "paths": [
            {"node": data, "distance": distance, "steps": route(identifier, reached, args.command)}
            for identifier, data, distance in matches[:args.limit]
        ],
    }


def compare_impact(connection, before, after, name):
    previous = metadata(connection, before)["export"]
    current = metadata(connection, after)["export"]
    for field in ("profile", "leanCommit", "scope"):
        if previous[field] != current[field]:
            raise ValueError(f"Impact comparison requires snapshots with matching {field}")
    origin = node_id(DECLARATION, name)
    roots = [lookup(connection, snapshot, origin) for snapshot in (before, after)]
    if all(root is None for root in roots):
        raise ValueError(f"Declaration absent from both snapshots: {name}")
    claims = []
    for snapshot, root in zip((before, after), roots):
        if root is None:
            claims.append(set())
            continue
        reached = traverse(connection, snapshot, origin, root, "impact", None, ("type", "value"))
        claims.append({
            data["name"] for identifier, (data, _, _, _) in reached.items()
            if identifier != origin and "claim" in data.get("roles", [])
        })
    old_claims, new_claims = claims
    return {
        "declaration": name, "before": before, "after": after,
        "beforeRoots": previous["roots"], "afterRoots": current["roots"],
        "presentBefore": roots[0] is not None, "presentAfter": roots[1] is not None,
        "addedClaims": sorted(new_claims - old_claims),
        "removedClaims": sorted(old_claims - new_claims),
        "retainedClaims": sorted(old_claims & new_claims),
    }


def members(connection, snapshot, module, limit):
    metadata(connection, snapshot)
    origin = node_id(MODULE, module)
    root = lookup(connection, snapshot, origin)
    if root is None:
        raise ValueError(f"Module absent from snapshot {snapshot}: {module}")
    reached = traverse(connection, snapshot, origin, root, "impact", 1, ("declaredIn",))
    declarations = [data for identifier, (data, _, _, _) in reached.items() if identifier != origin]
    return {
        "snapshot": snapshot, "module": root, "matches": len(declarations),
        "indexed": sum(item["indexed"] for item in declarations), "declarations": declarations[:limit],
    }


def as_dot(result):
    lines = ["digraph LeanDependencies {"]
    root = result["root"]
    origin = node_id(root["record"], root["name"])
    lines.append(f"  {json.dumps(origin, ensure_ascii=False)} [shape=box];")
    emitted = set()
    for path in result["paths"]:
        for step in path["steps"]:
            edge = tuple(step[key] for key in ("dependent", "dependency", "relation"))
            if edge not in emitted:
                left, right, relation = (json.dumps(value, ensure_ascii=False) for value in edge)
                lines.append(f"  {left} -> {right} [label={relation}];")
                emitted.add(edge)
    return "\n".join([*lines, "}"])


def nonnegative(value):
    number = int(value)
    if number < 0:
        raise argparse.ArgumentTypeError("expected a nonnegative integer")
    return number


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path(".graph/dependencies.sqlite3"))
    commands = parser.add_subparsers(dest="command", required=True)
    insert = commands.add_parser("load", help="Import an immutable NDJSON snapshot")
    insert.add_argument("snapshot")
    insert.add_argument("export", type=Path)
    insert.add_argument("--manifest", type=Path)
    commands.add_parser("snapshots", help="List indexed snapshots and provenance")
    compare = commands.add_parser("compare-impact", help="Compare downstream claims in two snapshots")
    compare.add_argument("before")
    compare.add_argument("after")
    compare.add_argument("name")
    module_members = commands.add_parser("members", help="List declarations belonging to a module")
    module_members.add_argument("snapshot")
    module_members.add_argument("module")
    module_members.add_argument("--limit", type=nonnegative, default=50)
    for direction, help_text in (("impact", "Find downstream users"), ("deps", "Find prerequisites")):
        command = commands.add_parser(direction, help=help_text)
        command.add_argument("snapshot")
        command.add_argument("name")
        command.add_argument("--kind", choices=(DECLARATION, MODULE), default=DECLARATION)
        command.add_argument("--relation", choices=("type", "value", "import"))
        command.add_argument("--claims-only", action="store_true")
        command.add_argument("--depth", type=nonnegative)
        command.add_argument("--limit", type=nonnegative, default=50)
        command.add_argument("--format", choices=("json", "dot"), default="json")
    args = parser.parse_args()
    try:
        if args.command == "load":
            result = load(args.db, args.snapshot, args.export, args.manifest)
        else:
            with closing(open_index(args.db)) as connection:
                if args.command == "snapshots":
                    result = [
                        {"name": name, **json.loads(info), "digest": digest}
                        for name, info, digest in connection.execute(
                            "SELECT name, metadata, digest FROM snapshots ORDER BY name")
                    ]
                elif args.command == "compare-impact":
                    result = compare_impact(connection, args.before, args.after, args.name)
                elif args.command == "members":
                    result = members(connection, args.snapshot, args.module, args.limit)
                else:
                    result = query(connection, args)
                    if args.format == "dot":
                        print(as_dot(result))
                        return 0
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (ValueError, OSError, sqlite3.Error) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    sys.exit(main())
