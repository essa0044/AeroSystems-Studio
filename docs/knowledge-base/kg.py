"""Knowledge graph for AeroSystems Studio. Stdlib only, Python 3.12, Windows-safe (no shell, utf-8 everywhere).

  python kg.py build [--strict] regenerate graph.json (next to this file) from ast + graph_semantic.json;
                                --strict lists semantic edges to code missing from this checkout, exits 1
  python kg.py query <text>     nodes whose id (else summary) contains <text>, with in/out edges;
                                rebuilds graph.json first when it is missing or stale
  python kg.py stats            node and edge counts by type / rel
  python kg.py anchors [--fix]  line anchors here that no longer match the symbol they name, and module lengths that
                                have changed, exits 1 if any; --fix corrects them. Run it after moving code

Structural part (from ast): mod/cls/fn/const/test nodes; defines, imports, tests, calls, reads edges.
"calls"/"reads" = module-level use of another aerostudio module's function/class (calls) or constant (reads).
Semantic part (graph_semantic.json, edited by hand): concepts, roadmap items, docs, data, cross-module calls.
graph.json is generated; do not edit or commit it.
"""

import ast
import json
import os
import re
from collections import Counter
import sys
from datetime import date
from pathlib import Path

KB = Path(__file__).resolve().parent
ROOT = next((p for p in (KB, *KB.parents) if (p / "aerostudio").is_dir()), KB.parent)
OUT, SEMANTIC = KB / "graph.json", KB / "graph_semantic.json"
SOURCES = ("aerostudio/*.py", "tests/*.py", "tools/windows/*.py")


def _git_head():
    """(branch, sha) read from .git files; ("unknown", "unknown") if unavailable."""
    git = ROOT / ".git"
    try:
        if git.is_file():  # worktree: "gitdir: <path>"
            git = (ROOT / git.read_text(encoding="utf-8").split(":", 1)[1].strip()).resolve()
        common = git / "commondir"
        common = (
            (git / common.read_text(encoding="utf-8").strip()).resolve()
            if common.is_file()
            else git
        )
        head = (git / "HEAD").read_text(encoding="utf-8").strip()
        if not head.startswith("ref: "):
            return "(detached)", head
        ref = head[5:]
        loose = common / ref
        if loose.is_file():
            return ref.removeprefix("refs/heads/"), loose.read_text(encoding="utf-8").strip()
        for line in (common / "packed-refs").read_text(encoding="utf-8").splitlines():
            if line.endswith(" " + ref):
                return ref.removeprefix("refs/heads/"), line.split()[0]
        return ref.removeprefix("refs/heads/"), "unknown"
    except (OSError, IndexError):
        return "unknown", "unknown"


def _summary(node, limit=110):
    doc = (
        ast.get_docstring(node)
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef))
        else None
    )
    return (doc or "").strip().split("\n")[0][:limit]


def _modname(path):
    rel = path.relative_to(ROOT).with_suffix("")
    return ".".join(rel.parts)


