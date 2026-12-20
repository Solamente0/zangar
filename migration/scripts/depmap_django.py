#!/usr/bin/env python3
# Copyright 2026 Anthropic PBC (starter: migration-kit/scripts/depmap_python.py)
# Copyright 2026 Zangar contributors (Django adaptation)
# SPDX-License-Identifier: Apache-2.0
"""migration/scripts/depmap_django.py — deterministic dependency map of Django 6.1.4 (stdlib only).

Adapted from the kit's depmap_python.py for kit prompt 01. Contract:
  - Nodes: every *.py file under reference/django/django/ (paths relative to reference/django,
    e.g. django/utils/text.py). Module names are dotted from that root (django.utils.text).
  - Edges: import statements only (ast, never regex), in-repo targets only; stdlib and
    third-party imports are neither edges nor misses. One row per (from, to, kind) with the
    first source line. Kinds:
      top       executed at import time: module level, class bodies, module-level if/try
      deferred  inside a function or method body (Django's usual way to break import cycles)
      typing    under `if TYPE_CHECKING:` (never executed)
  - Which file an import points at:
      import a.b.c            -> the deepest in-repo module of a.b.c
      from a.b import n       -> a/b/n.py (or a/b/n/__init__.py) when a.b.n is a module,
                                 else the module a.b (n is an attribute of it)
      relative imports are resolved against the importing file's package first.
  - Dotted-string references (import_string, settings defaults, backend paths, template
    builtins ...) are NOT import edges: every string literal that names an in-repo module
    (django.x.y or django.x.y.Attr) goes to strings.tsv, so later steps can see them.
  - Order and cycles (computed here, not by judgment):
      order.txt            topological, dependencies first, over ALL edge kinds (a Rust crate
                           needs every dependency, whenever Python runs the import)
      cycles.txt           strongly connected components > 1 file over all edges
      cycles-top.txt       the same over `top` edges only (the import-time cycles)
      crates.tsv           file -> crate -> target .rs path (naming rules: target_of)
      manifest-subs.txt    the same as make_manifest.py --sub lines
      inverted.tsv         edges the port inverts (not crate dependencies)
      crate-edges.tsv      edges condensed to crates (minus inverted), counts per kind
      crate-cycles.txt     SCCs of the crate graph (Cargo forbids any: must be empty)

Usage (from the repo root):
  python3 -B migration/scripts/depmap_django.py --root reference/django --out migration/depmap
Determinism: files walked in sorted order, every output sorted; two runs are byte-identical.
"""

import argparse
import ast
import collections
import re
import sys
from pathlib import Path

SUBTREE = "django"  # walk only reference/django/django; tests and docs are not ported code
SKIP_DIRS = {"venv", "node_modules", "__pycache__"}  # plus any part starting with "."
DOTTED = re.compile(r"^django(\.[A-Za-z_][A-Za-z0-9_]*)+$")

# Target crates (Step 1 decision, migration/step-1/REPORT.md). Guide §6's one-crate-per-package
# layout is a 21-crate cycle in Django's real import graph (utils imports conf and core, core
# imports db, ...) and Cargo forbids crate cycles, so:
#   zangar                 everything under django/ except contrib/ and test/ (one crate; module
#                          cycles are legal inside a crate)
#   zangar-test            django/test/ plus the test-support modules elsewhere (MOVED below), so
#                          no production crate depends on the test framework
#   zangar-contrib-<app>   one crate per contrib app, except each app's admin registration module,
#                          which imports the admin and so lives in zangar-contrib-admin (MOVED)
# A crate's source root mirrors one directory (ROOTS); a moved file keeps its django/ path below
# its new crate's src/, so every target still names its origin.
MOVED = {
    "django/contrib/admin/tests.py": "zangar-test",
    "django/contrib/staticfiles/testing.py": "zangar-test",
    "django/core/management/commands/test.py": "zangar-test",
    "django/contrib/auth/admin.py": "zangar-contrib-admin",
    "django/contrib/contenttypes/admin.py": "zangar-contrib-admin",
    "django/contrib/sites/admin.py": "zangar-contrib-admin",
}
# Edges the port inverts (the lower crate exposes a hook that the higher one fills at startup), so
# they are not crate dependencies. Each is a rulebook item and a deviation-log line.
INVERTED = {
    ("django/templatetags/static.py", "django/contrib/staticfiles/storage.py"):
        "static tag asks staticfiles' storage for URLs when that app is installed: hook set by staticfiles",
}
RUST_KEYWORDS = set("""as async await break const continue crate dyn else enum extern false fn for gen if impl in
let loop match mod move mut pub ref return self Self static struct super trait true try type unsafe use where while
abstract become box do final macro override priv typeof unsized virtual yield""".split())


def crate_of(path):
    if path in MOVED:
        return MOVED[path]
    m = re.match(r"django/contrib/([^/]+)/", path)
    if m:
        return "zangar-contrib-" + m.group(1)
    if path.startswith("django/test/"):
        return "zangar-test"
    return "zangar"


