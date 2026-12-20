#!/bin/bash
# .claude/hooks/test_guard_paths.sh — self-test for guard_paths.py: unsealed, sealed by a path list (on disk, in HEAD,
# working copy emptied), and an empty SEALED (seals all of judge/). Exits 1 on any failure.
H=$(cd "$(dirname "$0")" && pwd)/guard_paths.py
T=$(mktemp -d); cd $T; git init -q; mkdir -p reference/django judge/extract judge/goldens judge/layer_b judge/drivers src; export CLAUDE_PROJECT_DIR=$T
touch judge/codec.py judge/run.py judge/goldens/a.jsonl judge/drivers/d.py
fail=0
run(){ exp=$1; shift; printf '%s' "$1" | python3 -B $H 2>/dev/null; got=$?; [ $got = 0 ] && g=allow || g=block
  [ "$g" = "$exp" ] && echo "ok   $exp  $2" || { echo "FAIL want=$exp got=$g  $2"; fail=1; }; }
e(){ python3 -c 'import json,sys;print(json.dumps({"tool_name":sys.argv[1],"tool_input":{sys.argv[2]:sys.argv[3]}}))' "$@"; }
ec(){ python3 -c 'import json,sys;print(json.dumps({"tool_name":"Bash","cwd":sys.argv[1],"tool_input":{"command":sys.argv[2]}}))' "$@"; }
commit(){ git add -A judge; git -c user.name=t -c user.email=t@t commit -qm "$1"; }
LIST=$'# sealed judge paths\njudge/codec.py\njudge/extract/\njudge/goldens/*.jsonl\n/judge/drivers\n'
for phase in unsealed list-disk list-head list-head-emptied-copy empty-head typo-head; do
  case $phase in
    list-disk) printf '%s' "$LIST" > judge/SEALED;;
    list-head) commit list;;
    list-head-emptied-copy) : > judge/SEALED;;   # working copy emptied: HEAD list still counts, empty copy seals all
    empty-head) git checkout -q judge/SEALED; : > judge/SEALED; commit empty; ;;
    typo-head) printf 'judge/codex.py\n' > judge/SEALED; commit typo;;   # names no file: seals all
  esac
  echo "== $phase"
  case $phase in
    unsealed) S=allow; U=allow;;               # S: listed paths, U: unlisted judge paths
    list-disk|list-head) S=block; U=allow;;
    *) S=block; U=block;;
  esac
  run block "$(e Write file_path $T/reference/django/x.py)" "Write reference"
  run block "$(e Edit file_path reference/django/x.py)" "Edit reference relative"
  run block "$(e Bash command "sed -i s/a/b/ reference/django/x.py")" "sed -i reference"
  run block "$(e Bash command "rm -rf reference/django")" "rm reference"
  run block "$(e Bash command "echo hi > reference/x")" "redirect reference"
  run block "$(e Bash command "git -C reference/django checkout HEAD~1")" "git -C reference checkout"
  run $S "$(e Write file_path $T/judge/codec.py)" "Write listed file"
  run $S "$(e Edit file_path judge/extract/a.py)" "Edit under listed dir"
  run $S "$(e Bash command "echo x >> judge/goldens/a.jsonl")" "redirect into listed glob"
  run $S "$(e Bash command "rm -rf judge/extract")" "rm listed dir"
  run $S "$(e Bash command "rm -rf judge")" "rm judge (parent of listed)"
  run $S "$(e Bash command "rm -rf judge/goldens")" "rm dir holding listed glob"
  [ $phase = unsealed ] && SS=allow || SS=block
  run $SS "$(e Write file_path $T/judge/SEALED)" "Write SEALED itself"
  run $U "$(e Write file_path $T/judge/layer_b/run.py)" "Write unlisted judge file"
  run $U "$(e Bash command "cp src/a judge/b")" "cp into unlisted judge path"
  run $U "$(e Write file_path $T/judge/goldens/notes.md)" "Write unlisted file beside glob"
  run $U "$(e Bash command "rm judge/layer_b/*")" "rm unlisted dir glob"
  run $S "$(e Bash command "rm -rf judge/*")" "rm judge/* (shell glob)"
  run $S "$(e Bash command "rm judge/goldens/*")" "rm judge/goldens/* (shell glob)"
  run $S "$(e Write file_path $T/judge/drivers/d.py)" "Write under entry with leading slash, no trailing slash"
  run $S "$(e Bash command "cd judge && rm codec.py")" "cd judge && rm"
  run $S "$(ec $T/judge "rm codec.py")" "rm relative to the hook's cwd"
  run $S "$(e Bash command "echo x &> judge/codec.py")" "&> redirect"
  run $S "$(e Bash command "echo x >| judge/codec.py")" ">| redirect"
  run $S "$(e Bash command "git reset --hard HEAD~1")" "git reset --hard"
  run $S "$(e Bash command "git stash")" "git stash"
  run $S "$(e Bash command "git clean -fdx")" "git clean"
  run $S "$(e Bash command "git checkout HEAD~1 -- .")" "git checkout -- ."
  run $S "$(e Bash command "mv judge old")" "mv judge"
  run $S "$(e Bash command "cp -t judge/extract src/a")" "cp -t into sealed dir"
  run allow "$(ec $T/src "mkdir -p reference && rm -rf reference")" "reference/ relative to another cwd"
  run allow "$(e Bash command "git reset --soft HEAD~1")" "git reset --soft"
  run allow "$(e Bash command "rm -rf src/*")" "rm src/* (shell glob)"
  run allow "$(e Bash command "cp reference/django/LICENSE src/")" "cp from reference"
  run allow "$(e Bash command "grep -rn foo reference/ judge/")" "grep"
  run allow "$(e Bash command $'cat > src/n.md <<X\nedit reference/django/ and judge/\nX')" "heredoc mentions paths"
  run allow "$(e Bash command "git submodule update --init --depth 1")" "submodule update"
  run allow "$(e Write file_path $T/src/lib.rs)" "Write src"
  run allow "$(e Bash command "python3 -B judge/run.py --driver x")" "run judge"
done
rm -rf $T; exit $fail
