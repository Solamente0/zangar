#!/usr/bin/env python3
""".claude/hooks/guard_paths.py — PreToolUse guard: block writes to reference/ and judge/.

The Django reference checkout is the specification and the judge is the referee;
agents must never edit either (docs/zangar-guide.md §3, §7.3).

- reference/ is always blocked.
- judge/ is writable while it is being built. Sealing is by a list: judge/SEALED holds
  one path or glob per line (relative to the repository root, e.g. judge/codec.py,
  judge/goldens/*.jsonl, judge/drivers/; '#' starts a comment). Listed paths, and
  judge/SEALED itself, are blocked; the rest of judge/ stays writable so later layers
  can be built. A SEALED file with no entries, or one that cannot be read, seals all
  of judge/ (fail closed). Entries from the file on disk AND from the committed HEAD
  both count, so deleting or editing the working copy unseals nothing. Changing a
  sealed path is a human action.

Edit/Write/NotebookEdit are checked by file path. Bash commands are parsed for write
targets (redirects, rm/mv/cp destination, sed -i, git checkout/restore/...); it is a
guardrail against accidents, not a sandbox.
Exit 2 blocks the tool call and shows stderr to Claude.
"""
import fnmatch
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


def _sealed_entries(text):
    out = []
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if line:
            out.append(line.lstrip("./") if line.startswith("./") else line)
    return out


def sealed_entries(root):
    """None = judge not sealed; [] never returned (no entries means everything)."""
    found, entries = False, []
    disk = os.path.join(root, "judge", "SEALED")
    if os.path.exists(disk):
        found = True
        try:
            with open(disk, encoding="utf-8") as f:
                e = _sealed_entries(f.read())
            entries += e or ["judge/"]
        except Exception:
            entries.append("judge/")
    try:
        r = subprocess.run(["git", "-C", root, "show", "HEAD:judge/SEALED"],
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=5)
        if r.returncode == 0:
            found = True
            entries += _sealed_entries(r.stdout.decode("utf-8", "replace")) or ["judge/"]
    except Exception:
        found = True
        entries.append("judge/")  # cannot tell: fail closed
    if not found:
        return None
    return entries + ["judge/SEALED"]


def _literal_prefix(entry):
    m = re.search(r"[*?\[]", entry)
    return (entry[:m.start()] if m else entry).rstrip("/")


def _sealed_hit(rel, entries):
    for entry in entries:
        if entry.endswith("/"):
            base = entry.rstrip("/")
            if rel == base or rel.startswith(base + "/") or base.startswith(rel + "/"):
                return True
        elif fnmatch.fnmatchcase(rel, entry):
            return True
        else:
            prefix = _literal_prefix(entry)
            if prefix and (prefix == rel or prefix.startswith(rel + "/")):
                return True  # rel is the entry itself or a directory above it
    return False


def protected_hit(path, root):
    full = os.path.realpath(path if os.path.isabs(path) else os.path.join(root, path))
    ref = os.path.join(root, "reference")
    if full == ref or full.startswith(ref + os.sep):
        return "reference"
    if not full.startswith(root + os.sep):
        return None
    rel = os.path.relpath(full, root).replace(os.sep, "/")
    if rel == "judge" or rel.startswith("judge/"):
        entries = sealed_entries(root)
        if entries is not None and _sealed_hit(rel, entries):
            return "judge"
    return None


def block(name, what):
    extra = "" if name == "reference" else (
        " This judge path is sealed (listed in judge/SEALED); only the human changes a sealed path.")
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
