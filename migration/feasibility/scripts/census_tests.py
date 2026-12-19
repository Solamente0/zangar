#!/usr/bin/env python3
"""migration/feasibility/scripts/census_tests.py — classify Django's upstream tests by how a Rust judge could cover them.

Read-only static analysis of reference/django/tests (Python ast; no test is run). Every
test method gets ONE primary class, first match wins:

  internal   uses mock/patch, or reaches private attributes (obj._name, excluding _meta)
  template   template_tests-style @setup({...}) data -> golden corpus (Layer A)
  http       drives self.client / self.async_client / RequestFactory -> differential HTTP (Layer B)
  db         runs on a TestCase/TransactionTestCase (needs the ORM) -> SQL goldens / shared DB (A-sql, C)
  pure       everything else: input -> output on public API -> golden corpus (Layer A) or PyO3 (Layer D)

All Django tests import Django, so none run against Rust unchanged; "portable" here means the
behaviour can be expressed as an external input/output case. These are heuristics for a
feasibility gate; prompt 00b does the real categorisation.

Writes migration/feasibility/test-census.tsv (one row per test package) and prints totals.
"""
import argparse
import ast
import collections
import os
import re

DB_BASES = {"TestCase", "TransactionTestCase", "LiveServerTestCase", "StaticLiveServerTestCase"}
MOCK = re.compile(r"\b(mock\.|patch\(|patch\.object|MagicMock|Mock\()")
PRIVATE = re.compile(r"\.\_(?!_|meta\b)[a-zA-Z]\w*")
HTTP = re.compile(r"\b(self\.client|self\.async_client|RequestFactory|AsyncRequestFactory|Client\()")


def classify(seg, decorators, db_class):
    if MOCK.search(seg) or any(MOCK.search(d) for d in decorators) or PRIVATE.search(seg):
        return "internal"
    if any(re.match(r"@?setup\(", d) for d in decorators):
        return "template"
    if HTTP.search(seg):
        return "http"
    if db_class:
        return "db"
    return "pure"


def base_names(cls):
    out = set()
    for b in cls.bases:
        if isinstance(b, ast.Name):
            out.add(b.id)
        elif isinstance(b, ast.Attribute):
            out.add(b.attr)
    return out


def scan_file(path, db_classes):
    with open(path, encoding="utf-8", errors="replace") as fh:
        src = fh.read()
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return []
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.ClassDef):
            continue
        bases = base_names(node)
        db = bool(bases & DB_BASES) or bool(bases & db_classes)
        if db:
            db_classes.add(node.name)
        class_decos = [ast.get_source_segment(src, d) or "" for d in node.decorator_list]
        for item in node.body:
            if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name.startswith("test"):
                seg = ast.get_source_segment(src, item) or ""
                decos = [ast.get_source_segment(src, d) or "" for d in item.decorator_list] + class_decos
                found.append((node.name, item.name, classify(seg, decos, db)))
    return found


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--root", default="reference/django")
    ap.add_argument("--out", default="migration/feasibility/test-census.tsv")
    ap.add_argument("--examples", type=int, default=3)
    args = ap.parse_args()
    tests = os.path.join(args.root, "tests")
    kinds = ["pure", "template", "http", "db", "internal"]
    per_pkg = collections.OrderedDict()
    examples = collections.defaultdict(list)
    for pkg in sorted(os.listdir(tests)):
        pdir = os.path.join(tests, pkg)
        if not os.path.isdir(pdir) or pkg.startswith((".", "__")):
            continue
        counts = collections.Counter()
        db_classes = set()
        for base, dirs, names in os.walk(pdir):
            dirs.sort()
            for n in sorted(names):
                if n.endswith(".py"):
                    full = os.path.join(base, n)
                    for cls, meth, kind in scan_file(full, db_classes):
                        counts[kind] += 1
                        if len(examples[kind]) < args.examples and pkg not in [e[0] for e in examples[kind]]:
                            examples[kind].append((pkg, os.path.relpath(full, args.root), cls, meth))
        per_pkg[pkg] = counts
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as fh:
        fh.write("package\ttotal\t" + "\t".join(kinds) + "\n")
        for pkg, c in per_pkg.items():
            fh.write("%s\t%d\t%s\n" % (pkg, sum(c.values()), "\t".join(str(c[k]) for k in kinds)))
    tot = collections.Counter()
    for c in per_pkg.values():
        tot.update(c)
    n = sum(tot.values())
    print("packages\t%d\ntest methods\t%d" % (len(per_pkg), n))
    for k in kinds:
        print("%s\t%d\t%.1f%%" % (k, tot[k], 100.0 * tot[k] / max(n, 1)))
    print("\nexamples:")
    for k in kinds:
        for e in examples[k]:
            print("%s\t%s\t%s::%s.%s" % (k, e[0], e[1], e[2], e[3]))


if __name__ == "__main__":
    main()
