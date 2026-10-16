#!/bin/bash
# Rebuild athenadria-icon's source tarball from the tracked artwork.
#
#     bash regenerate-source.sh
#
# The tarball is NOT in git - the repo's convention (see linux-firmware-amd)
# is recipe + regenerate script tracked, archive rebuilt. Unlike that package
# there is no upstream to re-fetch from: the artwork IS the source, so files/
# is tracked and this assembles it.
#
# WHAT MAKES THE DIGEST REPRODUCIBLE, AND WHAT BROKE IT TWICE
#
# Sorted names, a fixed mtime and numeric 0:0 were here from the start. Two
# more inputs were not, and the first pin this recipe carried could only ever
# be rebuilt on the one working tree that made it:
#
#   --mode  git records only the executable bit, so every other permission is
#           whatever the clone's umask gave it. The original pin was built
#           from a src/source-photo.jpg that happened to be 0600 - a mode no
#           clone can recover - and rebuilding it anywhere else produced 0644
#           and a different digest.
#
#           a+X is the part that is easy to get wrong, and getting it wrong
#           fails only under an unusual umask. go+r normalises FILES, but a
#           directory checked out under umask 077 is 0700, and go+r makes that
#           0744 - read without traverse, and a third digest. The capital X
#           adds execute to directories and to files that already have it for
#           somebody, so dirs land on 0755 and make-icon.py keeps 0755, while
#           a plain file stays 0644 whatever it arrived as. Verified identical
#           under umask 077, 027, 022, 007 and 002.
#
#   -T1     xz writes a MULTI-BLOCK stream when it is threading and a single
#           block when it is not, and the two do not compare equal. -T4 is
#           therefore not a constant: xz reduces its thread count under a
#           memory limit, and an xz built without thread support ignores -T
#           altogether. -T1 is the stream every xz produces, so it is the only
#           thread setting that is actually part of a reproducible recipe.
#           The input is 570 KiB; giving up the threads costs milliseconds.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
WORK=$(mktemp -d); trap 'rm -rf "$WORK"' EXIT
cp -a "$HERE/files" "$WORK/athenadria-icon-1.0"
cd "$WORK"
tar --sort=name --mtime='2026-10-15 00:00:00Z' --owner=0 --group=0 \
    --numeric-owner --mode='u+rw,go+r,go-w,a+X' \
    -cf - athenadria-icon-1.0 | xz -2 -T1 > "$WORK/out.tar.xz"

got=$(sha256sum "$WORK/out.tar.xz" | cut -d' ' -f1)
want=$(grep -oE '[0-9a-f]{64}' "$HERE/recipe" | head -1)
echo "rebuilt : $got"
echo "recipe  : $want"

# Compare BEFORE installing. The previous version wrote the tarball and then
# compared, so a rebuild that disagreed destroyed the pinned archive - which
# is gitignored, so the repo held no copy to restore it from. On a mismatch
# now, the archive already in place is left exactly as it was.
if [ "$got" = "$want" ]; then
    mv "$WORK/out.tar.xz" "$HERE/athenadria-icon-1.0.tar.xz"
    echo "MATCH"
else
    echo "DIFFERENT - files/ or the tar invocation moved." >&2
    echo "  $HERE/athenadria-icon-1.0.tar.xz left untouched." >&2
    exit 1
fi
