#!/bin/sh
# omid-company/install.sh — install or upgrade the Omid Company Generic Skill from this skill dir.
#
#   sh install.sh --user                  into ~/.claude (all local projects)
#   sh install.sh --project <repo-dir>    into <repo-dir>/.claude (needed for cloud sessions)
#   options: --dry-run (show actions, write nothing) · --no-hooks (files only)
#
# Self-contained: works from the package or from an installed copy, e.g.
#   sh .claude/skills/omid-company/install.sh --user
# Idempotent. Upgrades code in place; never touches an existing history/ or
# config.json; preserves every foreign key and hook in settings.json; migrates
# and removes a legacy v1.0 "company" install (skill, co-* agents, hooks).
set -eu

SRC=$(cd "$(dirname "$0")" && pwd)
MODE="" TARGET="" DRY=0 HOOKS=1
usage() { sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'; exit "${1:-0}"; }

while [ $# -gt 0 ]; do
  case "$1" in
    --user) MODE=user ;;
    --project) MODE=project; shift; TARGET=${1:-} ;;
    --dry-run) DRY=1 ;;
    --no-hooks) HOOKS=0 ;;
    -h|--help) usage 0 ;;
    *) echo "install.sh: unknown argument: $1" >&2; usage 2 ;;
  esac
  shift
done

case "$MODE" in
  user)
    BASE="$HOME/.claude"
    PREFIX='$HOME/.claude/skills/omid-company/scripts' ;;
  project)
    [ -n "$TARGET" ] && [ -d "$TARGET" ] || { echo "install.sh: --project needs an existing directory" >&2; exit 2; }
    BASE="$(cd "$TARGET" && pwd)/.claude"
    PREFIX='${CLAUDE_PROJECT_DIR}/.claude/skills/omid-company/scripts' ;;
  *) usage 2 ;;
esac
command -v python3 >/dev/null 2>&1 || { echo "install.sh: python3 is required" >&2; exit 1; }

DEST="$BASE/skills/omid-company"
OLD="$BASE/skills/company"
PCT=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("autocompact_pct", 50))' "$SRC/config.json")
run() { if [ "$DRY" -eq 1 ]; then echo "would: $*"; else "$@"; fi; }

run mkdir -p "$DEST" "$BASE/agents" "$BASE/commands"
if [ "$SRC" != "$DEST" ]; then
  for part in references templates scripts evals assets; do
    run rm -rf "$DEST/$part"
    run cp -R "$SRC/$part" "$DEST/$part"
  done
  run rm -rf "$DEST/scripts/__pycache__"
  for f in SKILL.md install.sh uninstall.sh; do run cp "$SRC/$f" "$DEST/$f"; done
  if [ -f "$DEST/config.json" ]; then
    echo "kept existing $DEST/config.json"
  else
    run cp "$SRC/config.json" "$DEST/config.json"
  fi
  if [ -d "$DEST/history" ]; then
    echo "kept existing $DEST/history"
  else
    run mkdir -p "$DEST/history/sessions"
    run cp "$SRC/assets/HISTORY.seed.md" "$DEST/history/HISTORY.md"
  fi
fi
for f in "$SRC"/assets/agents/omid-*.md; do run cp "$f" "$BASE/agents/"; done
# The manager role is gone in the 5-stage version: drop an installed omid-manager agent.
if [ -f "$BASE/agents/omid-manager.md" ] && grep -q "^name: omid-manager\$" "$BASE/agents/omid-manager.md"; then
  run rm -f "$BASE/agents/omid-manager.md"
fi
run cp "$SRC/assets/commands/co.md" "$BASE/commands/co.md"

# Legacy v1.0 ("company"): migrate its history, then remove skill dir and co-* agents.
if [ -f "$OLD/SKILL.md" ] && grep -q '^name: company$' "$OLD/SKILL.md"; then
  run python3 "$SRC/scripts/migrate_legacy.py" "$OLD/history" "$DEST/history"
  run rm -rf "$OLD"
fi
for a in co-manager co-worker co-qa; do
  if [ -f "$BASE/agents/$a.md" ] && grep -q "^name: $a\$" "$BASE/agents/$a.md"; then run rm -f "$BASE/agents/$a.md"; fi
done

if [ "$HOOKS" -eq 1 ]; then
  if [ "$DRY" -eq 1 ]; then
    python3 "$SRC/scripts/install_settings.py" --settings "$BASE/settings.json" \
      --scripts-prefix "$PREFIX" --autocompact-pct "$PCT" --dry-run >/dev/null
  else
    python3 "$SRC/scripts/install_settings.py" --settings "$BASE/settings.json" \
      --scripts-prefix "$PREFIX" --autocompact-pct "$PCT"
  fi
fi
if [ "$DRY" -eq 1 ]; then echo "dry run: nothing written."; exit 0; fi
echo "omid-company installed in $BASE ($MODE). Use /co or /omid-company. Restart Claude Code to load hooks."
