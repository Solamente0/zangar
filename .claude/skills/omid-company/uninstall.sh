#!/bin/sh
# omid-company/uninstall.sh — remove the Omid Company Generic Skill (files, agents, /co alias, hooks).
#
#   sh uninstall.sh --user | --project <repo-dir>
#   options: --purge (also delete history/ and config.json) · --keep-env (leave
#   CLAUDE_AUTOCOMPACT_PCT_OVERRIDE in settings.json)
#
# Without --purge the docs history and config.json stay in skills/omid-company/.
# The env value is removed only when it still equals the installed percent.
set -eu

SRC=$(cd "$(dirname "$0")" && pwd)
MODE="" TARGET="" PURGE=0 KEEPENV=""
usage() { sed -n '2,9p' "$0" | sed 's/^# \{0,1\}//'; exit "${1:-0}"; }

while [ $# -gt 0 ]; do
  case "$1" in
    --user) MODE=user ;;
    --project) MODE=project; shift; TARGET=${1:-} ;;
    --purge) PURGE=1 ;;
    --keep-env) KEEPENV=--keep-env ;;
    -h|--help) usage 0 ;;
    *) echo "uninstall.sh: unknown argument: $1" >&2; usage 2 ;;
  esac
  shift
done

case "$MODE" in
  user) BASE="$HOME/.claude" ;;
  project)
    [ -n "$TARGET" ] && [ -d "$TARGET" ] || { echo "uninstall.sh: --project needs an existing directory" >&2; exit 2; }
    BASE="$(cd "$TARGET" && pwd)/.claude" ;;
  *) usage 2 ;;
esac

DEST="$BASE/skills/omid-company"
PCT=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("autocompact_pct", 50))' "$SRC/config.json")

if [ -f "$BASE/settings.json" ]; then
  python3 "$SRC/scripts/install_settings.py" --settings "$BASE/settings.json" \
    --remove --autocompact-pct "$PCT" $KEEPENV
fi
rm -f "$BASE/agents/omid-manager.md" "$BASE/agents/omid-worker.md" "$BASE/agents/omid-qa.md"
if [ -f "$BASE/commands/co.md" ] && grep -q 'omid-company' "$BASE/commands/co.md"; then rm -f "$BASE/commands/co.md"; fi
if [ "$PURGE" -eq 1 ]; then
  rm -rf "$DEST"
  echo "omid-company removed from $BASE, history purged."
else
  for part in references templates scripts evals assets SKILL.md install.sh uninstall.sh; do rm -rf "${DEST:?}/$part"; done
  echo "omid-company removed from $BASE; history and config kept in $DEST (use --purge to delete)."
fi