def build(strict=False):
    nodes, edges = {}, set()

    def node(nid, ntype, path, line, summary=""):
        nodes[nid] = {"id": nid, "type": ntype, "path": path, "line": line, "summary": summary}

    files = sorted(p for pattern in SOURCES for p in ROOT.glob(pattern))
    pkg = {p.stem for p in files if p.parent.name == "aerostudio"}
    parsed = {}
    for path in files:
        rel = path.relative_to(ROOT).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        name = _modname(path)
        is_test = rel.startswith("tests/test_")
        mid = f"test:{rel}" if is_test else f"mod:{name}"
        parsed[mid] = (tree, name, rel)
        node(mid, "test" if is_test else "module", rel, 1, _summary(tree))
        for item in tree.body:
            if isinstance(item, ast.ClassDef):
                cid = f"cls:{name}.{item.name}"
                node(
                    cid,
                    "class",
                    rel,
                    item.lineno,
                    _summary(item) or f"bases: {', '.join(map(ast.unparse, item.bases))}",
                )
                edges.add((mid, cid, "defines"))
                for sub in item.body:
                    if isinstance(sub, ast.FunctionDef) and not (
                        sub.name.startswith("_") or is_test
                    ):
                        fid = f"fn:{name}.{item.name}.{sub.name}"
                        node(fid, "method", rel, sub.lineno, _summary(sub))
                        edges.add((cid, fid, "defines"))
            elif isinstance(item, ast.FunctionDef) and not is_test:
                fid = f"fn:{name}.{item.name}"
                node(
                    fid,
                    "function",
                    rel,
                    item.lineno,
                    _summary(item) or f"({', '.join(a.arg for a in item.args.args)})",
                )
                edges.add((mid, fid, "defines"))
            elif isinstance(item, (ast.Assign, ast.AnnAssign)) and not is_test:
                targets = item.targets if isinstance(item, ast.Assign) else [item.target]
                for target in targets:
                    if (
                        isinstance(target, ast.Name)
                        and target.id.lstrip("_").isupper()
                        and item.value is not None
                    ):
                        kid = f"const:{name}.{target.id}"
                        node(kid, "constant", rel, item.lineno, ast.unparse(item.value)[:90])
                        edges.add((mid, kid, "defines"))
    for mid, (tree, name, rel) in parsed.items():
        alias = {}  # local name -> (module, symbol or None)
        for item in ast.walk(tree):
            if not isinstance(item, ast.ImportFrom):
                continue
            base = item.module or ""
            if item.level == 1 and name.startswith("aerostudio."):
                base = f"aerostudio.{base}" if base else "aerostudio"
            if not base.startswith("aerostudio"):
                continue
            for a in item.names:
                if base == "aerostudio" and a.name in pkg:
                    alias[a.asname or a.name] = (f"aerostudio.{a.name}", None)
                elif base != "aerostudio" or a.name == "__version__":
                    alias[a.asname or a.name] = (base, a.name)
        for item in ast.walk(tree):
            if isinstance(item, ast.Import):
                for a in item.names:
                    if a.name.startswith("aerostudio."):
                        alias[a.asname or a.name.split(".")[0]] = (a.name, None)
        targets = set()
        for module, symbol in alias.values():
            target = f"mod:{module}" if module != "aerostudio" else "mod:aerostudio.__init__"
            targets.add(target)
        for target in targets:
            edges.add((mid, target, "tests" if mid.startswith("test:") else "imports"))
        for item in ast.walk(tree):
            ref = None
            if (
                isinstance(item, ast.Attribute)
                and isinstance(item.value, ast.Name)
                and item.value.id in alias
            ):
                module, symbol = alias[item.value.id]
                if symbol is None:
                    ref = (module, item.attr)
            elif isinstance(item, ast.Name) and item.id in alias and alias[item.id][1]:
                ref = alias[item.id]
            if ref:
                for prefix, rel_name in (("fn", "calls"), ("cls", "calls"), ("const", "reads")):
                    target = f"{prefix}:{ref[0]}.{ref[1]}"
                    if target in nodes and target != mid:
                        edges.add((mid, target, rel_name))
    for pattern, ntype in (
        ("docs/*.md", "doc"),
        ("aerostudio/data/**/*", "data"),
        ("examples/*.json", "data"),
    ):
        for path in sorted(ROOT.glob(pattern)):
            if path.is_file():
                rel = path.relative_to(ROOT).as_posix()
                first = (
                    path.read_text(encoding="utf-8", errors="replace").split("\n", 1)[0]
                    if path.suffix in (".md",)
                    else ""
                )
                node(f"{ntype}:{rel}", ntype, rel, 1, first.lstrip("# ")[:110])
    semantic = (
        json.loads(SEMANTIC.read_text(encoding="utf-8"))
        if SEMANTIC.exists()
        else {"nodes": [], "edges": []}
    )
    for item in semantic.get("nodes", []):
        merged = {"path": "", "line": 0, "summary": ""} | nodes.get(item["id"], {}) | item
        nodes[item["id"]] = merged
    dangling = []
    for e in semantic.get("edges", []):
        if e["from"] not in nodes or e["to"] not in nodes:
            # Code that is not in this checkout, e.g. on a branch without a later feature.
            dangling.append(e)
            continue
        edges.add((e["from"], e["to"], e["rel"]))
    branch, sha = _git_head()
    graph = {
        "meta": {
            "repo": "essa0044/AeroSystems-Studio",
            "branch": branch,
            "sha": sha,
            "built": date.today().isoformat(),
            "schema": 1,
        },
        "nodes": sorted(nodes.values(), key=lambda n: n["id"]),
        "edges": [{"from": a, "to": b, "rel": r} for a, b, r in sorted(edges)],
    }
    with OUT.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(graph, indent=1, ensure_ascii=False, sort_keys=True) + "\n")
    print(
        f"wrote {OUT.relative_to(ROOT).as_posix()}: {len(graph['nodes'])} nodes, {len(graph['edges'])} edges"
    )
    if dangling:
        hint = "" if strict else "; run `build --strict` to list them"
        print(f"skipped {len(dangling)} semantic edge(s) whose code is not in this checkout{hint}")
        if strict:
            for e in dangling:
                print(f"  {e}")
    return 1 if strict and dangling else 0


def _stale():
    if not OUT.exists():
        return True
    built = OUT.stat().st_mtime
    inputs = [SEMANTIC, *(p for pattern in SOURCES for p in ROOT.glob(pattern))]
    return any(p.exists() and p.stat().st_mtime > built for p in inputs)


def _load():
    if _stale():
        build()
    return json.loads(OUT.read_text(encoding="utf-8"))


def query(text, limit=30):
    graph = _load()
    text = text.lower()
    hits = [n for n in graph["nodes"] if text in n["id"].lower()]
    if not hits:
        hits = [n for n in graph["nodes"] if text in n.get("summary", "").lower()]
    for n in hits[:limit]:
        where = f"{n['path']}:{n['line']}" if n.get("path") else ""
        print(f"{n['id']}  [{n['type']}] {where}\n    {n.get('summary', '')}")
        out = [e for e in graph["edges"] if e["from"] == n["id"]]
        inc = [e for e in graph["edges"] if e["to"] == n["id"]]
        for arrow, items, key in (("->", out, "to"), ("<-", inc, "from")):
            for e in items[:25]:
                print(f"    {arrow} {e['rel']:<10} {e[key]}")
            if len(items) > 25:
                print(f"    {arrow} ... {len(items) - 25} more")
    if len(hits) > limit:
        print(f"... {len(hits) - limit} more matches; refine the query")
    if not hits:
        print("no match")


