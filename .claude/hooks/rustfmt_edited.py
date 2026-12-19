#!/usr/bin/env python3
""".claude/hooks/rustfmt_edited.py — PostToolUse: run rustfmt on a .rs file Claude just edited.

Formats with edition 2024 (the workspace edition); rustfmt.toml options still apply.
Never blocks: any failure is silent (exit 0).
"""
import json
import os
import shutil
import subprocess
import sys


def main():
    try:
        data = json.load(sys.stdin)
    except Exception:
        return
    path = (data.get("tool_input") or {}).get("file_path") or ""
    if not path.endswith(".rs") or not os.path.isfile(path) or not shutil.which("rustfmt"):
        return
    root = os.path.realpath(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())
    if os.path.realpath(path).startswith(os.path.join(root, "reference") + os.sep):
        return
    subprocess.run(["rustfmt", "--edition", "2024", path], capture_output=True, timeout=30)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
    sys.exit(0)
