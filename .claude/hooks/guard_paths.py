#!/usr/bin/env python3
""".claude/hooks/guard_paths.py — PreToolUse guard: block writes to reference/ and judge/.

The Django reference checkout is the specification and the judge is the referee;
agents must never edit either (docs/zangar-guide.md §3, §7.3).

- reference/ is always blocked.
- judge/ is writable only while it is being built (Stage 0b). Once the human signs off
  the judge, judge/SEALED is committed and from then on judge/ is blocked. The seal
  counts if the file exists on disk OR in the committed HEAD, so deleting it from the
  working tree does not unseal anything. Changing a sealed judge is a human action.

Edit/Write/NotebookEdit are checked by file path. Bash commands are parsed for write
targets (redirects, rm/mv/cp destination, sed -i, git checkout/restore/...); it is a
guardrail against accidents, not a sandbox.
Exit 2 blocks the tool call and shows stderr to Claude.
"""
import json
import os
import re
import shlex
import sys

import subprocess

HEREDOC = re.compile(r"<<-?\s*(['\"]?)(\w+)\1[^\n]*\n.*?\n\s*\2[ \t]*(?=\n|$)", re.S)
WRITERS = {"rm", "mv", "touch", "mkdir", "rmdir", "chmod", "chown", "truncate", "tee", "unlink", "patch", "ln"}
COPIERS = {"cp", "install", "rsync"}  # only the destination (last argument) is written
GIT_WRITES = {"checkout", "restore", "apply", "am", "rm", "mv", "clean", "reset", "stash", "switch", "commit"}


def bash_write_targets(cmd):
    """Paths a shell command would write, by simple parsing (heredoc bodies and quoted text are not paths)."""
    cmd = HEREDOC.sub(lambda m: m.group(0).split("\n", 1)[0], cmd)
    try:
        lex = shlex.shlex(cmd, posix=True, punctuation_chars=";&|<>()")
        lex.whitespace_split = True
        tokens = list(lex)
    except ValueError:
        tokens = cmd.split()
    commands = [[]]
    for tok in tokens:
        if tok and set(tok) <= set(";&|()"):
            commands.append([])
        else:
            commands[-1].append(tok)
    for words in commands:
        for i, tok in enumerate(words[:-1]):
            if tok in (">", ">>"):
                yield words[i + 1]
        args = [t for t in words if t not in (">", ">>", "<") and not t.startswith("-")]
        if not args:
            continue
        prog = os.path.basename(args[0])
        if prog in WRITERS:
            yield from args[1:]
        elif prog in COPIERS and len(args) > 2:
            yield args[-1]
        elif prog in ("sed", "perl") and any(re.match(r"-[a-zA-Z]*i|--in-place", t) for t in words[1:]):
            yield from args[1:]
        elif prog == "git" and GIT_WRITES.intersection(args[1:]):
            if "-C" in words and words.index("-C") + 1 < len(words):
                yield words[words.index("-C") + 1]
            yield from args[1:]


def project_root():
    return os.path.realpath(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())


def judge_sealed(root):
    if os.path.exists(os.path.join(root, "judge", "SEALED")):
        return True
    try:
        r = subprocess.run(["git", "-C", root, "cat-file", "-e", "HEAD:judge/SEALED"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
        return r.returncode == 0
    except Exception:
        return True  # cannot tell: fail closed


def protected_names(root):
    return ["reference", "judge"] if judge_sealed(root) else ["reference"]


def protected_hit(path, root):
    full = os.path.realpath(path if os.path.isabs(path) else os.path.join(root, path))
    for name in protected_names(root):
        base = os.path.join(root, name)
        if full == base or full.startswith(base + os.sep):
            return name
    return None


def block(name, what):
    extra = "" if name == "reference" else (
        " The judge is sealed (judge/SEALED); only the human changes a sealed judge.")
    sys.stderr.write(
        "Blocked by .claude/hooks/guard_paths.py: %s is under %s/ (read-only for agents).%s "
        "If a judge test looks wrong, write the reason in migration/judge-disputes.md and stop.\n"
        % (what, name, extra))
    sys.exit(2)


def main():
    try:
        data = json.load(sys.stdin)
    except Exception:
        return
    tool = data.get("tool_name", "")
    args = data.get("tool_input") or {}
    root = project_root()
    if tool in ("Edit", "Write", "NotebookEdit", "MultiEdit"):
        path = args.get("file_path") or args.get("notebook_path") or ""
        name = protected_hit(path, root) if path else None
        if name:
            block(name, path)
    elif tool == "Bash":
        for target in bash_write_targets(args.get("command") or ""):
            name = protected_hit(target, root)
            if name:
                block(name, "the shell command writes " + target + ", which")


if __name__ == "__main__":
    main()