def crate_root(crate):
    """The source directory a crate's src/ mirrors."""
    if crate == "zangar":
        return "django/"
    if crate == "zangar-test":
        return "django/test/"
    return "django/contrib/%s/" % crate[len("zangar-contrib-"):]


def target_of(path):
    """crates/<crate>/src/<path below the crate root>.rs; __init__.py -> mod.rs (lib.rs at the
    crate root); a file stem starting with a digit gets an "m" prefix (migrations); a moved file
    keeps its path below django/."""
    crate = crate_of(path)
    root = crate_root(crate)
    rel = path[len(root):] if path.startswith(root) and path not in MOVED else path[len("django/"):]
    parts = rel[:-3].split("/")
    if parts[-1] == "__init__":
        parts[-1] = "lib" if len(parts) == 1 else "mod"
    parts = ["m" + x if x[:1].isdigit() else x for x in parts]
    return "crates/%s/src/%s.rs" % (crate, "/".join(parts))


def find_py_files(root):
    base = root / SUBTREE
    return sorted(p for p in base.rglob("*.py")
                  if not any(part.startswith(".") or part in SKIP_DIRS
                             for part in p.relative_to(root).parts))


def module_name(path, root):
    parts = list(path.relative_to(root).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def deepest(name, index):
    while name:
        if name in index:
            return name
        name = name.rpartition(".")[0]
    return None


def resolve_import(node, current_mod, is_pkg, index):
    """In-repo module names this import statement loads, per the contract above."""
    if isinstance(node, ast.Import):
        for alias in node.names:
            hit = deepest(alias.name, index)
            if hit:
                yield hit
        return
    if node.level:
        base = current_mod.split(".")
        if not is_pkg:
            base = base[:-1]
        base = base[: max(0, len(base) - (node.level - 1))]
        mod = ".".join(base + ([node.module] if node.module else []))
    else:
        mod = node.module or ""
    for alias in node.names:
        sub = "%s.%s" % (mod, alias.name) if mod else alias.name
        if alias.name != "*" and sub in index:
            yield sub
        else:
            hit = deepest(mod, index)
            if hit:
                yield hit


def is_type_checking(test):
    return (isinstance(test, ast.Name) and test.id == "TYPE_CHECKING") or \
           (isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING")


def walk_imports(tree):
    """Yield (node, kind) for every import statement, with the context it runs in."""
    stack = [(n, "top") for n in reversed(tree.body)]
    while stack:
        node, kind = stack.pop()
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            yield node, kind
            continue
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            inner = "typing" if kind == "typing" else "deferred"
            children = list(ast.iter_child_nodes(node))
            stack.extend((c, inner) for c in reversed(children))
            continue
        if isinstance(node, ast.If) and is_type_checking(node.test):
            stack.extend((c, "typing") for c in reversed(node.body))
            stack.extend((c, kind) for c in reversed(node.orelse))
            continue
        stack.extend((c, kind) for c in reversed(list(ast.iter_child_nodes(node))))


def extract(files, root):
    index = {module_name(p, root): p for p in files}
    rel = {p: p.relative_to(root).as_posix() for p in files}
    edges = {}  # (from, to, kind) -> first line
    strings = {}  # (from, to, literal) -> first line
    for path in files:
        src = module_name(path, root)
        is_pkg = path.name == "__init__.py"
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        except SyntaxError as e:
            raise SystemExit("unparseable: %s (%s)" % (path, e))
        for node, kind in walk_imports(tree):
            for dep in resolve_import(node, src, is_pkg, index):
                if dep != src:
                    key = (rel[path], rel[index[dep]], kind)
                    edges[key] = min(edges.get(key, node.lineno), node.lineno)
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and DOTTED.match(node.value):
                dep = deepest(node.value, index)
                if dep and dep != src:
                    key = (rel[path], rel[index[dep]], node.value)
                    strings[key] = min(strings.get(key, node.lineno), node.lineno)
    return edges, strings, sorted(rel.values())


def tarjan_scc(nodes, pairs):
    """Iterative Tarjan; SCCs in dependencies-first order (kit starter, unchanged)."""
    adj = {n: [] for n in nodes}
    for a, b in pairs:
        adj[a].append(b)
    for n in adj:
        adj[n] = sorted(set(adj[n]))
    counter = [0]
    stack, on_stack, index, low, sccs = [], set(), {}, {}, []
    for start in sorted(nodes):
        if start in index:
            continue
        work = [(start, 0)]
        while work:
            node, pi = work[-1]
            if pi == 0:
                index[node] = low[node] = counter[0]
                counter[0] += 1
                stack.append(node)
                on_stack.add(node)
            recurse = False
            for i in range(pi, len(adj[node])):
                succ = adj[node][i]
                if succ not in index:
                    work[-1] = (node, i + 1)
                    work.append((succ, 0))
                    recurse = True
                    break
                elif succ in on_stack:
                    low[node] = min(low[node], index[succ])
            if recurse:
                continue
            if low[node] == index[node]:
                scc = []
                while True:
                    w = stack.pop()
                    on_stack.discard(w)
                    scc.append(w)
                    if w == node:
                        break
                sccs.append(sorted(scc))
            work.pop()
            if work:
                parent = work[-1][0]
                low[parent] = min(low[parent], low[node])
    return sccs


def write_cycles(path, title, sccs):
    cycles = sorted((s for s in sccs if len(s) > 1), key=lambda s: (-len(s), s))
    with open(path, "w", encoding="utf-8") as f:
        f.write("# %s: %d strongly connected components > 1 node (largest first)\n" % (title, len(cycles)))
        for s in cycles:
            f.write("%d\t%s\n" % (len(s), "\t".join(s)))
    return cycles


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    args = ap.parse_args()
    root = args.root.resolve()
    files = find_py_files(root)
    edges, strings, nodes = extract(files, root)
    args.out.mkdir(parents=True, exist_ok=True)
    out = args.out

    with open(out / "edges.tsv", "w", encoding="utf-8") as f:
        f.write("from\tto\tkind\tline\n")
        for (a, b, k), line in sorted(edges.items()):
            f.write("%s\t%s\t%s\t%d\n" % (a, b, k, line))
    with open(out / "strings.tsv", "w", encoding="utf-8") as f:
        f.write("from\tto\tliteral\tline\n")
        for (a, b, s), line in sorted(strings.items()):
            f.write("%s\t%s\t%s\t%d\n" % (a, b, s, line))

    all_pairs = sorted({(a, b) for a, b, _ in edges})
    top_pairs = sorted({(a, b) for a, b, k in edges if k == "top"})
    order = tarjan_scc(nodes, all_pairs)
    with open(out / "order.txt", "w", encoding="utf-8") as f:
        f.write("# migration order: one batch per line, dependencies first (all edge kinds)\n")
        for scc in order:
            f.write("\t".join(scc) + "\n")
    cycles = write_cycles(out / "cycles.txt", "file cycles, all edge kinds", order)
    cycles_top = write_cycles(out / "cycles-top.txt", "file cycles, import-time (top) edges only",
                              tarjan_scc(nodes, top_pairs))

    crates = sorted({crate_of(n) for n in nodes})
    targets = {n: target_of(n) for n in nodes}
    if len(set(targets.values())) != len(targets):
        raise SystemExit("two sources map to one target")
    with open(out / "crates.tsv", "w", encoding="utf-8") as f:
        f.write("file\tcrate\ttarget\n")
        for n in nodes:
            f.write("%s\t%s\t%s\n" % (n, crate_of(n), targets[n]))
    with open(out / "manifest-subs.txt", "w", encoding="utf-8") as f:
        # make_manifest.py --sub arguments, one per line: each source path mapped whole (plain
        # string replacement cannot express the crate roots and moved files safely).
        for n in nodes:
            f.write("%s=%s\n" % (n, targets[n]))
    missing = [k for k in INVERTED if k not in {(a, b) for a, b, _ in edges}]
    if missing:
        raise SystemExit("INVERTED names an edge the map does not have: %s" % missing)
    with open(out / "inverted.tsv", "w", encoding="utf-8") as f:
        f.write("from\tto\treason\n")
        for (a, b), why in sorted(INVERTED.items()):
            f.write("%s\t%s\t%s\n" % (a, b, why))
    counts = collections.Counter((crate_of(a), crate_of(b), k) for a, b, k in edges
                                 if crate_of(a) != crate_of(b) and (a, b) not in INVERTED)
    pairs = sorted({(a, b) for a, b, _ in counts})
    with open(out / "crate-edges.tsv", "w", encoding="utf-8") as f:
        f.write("from\tto\ttop\tdeferred\ttyping\n")
        for a, b in pairs:
            f.write("%s\t%s\t%d\t%d\t%d\n" % (a, b, counts[(a, b, "top")], counts[(a, b, "deferred")],
                                             counts[(a, b, "typing")]))
    crate_cycles = write_cycles(out / "crate-cycles.txt", "crate cycles, all edge kinds",
                                tarjan_scc(crates, pairs))

    kinds = collections.Counter(k for _, _, k in edges)
    print("files=%d edges=%d (top=%d deferred=%d typing=%d) string-refs=%d batches=%d"
          % (len(nodes), len(edges), kinds["top"], kinds["deferred"], kinds["typing"], len(strings), len(order)))
    print("file cycles: all=%d (largest %d) top-only=%d (largest %d); crates=%d crate cycles=%d (largest %d)"
          % (len(cycles), len(cycles[0]) if cycles else 0, len(cycles_top), len(cycles_top[0]) if cycles_top else 0,
             len(crates), len(crate_cycles), len(crate_cycles[0]) if crate_cycles else 0))


if __name__ == "__main__":
    sys.exit(main())
