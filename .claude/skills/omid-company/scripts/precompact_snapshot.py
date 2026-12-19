#!/usr/bin/env python3
"""omid-company/scripts/precompact_snapshot.py — PreCompact hook: mechanical session snapshot.

Writes history/sessions/<date>-snapshot-<session>.md (trigger, cwd, git state,
last user prompts, stage switches, session notes written this session), appends a row to
history/HISTORY.md and prints short instructions for the compaction summarizer.
This is the guaranteed "doc before compaction". Silent in mode off. Never blocks: always exits 0
and prints nothing on internal errors.
"""
import argparse
import datetime
import json
import os
import re
import subprocess
import sys

sys.dont_write_bytecode = True


def git(cwd, *cmd):
    try:
        out = subprocess.run(("git",) + cmd, cwd=cwd, capture_output=True, text=True, timeout=5)
        return out.stdout.strip() if out.returncode == 0 else ""
    except Exception:
        return ""


def user_prompts(_co, transcript, count, width):
    """Last `count` human prompts (newest first), each truncated to `width` chars."""
    found = []
    for raw in _co.lines_reversed(transcript, max_bytes=16 * 1024 * 1024):
        if b'"user"' not in raw or b'"tool_result"' in raw[:400]:
            continue
        try:
            entry = json.loads(raw)
        except Exception:
            continue
        if entry.get("type") != "user" or entry.get("isSidechain") or entry.get("isMeta") \
                or entry.get("isCompactSummary"):
            continue
        content = (entry.get("message") or {}).get("content")
        if isinstance(content, list):
            if any(isinstance(b, dict) and b.get("type") == "tool_result" for b in content):
                continue
            content = " ".join(b.get("text", "") for b in content
                               if isinstance(b, dict) and b.get("type") == "text")
        if not isinstance(content, str):
            continue
        text = " ".join(re.sub(r"<([a-z-]+)[^>]*>.*?</\1>", " ", content, flags=re.S).split())
        if not text or text.startswith(("[", "This session is being continued from")):
            continue
        found.append(text[:width] + ("…" if len(text) > width else ""))
        if len(found) >= count:
            break
    return found


def session_start(transcript):
    """Timestamp of the first transcript entry (epoch seconds), else 12h ago."""
    try:
        with open(transcript, "rb") as fh:
            head = fh.read(65536).decode("utf-8", "replace")
        stamp = re.search(r'"timestamp":"([^"]+)"', head).group(1)
        return datetime.datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp()
    except Exception:
        return datetime.datetime.now().timestamp() - 12 * 3600


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--prompts", type=int, default=5, help="user prompts to keep (default 5)")
    ap.add_argument("--width", type=int, default=300, help="max chars per prompt (default 300)")
    args = ap.parse_args()

    import _co
    data = _co.read_stdin_json(sys.stdin)
    if not data or _co.deferred_to_project() or _co.get_mode(_co.session_id(data)) == "off":
        return
    hist, note = _co.history_dir(hook_cwd=data.get("cwd"))
    sessions = os.path.join(hist, "sessions")
    now = datetime.datetime.now()
    sid = _co.session_id(data) or "nosession"
    cwd = data.get("cwd") or os.getcwd()
    transcript = data.get("transcript_path") or ""
    have_tx = os.path.isfile(transcript)
    trigger = data.get("trigger") or data.get("matcher") or "unknown"

    since = session_start(transcript) if have_tx else now.timestamp() - 12 * 3600
    handoffs = []
    for other in _co.history_dirs(hook_cwd=cwd):  # every repo of a multi-repo workspace
        folder = os.path.join(other, "sessions")
        if os.path.isdir(folder):
            handoffs += [os.path.join(folder, n) for n in os.listdir(folder)
                         if n.endswith(".md") and "-snapshot-" not in n
                         and os.path.getmtime(os.path.join(folder, n)) >= since - 60
                         and _co.doc_belongs(os.path.join(folder, n), cwd)]
    handoffs.sort(key=os.path.getmtime)

    stage_flags, _ = _co.get_stages(_co.session_id(data))
    lines = [
        "<!-- omid-company/history/sessions — mechanical pre-compaction snapshot (written by precompact_snapshot.py) -->",
        "# Snapshot %s" % now.strftime("%Y-%m-%d %H:%M"),
        "",
        "- Session: %s" % sid,
        "- Trigger: %s" % trigger,
        "- Project: %s" % cwd,
    ]
    if have_tx:
        tokens = _co.context_tokens(transcript)
        if tokens:
            lines.append("- Context at compaction: ~%dk tokens" % (tokens // 1000))
        lines.append("- Transcript: %s" % transcript)
    lines += ["- Stages: %s" % _co.format_stages(stage_flags),
              "- Session notes this session: %s" % (", ".join(handoffs) or "none (snapshot only)"), ""]

    branch = git(cwd, "rev-parse", "--abbrev-ref", "HEAD")
    if branch:
        status = git(cwd, "status", "--short").splitlines()
        lines += ["## Git", "", "- Branch: %s" % branch, "- Dirty files: %d" % len(status), "", "```"]
        lines += status[:25] + (["… +%d more" % (len(status) - 25)] if len(status) > 25 else [])
        lines += ["```", "", "Last commits:", "", "```", git(cwd, "log", "-5", "--oneline"), "```", ""]
    if have_tx:
        prompts = user_prompts(_co, transcript, args.prompts, args.width)
        if prompts:
            lines += ["## Last user prompts (newest first)", ""]
            lines += ["%d. %s" % (i, p) for i, p in enumerate(prompts, 1)] + [""]

    path = os.path.join(sessions, "%s-snapshot-%s.md" % (now.strftime("%Y-%m-%d-%H%M%S"), sid[:8]))
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))
    _co.append_index(hist, sid[:8], "snapshot", "pre-compact (%s) %s" % (trigger, os.path.basename(cwd)), path)

    off = ", ".join(st for st in _co.STAGES if not stage_flags[st]) or "none"
    print("[omid-company] Preserve verbatim in the summary: (1) current stage, solo or team, and the job dir; "
          "(2) which stages are switched off (%s); (3) team jobs: tasks.json state, ids passing vs pending; "
          "(4) open decisions and pending approvals; (5) these paths: snapshot %s; note %s. After compaction "
          "the resume routine reads those files; do not restate their content."
          % (off, path, handoffs[-1] if handoffs else "none") + (" Note: " + note if note else ""))

if __name__ == "__main__":
    HELP = any(a in ("-h", "--help") for a in sys.argv[1:])
    try:
        main()
    except SystemExit as exc:
        sys.exit(exc.code if HELP else 0)
    except Exception:
        pass
    sys.exit(0)
