#!/bin/bash
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
# aegis check (for editors): it finds problems, builds nothing, says each
# in one tab-separated line with --brief, and reads unsaved text with
# --stdin. Usage: tests/check/run.sh [AEGIS]
set -u
cd "$(dirname "$0")"
aegis="$(realpath "${1:-../../aegis}")"
w="$(mktemp -d)"; trap 'rm -rf "$w"' EXIT
pass=0; fail=0
t() { if eval "$2"; then pass=$((pass+1)); else fail=$((fail+1)); echo "FAIL: $1"; fi; }
printf 'procedure Main is\nbegin\n   Print ("hi");\nend Main;\n' > "$w/good.aeg"
printf 'procedure Main is\n   X : Integer := "text";\nbegin\n   null;\nend Main;\n' > "$w/bad.aeg"
printf 'with Helper;\nprocedure Main is\nbegin\n   Print (Helper_Name);\nend Main;\n' > "$w/uses.aeg"
printf 'function Helper_Name return Text is\nbegin\n   return "helper";\nend Helper_Name;\n' > "$w/helper.aeg"
printf 'function Twice (N : Integer) return Integer is\nbegin\n   return N * 2;\nend Twice;\nexport Twice as "twice";\n' > "$w/lib.aeg"

t "a good file has no problems" '"$aegis" check "$w/good.aeg" > "$w/out" 2>&1 && grep -q "no problems found" "$w/out"'
t "and nothing is built" '[ ! -e "$w/good" ]'
t "a bad file fails" '! "$aegis" check "$w/bad.aeg" > /dev/null 2>&1'
"$aegis" check --brief "$w/bad.aeg" > "$w/brief"
t "--brief: exactly one line" '[ "$(wc -l < "$w/brief")" = 1 ]'
IFS=$'\t' read -r kind file line col len msg _ < "$w/brief"
t "--brief: problem, file, line 2, column 19, length 6" '[ "$kind $file $line $col $len" = "problem $w/bad.aeg 2 19 6" ]'
t "--brief: the message" '[ "$msg" = "X is an Integer, so it can'"'"'t hold text." ]'
t "--brief on a good file says nothing" '[ -z "$("$aegis" check --brief "$w/good.aeg")" ]'
printf 'procedure Main is\nbegin\n   Print (Nope);\nend Main;\n' | "$aegis" check --brief --stdin "$w/good.aeg" > "$w/stdin"
t "--stdin checks the given text, not the file" 'grep -q "Nope" "$w/stdin"'
t "--stdin names the file it was given" 'cut -f2 "$w/stdin" | grep -q "good.aeg"'
t "--stdin leaves the file alone" 'grep -q "\"hi\"" "$w/good.aeg"'
t "--stdin still finds with files next to it" 'cat "$w/uses.aeg" | "$aegis" check --stdin "$w/uses.aeg" > /dev/null 2>&1'
t "a file with exports is checked as a library" '"$aegis" check "$w/lib.aeg" > /dev/null 2>&1'
"$aegis" check --brief "$w/missing.aeg" > "$w/miss"; rc=$?
t "a missing file is a problem, not a crash" '[ $rc = 1 ] && grep -q "can.t find" "$w/miss"'
echo "$pass passed, $fail failed"
[ $fail -eq 0 ]
