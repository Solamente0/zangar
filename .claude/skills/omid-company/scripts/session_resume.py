#!/usr/bin/env python3
"""omid-company/scripts/session_resume.py — SessionStart hook (compact|resume): resume pointer.

Prints at most 15 lines: the latest session note and snapshot docs for this project
and the resume routine. Prints nothing when there is no history for the
project, and nothing in mode off. Searches every history location
(all repos of a multi-repo workspace). Always exits 0 and prints nothing on internal errors.
"""
import argparse
import os
import sys

sys.dont_write_bytecode = True


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--cwd", help="project dir (default: hook stdin cwd, else current dir)")
    args = ap.parse_args()

    import _co
    data = _co.read_stdin_json(sys.stdin)
    if _co.deferred_to_project() or _co.get_mode(_co.session_id(data)) == "off":
        return
    cwd = args.cwd or data.get("cwd") or os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
    docs = []
    for hist in _co.history_dirs(hook_cwd=cwd):
        sessions = os.path.join(hist, "sessions")
        if os.path.isdir(sessions):
            names = sorted((n for n in os.listdir(sessions) if n.endswith(".md")), reverse=True)[:40]
            docs += [os.path.join(sessions, n) for n in names]
    docs = sorted((p for p in docs if _co.doc_belongs(p, cwd)), key=os.path.basename, reverse=True)
    handoff = next((p for p in docs if "-snapshot-" not in os.path.basename(p)), None)
    snapshot = next((p for p in docs if "-snapshot-" in os.path.basename(p)), None)
    if not handoff and not snapshot:
        return
    out = ["[omid-company] Resume routine (run before any other work):"]
    if handoff:
        out.append("1. Read the latest session note: %s" % handoff)
        if snapshot:
            out.append("   Mechanical snapshot (git state, last prompts): %s" % snapshot)
    else:
        out.append("1. No session note; read the mechanical snapshot: %s" % snapshot)
    out += [
        "2. Team job: open the job dir named there; read tasks.json and plan.md. Files win over memory.",
        "3. Verify basics: git status/branch match the note; rerun the last verification command.",
        "4. Stages in effect: %s. Print one stage line with the recorded stage, then continue from 'Next steps'."
        % _co.format_stages(_co.get_stages(_co.session_id(data))[0]),
        "Index of all session docs: %s" % os.path.join(os.path.dirname(os.path.dirname(handoff or snapshot)), "HISTORY.md"),
    ]
    print("\n".join(out[:15]))


if __name__ == "__main__":
    HELP = any(a in ("-h", "--help") for a in sys.argv[1:])
    try:
        main()
    except SystemExit as exc:
        sys.exit(exc.code if HELP else 0)
    except Exception:
        pass
    sys.exit(0)