def stats():
    graph = _load()
    print("nodes:", dict(sorted(Counter(n["type"] for n in graph["nodes"]).items())))
    print("edges:", dict(sorted(Counter(e["rel"] for e in graph["edges"]).items())))
    print("meta:", graph["meta"])


# A line anchor in the other files here: `model.py:76 SOLVER_VERSION` anywhere, or `:76 SOLVER_VERSION` in the card or
# table row of its module. A file named without a line sets the module for the anchors after it.
ANCHOR = re.compile(
    r"(?:(?P<file>\w+)\.py)?(?<=[`y]):(?P<line>\d+)(?:-\d+)? (?P<name>[A-Za-z_][\w.]*)"
    r"|(?P<alone>\w+)\.py(?!:)"
)
OWNER = re.compile(
    r"(?:### \w+ — `aerostudio/(\w+)\.py`|\| `(\w+)`(?= \(\d))(?: \((?P<length>\d+))?"
)


def _lines(module):
    """Where a module defines each name: functions, classes, methods (also as Class.method), constants and fields."""
    found = {}

    def visit(body, prefix=""):
        for node in body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                for name in {node.name, prefix + node.name}:
                    found.setdefault(name, []).append(node.lineno)
                visit(node.body, f"{node.name}." if isinstance(node, ast.ClassDef) else prefix)
            elif isinstance(node, (ast.Assign, ast.AnnAssign)):
                for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                    for item in ast.walk(target):
                        if isinstance(item, ast.Name):
                            found.setdefault(item.id, []).append(node.lineno)
            else:
                visit(
                    [item for item in ast.iter_child_nodes(node) if isinstance(item, ast.stmt)],
                    prefix,
                )

    visit(ast.parse((ROOT / "aerostudio" / f"{module}.py").read_text(encoding="utf-8")).body)
    return found


def anchors(fix=False):
    """Compare each line anchor with the symbol it names; where a name occurs more than once, with the nearest."""
    modules = {path.stem: _lines(path.stem) for path in (ROOT / "aerostudio").glob("*.py")}
    lengths = {
        name: (ROOT / "aerostudio" / f"{name}.py").read_text(encoding="utf-8").count("\n")
        for name in modules
    }
    total, stale, unknown = 0, [], []
    for path in sorted(KB.glob("*.md")):
        if path.name == "BOARD.md":  # its notes keep the lines of their day
            continue
        text = path.read_text(encoding="utf-8")
        new, owner = [], None
        for number, line in enumerate(text.split("\n"), 1):
            if line.startswith(("#", "|")):
                owner = (found := OWNER.match(line)) and (found[1] or found[2])
                if owner in modules and found["length"]:
                    total += 1
                    if int(found["length"]) != lengths[owner]:
                        stale.append(
                            f"{path.name}:{number}: {owner}.py has {lengths[owner]} lines, not {found['length']}"
                        )
                        line = f"{line[: found.start('length')]}{lengths[owner]}{line[found.end('length') :]}"
            module = owner

            def correct(match):
                nonlocal module, total
                module = match["alone"] or match["file"] or module
                if match["alone"] or module not in modules:
                    return match[0]
                total += 1
                name, old = match["name"], int(match["line"])
                places = modules[module].get(name) or modules[module].get(name.rpartition(".")[2])
                where = f"{path.name}:{number}: {module}.py:{old} {name}"
                if not places:
                    unknown.append(where)
                    return match[0]
                place = min(places, key=lambda line: abs(line - old))
                if place != old:
                    stale.append(f"{where} is at {place}")
                return match[0].replace(f":{old}", f":{place}", 1)

            new.append(ANCHOR.sub(correct, line))
        if fix and "\n".join(new) != text:
            path.write_text("\n".join(new), encoding="utf-8", newline="\n")
    print("\n".join([*unknown, *([] if fix else stale)]))
    print(
        f"{total} anchors and lengths, {len(stale)} {'corrected' if fix else 'stale'}, "
        f"{len(unknown)} without a symbol"
    )
    return 1 if unknown or (stale and not fix) else 0


if __name__ == "__main__":
    command = sys.argv[1] if len(sys.argv) > 1 else ""
    if command == "build":
        sys.exit(build(strict="--strict" in sys.argv[2:]))
    elif command == "query" and len(sys.argv) > 2:
        try:
            query(" ".join(sys.argv[2:]))
        except BrokenPipeError:
            # The reader (e.g. `head`) closed the pipe early: stop quietly, without a traceback.
            os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
    elif command == "stats":
        stats()
    elif command == "anchors":
        sys.exit(anchors(fix="--fix" in sys.argv[2:]))
    else:
        sys.exit(__doc__)
