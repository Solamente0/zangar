#!/usr/bin/env python3
# migration/scripts/diff_review.py — diff a skeptic reviewer's independent edge rows against the depmap (kit prompt 01)
"""Usage: python3 -B migration/scripts/diff_review.py REVIEW.tsv SAMPLE.txt [--depmap migration/depmap]

REVIEW.tsv: header from/to/kind/line/evidence, then optionally a `# strings` section
(from/literal/line). SAMPLE.txt: the reviewer's file list. Prints, for files in the sample only:
  MISSED    rows the reviewer found that the map lacks (same from, to, kind)
  INVENTED  map rows for a sample file that the reviewer did not find
  KIND/LINE rows on both sides that differ only in kind or first line
  STRINGS   string references, missed / invented, the same way
Every discrepancy still has to be checked against the source line before it counts.
"""
import csv
import sys


def read_review(path):
    edges, strings, section = {}, set(), "edges"
    with open(path, encoding="utf-8") as f:
        for raw in f:
            line = raw.rstrip("\n")
            if not line.strip():
                continue
            if line.startswith("# strings"):
                section = "strings"
                continue
            if line.startswith("#"):
                continue
            cols = line.split("\t")
            if cols[0] == "from":
                continue
            if section == "edges" and len(cols) >= 4:
                edges[(cols[0], cols[1], cols[2])] = cols[3]
            elif section == "strings" and len(cols) >= 2:
                strings.add((cols[0], cols[1]))
    return edges, strings


def main():
    args = sys.argv[1:]
    depmap = args[args.index("--depmap") + 1] if "--depmap" in args else "migration/depmap"
    review, sample = args[0], args[1]
    files = {l.strip() for l in open(sample, encoding="utf-8") if l.strip()}
    got, got_strings = read_review(review)
    with open("%s/edges.tsv" % depmap, encoding="utf-8") as f:
        mine = {(r["from"], r["to"], r["kind"]): r["line"] for r in csv.DictReader(f, delimiter="\t")
                if r["from"] in files}
    with open("%s/strings.tsv" % depmap, encoding="utf-8") as f:
        mine_strings = {(r["from"], r["literal"]) for r in csv.DictReader(f, delimiter="\t") if r["from"] in files}
    got = {k: v for k, v in got.items() if k[0] in files}
    pairs = lambda d: {(a, b) for a, b, _ in d}  # noqa: E731
    n = 0
    for k in sorted(set(got) - set(mine)):
        if (k[0], k[1]) in pairs(mine):
            print("KIND      %s -> %s  reviewer %s line %s; map %s" % (k[0], k[1], k[2], got[k],
                  [(kk[2], v) for kk, v in mine.items() if kk[:2] == k[:2]]))
        else:
            print("MISSED    %s -> %s  %s line %s" % (k[0], k[1], k[2], got[k]))
        n += 1
    for k in sorted(set(mine) - set(got)):
        if (k[0], k[1]) not in pairs(got):
            print("INVENTED  %s -> %s  %s line %s" % (k[0], k[1], k[2], mine[k]))
            n += 1
    for k in sorted(set(mine) & set(got)):
        if mine[k] != got[k]:
            print("LINE      %s -> %s  %s reviewer %s map %s" % (k[0], k[1], k[2], got[k], mine[k]))
            n += 1
    for k in sorted(got_strings - mine_strings):
        print("STR-MISSED   %s  %s" % k)
        n += 1
    for k in sorted(mine_strings - got_strings):
        print("STR-INVENTED %s  %s" % k)
        n += 1
    print("files %d  reviewer rows %d  map rows %d  discrepancies %d" % (len(files), len(got), len(mine), n))


if __name__ == "__main__":
    main()
