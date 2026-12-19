#!/usr/bin/env python3
"""migration/feasibility/scripts/census_api.py — count Django's public API and lines, per guide milestone.

Read-only static analysis of reference/django/django (Python ast; nothing is imported or run).
Writes migration/feasibility/api-census.tsv (one row per module) and prints totals per kind
and per milestone. Milestone mapping follows docs/zangar-guide.md §6; it is a first cut for
the feasibility estimate, not the manifest (Step 1 generates that).

Usage: python3 migration/feasibility/scripts/census_api.py [--root reference/django]
"""
import argparse
import ast
import collections
import os
import re

# First matching prefix wins (paths relative to the django/ package).
MILESTONES = [
    ("contrib/gis/", "M11"),
    ("contrib/admin/", "M9"), ("contrib/admindocs/", "M9"),
    ("contrib/postgres/", "M10"), ("contrib/sites/", "M10"), ("contrib/flatpages/", "M10"),
    ("contrib/redirects/", "M10"), ("contrib/sitemaps/", "M10"), ("contrib/syndication/", "M10"),
    ("contrib/humanize/", "M10"),
    ("contrib/", "M7"),
    ("db/migrations/", "M5"),
    ("core/management/commands/makemigrations", "M5"), ("core/management/commands/migrate", "M5"),
    ("core/management/commands/squashmigrations", "M5"), ("core/management/commands/optimizemigration", "M5"),
    ("core/management/commands/showmigrations", "M5"), ("core/management/commands/sqlmigrate", "M5"),
    ("db/backends/postgresql/", "M6"), ("db/backends/mysql/", "M6"), ("db/backends/oracle/", "M6"),
    ("core/management/commands/inspectdb", "M6"),
    ("db/", "M4"),
    ("core/handlers/", "M2"), ("core/servers/", "M2"), ("core/management/commands/runserver", "M2"),
    ("http/", "M2"), ("urls/", "M2"), ("middleware/", "M2"),
    ("template/", "M3"), ("templatetags/", "M3"), ("forms/", "M3"), ("utils/translation/", "M3"),
    ("core/cache/", "M7"), ("core/mail/", "M7"), ("core/serializers/", "M7"), ("core/files/", "M7"),
    ("core/management/commands/createcachetable", "M7"), ("core/management/commands/loaddata", "M7"),
    ("core/management/commands/dumpdata", "M7"), ("core/management/commands/sendtestemail", "M7"),
    ("tasks/", "M7"),
    ("views/", "M8"), ("test/", "M8"), ("core/management/", "M8"), ("conf/project_template/", "M8"),
    ("conf/app_template/", "M8"),
    ("utils/", "M1"), ("conf/", "M1"), ("apps/", "M1"), ("dispatch/", "M1"), ("core/", "M1"),
    ("", "M1"),
]


def milestone(rel):
    for prefix, m in MILESTONES:
        if rel.startswith(prefix):
            return m
    return "M1"


def public(name):
    return not name.startswith("_")


def scan(path):
    with open(path, encoding="utf-8") as fh:
        src = fh.read()
    tree = ast.parse(src)
    classes = methods = functions = 0
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and public(node.name):
            classes += 1
            methods += sum(1 for n in node.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                           and (public(n.name) or (n.name.startswith("__") and n.name.endswith("__"))))
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and public(node.name):
            functions += 1
    metaclass = len(re.findall(r"metaclass\s*=", src))
    kwargs = len(re.findall(r"\*\*kwargs", src))
    dyn_import = len(re.findall(r"\b(import_module|import_string)\(", src))
    return src.count("\n"), classes, methods, functions, metaclass, kwargs, dyn_import


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--root", default="reference/django")
    ap.add_argument("--out", default="migration/feasibility/api-census.tsv")
    args = ap.parse_args()
    pkg = os.path.join(args.root, "django")
    rows = []
    for base, dirs, names in os.walk(pkg):
        dirs.sort()
        for n in sorted(names):
            if n.endswith(".py"):
                full = os.path.join(base, n)
                rel = os.path.relpath(full, pkg).replace(os.sep, "/")
                rows.append((rel, milestone(rel)) + scan(full))
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    cols = ["module", "milestone", "lines", "classes", "methods", "functions", "metaclass", "kwargs_star", "dyn_import"]
    with open(args.out, "w", encoding="utf-8") as fh:
        fh.write("\t".join(cols) + "\n")
        for r in rows:
            fh.write("\t".join(str(x) for x in r) + "\n")
    tot = collections.Counter()
    per = collections.defaultdict(collections.Counter)
    for r in rows:
        for c, v in zip(cols[2:], r[2:]):
            tot[c] += v
            per[r[1]][c] += v
        per[r[1]]["modules"] += 1
    print("modules\t%d" % len(rows))
    for c in cols[2:]:
        print("%s\t%d" % (c, tot[c]))
    print("\nmilestone\tmodules\tlines\tclasses\tmethods\tfunctions")
    for m in sorted(per, key=lambda k: int(k[1:])):
        p = per[m]
        print("%s\t%d\t%d\t%d\t%d\t%d" % (m, p["modules"], p["lines"], p["classes"], p["methods"], p["functions"]))


if __name__ == "__main__":
    main()
