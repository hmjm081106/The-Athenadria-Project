#!/bin/bash
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
# Run every test program and compare everything it prints (output and
# errors) and its exit status with NAME.expect next to it. If NAME.args
# exists, the program is started with the arguments written in it.
#   tests/run.sh           check them all
#   tests/run.sh --record  write the .expect files from what happens now
cd "$(dirname "$0")/.." || exit 1
pass=0; fail=0
export AEGIS_PATH=tests/lib    # files the tests use with:, not programs
for src in tests/*/*.aeg; do
    case "$src" in tests/lib/* | tests/library/* | tests/check/*) continue ;; esac
    expect="${src%.aeg}.expect"
    args="${src%.aeg}.args"   # optional: the arguments, one line
    if [ -f "$args" ]; then
        got=$(./aegis build "$src" 2>&1 && eval "./${src%.aeg} $(cat "$args")" 2>&1; echo "exit $?")
    else
        got=$(./aegis run "$src" 2>&1; echo "exit $?")
    fi
    rm -f "${src%.aeg}"
    if [ "$1" = "--record" ]; then
        printf '%s\n' "$got" > "$expect"
    elif [ "$got" = "$(cat "$expect" 2>/dev/null)" ]; then
        pass=$((pass + 1))
    else
        fail=$((fail + 1))
        echo "FAIL: $src"
        diff <(printf '%s\n' "$got") "$expect" | head -20
    fi
done
[ "$1" = "--record" ] && { echo "recorded"; exit 0; }
# A shared library, called from C (needs a C compiler)
if command -v cc >/dev/null; then
    if tests/library/run.sh ../../aegis > /tmp/aegis-library-test.$$ 2>&1; then
        pass=$((pass + 1))
    else
        fail=$((fail + 1)); echo "FAIL: tests/library/run.sh"; tail -20 /tmp/aegis-library-test.$$
    fi
    rm -f /tmp/aegis-library-test.$$ tests/library/use_counter tests/library/libcounter.so.1
fi
# aegis check, the editors' way in
if tests/check/run.sh ../../aegis > /tmp/aegis-check-test.$$ 2>&1; then
    pass=$((pass + 1))
else
    fail=$((fail + 1)); echo "FAIL: tests/check/run.sh"; tail -20 /tmp/aegis-check-test.$$
fi
rm -f /tmp/aegis-check-test.$$
echo "$pass passed, $fail failed"
[ "$fail" -eq 0 ]
