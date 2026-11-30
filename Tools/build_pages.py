"""Build a GitHub Pages site from the tracked CryptoLib Lean demo."""

import argparse
from contextlib import closing
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

import graph
import serve_graph as web


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")


def publish_snapshot(connection, entry, directory, index):
    snapshot = entry["id"]
    nodes = [(identifier, json.loads(data)) for identifier, data in connection.execute(
        "SELECT id, data FROM nodes WHERE snapshot = ? ORDER BY id", (snapshot,)
    )]
    edges = list(connection.execute("""
        SELECT dependent, dependency, relation FROM edges
        WHERE snapshot = ? AND relation != 'declaredIn'
        ORDER BY dependent, dependency, relation
    """, (snapshot,)))
    sources = {}
    for _, node in nodes:
        name = node["name"]
        if node["record"] != graph.MODULE or not (name == "CryptoLib" or name.startswith("CryptoLib.")):
            continue
        try:
            sources[name] = web.local_source(connection, snapshot, graph.MODULE, name)
        except web.Missing:
            continue
    file = f"snapshot-{index}.json"
    write_json(directory / file, {"nodes": nodes, "edges": edges, "sources": sources})
    return {"snapshot": entry, "overview": web.overview(connection, snapshot, entry), "file": "./data/" + file}


def build(output):
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise ValueError("Choose an empty output directory for the Pages artifact.")
    with TemporaryDirectory() as temporary:
        database = Path(temporary) / "demo.sqlite3"
        web.demo_snapshots(database)
        directory = output / "data"
        directory.mkdir(parents=True, exist_ok=True)
        with closing(graph.open_index(database)) as connection:
            entries = [
                publish_snapshot(connection, entry, directory, index)
                for index, entry in enumerate(web.snapshots(connection))
            ]
        write_json(directory / "index.json", entries)
    for filename in ("app.js", "styles.css", "pages-data.js"):
        shutil.copyfile(web.WEB / filename, output / filename)
    html = (web.WEB / "index.html").read_text(encoding="utf-8")
    document = '<html lang="zh-CN">'
    if document not in html:
        raise ValueError("Could not locate the dashboard document root.")
    (output / "index.html").write_text(
        html.replace(document, '<html lang="zh-CN" data-graph-source="static">', 1), encoding="utf-8"
    )
    (output / ".nojekyll").touch()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="Empty directory for the generated website")
    args = parser.parse_args()
    build(args.output.resolve())
    print(f"GitHub Pages artifact: {args.output.resolve()}")


if __name__ == "__main__":
    main()
