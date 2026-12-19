#!/usr/bin/env python3
"""omid-company/scripts/install_settings.py — idempotent merge of company hooks/env into a settings.json.

Adds (or with --remove, deletes) the four company hooks and the
CLAUDE_AUTOCOMPACT_PCT_OVERRIDE env value. Every foreign key and hook is left
untouched; our hooks are recognised by "skills/omid-company/scripts/" in the
command (legacy "/skills/company/scripts/" entries are removed too).
Invalid JSON aborts without writing. Use --dry-run to preview.
"""
import argparse
import copy
import json
import os
import sys

MARKS = ("skills/omid-company/scripts/", "/skills/company/scripts/")  # current, legacy (v1.0)
ENV_KEY = "CLAUDE_AUTOCOMPACT_PCT_OVERRIDE"
HOOKS = (  # event, matcher, script, timeout (s)
    ("UserPromptSubmit", None, "context_budget.py", 10),
    ("PostToolUse", None, "context_budget.py", 10),
    ("PreCompact", None, "precompact_snapshot.py", 20),
    ("SessionStart", "resume|compact", "session_resume.py", 10),
)


def is_ours(entry):
    return isinstance(entry, dict) and any(
        any(m in str(h.get("command", "")) for m in MARKS) for h in entry.get("hooks", []) if isinstance(h, dict))


def strip(settings, prune):
    """Drop our hook entries; with prune, also drop containers left empty."""
    hooks = settings.get("hooks")
    if not isinstance(hooks, dict):
        return
    for event in list(hooks):
        if isinstance(hooks[event], list):
            hooks[event] = [e for e in hooks[event] if not is_ours(e)]
            if prune and not hooks[event]:
                del hooks[event]
    if prune and not hooks:
        del settings["hooks"]


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--settings", required=True, help="path of the settings.json to edit")
    ap.add_argument("--scripts-prefix", help='literal scripts dir used in hook commands, e.g. '
                    '"$HOME/.claude/skills/omid-company/scripts" (required unless --remove)')
    ap.add_argument("--autocompact-pct", type=int, default=50, help="auto-compact percent (default 50)")
    ap.add_argument("--remove", action="store_true", help="remove company hooks (and our env value)")
    ap.add_argument("--keep-env", action="store_true", help="never touch the env block")
    ap.add_argument("--dry-run", action="store_true", help="print the result instead of writing")
    args = ap.parse_args()
    if not args.remove and not args.scripts_prefix:
        ap.error("--scripts-prefix is required unless --remove")

    original = None
    if os.path.exists(args.settings):
        try:
            with open(args.settings, encoding="utf-8") as fh:
                text = fh.read()
            original = json.loads(text) if text.strip() else {}
        except ValueError as exc:
            sys.exit("install_settings: %s is not valid JSON (%s); nothing written" % (args.settings, exc))
        if not isinstance(original, dict):
            sys.exit("install_settings: %s is not a JSON object; nothing written" % args.settings)
    settings = copy.deepcopy(original) if original is not None else {}

    strip(settings, prune=args.remove)
    env = settings.get("env")
    if args.remove:
        if not args.keep_env and isinstance(env, dict) and str(env.get(ENV_KEY)) == str(args.autocompact_pct):
            del env[ENV_KEY]
            if not env:
                del settings["env"]
    else:
        hooks = settings.setdefault("hooks", {})
        for event, matcher, script, timeout in HOOKS:
            entry = {"matcher": matcher} if matcher else {}
            entry["hooks"] = [{"type": "command", "timeout": timeout,
                               "command": 'python3 "%s/%s" 2>/dev/null || true' % (args.scripts_prefix.rstrip("/"), script)}]
            hooks.setdefault(event, []).append(entry)
        if not args.keep_env:
            env = settings.setdefault("env", {})
            try:
                current = int(str(env.get(ENV_KEY, "")).strip())
            except ValueError:
                current = None
            if current is None or current > args.autocompact_pct:
                env[ENV_KEY] = str(args.autocompact_pct)

    changed = settings != original and not (original is None and not settings)
    rendered = json.dumps(settings, indent=2, ensure_ascii=False) + "\n"
    if args.dry_run:
        sys.stdout.write(rendered)
        print("install_settings: dry run, %s" % ("would change" if changed else "no change"), file=sys.stderr)
        return
    if changed:
        os.makedirs(os.path.dirname(os.path.abspath(args.settings)), exist_ok=True)
        tmp = args.settings + ".co-tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(rendered)
        os.replace(tmp, args.settings)
    print("install_settings: %s %s" % (args.settings, "updated" if changed else "unchanged"))


if __name__ == "__main__":
    main()
