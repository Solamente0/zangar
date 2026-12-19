"""omid-company/scripts/_co.py — shared helpers for the company skill scripts.

Config loading, history-dir resolution, HISTORY.md index appends, per-session
mode and stage switches, and efficient reverse reading of Claude Code transcript
JSONL files. Stdlib only.
"""
import datetime
import json
import os
import re
import hashlib
import tempfile
import time

SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILL_NAME = "omid-company"
HOOK_MARK = "skills/omid-company/scripts/"
MODES = ("on", "auto", "off")
STAGES = ("plan", "develop", "test", "qa", "done")
REQUIRED_STAGES = ("develop", "done")  # cannot be switched off
INDEX_HEAD = (
    "<!-- omid-company/history/HISTORY.md — index of session docs (handoffs, snapshots) "
    "and jobs; append-only, newest last -->\n"
    "# Omid Company history\n\n"
    "Rows are appended by `scripts/new_session_doc.py`, `scripts/new_job.py` and the "
    "PreCompact hook. Never delete rows.\n\n"
    "| date | session | type | title | path |\n|---|---|---|---|---|\n"
)


def load_config():
    """Return config.json of this skill copy ({} when unreadable)."""
    try:
        with open(os.path.join(SKILL_DIR, "config.json"), encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return {}


# --- history resolution -------------------------------------------------------

def _install(root):
    """<root>/.claude/skills/omid-company when it exists, else None."""
    cand = os.path.join(root, ".claude", "skills", SKILL_NAME)
    return cand if os.path.isdir(cand) else None


def _user_skill_dir():
    return os.path.realpath(os.path.join(os.path.expanduser("~"), ".claude", "skills", SKILL_NAME))


def _walk_up(start):
    """Nearest ancestor of `start` with a project install (the user-level copy does not count)."""
    try:
        here = os.path.realpath(start)
    except Exception:
        return None
    while True:
        cand = _install(here)
        if cand and os.path.realpath(cand) != _user_skill_dir():
            return cand
        parent = os.path.dirname(here)
        if parent == here:
            return None
        here = parent


def _workspace_installs(root):
    """Project installs in children of a workspace root (depth <= 2), newest git activity first."""
    found = []
    try:
        level1 = [os.path.join(root, n) for n in sorted(os.listdir(root)) if not n.startswith(".")]
    except OSError:
        return found
    level1 = [p for p in level1 if os.path.isdir(p)][:200]
    for path in level1:
        hit = _install(path)
        if hit:
            found.append(hit)
            continue
        try:
            subs = [os.path.join(path, n) for n in sorted(os.listdir(path)) if not n.startswith(".")][:100]
        except OSError:
            continue
        found += [h for h in (_install(p) for p in subs if os.path.isdir(p)) if h]

    def activity(skill):
        repo = os.path.dirname(os.path.dirname(os.path.dirname(skill)))
        try:
            return os.path.getmtime(os.path.join(repo, ".git", "index"))
        except OSError:
            return 0.0
    return sorted(found, key=activity, reverse=True)


def skill_candidates(project=None, hook_cwd=None):
    """Ordered [(skill_dir_or_history_dir, note, is_history_path)] for history resolution.

    Order: $OMID_COMPANY_HISTORY, --project DIR, walk up from the hook cwd then the
    process cwd, $CLAUDE_PROJECT_DIR, installs in its child repos (most recent git
    activity first), and last this skill copy (user-level: may be ephemeral).
    """
    out, seen = [], set()

    def add(path, note=None, is_history=False):
        key = os.path.realpath(path)
        if key not in seen:
            seen.add(key)
            out.append((path, note, is_history))

    env = os.environ.get("OMID_COMPANY_HISTORY")
    if env:
        add(env, None, True)
    if project:
        add(os.path.join(os.path.abspath(project), ".claude", "skills", SKILL_NAME))
    for start in (hook_cwd, os.getcwd()):
        hit = _walk_up(start) if start else None
        if hit:
            add(hit)
    # Workspace root: $CLAUDE_PROJECT_DIR in hooks; the Bash tool does not set it, so use the cwd.
    for root in ([os.environ["CLAUDE_PROJECT_DIR"]] if os.environ.get("CLAUDE_PROJECT_DIR")
                 else [r for r in (hook_cwd, os.getcwd()) if r]):
        hit = _install(root)
        if hit and os.path.realpath(hit) != _user_skill_dir():
            add(hit)
        kids = [k for k in _workspace_installs(root) if os.path.realpath(k) not in seen]
        for i, kid in enumerate(kids):
            repo = os.path.dirname(os.path.dirname(os.path.dirname(kid)))
            add(kid, "workspace has %d repos with the skill; using %s (most recent git activity). "
                "Pass --project DIR to choose another." % (len(kids), repo) if len(kids) > 1 and i == 0 else None)
    note = None
    if os.path.realpath(SKILL_DIR) == _user_skill_dir():
        note = ("WARNING: no project install found; history goes to the user-level copy %s, which may be "
                "ephemeral (cloud sessions). Pass --project DIR or set OMID_COMPANY_HISTORY." % SKILL_DIR)
    add(SKILL_DIR, note)
    return out


def _hist_of(entry):
    path, _, is_history = entry
    return path if is_history else os.path.join(path, load_config().get("history_dir") or "history")


def history_dirs(project=None, hook_cwd=None):
    """Every candidate history dir, best first (used to find docs on resume)."""
    return [_hist_of(e) for e in skill_candidates(project, hook_cwd)]


def history_dir(project=None, hook_cwd=None, create=True):
    """Resolve the history dir. Returns (path, note); note is a line to show, or None."""
    entry = skill_candidates(project, hook_cwd)[0]
    hist = _hist_of(entry)
    if create:
        os.makedirs(os.path.join(hist, "sessions"), exist_ok=True)
        index = os.path.join(hist, "HISTORY.md")
        if not os.path.exists(index):
            with open(index, "w", encoding="utf-8") as fh:
                fh.write(INDEX_HEAD)
    return hist, entry[1]


def project_of(hist):
    """Project root that owns a history dir (<root>/.claude/skills/omid-company/history), else cwd/git root."""
    parts = os.path.realpath(hist).split(os.sep)
    if len(parts) > 4 and parts[-4:-1] == [".claude", "skills", SKILL_NAME] \
            and os.path.dirname(os.path.realpath(hist)) != _user_skill_dir():
        return os.sep.join(parts[:-4]) or os.sep
    try:
        import subprocess
        top = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True,
                             text=True, timeout=5).stdout.strip()
        if top:
            return top
    except Exception:
        pass
    return os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()


