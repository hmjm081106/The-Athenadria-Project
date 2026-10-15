#!/bin/bash
# Rebuild athenadria-icon's source tarball from the tracked artwork.
#
#     bash regenerate-source.sh
#
# The tarball is NOT in git - the repo's convention (see linux-firmware-amd)
# is recipe + regenerate script tracked, archive rebuilt. Unlike that package
# there is no upstream to re-fetch from: the artwork IS the source, so files/
# is tracked and this assembles it. Deterministic - sorted names, fixed mtime,
# numeric 0:0 - so the digest the recipe pins is reproducible.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
WORK=$(mktemp -d); trap 'rm -rf "$WORK"' EXIT
cp -a "$HERE/files" "$WORK/athenadria-icon-1.0"
cd "$WORK"
tar --sort=name --mtime='2026-10-15 00:00:00Z' --owner=0 --group=0 \
    --numeric-owner -cf - athenadria-icon-1.0 | xz -2 -T4 > "$HERE/athenadria-icon-1.0.tar.xz"
got=$(sha256sum "$HERE/athenadria-icon-1.0.tar.xz" | cut -d' ' -f1)
want=$(grep -oE '[0-9a-f]{64}' "$HERE/recipe" | head -1)
echo "rebuilt : $got"
echo "recipe  : $want"
[ "$got" = "$want" ] && echo "MATCH" || { echo "DIFFERENT - files/ or the tar invocation moved"; exit 1; }
