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
    (2, "echo \"$LC_ALL\" | cat"),
    (2, "echo '$x' \"\\$x\""),

    # ---- stage 3: pipelines and redirections ------------------------------
    (3, "echo a | tr a b"),
    (3, "echo a b c | tr ' ' '\\n' | sort -r"),
    (3, "echo hi > f; cat f"),
    (3, "echo one > f; echo two >> f; cat f"),
    (3, "echo in > f; cat < f"),
    (3, "ls /nonexistent_athenadria 2>/dev/null || echo quiet"),
    (3, "echo err 1>&2"),
    (3, "false | true"),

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
