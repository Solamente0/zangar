#!/usr/bin/env python3
"""omid-company/scripts/new_job.py — create a team-job dir (plan, light tasks.json) and index it.

Only for team jobs (lead + workers); solo jobs keep the plan in chat. Creates
history/jobs/YYYY-MM-DD-<slug>/ from templates/ (plan.md, tasks.json, plus empty
briefs/ and results/), appends a row to history/HISTORY.md and prints the job dir.
Existing files are never overwritten.
"""
import argparse
import datetime
import os
import sys

sys.dont_write_bytecode = True
import _co  # noqa: E402

FILES = (("plan.md", "plan.md"), ("tasks.json", "tasks.json"))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--title", required=True, help="short human title of the job")
    ap.add_argument("--slug", help="dir slug (default: derived from the title)")
    ap.add_argument("--project", help="repo whose history gets the job dir (multi-repo workspaces); "
                    "default: nearest install above the cwd")
    args = ap.parse_args()

    if args.project and not os.path.isdir(args.project):
        ap.error("--project: no such directory: %s" % args.project)
    hist, note = _co.history_dir(project=args.project)
    if note:
        print("new_job: " + note, file=sys.stderr)
    now = datetime.datetime.now()
    job = os.path.join(hist, "jobs", "%s-%s" % (now.strftime("%Y-%m-%d"), _co.slugify(args.slug or args.title, "job")))
    fresh = not os.path.isdir(job)
    for sub in ("briefs", "results"):
        os.makedirs(os.path.join(job, sub), exist_ok=True)
    for src, dst in FILES:
        target = os.path.join(job, dst)
        if os.path.exists(target):
            continue
        with open(os.path.join(_co.SKILL_DIR, "templates", src), encoding="utf-8") as fh:
            body = fh.read()
        for key, value in (("title", args.title), ("date", now.strftime("%Y-%m-%d"))):
            body = body.replace("{{%s}}" % key, value)
        with open(target, "w", encoding="utf-8") as fh:
            fh.write(body)
    if fresh:
        _co.append_index(hist, "-", "job", "[team] %s" % args.title, job)
    print(job)


if __name__ == "__main__":
    main()
