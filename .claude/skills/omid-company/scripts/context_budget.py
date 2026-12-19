#!/usr/bin/env python3
"""omid-company/scripts/context_budget.py — context-budget guard (hook + CLI).

Hook mode (UserPromptSubmit, PostToolUse): reads the hook JSON on stdin, measures
the session's current context from the transcript and prints a short nudge once
the session crosses warn_at_tokens, or an urgent session-note instruction at
budget_tokens. Silent below the warn line and rate-limited above it. Also
applies the session mode: records "/co on|off|auto" and "/co stages ..." typed by the
user, prints one ON/OFF line per prompt in those modes (ON names the stage
switches), and stays silent when OFF. Always
exits 0 and prints nothing on internal errors.

CLI mode: context_budget.py --transcript PATH  -> "tokens / budget (pct%)".
Overrides: --budget/--warn, or env OMID_COMPANY_BUDGET_TOKENS / OMID_COMPANY_WARN_TOKENS.
"""
import argparse
import json
import os
import re
import sys

sys.dont_write_bytecode = True

TOGGLE = re.compile(r"^\s*/(?:co|omid-company)\s+(on|off|auto)\s*$", re.I)
STAGES_CMD = re.compile(r"^\s*/(?:co|omid-company)\s+stages(?:\s+(.*?))?\s*$", re.I)

OURS = re.compile(r"^\s*/(?:co|omid-company)(\s|$)", re.I)


def emit(event, text):
    if event == "PostToolUse":
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PostToolUse", "additionalContext": text}}))
    else:
        print(text)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--transcript", help="CLI mode: transcript JSONL to measure")
    ap.add_argument("--budget", type=int, help="override budget_tokens")
    ap.add_argument("--warn", type=int, help="override warn_at_tokens")
    args = ap.parse_args()

    import _co
    cfg = _co.load_config()
    budget = args.budget or int(os.environ.get("OMID_COMPANY_BUDGET_TOKENS") or cfg.get("budget_tokens") or 450000)
    warn = args.warn or int(os.environ.get("OMID_COMPANY_WARN_TOKENS") or cfg.get("warn_at_tokens") or int(budget * 0.85))
    warn = min(warn, budget)

    if args.transcript:
        tokens = _co.context_tokens(args.transcript)
        if tokens is None:
            print("no usage data in transcript")
            return 1
        level = "URGENT" if tokens >= budget else "WARN" if tokens >= warn else "ok"
        print("%d / %d tokens (%.0f%% of budget, warn at %d) %s" % (
            tokens, budget, 100.0 * tokens / budget, warn, level))
        return 0

    data = _co.read_stdin_json(sys.stdin)
    if not data or _co.deferred_to_project():
        return 0
    event = data.get("hook_event_name")
    sid = _co.session_id(data)
    out = []

    prompt = str(data.get("prompt") or "")
    if event == "UserPromptSubmit":
        toggle = TOGGLE.match(prompt)
        if toggle:
            _co.set_mode(sid, toggle.group(1).lower())
        stages_cmd = STAGES_CMD.match(prompt)
        if stages_cmd:  # same parser as mode.py stages; bad input is left for the skill to report
            try:
                flags, _ = _co.parse_stage_spec((stages_cmd.group(1) or "").split(), _co.get_stages(sid)[0])
                if stages_cmd.group(1):
                    _co.set_stages(sid, flags)
            except ValueError:
                pass
    mode = _co.get_mode(sid)
    if mode == "off":
        if event == "UserPromptSubmit" and not OURS.match(prompt):  # an explicit /co … still works
            print("[omid-company] OFF for this session — do not invoke the skill unless the user types /co on")
        return 0
    if mode == "on" and event == "UserPromptSubmit":
        flags, _ = _co.get_stages(sid)
        out.append("[omid-company] ON for this session — run this request through the omid-company "
                   "stages (invoke the skill if it is not loaded). Stages: %s." % _co.format_stages(flags))

    transcript = data.get("transcript_path")
    tokens = _co.context_tokens(transcript) if transcript and os.path.isfile(transcript) else None
    if tokens is not None:
        state = _co.load_state(sid)
        level = 2 if tokens >= budget else 1 if tokens >= warn else 0
        last_level, last_tokens = state.get("level", 0), state.get("tokens", 0)
        step = int(cfg.get("urgent_repeat_tokens") or 20000) if level == 2 else int(cfg.get("warn_repeat_tokens") or 30000)
        if level == 0:
            if last_level:  # compacted or cleared: re-arm
                state.update({"level": 0, "tokens": 0})
                _co.save_state(sid, state)
        elif level != last_level or not 0 <= tokens - last_tokens < step:
            state.update({"level": level, "tokens": tokens})
            _co.save_state(sid, state)
            k, bk = tokens // 1000, budget // 1000
            doc = 'python3 "%s" --title "<title>"' % os.path.join(_co.SKILL_DIR, "scripts", "new_session_doc.py")
            if level == 2:
                out.append(
                    "[omid-company] CONTEXT BUDGET REACHED: %dk >= %dk tokens. Stop starting new work. "
                    "1) Run %s and fill the doc (stage, state, decisions, next steps). "
                    "2) Tell the user in one line: \"Handoff written: <path>. Please type /compact.\" "
                    "Do nothing else until compaction." % (k, bk, doc))
            else:
                out.append(
                    "[omid-company] Context %dk of %dk budget. Finish the current step, delegate remaining "
                    "reads to workers, and write the session note before %dk (%s)." % (k, bk, bk, doc))
    if out:
        emit(event, " ".join(out))
    return 0


if __name__ == "__main__":
    CLI = any(a.startswith("--transcript") or a in ("-h", "--help") for a in sys.argv[1:])
    try:
        code = main()
    except SystemExit as exc:  # argparse; a hook must never exit 2 (= block)
        code = exc.code if CLI else 0
    except Exception:
        code = 1 if CLI else 0
    sys.exit(code or 0)
