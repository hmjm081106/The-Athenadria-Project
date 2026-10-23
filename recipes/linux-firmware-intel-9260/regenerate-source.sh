#!/bin/bash
# Rebuild linux-firmware-intel-9260's source tarball from upstream, byte-identically.
#
#     bash regenerate-source.sh [commit]
#
# The recipe pins a digest, so this has to be deterministic: sorted names, a
# fixed mtime, numeric 0:0 ownership and the same xz level. Run it to verify
# the vendored tarball really is those two files at that commit. Same commit
# as linux-firmware-amd's regenerate-source.sh, on purpose - one upstream
# snapshot for both.
set -euo pipefail
COMMIT=${1:-d5455717ead0affc6116809d8c6e71f95c63e8e1}
HERE=$(cd "$(dirname "$0")" && pwd)
WORK=$(mktemp -d); trap 'rm -rf "$WORK"' EXIT

git clone --no-checkout \
    https://git.kernel.org/pub/scm/linux/kernel/git/firmware/linux-firmware.git \
    "$WORK/lf"
cd "$WORK/lf"
git checkout "$COMMIT" -- intel/ibt-18-16-1.sfi intel/ibt-18-16-1.ddc
tar --sort=name --mtime='2026-10-14 00:00:00Z' --owner=0 --group=0 \
    --numeric-owner -cf - intel/ibt-18-16-1.sfi intel/ibt-18-16-1.ddc \
    | xz -2 -T4 > "$WORK/out.tar.xz"

echo
echo "rebuilt : $(sha256sum "$WORK/out.tar.xz" | cut -d' ' -f1)"
echo "recipe  : $(grep -oE '[0-9a-f]{64}' "$HERE/recipe" | head -1)"
if [ "$(sha256sum "$WORK/out.tar.xz" | cut -d' ' -f1)" = "$(grep -oE '[0-9a-f]{64}' "$HERE/recipe" | head -1)" ]; then
    echo "MATCH - the vendored tarball is exactly upstream at $COMMIT"
else
    echo "DIFFERENT - upstream, the commit or the tar invocation has moved"
    exit 1
fi
