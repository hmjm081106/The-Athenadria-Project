#!/bin/bash
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
# Run every test suite in the repo, and report repo-vs-installed drift.
#
#     bash tools/run-tests.sh
#
# There are 696 checks across 11 suites and, until now, nothing ran them but
# a person remembering to. That is also how /usr/lib/minerva/build.py came to
# be two days ahead of the repo with nothing saying so: the lint fix was
# installed and the repo copy was never updated, which would have been undone
# silently by anything copying the repo over /usr/lib.
#
# Exits non-zero if any suite fails. Drift is reported, not failed on: some of
# it is legitimate, and only the operator knows which.
set -uo pipefail

REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
cd "$REPO"

fail=0
total=0
echo "test suites"
for t in tests/test_*.py minerva/test_minerva.py; do
    line=$(python3 -I "$t" 2>&1 | tail -1)
    n=${line%% passed*}
    case $n in ''|*[!0-9]*) n=0 ;; esac
    total=$((total + n))
    case "$line" in
        *", 0 failed"*) printf '  ok    %-24s %s\n' "$(basename "$t")" "$line" ;;
        *) printf '  FAIL  %-24s %s\n' "$(basename "$t")" "$line"; fail=1 ;;
    esac
done
printf '  %s\n' "------------------------------------------------"
printf '  %-30s %s checks\n' "total" "$total"

# -------------------------------------------------------------- shell scripts
# `bash -n` cannot see inside a heredoc, so a python block embedded in a shell
# script is unchecked by anything - and a de-indenting edit once left one with
# an IndentationError that bash -n called fine. Both are checked here.
echo
echo "shell scripts in tools/"
for sh in tools/*.sh; do
    if bash -n "$sh" 2>/dev/null; then
        hd=$(python3 -I - "$sh" <<'PYHD'
import re, sys
src = open(sys.argv[1], encoding="utf-8").read()
bad = []
for tag, body in re.findall(r"<<'(PY[A-Z]*)'\n(.*?)\n\1\n", src, re.S):
    try:
        compile(body, tag, "exec")
    except SyntaxError as e:
        bad.append(f"{tag}:{e.lineno}: {e.msg}")
print("; ".join(bad))
PYHD
)
        if [ -z "$hd" ]; then
            printf '  ok    %s\n' "$(basename "$sh")"
        else
            printf '  FAIL  %-26s embedded python: %s\n' "$(basename "$sh")" "$hd"
            fail=1
        fi
    else
        printf '  FAIL  %-26s shell syntax\n' "$(basename "$sh")"
        fail=1
    fi
done

# ------------------------------------------------------------------ drift
# minerva is the one part of the repo that is also installed, and it is owned
# by athenadria-base, which has no recipe - so the installed copy can only be
# changed by editing the file and re-recording its digest. That makes drift
# between the two easy to create and invisible without a check like this one.
echo
echo "repo vs /usr/lib/minerva"
if [ ! -d /usr/lib/minerva ]; then
    echo "  (not installed here; nothing to compare)"
else
    drift=0
    for f in minerva/*.py; do
        base=$(basename "$f")
        inst=/usr/lib/minerva/$base
        if [ ! -f "$inst" ]; then
            printf '  repo only   %s\n' "$base"; drift=$((drift + 1))
        elif ! cmp -s "$f" "$inst"; then
            printf '  DIFFERS     %-20s repo %6s B, installed %6s B\n' \
                   "$base" "$(stat -c %s "$f")" "$(stat -c %s "$inst")"
            drift=$((drift + 1))
        fi
    done
    for f in /usr/lib/minerva/*.py; do
        base=$(basename "$f")
        [ -f "minerva/$base" ] || { printf '  installed only  %s\n' "$base"; drift=$((drift + 1)); }
    done
    if [ "$drift" = 0 ]; then
        echo "  in sync"
    else
        echo
        echo "  $drift file(s) differ. Legitimate reasons: a repo-only tool"
        echo "  (rerecord.py), or a fix committed here and not yet installed."
        echo "  Anything else means the two have diverged - decide which is right,"
        echo "  and remember the installed copy needs its digest re-recorded."
    fi
fi

echo
# Added 2026-10-19 after an upgrade run failed twice on the same package.
# minerva reads recipes from /var/lib/minerva/recipes, NOT from this repo, so
# a recipe fix committed here has no effect until it is copied into the
# store. Nothing reported that: the check above only compares minerva's own
# modules, so the repo looked clean while the live recipe was unchanged.
# Overridable so this check can be exercised against a known-good store as
# well as a drifted one. The first attempt at testing it pointed a COPY of
# this script at a fake store, which silently compared against the wrong repo
# root and reported all 324 recipes as store-only - a broken harness reading
# as a broken system. Run in place, with this variable, instead.
STORE=${MINERVA_RECIPE_STORE:-/var/lib/minerva/recipes}
echo "repo vs $STORE"
if [ ! -d "$STORE" ]; then
    echo "  (no recipe store here; nothing to compare)"
else
    rdrift=0
    for d in recipes/*/; do
        name=$(basename "$d")
        [ -f "$d/recipe" ] || continue
        if [ ! -f "$STORE/$name/recipe" ]; then
            printf '  repo only   %s\n' "$name"; rdrift=$((rdrift + 1))
        elif ! cmp -s "$d/recipe" "$STORE/$name/recipe"; then
            printf '  DIFFERS     %s\n' "$name"; rdrift=$((rdrift + 1))
        fi
    done
    for d in "$STORE"/*/; do
        name=$(basename "$d")
        [ -f "$d/recipe" ] || continue
        [ -f "recipes/$name/recipe" ] || { printf '  store only  %s\n' "$name"; rdrift=$((rdrift + 1)); }
    done
    if [ "$rdrift" = 0 ]; then
        echo "  in sync ($(find recipes -mindepth 2 -maxdepth 2 -name recipe | wc -l) recipes)"
    else
        echo
        echo "  $rdrift recipe(s) differ. The STORE is what minerva builds from."
        echo "  A recipe fixed here and not copied there does nothing at all -"
        echo "  which is how the xorgproto header fix failed twice in a row."
    fi
fi

echo
[ "$fail" = 0 ] && echo "all suites passed" || echo "SUITES FAILED"
exit $fail
