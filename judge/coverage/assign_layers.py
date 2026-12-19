"""judge/coverage/assign_layers.py — assign every upstream test package to a judge layer.

Guide §8 check 3 and the Stage 0b brief: "list every test package under reference/django/tests/
with the layer assigned to it. No package may be unassigned." This script is mechanical:

- Input: migration/feasibility/test-census.tsv (Stage 0 AST census: per package, test methods by
  kind: pure, template, http, db, internal) and judge/reports/layer-a-tests.tsv (what the
  built Layer A extractor actually covers, per upstream test run).
- Rule: the layer is chosen by the largest share of methods:
    pure + template -> A (golden corpus)      http -> B (differential HTTP)
    db              -> C (shared database, plus SQL goldens in A)
    internal >= 50% -> D (PyO3 bindings running Django's own tests) or not judge material
  Overrides: contrib.gis packages are waived for v1 (Stage 0 gate decision).
- Output: judge/coverage/packages.tsv. Exit status 1 if any directory under tests/ that holds
  Python test files is missing from the table, or any row has no layer.

Usage: .venv/bin/python -B judge/coverage/assign_layers.py
"""
import collections
import csv
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TESTS = os.path.join(ROOT, "reference", "django", "tests")
CENSUS = os.path.join(ROOT, "migration", "feasibility", "test-census.tsv")
LAYER_A = os.path.join(ROOT, "judge", "reports", "layer-a-tests.tsv")
OUT = os.path.join(ROOT, "judge", "coverage", "packages.tsv")
# Packages with Layer A goldens today: whatever judge/extract/build.py wrote.
BUILT = {f.split(".")[0] for f in os.listdir(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "goldens"))
         if f.endswith(".jsonl")}
WAIVED = {"gis_tests": "contrib.gis waived for v1 (Stage 0 gate)"}


def layer_for(row):
    n = {k: int(row[k]) for k in ("pure", "template", "http", "db", "internal")}
    total = int(row["total"])
    if total == 0:
        return "none", "", "no test methods"
    if n["internal"] * 2 >= total:
        return "D", "", "internal-bound majority (mock/private state)"
    shares = {"A": n["pure"] + n["template"], "B": n["http"], "C": n["db"]}
    ranked = sorted(shares.items(), key=lambda kv: (-kv[1], kv[0]))
    primary = ranked[0][0]
    secondary = ",".join(k for k, v in ranked[1:] if v * 5 >= total)  # >= 20% share
    return primary, secondary, ""


def layer_a_coverage():
    """Per package: upstream tests run, and tests Layer A covers fully / partially."""
    cov = collections.defaultdict(collections.Counter)
    if not os.path.exists(LAYER_A):
        return cov
    with open(LAYER_A, encoding="utf-8") as f:
        for row in csv.DictReader(f, delimiter="\t"):
            pkg = row["test"].split(".", 1)[0]
            c = cov[pkg]
            c["run"] += 1
            kind = row["coverage"]
            c[kind] += 1
    return cov


def main():
    with open(CENSUS, encoding="utf-8") as f:
        census = {r["package"]: r for r in csv.DictReader(f, delimiter="\t")}
    cov = layer_a_coverage()
    rows, problems = [], []
    for pkg in sorted(census):
        r = census[pkg]
        if pkg in WAIVED:
            layer, secondary, note, status = "waived", "", WAIVED[pkg], "waived"
        else:
            layer, secondary, note = layer_for(r)
            status = "built (Layer A)" if pkg in BUILT else "planned"
        c = cov.get(pkg, collections.Counter())
        rows.append([pkg, r["total"], r["pure"], r["template"], r["http"], r["db"], r["internal"], layer,
                     secondary, status, c["run"], c["full-builtin"], c["full-fixture-library"],
                     c["full-environment"], c["partial"], note])
        if not layer:
            problems.append("no layer: " + pkg)
    # Every directory under tests/ that holds Python files must be in the table.
    for name in sorted(os.listdir(TESTS)):
        path = os.path.join(TESTS, name)
        if os.path.isdir(path) and any(fn.endswith(".py") for _, _, fns in os.walk(path) for fn in fns):
            if name not in census:
                problems.append("unassigned package: " + name)
    with open(OUT, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, delimiter="\t", lineterminator="\n")
        w.writerow(["package", "methods", "pure", "template", "http", "db", "internal", "layer", "secondary",
                    "status", "layer_a_tests_run", "layer_a_full_builtin", "layer_a_full_fixture",
                    "layer_a_full_environment", "layer_a_partial", "note"])
        w.writerows(rows)
    by_layer = collections.Counter(r[7] for r in rows)
    methods = collections.Counter()
    for r in rows:
        methods[r[7]] += int(r[1])
    print("packages:", len(rows), "by layer:", dict(sorted(by_layer.items())))
    print("methods by layer:", dict(sorted(methods.items())), "total:", sum(methods.values()))
    for p in problems:
        print("PROBLEM:", p)
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
