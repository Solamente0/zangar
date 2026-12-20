#!/usr/bin/env python3
# migration/scripts/milestones.py — assign each Django file to a milestone (guide §6) and write per-milestone manifests and forward-edge lists
"""Usage (repo root, after depmap_django.py):
  python3 -B migration/scripts/milestones.py --depmap migration/depmap --out migration

Writes:
  depmap/milestones.tsv        file, milestone, status (todo | waived | deferred), crate, target
  manifest.M<n>.tsv            the kit's manifest format (source, target) for one milestone, in
                               order.txt's dependency order; waived and deferred files left out
  depmap/forward-edges.tsv     every import edge from a file to a file of a LATER milestone
                               (these get forward stubs, RULEBOOK §4)
Deterministic: rules are the ordered prefix table below; the first match wins.
"""
import argparse
import collections
import csv

# (path prefix or exact path, milestone, status). First match wins; order matters.
RULES = [
    ("django/contrib/gis/", "M11", "waived"),                 # owner decision, 2026-12-19
    ("django/db/backends/oracle/", "M6", "deferred"),         # decided again at the M6 gate
    ("django/db/backends/postgresql/", "M6", "todo"),
    ("django/db/backends/mysql/", "M6", "todo"),
    ("django/core/management/commands/inspectdb.py", "M6", "todo"),
    ("django/core/management/commands/runserver.py", "M2", "todo"),
    ("django/core/management/commands/makemigrations.py", "M5", "todo"),
    ("django/core/management/commands/migrate.py", "M5", "todo"),
    ("django/core/management/commands/optimizemigration.py", "M5", "todo"),
    ("django/core/management/commands/showmigrations.py", "M5", "todo"),
    ("django/core/management/commands/sqlmigrate.py", "M5", "todo"),
    ("django/core/management/commands/squashmigrations.py", "M5", "todo"),
    ("django/core/management/commands/check.py", "M1", "todo"),
    ("django/core/management/", "M8", "todo"),
    ("django/core/exceptions.py", "M1", "todo"),
    ("django/core/signing.py", "M1", "todo"),
    ("django/core/validators.py", "M1", "todo"),
    ("django/core/checks/", "M1", "todo"),
    ("django/core/signals.py", "M1", "todo"),
    ("django/core/__init__.py", "M1", "todo"),
    ("django/core/handlers/", "M2", "todo"),
    ("django/core/servers/", "M2", "todo"),
    ("django/core/wsgi.py", "M2", "todo"),
    ("django/core/asgi.py", "M2", "todo"),
    ("django/core/", "M7", "todo"),                           # cache, files, mail, serializers, paginator
    ("django/utils/", "M1", "todo"),
    ("django/conf/", "M1", "todo"),
    ("django/apps/", "M1", "todo"),
    ("django/dispatch/", "M1", "todo"),
    ("django/__init__.py", "M1", "todo"),
    ("django/http/", "M2", "todo"),
    ("django/urls/", "M2", "todo"),
    ("django/middleware/", "M2", "todo"),
    ("django/views/generic/", "M8", "todo"),
    ("django/views/", "M2", "todo"),
    ("django/template/", "M3", "todo"),
    ("django/templatetags/", "M3", "todo"),
    ("django/forms/", "M3", "todo"),
    ("django/db/migrations/", "M5", "todo"),
    ("django/db/", "M4", "todo"),
    ("django/tasks/", "M7", "todo"),
    ("django/test/", "M8", "todo"),
    ("django/shortcuts.py", "M8", "todo"),
    ("django/__main__.py", "M8", "todo"),
    ("django/contrib/admin/", "M9", "todo"),
    ("django/contrib/admindocs/", "M9", "todo"),
    ("django/contrib/contenttypes/", "M7", "todo"),
    ("django/contrib/auth/", "M7", "todo"),
    ("django/contrib/sessions/", "M7", "todo"),
    ("django/contrib/messages/", "M7", "todo"),
    ("django/contrib/staticfiles/", "M7", "todo"),
    ("django/contrib/", "M10", "todo"),                       # sites, flatpages, redirects, sitemaps, syndication, humanize, postgres
]


def milestone(path):
    for prefix, m, status in RULES:
        if path == prefix or (prefix.endswith("/") and path.startswith(prefix)):
            return m, status
    raise SystemExit("no milestone for %s" % path)


def mnum(m):
    return int(m[1:])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--depmap", default="migration/depmap")
    ap.add_argument("--out", default="migration")
    a = ap.parse_args()
    with open("%s/crates.tsv" % a.depmap, encoding="utf-8") as f:
        crates = {r["file"]: r for r in csv.DictReader(f, delimiter="\t")}
    ms = {p: milestone(p) for p in crates}
    with open("%s/milestones.tsv" % a.depmap, "w", encoding="utf-8") as f:
        f.write("file\tmilestone\tstatus\tcrate\ttarget\n")
        for p in sorted(crates):
            f.write("%s\t%s\t%s\t%s\t%s\n" % (p, ms[p][0], ms[p][1], crates[p]["crate"], crates[p]["target"]))
    order = []
    with open("%s/order.txt" % a.depmap, encoding="utf-8") as f:
        for line in f:
            if line.strip() and not line.startswith("#"):
                order.extend(x for x in line.rstrip("\n").split("\t") if x)
    per = collections.defaultdict(list)
    for p in order:
        m, status = ms[p]
        if status == "todo":
            per[m].append(p)
    for m in sorted(per, key=mnum):
        with open("%s/manifest.%s.tsv" % (a.out, m), "w", encoding="utf-8") as f:
            f.write("source\ttarget\n")
            for p in per[m]:
                f.write("%s\t%s\n" % (p, crates[p]["target"]))
    fwd = []
    with open("%s/edges.tsv" % a.depmap, encoding="utf-8") as f:
        for r in csv.DictReader(f, delimiter="\t"):
            fa, fb = ms[r["from"]][0], ms[r["to"]][0]
            if mnum(fb) > mnum(fa):
                fwd.append((r["from"], fa, r["to"], fb, r["kind"], r["line"]))
    with open("%s/forward-edges.tsv" % a.depmap, "w", encoding="utf-8") as f:
        f.write("from\tfrom_milestone\tto\tto_milestone\tkind\tline\n")
        for row in sorted(fwd):
            f.write("\t".join(row) + "\n")
    count = collections.Counter(m for m, _ in ms.values())
    status = collections.Counter(s for _, s in ms.values())
    print("files per milestone:", " ".join("%s=%d" % (m, count[m]) for m in sorted(count, key=mnum)))
    print("status:", dict(sorted(status.items())))
    print("manifest units per milestone:", " ".join("%s=%d" % (m, len(per[m])) for m in sorted(per, key=mnum)))
    fk = collections.Counter((r[1], r[4]) for r in fwd)
    print("forward edges:", len(fwd), " ".join("%s/%s=%d" % (m, k, n) for (m, k), n in sorted(fk.items(), key=lambda x: (mnum(x[0][0]), x[0][1]))))


if __name__ == "__main__":
    main()
