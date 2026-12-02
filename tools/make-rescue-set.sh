#!/bin/bash
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
# Build the rescue set: everything about Athenadria that cannot be downloaded
# again, in one file.
#
#     bash tools/make-rescue-set.sh [outdir]
#
# Default outdir is ~/athenadria-rescue. No root needed - every source is
# world-readable.
#
# WHY THIS EXISTS. Measured 2026-10-19: `git remote` was empty, 300 of 323
# recipes were tracked nowhere, and the 6.6 GB package cache that could
# rebuild the system sat on the same USB stick as everything else. One device
# failure would have taken the lot. The recipes are in git now; this covers
# the rest, and covers git itself for as long as there is no remote.
#
# It is a script rather than a file because a backup made once is a backup of
# a moment that has passed. Re-run it, then copy the archive somewhere that
# is not this stick.
set -euo pipefail

REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
OUT=${1:-/home/athenadriauser/athenadria-rescue}
STAMP=$(date +%Y%m%d)
WORK=$OUT/staging-$STAMP
ARCHIVE=$OUT/athenadria-rescue-$STAMP.tar.zst

# Anything bigger than this in the recipe store is a build output, not source.
# Currently exactly two files: orrery3d and minerva3d, 113 MiB each, both
# rebuildable from sources that ARE included.
MAXSIZE=8M   # find syntax: M is mebibytes, lowercase m is not valid

rm -rf "$WORK"
mkdir -p "$WORK"

echo "== the git repository, all branches and history"
git -C "$REPO" bundle create "$WORK/repo.bundle" --all 2>&1 | sed 's/^/   /'

echo "== the recipe store"
find /var/lib/minerva/recipes -type f -size +$MAXSIZE -printf '%s\t%p\n' \
    | sort -rn > "$WORK/EXCLUDED-build-outputs.txt"
rsync -a --exclude-from=<(awk -F'\t' '{print "/"$2}' "$WORK/EXCLUDED-build-outputs.txt") \
      /var/lib/minerva/recipes "$WORK/"
printf '   %s recipes, %s build output(s) left out\n' \
       "$(find "$WORK/recipes" -name recipe -type f | wc -l)" \
       "$(wc -l < "$WORK/EXCLUDED-build-outputs.txt")"

echo "== the installed-package database"
rsync -a /var/lib/minerva/db "$WORK/"
printf '   %s packages\n' "$(find "$WORK/db" -maxdepth 1 -mindepth 1 -type d | wc -l)"

echo "== manifest and checksums"
{
    printf 'ATHENADRIA RESCUE SET - %s\n\n' "$(date -u '+%Y-%m-%d %H:%M UTC')"
    printf 'repo.bundle   %s commits, HEAD %s\n' \
           "$(git -C "$REPO" log --oneline --all | wc -l)" \
           "$(git -C "$REPO" rev-parse --short HEAD)"
    printf '              restore with:  git clone repo.bundle athenadria\n'
    printf 'recipes/      %s recipes -> /var/lib/minerva/recipes\n' \
           "$(find "$WORK/recipes" -name recipe -type f | wc -l)"
    printf 'db/           %s packages -> /var/lib/minerva/db\n' \
           "$(find "$WORK/db" -maxdepth 1 -mindepth 1 -type d | wc -l)"
    printf '\nLEFT OUT ON PURPOSE\n'
    printf '  the build outputs in EXCLUDED-build-outputs.txt (rebuildable)\n'
    printf '  the %s binary package cache (rebuilds from the recipes)\n' \
           "$(du -sh /var/cache/minerva/packages 2>/dev/null | cut -f1)"
    printf '  /usr/local/src build trees\n'
    printf '\nWHAT THIS DOES NOT DO\n'
    printf '  It does not make Athenadria installable. The installer has never\n'
    printf '  run end to end on real hardware. This preserves the source and the\n'
    printf '  state, not a proven path back to a running system.\n'
} > "$WORK/MANIFEST.txt"
( cd "$WORK" && find . -type f ! -name SHA256SUMS -print0 | xargs -0 sha256sum > SHA256SUMS )
printf '   %s files checksummed\n' "$(wc -l < "$WORK/SHA256SUMS")"

echo "== seal it"
tar --zstd -cf "$ARCHIVE" -C "$OUT" "staging-$STAMP"
sha256sum "$ARCHIVE" > "$ARCHIVE.sha256"
printf '   %s  %s\n' "$(du -h "$ARCHIVE" | cut -f1)" "$ARCHIVE"

echo "== verify it, because a backup nobody has restored is not a backup"
# Extracted somewhere else entirely, checksums re-checked, the bundle cloned,
# and the clone's own test suite run. A fresh clone, not the tree that built it.
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
tar --zstd -xf "$ARCHIVE" -C "$T"
( cd "$T/staging-$STAMP" && sha256sum -c SHA256SUMS --quiet )
echo "   checksums: all match after the round trip"
git clone -q "$T/staging-$STAMP/repo.bundle" "$T/clone"
printf '   clone HEAD: %s\n' "$(git -C "$T/clone" log --oneline -1)"
suites=$(bash "$T/clone/tools/run-tests.sh" 2>&1 | sed -n 's/^  total *\([0-9]*\) checks/\1/p')
printf '   the restored clone runs its own suite: %s checks\n' "${suites:-NONE}"
bash "$T/clone/tools/run-tests.sh" >/dev/null 2>&1 \
    || { echo "   the restored clone FAILS its own tests" >&2; exit 1; }
echo "   and passes."

rm -rf "$WORK"
echo
echo "done: $ARCHIVE"
echo "  it is still on the stick it is meant to survive. Copy it off."
