#!/usr/bin/env python3
"""omid-company/scripts/new_session_doc.py — create a short session note and index it.

Copies templates/handoff.md to history/sessions/YYYY-MM-DD-HHMM-<slug>.md with
date, project, branch, job and the stage switches filled in, appends a row to history/HISTORY.md
and prints the new path. Fill the doc right after creating it.
"""
import argparse
import datetime
import os
import subprocess
import sys

sys.dont_write_bytecode = True
import _co  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--title", required=True, help="short human title of the session/job")
    ap.add_argument("--slug", help="file slug (default: derived from the title)")
    ap.add_argument("--job", default="none", help="job dir this session belongs to (from new_job.py)")
    ap.add_argument("--project", help="repo whose history gets the doc (multi-repo workspaces); "
                    "default: nearest install above the cwd")
    ap.add_argument("--session", default=os.environ.get("CLAUDE_CODE_SESSION_ID", "-"), help="session id, if known")
    args = ap.parse_args()

    if args.project and not os.path.isdir(args.project):
        ap.error("--project: no such directory: %s" % args.project)
    hist, note = _co.history_dir(project=args.project)
    if note:
        print("new_session_doc: " + note, file=sys.stderr)
    now = datetime.datetime.now()
    cwd = _co.project_of(hist)
    try:
        branch = subprocess.run(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=cwd,
                                capture_output=True, text=True, timeout=5).stdout.strip()
    except Exception:
        branch = ""
    flags, _ = _co.get_stages(_co.session_id())
    stages = "%s (off: %s)" % (_co.format_stages(flags), ", ".join(s for s in _co.STAGES if not flags[s]) or "none")
    with open(os.path.join(_co.SKILL_DIR, "templates", "handoff.md"), encoding="utf-8") as fh:
        body = fh.read()
    for key, value in (("title", args.title), ("date", now.strftime("%Y-%m-%d %H:%M")),
                       ("cwd", cwd), ("branch", branch or "n/a"), ("job", args.job),
                       ("session", args.session), ("stages", stages)):
        body = body.replace("{{%s}}" % key, value)
    slug = _co.slugify(args.slug or args.title)
    path = os.path.join(hist, "sessions", "%s-%s.md" % (now.strftime("%Y-%m-%d-%H%M"), slug))
    n = 2
    while os.path.exists(path):
        path = os.path.join(hist, "sessions", "%s-%s-%d.md" % (now.strftime("%Y-%m-%d-%H%M"), slug, n))
        n += 1
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(body)
    _co.append_index(hist, args.session[:8], "note", args.title, path)
    print(path)


if __name__ == "__main__":
    main()
