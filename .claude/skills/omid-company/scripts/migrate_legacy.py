#!/usr/bin/env python3
"""omid-company/scripts/migrate_legacy.py — move a v1.0 "company" history into omid-company.

Moves sessions/* and jobs/* from OLD to NEW (never overwriting) and appends the
HISTORY.md rows NEW does not have yet. Used by install.sh before it deletes the
legacy skill dir. Prints one summary line.
"""
import argparse
import os
import shutil
import sys

sys.dont_write_bytecode = True
import _co  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("old", help="legacy history dir (…/skills/company/history)")
    ap.add_argument("new", help="new history dir (…/skills/omid-company/history)")
    args = ap.parse_args()
    if not os.path.isdir(args.old):
        print("migrate_legacy: nothing to migrate")
        return
    os.makedirs(os.path.join(args.new, "sessions"), exist_ok=True)
    moved = 0
    for sub in ("sessions", "jobs"):
        src = os.path.join(args.old, sub)
        if not os.path.isdir(src):
            continue
        os.makedirs(os.path.join(args.new, sub), exist_ok=True)
        for name in sorted(os.listdir(src)):
            dst = os.path.join(args.new, sub, name)
            if name == ".gitkeep" or os.path.exists(dst):
                continue
            shutil.move(os.path.join(src, name), dst)
            moved += 1
    index = os.path.join(args.new, "HISTORY.md")
    if not os.path.exists(index):
        with open(index, "w", encoding="utf-8") as fh:
            fh.write(_co.INDEX_HEAD)
    with open(index, encoding="utf-8") as fh:
        have = set(fh.read().splitlines())
    rows = []
    try:
        with open(os.path.join(args.old, "HISTORY.md"), encoding="utf-8") as fh:
            rows = [ln for ln in fh.read().splitlines()
                    if ln.startswith("| ") and not ln.startswith(("| date", "|---")) and ln not in have]
    except OSError:
        pass
    if rows:
        with open(index, "a", encoding="utf-8") as fh:
            fh.write("\n".join(rows) + "\n")
    print("migrate_legacy: moved %d item(s), %d index row(s) into %s" % (moved, len(rows), args.new))


if __name__ == "__main__":
    main()