def doc_belongs(path, cwd):
    """True when the doc records this project, a parent or a child of it (or records none)."""
    try:
        with open(path, encoding="utf-8") as fh:
            head = fh.read(2000)
    except Exception:
        return False
    marks = [ln.split(":", 1)[1].strip() for ln in head.splitlines() if ln.startswith("- Project:")]
    if not marks or not cwd:
        return True
    here = os.path.realpath(cwd) + os.sep
    return any(m and (here.startswith(os.path.realpath(m) + os.sep) or (os.path.realpath(m) + os.sep).startswith(here))
               for m in marks)


def deferred_to_project():
    """True when this is not the project's copy but the project registers its own hooks.

    Prevents double nudges / double snapshots when user-level and project installs coexist.
    """
    root = os.environ.get("CLAUDE_PROJECT_DIR")
    proj = _install(root) if root else None
    if not proj or os.path.realpath(proj) == os.path.realpath(SKILL_DIR):
        return False
    for name in ("settings.json", "settings.local.json"):
        try:
            with open(os.path.join(root, ".claude", name), encoding="utf-8") as fh:
                if HOOK_MARK in fh.read():
                    return True
        except Exception:
            pass
    return False


def append_index(hist, session, kind, title, path):
    """Append one row to HISTORY.md (path stored relative to the history dir)."""
    date = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    rel = os.path.relpath(path, hist).replace(os.sep, "/")
    title = " ".join(str(title).split()).replace("|", "/")[:100]
    with open(os.path.join(hist, "HISTORY.md"), "a", encoding="utf-8") as fh:
        fh.write("| %s | %s | %s | %s | %s |\n" % (date, session or "-", kind, title, rel))


def slugify(text, fallback="session", limit=40):
    slug = re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-")[:limit].strip("-")
    return slug or fallback


# --- per-session state (never inside a repo) ----------------------------------

def state_dir():
    path = os.path.join(os.environ.get("TMPDIR") or tempfile.gettempdir(), "omid-company-state")
    os.makedirs(path, exist_ok=True)
    return path


def session_id(data=None):
    """Session id from hook stdin, else $CLAUDE_CODE_SESSION_ID, else ''."""
    raw = str((data or {}).get("session_id") or os.environ.get("CLAUDE_CODE_SESSION_ID") or "")
    return "".join(c for c in raw if c.isalnum() or c in "-_")


def _state_path(sid):
    if sid:
        return os.path.join(state_dir(), sid + ".json")
    root = os.path.realpath(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())
    return os.path.join(state_dir(), "project-%s.json" % hashlib.sha1(root.encode()).hexdigest()[:12])


