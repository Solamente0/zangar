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

Edit/Write/NotebookEdit are checked by file path, relative to the hook's cwd. Bash commands
are parsed for write targets (redirects incl. &> and >|, rm/mv/cp destination and cp -t,
sed -i, git checkout/restore/..., and git reset --hard/stash/clean as whole-tree writes),
following `cd` inside the command; shell globs are expanded, and the root or any directory
above a protected path counts as a hit. It is a guardrail against accidents, not a sandbox:
dd, find -delete, scripts (python -c) and checking out an old commit are not caught.
Exit 2 blocks the tool call and shows stderr to Claude.
"""
import fnmatch
import glob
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


def _is_redirect(tok):
    return bool(tok) and set(tok) <= set("&|<>") and ">" in tok  # > >> &> >| &>> >&


def bash_write_targets(cmd, cwd):
    """(directory, path) pairs a shell command would write, by simple parsing (heredoc bodies
    and quoted text are not paths). `cd DIR` inside the command moves the base directory."""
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
    base = cwd
    for words in commands:
        for i, tok in enumerate(words[:-1]):
            if _is_redirect(tok):
                yield base, words[i + 1]
        skip = {i + 1 for i, t in enumerate(words[:-1]) if _is_redirect(t)}
        args = [t for i, t in enumerate(words) if i not in skip and not _is_redirect(t) and t != "<"
                and not t.startswith("-")]
        if not args:
            continue
        prog = os.path.basename(args[0])
        if prog == "cd":
            target = args[1] if len(args) > 1 else os.path.expanduser("~")
            base = os.path.normpath(os.path.join(base, os.path.expanduser(target)))
            continue
        if prog in WRITERS:
            yield from ((base, a) for a in args[1:])
        elif prog in COPIERS and len(args) > 2:
            yield base, args[-1]
            if "-t" in words and words.index("-t") + 1 < len(words):
                yield base, words[words.index("-t") + 1]
        elif prog in ("sed", "perl") and any(re.match(r"-[a-zA-Z]*i|--in-place", t) for t in words[1:]):
            yield from ((base, a) for a in args[1:])
        elif prog == "git" and GIT_WRITES.intersection(args[1:]):
            gbase = base
            if "-C" in words and words.index("-C") + 1 < len(words):
                gbase = os.path.normpath(os.path.join(base, words[words.index("-C") + 1]))
                yield base, gbase
            # git rewrites tracked files of this repository, never the reference submodule's files
            yield from ((gbase, "\0git:" + a) for a in args[1:])
            sub = next((a for a in args[1:] if a in GIT_WRITES), "")
            hard = {"--hard", "--merge", "--keep"}.intersection(words)
            if sub in ("clean", "stash") or (sub == "reset" and hard):
                yield gbase, "\0git:."  # rewrites the whole work tree


def project_root():
    return os.path.realpath(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())


def _sealed_entries(text, root):
    """Entries of a SEALED file. Fail closed: an entry outside judge/, or one that names no
    existing path (a typo, or a glob matching nothing), seals all of judge/."""
    out = []
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        while line.startswith("./"):
            line = line[2:]
        line = line.lstrip("/")
        norm = os.path.normpath(line).replace(os.sep, "/")
        if norm != "judge" and not norm.startswith("judge/"):
            out.append("judge/")
            continue
        full = os.path.join(root, norm)
        if re.search(r"[*?\[]", norm):
            if not glob.glob(full):
                out.append("judge/")
                continue
            out.append(norm)
        elif os.path.isdir(full) or line.endswith("/"):
            out.append(norm.rstrip("/") + "/")
        elif os.path.exists(full):
            out.append(norm)
        else:
            out.append("judge/")
    return out


def sealed_entries(root):
    """None = judge not sealed; [] never returned (no entries means everything)."""
    found, entries = False, []
    disk = os.path.join(root, "judge", "SEALED")
    if os.path.exists(disk):
        found = True
        try:
            with open(disk, encoding="utf-8") as f:
                e = _sealed_entries(f.read(), root)
            entries += e or ["judge/"]
        except Exception:
            entries.append("judge/")
    try:
        r = subprocess.run(["git", "-C", root, "show", "HEAD:judge/SEALED"],
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=5)
        if r.returncode == 0:
            found = True
            entries += _sealed_entries(r.stdout.decode("utf-8", "replace"), root) or ["judge/"]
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


def _hit_one(full, root, judge_only=False):
    ref = os.path.join(root, "reference")
    if not judge_only and (full == ref or full.startswith(ref + os.sep) or ref.startswith(full.rstrip(os.sep) + os.sep)):
        return "reference"
    if full != root and not full.startswith(root + os.sep) and not root.startswith(full.rstrip(os.sep) + os.sep):
        return None
    rel = "" if full == root or root.startswith(full.rstrip(os.sep) + os.sep) else \
        os.path.relpath(full, root).replace(os.sep, "/")
    if rel == "" or rel == "judge" or rel.startswith("judge/"):
        entries = sealed_entries(root)
        if entries is not None and (rel == "" or _sealed_hit(rel, entries)):
            return "judge"
    return None


def protected_hit(path, root, base=None, judge_only=False):
    """Which protected tree (reference, judge) writing `path` would touch; the root itself and
    any directory above a protected path count. Shell globs are expanded; one that matches
    nothing is judged by its directory."""
    base = base or root
    joined = os.path.join(base, os.path.expanduser(path))
    candidates = [joined]
    if re.search(r"[*?\[]", path):
        prefix = re.split(r"[*?\[]", joined)[0]
        candidates = glob.glob(joined) or [prefix if prefix.endswith(os.sep) else os.path.dirname(prefix)]
    for c in candidates:
        full = os.path.realpath(c)
        name = _hit_one(full, root, judge_only)
        if name:
            return name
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
    cwd = os.path.realpath(data.get("cwd") or root)
    if tool in ("Edit", "Write", "NotebookEdit", "MultiEdit"):
        path = args.get("file_path") or args.get("notebook_path") or ""
        name = protected_hit(path, root, cwd) if path else None
        if name:
            block(name, path)
    elif tool == "Bash":
        for base, target in bash_write_targets(args.get("command") or "", cwd):
            git = target.startswith("\0git:")
            target = target[len("\0git:"):] if git else target
            name = protected_hit(target, root, base, judge_only=git)
            if name:
                block(name, "the shell command writes " + target + ", which")


if __name__ == "__main__":
    main()
