"""Estimate GDScript dependency closures. Pure Python, no project execution."""
from __future__ import annotations

import argparse
import ast
import collections
import json
import posixpath
import re
from pathlib import Path

# Do not count references from comments or the content of string literals.
TOKEN = re.compile(
    r"""(?P<comment>\#[^\n]*)|(?P<lit>r?(?:\"\"\"(?:\\.|(?!\"\"\").)*?\"\"\"|'''(?:\\.|(?!''').)*?'''|"""
    r'''\"(?:\\.|[^"\\])*\"|'(?:\\.|[^'\\])*'))|(?P<word>[^\W\d]\w*)|(?P<other>\S)''',
    re.S,
)
EAGER = ("preload", "extends", "extends-class")
SKIP = {".git", ".godot"}


def lex(code):
    return [m.group() for m in TOKEN.finditer(code) if m.lastgroup != "comment"]


def literal(token):
    if token.startswith(('"', "'", 'r"', "r'")):
        try:
            return ast.literal_eval(token)
        except (SyntaxError, ValueError):
            pass
    return None


def references(tokens, path, classes):
    toks = [None] + tokens + [""] * 4
    for i, tok in enumerate(tokens, 1):
        prev = toks[i - 1]
        second = toks[i + 1]
        kind, value = None, None
        if tok == "extends":
            if second in classes:
                yield "extends-class", classes[second]
                continue
            value = literal(second)
            if value is None:
                continue
            kind = "extends"
        elif tok in ("preload", "load") and second == "(":
            if prev == "func":
                continue
            if prev == "." and (i < 3 or toks[i - 2] != "ResourceLoader"):
                continue
            value = literal(toks[i + 2])
            if value is None or toks[i + 3] not in (")", ","):
                yield "dynamic-" + tok, None
                continue
            kind = tok
        elif tok in classes and prev not in (".", "class_name", "extends", "class", "func", "var", "const"):
            if classes[tok] != path:
                yield "possible-class", classes[tok]
            continue
        else:
            continue
        if value.startswith("uid://"):
            yield "uid-" + kind, value
        elif value.endswith(".gd"):
            local = value[6:] if value.startswith("res://") else posixpath.join(posixpath.dirname(path), value)
            yield kind, posixpath.normpath(local)
        else:
            yield "asset-" + kind, value


def index(root, folders):
    sources, sizes, classes = {}, {}, {}
    for folder in folders:
        for f in sorted((root / folder).rglob("*.gd")):
            name = f.relative_to(root)
            if any(p in SKIP for p in name.parts):
                continue
            path = name.as_posix()
            data = f.read_bytes()
            sizes[path] = len(data)
            toks = lex(data.decode("utf-8-sig"))
            sources[path] = toks
            for i, t in enumerate(toks[:-1]):
                if t == "class_name":
                    ident = toks[i + 1]
                    if ident in classes and classes[ident] != path:
                        raise ValueError("Duplicate class_name " + ident)
                    classes[ident] = path
    return {p: list(references(t, p, classes)) for p, t in sources.items()}, sizes


def reachable(graph, start, skip=None, cut=None):
    seen, stack = set(), [start]
    while stack:
        v = stack.pop()
        if v not in seen and v != skip:
            seen.add(v)
            stack.extend(w for w in graph[v] if w not in seen and (v, w) != cut)
    return seen


def components(graph, nodes):
    # Kosaraju in post-order. A dependency can be several thousand files deep.
    order, visited = [], set()
    inverse = {v: set() for v in nodes}
    for v in sorted(nodes):
        for w in graph[v]:
            inverse[w].add(v)
        stack = [(v, False)]
        while stack:
            p, leaving = stack.pop()
            if leaving:
                order.append(p)
            elif p not in visited:
                visited.add(p)
                stack.append((p, True))
                stack.extend((q, False) for q in sorted(graph[p]))
    ids, groups = {}, []
    for v in reversed(order):
        if v in ids:
            continue
        group, todo = [], [v]
        while todo:
            p = todo.pop()
            if p not in ids:
                ids[p] = len(groups)
                group.append(p)
                todo.extend(inverse[p])
        groups.append(sorted(group))
    heights = {}
    for i in reversed(range(len(groups))):
        heights[i] = 1 + max((heights[ids[w]] for v in groups[i] for w in graph[v] if ids[w] != i), default=0)
    cycles = [g for g in groups if len(g) > 1 or g[0] in graph[g[0]]]
    return cycles, max(heights.values(), default=0)


def analyze(rows, sizes, entries, include_classes=True):
    eager = EAGER + (("possible-class",) if include_classes else ())
    graph = {p: {w for k, w in deps if k in eager and w in rows} for p, deps in rows.items()}
    result, shared = {}, None
    for path in entries:
        nodes = reachable(graph, path)
        shared = nodes if shared is None else shared & nodes
        cycles, depth = components(graph, nodes)
        kinds = collections.Counter(k for v in sorted(nodes) for k, _ in rows[v])
        by_target = collections.Counter(w for v in sorted(nodes) for k, w in rows[v] if k in eager and w in rows)
        cuts = []
        for v in graph[path] - {path}:
            sub = reachable(graph, v, skip=path)
            # Remove only this edge. A sibling may still pull in v.
            unique = nodes - reachable(graph, path, cut=(path, v))
            cuts.append(dict(path=v, total=len(sub), bytes=sum(sizes[w] for w in sub),
                             exclusive=len(unique), exclusive_bytes=sum(sizes[w] for w in unique)))
        result[path] = dict(
            count=len(nodes), source_bytes=sum(sizes[v] for v in nodes),
            max_depth_nodes=depth, cycles=cycles, direct=len(graph[path]), kinds=dict(kinds),
            repeated_edges=sum(n - 1 for n in by_target.values()),
            references=dict(by_target.most_common()), members=sorted(nodes),
            missing=sorted({(v, w) for v in nodes for k, w in rows[v] if k in eager and w not in rows}),
            branches=sorted(cuts, key=lambda c: (-c["exclusive_bytes"], c["path"])),
        )
    return dict(entries=result, shared=sorted(shared or []), include_possible_class=include_classes)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("project", type=Path)
    cli.add_argument("entries", nargs="+")
    cli.add_argument("--folder", action="append", help="Project-relative subtree to scan; repeatable")
    cli.add_argument("--out", type=Path)
    cli.add_argument("--edges", type=Path)
    cli.add_argument("--strict", action="store_true", help="Exclude unqualified class identifier guesses")
    args = cli.parse_args()
    rows, sizes = index(args.project, args.folder or ["."])
    paths = [s.removeprefix("res://") for s in args.entries]
    for p in paths:
        if p not in sizes:
            cli.error(f"{p} was not in the scanned folders")
    data = analyze(rows, sizes, paths, not args.strict)
    if args.edges:
        args.edges.write_text(json.dumps(rows, indent=1, ensure_ascii=False), encoding="utf-8")
    if args.out:
        args.out.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    for p, r in data["entries"].items():
        print(p, "files", r["count"], "bytes", r["source_bytes"], "direct", r["direct"],
              "depth", r["max_depth_nodes"], "cycles", len(r["cycles"]), "missing", len(r["missing"]))
        for c in r["branches"][:5]:
            print(" ", c["path"], "exclusive", c["exclusive"], c["exclusive_bytes"], "subtree", c["total"])
    print("Shared files", len(data["shared"]))


if __name__ == "__main__":
    main()