def load_state(sid):
    try:
        with open(_state_path(sid), encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_state(sid, state):
    path = _state_path(sid)
    with open(path + ".tmp", "w", encoding="utf-8") as fh:
        json.dump(state, fh)
    os.replace(path + ".tmp", path)


def get_mode(sid):
    """Mode for this session: session state, project fallback (< 12h old), env, config, 'auto'."""
    mode = load_state(sid).get("mode")
    if mode not in MODES and sid:
        fallback = load_state("")
        if time.time() - float(fallback.get("mode_at") or 0) < 12 * 3600:
            mode = fallback.get("mode")
    if mode not in MODES:
        mode = (os.environ.get("OMID_COMPANY_MODE") or "").strip().lower()
    if mode not in MODES:
        mode = str(load_config().get("default_mode") or "auto").lower()
    return mode if mode in MODES else "auto"


def set_mode(sid, mode):
    state = load_state(sid)
    state.update({"mode": mode, "mode_at": time.time()})
    save_state(sid, state)


# --- stage switches -------------------------------------------------------------

def _stage_flags(raw, warnings, where):
    """Normalise a {stage: bool} mapping: unknown keys ignored, develop/done forced on."""
    flags = {s: True for s in STAGES}
    for name, value in (raw if isinstance(raw, dict) else {}).items():
        if name in flags and isinstance(value, bool):
            flags[name] = value
    for name in REQUIRED_STAGES:
        if not flags[name]:
            flags[name] = True
            warnings.append("warning: %s cannot be turned off (ignored in %s)" % (name, where))
    return flags


def get_stages(sid):
    """(flags, warnings): session override, project fallback (< 12h old), config.json, all on."""
    warnings = []
    state = load_state(sid)
    where = "session"
    raw = state.get("stages")
    if not isinstance(raw, dict) and sid:
        fallback = load_state("")
        if time.time() - float(fallback.get("stages_at") or 0) < 12 * 3600:
            raw, where = fallback.get("stages"), "project fallback"
    if not isinstance(raw, dict):
        raw, where = load_config().get("stages"), "config.json"
    return _stage_flags(raw, warnings, where), warnings


def format_stages(flags):
    return " ".join("%s=%s" % (s, "on" if flags[s] else "off") for s in STAGES)


def parse_stage_spec(tokens, current):
    """Apply a spec to `current` flags. Returns (flags, warnings); raises ValueError on bad input.

    Forms: "plan,develop,test" (exactly those on) · "+qa" / "-qa" (delta, several allowed) · "reset" (None).
    """
    toks = [t for raw in tokens for t in raw.replace(",", " ").split()]
    warnings = []
    if toks == ["reset"]:
        return None, warnings
    if not toks:
        return dict(current), warnings
    deltas = [t for t in toks if t[0] in "+-"]
    if deltas and len(deltas) != len(toks):
        raise ValueError("mix of +/- and plain names; use either a list (plan,develop,test) or +stage / -stage")
    names = [t.lstrip("+-") for t in toks]
    bad = [n for n in names if n not in STAGES]
    if bad:
        raise ValueError("unknown stage %s; stages are %s" % (", ".join(bad), ", ".join(STAGES)))
    flags = dict(current)
    if deltas:
        for t in toks:
            flags[t[1:]] = t[0] == "+"
        for name in REQUIRED_STAGES:
            if not flags[name]:
                flags[name] = True
                warnings.append("warning: %s cannot be turned off; kept on" % name)
    else:  # list form: develop and done are always added
        flags = {s: s in names or s in REQUIRED_STAGES for s in STAGES}
    return flags, warnings


def set_stages(sid, flags):
    """Store a per-session override (flags=None clears it)."""
    state = load_state(sid)
    if flags is None:
        state.pop("stages", None)
        state.pop("stages_at", None)
    else:
        state.update({"stages": flags, "stages_at": time.time()})
    save_state(sid, state)


def read_stdin_json(stream):
    """Parse hook stdin; {} on a TTY, empty or invalid input."""
    try:
        if stream.isatty():
            return {}
        raw = stream.read()
        data = json.loads(raw) if raw.strip() else {}
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def lines_reversed(path, max_bytes=64 * 1024 * 1024, chunk=262144):
    """Yield the lines of a file last-to-first, reading at most max_bytes from the end."""
    with open(path, "rb") as fh:
        fh.seek(0, os.SEEK_END)
        pos = fh.tell()
        floor = max(0, pos - max_bytes)
        tail = b""
        while pos > floor:
            step = min(chunk, pos - floor)
            pos -= step
            fh.seek(pos)
            parts = (fh.read(step) + tail).split(b"\n")
            tail = parts[0]
            for line in reversed(parts[1:]):
                if line.strip():
                    yield line
        if tail.strip() and pos == 0:
            yield tail


def context_tokens(transcript):
    """Current context size: usage of the last main-thread assistant entry, or None."""
    for raw in lines_reversed(transcript):
        if b'"usage"' not in raw or b'"assistant"' not in raw:
            continue
        try:
            entry = json.loads(raw)
        except Exception:
            continue
        if entry.get("type") != "assistant" or entry.get("isSidechain"):
            continue
        usage = (entry.get("message") or {}).get("usage") or {}
        total = sum(int(usage.get(k) or 0) for k in (
            "input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
        if total > 0:
            return total
    return None
