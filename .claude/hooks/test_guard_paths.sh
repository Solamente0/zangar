#!/bin/bash
# .claude/hooks/test_guard_paths.sh — self-test for guard_paths.py (unsealed, sealed on disk, sealed in HEAD); exits 1 on any failure.
H=$(cd "$(dirname "$0")" && pwd)/guard_paths.py
T=$(mktemp -d); cd $T; git init -q; mkdir -p reference/django judge src; export CLAUDE_PROJECT_DIR=$T
fail=0
run(){ exp=$1; shift; printf '%s' "$1" | python3 -B $H 2>/dev/null; got=$?; [ $got = 0 ] && g=allow || g=block
  [ "$g" = "$exp" ] && echo "ok   $exp  $2" || { echo "FAIL want=$exp got=$g  $2"; fail=1; }; }
e(){ python3 -c 'import json,sys;print(json.dumps({"tool_name":sys.argv[1],"tool_input":{sys.argv[2]:sys.argv[3]}}))' "$@"; }
for phase in unsealed sealed-disk sealed-head; do
  case $phase in sealed-disk) touch judge/SEALED;; sealed-head) git add judge/SEALED; git -c user.name=t -c user.email=t@t commit -qm s; rm judge/SEALED;; esac
  echo "== $phase"; J=$([ $phase = unsealed ] && echo allow || echo block)
  run block "$(e Write file_path $T/reference/django/x.py)" "Write reference"
  run block "$(e Edit file_path reference/django/x.py)" "Edit reference relative"
  run $J "$(e Write file_path $T/judge/x.py)" "Write judge"
  run $J "$(e Edit file_path judge/extract/a.py)" "Edit judge relative"
  run block "$(e Bash command "sed -i s/a/b/ reference/django/x.py")" "sed -i reference"
  run block "$(e Bash command "rm -rf reference/django")" "rm reference"
  run block "$(e Bash command "echo hi > reference/x")" "redirect reference"
  run block "$(e Bash command "git -C reference/django checkout HEAD~1")" "git -C reference checkout"
  run $J "$(e Bash command "echo x >> judge/goldens/a.json")" "redirect judge"
  run $J "$(e Bash command "cp src/a judge/b")" "cp into judge"
  run allow "$(e Bash command "cp reference/django/LICENSE src/")" "cp from reference"
  run allow "$(e Bash command "grep -rn foo reference/ judge/")" "grep"
  run allow "$(e Bash command $'cat > src/n.md <<X\nedit reference/django/ and judge/\nX')" "heredoc mentions paths"
  run allow "$(e Bash command "git submodule update --init --depth 1")" "submodule update"
  run allow "$(e Write file_path $T/src/lib.rs)" "Write src"
  run allow "$(e Bash command "python3 -B judge/run.py --driver x")" "run judge"
done
rm -rf $T; exit $fail
