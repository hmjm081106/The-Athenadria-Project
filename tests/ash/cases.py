"""The ash corpus: (stage, script) pairs, run under `bash -c` and `ash -c`.

bash is the oracle. A case passes when stdout and the exit status are
identical and both shells agree on whether anything went to stderr (the
wording of errors may differ -- "bash: ..." vs "ash: ...").

The stage is the roadmap stage that makes the case pass (see the ash.c
header). Cases at or below the gate stage must pass; later ones are
reported as progress. Every case runs in its own empty temp directory, so
it may create files.

Keep cases deterministic: no racing background output, no timing, nothing
that depends on this machine's files outside the temp dir.

Copyright (C) 2026 The Athenadria Project (Hmjm). All Rights Reserved.
No licence is granted; see LICENSE at the repository root.
"""

CASES = [
    # ---- stage 1: lexer -- words and quoting ------------------------------
    (1, "echo hello"),
    (1, "echo   spaced    out\twords"),
    (1, "echo 'a b'"),
    (1, 'echo "a b"'),
    (1, "echo 'a'\"b\"c"),
    (1, "printf '[%s]\\n' '' a \"\""),
    (1, "echo a\\ b"),
    (1, "echo \\'"),
    (1, 'echo "\\""'),
    (1, 'echo "a\\b"'),
    (1, "echo 'a\\b'"),
    (1, 'echo "\\\\"'),
    (1, 'echo "a\\$b\\\\c\\d"'),
    (1, "echo a\\"),
    (1, "echo a\\\nb"),
    (1, 'echo "a\\\nb"'),
    (1, "echo 'a\nb'"),
    (1, "echo '$(not run)' '${x}' '`y`'"),
    (1, "echo 'semi;colon' 'amp&' 'pipe|' '(paren)' '<lt>'"),
    (1, "echo a\\;b a\\&b a\\|b"),
    (1, "echo -n a; echo b"),
    # ---- stage 1: comments ------------------------------------------------
    (1, "echo a # comment"),
    (1, "echo a#b"),
    (1, "# only a comment"),
    (1, "echo a;#b"),
    (1, "echo '#x' \"#y\" \\#z"),
    (1, "# first\necho second"),
    # ---- stage 1: lists ---------------------------------------------------
    (1, "echo a; echo b"),
    (1, "echo a;echo b"),
    (1, "echo a;"),
    (1, "echo a\necho b\n\necho c\n"),
    (1, "\n\n"),
    (1, ""),
    (1, "true && echo y"),
    (1, "false && echo y"),
    (1, "false || echo y"),
    (1, "true || echo y"),
    (1, "false && echo x || echo y"),
    (1, "true && false || echo z"),
    (1, "true || echo x && echo y"),
    (1, "echo a&&echo b"),
    (1, "echo a||echo b"),
    (1, "true &&\necho continued"),
    (1, "false ||\n\necho continued"),
    (1, "false"),
    (1, "true; false"),
    (1, "true && false"),
    (1, "false || false"),
    (1, "false && true"),
    (1, "false; echo after"),
    # ---- stage 1: background ----------------------------------------------
    (1, "true & echo hi"),
    (1, "false &"),
    (1, "true &\necho next"),
    # ---- stage 1: exit, cd, not found ------------------------------------
    (1, "exit 3"),
    (1, "true; exit 3; echo no"),
    (1, "false; exit"),
    (1, "exit 300"),
    (1, "echo a; exit 0; echo b"),
    (1, "true && exit 4 || echo no"),
    (1, "nosuchcmd_athenadria"),
    (1, "nosuchcmd_athenadria; echo after"),
    (1, "nosuchcmd_athenadria || echo fallback"),
    (1, "cd / && pwd"),
    (1, "cd /nonexistent_athenadria || echo failed"),
    # ---- stage 1: 0.4 audit regressions ----------------------------------
    (1, "cd /usr && printenv PWD"),
    (1, "cd /etc; cd /usr; printenv OLDPWD"),
    (1, "cd /etc; cd /usr; cd -; echo after-cd-dash"),
    (1, "cd /usr /etc"),
    (1, "mkdir d; ./d"),
    (1, "./no_such_file_athenadria"),
    (1, "cd /; pwd; cd /usr; pwd"),
    # ---- stage 1: syntax errors (status 2, nothing runs) ------------------
    (1, "echo a; ;"),
    (1, "&& echo a"),
    (1, "echo a &&"),
    (1, "echo a ||"),
    (1, "echo a ;;"),
    (1, "echo a; )"),
    (1, "; echo a"),
    (1, "echo 'a"),
    (1, 'echo "a'),
    (1, "echo `a"),
    (1, "echo one\necho a; ;\necho three"),

    # ---- stage 2: expansions and assignments ------------------------------
    (2, "x=1; echo $x"),
    (2, 'x="a b"; echo "$x"'),
    (2, "false; echo $?"),
    (2, "echo ${unset_athenadria:-default}"),
    (2, "x=file.tar.gz; echo ${x%%.*} ${x#*.}"),
    (2, "echo '$x' \"\\$x\""),
    # plain and braced references, literal dollars
    (2, "x=v; echo ${x}y $x.y"),
    (2, "echo $unset_athenadria x"),
    (2, "printf '[%s]\\n' \"$unset_athenadria\" x"),
    (2, "echo $ a$ \"$\" x$"),
    (2, "x=1 y=2; echo $x$y"),
    # ${#x} and the unset/null family
    (2, "x=hello; echo ${#x}"),
    (2, "x=; echo [${x-dash}] [${x:-colon}]"),
    (2, "x=set; echo ${x+alt} [${unset_athenadria+alt}] ${x:+calt}"),
    (2, "echo ${unset_athenadria:=assigned}; echo $unset_athenadria"),
    (2, "x=; echo [${x=no}] ${x:=yes}; echo $x"),
    (2, "echo ${unset_athenadria:?gone}; echo not reached"),
    (2, "x=ok; echo ${x:?never}"),
    (2, "y=inner; echo ${unset_athenadria:-$y}"),
    (2, "echo ${unset_athenadria:-'a  b'}"),
    # pattern removal
    (2, "x=a/b/c; echo ${x#*/} ${x##*/} ${x%/*} ${x%%/*}"),
    (2, "x=aaa; echo ${x#a} ${x##a*} [${x%%a*}]"),
    (2, "x=abc; echo ${x%z} ${x#z}"),
    (2, "x=v1.2.3; echo ${x#v} ${x%.[0-9]}"),
    # status
    (2, "true; echo $?"),
    (2, "nonexistent_cmd_athenadria; echo $?"),
    (2, "false || echo $?"),
    # assignments: value is not field-split, prefix is per-command
    (2, "x='a  b'; y=$x; echo \"$y\""),
    (2, "X_ATH=pre printenv X_ATH; echo [$X_ATH]"),
    (2, "x=1 && echo $x"),
    (2, "x=old; x=new; echo $x"),
    (2, "a=1 b=$a; echo $b"),
    (2, "x=1; x=2 y=$x printenv y; echo $x"),
    (2, "x='  lead  trail  '; printf '[%s]' $x \"$x\" \"\"$x; echo"),
    (2, "PATH_ATH=1; printenv PATH_ATH || echo unexported"),
    (2, "HOME=/athenadria; echo $HOME"),
    (2, "echo x=1"),
    (2, "'x'=1; echo $?"),
    # unquoted expansions split on default IFS; empty ones vanish
    (2, "x='a b'; printf '[%s]\\n' $x \"$x\""),
    (2, "x=; printf '[%s]\\n' $x \"$x\" end"),
    # positional parameters (no $0 value test: bash vs ash name differs)
    (2, "echo $# [$1] [$@]"),
    (2, "printf '[%s]\\n' \"$@\" end"),
    (2, "echo ${#} ${#@} $@x"),
    (2, "echo $10 ${10}"),
    # bash's substitution form -- recipes use ${version//./_}
    (2, "v=1.2.3; echo ${v//./_} ${v/./-} ${v/#1/X} ${v/%3/Y} ${v//[0-9]}"),
    (2, "x=1; echo ${x//}"),
    # quoting inside the word of ${x-word}, and quoted patterns
    (2, "printf '[%s]\\n' \"${u_athenadria:-'a'}\" ${u_athenadria:-\"b  c\"} ${u_athenadria:-d  e}"),
    (2, "x='a*'; echo ${#x} \"${x%\\*}\" ${x%\"*\"}"),
    (2, "echo ${x_athenadria!}; echo after"),
    (2, "echo ${1:=a}; echo after"),
    # tilde
    (2, "HOME=/h; echo ~ ~/x a~ \"~\" '~'; x=~/y:~/z; echo $x"),

    # ---- stage 3: pipelines and redirections ------------------------------
    (3, "echo a | tr a b"),
    (3, "echo a b c | tr ' ' '\\n' | sort -r"),
    (3, "echo hi > f; cat f"),
    (3, "echo one > f; echo two >> f; cat f"),
    (3, "echo in > f; cat < f"),
    (3, "ls /nonexistent_athenadria 2>/dev/null || echo quiet"),
    (3, "echo err 1>&2"),
    (3, "false | true"),
    (3, "echo \"$LC_ALL\" | cat"),
    # pipelines: status, !, built-ins in a pipeline, long chains
    (3, "true | false; echo $?"),
    (3, "! true; echo $?"),
    (3, "! false | false; echo $?"),
    (3, "! ! true; echo $?"),
    (3, "x=1 | true; echo [$x]"),
    (3, "cd / | true; pwd | grep -c /"),
    (3, "echo a | cat | cat | cat | cat | tr a z"),
    (3, "printf 'b\\na\\n' | sort | head -n 1"),
    (3, "echo a |\ncat"),
    (3, "echo a && echo b | tr b c || echo no"),
    (3, "seq 1 100000 | head -n 2"),
    (3, "help | head -n 3 | wc -l"),
    (3, "exit 3 | true; echo after $?"),
    (3, "true | exit 4; echo after $?"),
    # redirections: files, appending, fds, order
    (3, ">f echo pre; cat f"),
    (3, "echo a > f > g; cat f; echo -; cat g"),
    (3, "echo x >> new; cat new"),
    (3, "echo data > f; cat 0<f"),
    (3, "echo rw > f; cat <> f"),
    (3, "echo c >| f; cat f"),
    (3, "ls /nonexistent_athenadria 2>&1 | wc -l"),
    (3, "ls /nonexistent_athenadria 2>&1 >/dev/null | wc -l"),
    (3, "ls /nonexistent_athenadria >/dev/null 2>&1 | wc -l"),
    (5, "{ echo out; } 2>/dev/null; echo done"),
    (3, "echo hidden >&-; echo $?"),
    (3, "echo to3 3>f >&3; cat f"),
    (3, "echo e 1>&2 2>/dev/null"),
    (3, "cat < missing_athenadria; echo rc=$?"),
    (3, "echo a > /nonexistent_athenadria/f; echo rc=$?"),
    (3, "echo a >&9; echo rc=$?"),
    (3, "x='a b'; echo hi > $x; echo rc=$?"),
    (3, "x=out; echo hi > \"$x\".txt; cat out.txt"),
    (3, "x=1 > f; echo [$x]; ls f"),
    (3, "> empty; wc -c < empty"),
    (3, "help > f; test -s f && echo nonempty"),
    (3, "cd /nonexistent_athenadria 2>/dev/null || echo silent"),
    (4, "echo $(echo) 2>f; cat f"),
    (3, "echo a | ; echo no"),
    (3, "| echo no"),
    (3, "echo a >"),
    (3, "echo a |"),
    (3, "echo a 2>"),

    # ---- stage 4: command and arithmetic substitution ---------------------
    (4, "echo $(echo a   b)"),
    (4, "echo \"$(echo 'a   b')\""),
    (4, "echo `echo tick`"),
    (4, "echo $((1 + 2 * 3))"),
    (4, "echo $(echo $(echo nested))"),

    # ---- stage 5: control flow -------------------------------------------
    (5, "if true; then echo y; else echo n; fi"),
    (5, "if false; then echo y; elif true; then echo e; fi"),
    (5, "for i in a b c; do echo $i; done"),
    (5, "i=0; while [ $i -lt 3 ]; do echo $i; i=$((i+1)); done"),
    (5, "case abc in a*) echo match;; *) echo no;; esac"),
    (5, "(echo sub; exit 3); echo $?"),
    (5, "{ echo group; }"),

    # ---- stage 6: functions, sourcing, built-ins --------------------------
    (6, "f() { echo in f $1; }; f arg"),
    (6, "f() { local v=inner; echo $v; }; v=outer; f; echo $v"),
    (6, "export X_ATH=1; printenv X_ATH"),
    (6, ": ; echo colon"),
    (6, "[ a = a ] && test 1 -eq 1 && echo t"),
    (6, "set -- a b c; shift; echo $# $1"),
    (6, "echo 'echo sourced' > s.sh; . ./s.sh"),

    # ---- stage 7: globbing and field splitting ----------------------------
    (7, "touch a1 a2 b1; echo a*"),
    (7, "echo nomatch_athenadria*"),
    (7, "x='a  b'; printf '[%s]\\n' $x"),
    (7, "IFS=:; x=a:b; printf '[%s]\\n' $x"),

    # ---- stage 8: here-documents -----------------------------------------
    (8, "cat <<EOF\nhi\nEOF"),
    (8, "x=v; cat <<EOF\n$x\nEOF"),
    (8, "cat <<'EOF'\n$x\nEOF"),
    (8, "cat <<-EOF\n\tindented\n\tEOF"),

    # ---- stage 9: set -e / -u / pipefail, traps --------------------------
    (9, "set -e; false; echo no"),
    (9, "set -u; echo $unset_athenadria; echo no"),
    (9, "trap 'echo bye' EXIT; echo hi"),
    (9, "set -o pipefail; false | true; echo $?"),
]
