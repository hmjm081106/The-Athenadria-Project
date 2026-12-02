#!/bin/bash
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
# AMD support, the userspace half: firmware blobs and a mesa that can render.
#
#     sudo bash /home/athenadriauser/build-work/install-amd-userspace.sh
#
# Install the kernel (install-pm4.sh) before or after this; the two halves are
# independent. Neither is any use without the other, but neither breaks
# anything on its own either.
#
# WHAT GOES IN
#
#   linux-firmware-amd 20261014   722 files, 27 MB. All 699 amdgpu blobs that
#                                 upstream publishes, 13 microcode files and
#                                 the PSP/SEV set. amdgpu REFUSES TO PROBE
#                                 without the blobs for the card it finds, so
#                                 this is the difference between a working GPU
#                                 and a black screen - not between fast and
#                                 slow.
#   mesa 26.2.4-2                 the same mesa, rebuilt with radeonsi, r600,
#                                 r300 and RADV. An upgrade in place of
#                                 26.2.4-1, same version, release bumped.
#
# WHY MESA IS THE RISKY ONE, AND HOW THAT IS CHECKED
#
# This machine renders on iris (Intel) and the NVIDIA driver, and mesa is in
# that path. A rebuild that quietly broke iris would break the desktop. So
# gl-smoke runs afterwards on BOTH driver paths: it creates a real GL context,
# clears an FBO to Athenadria gold and reads the pixel back. Recorded before
# this script was written, with mesa 26.2.4-1:
#
#   NVIDIA path : NVIDIA GeForce RTX 5060 Laptop GPU/PCIe/SSE2, 595.99.02
#   mesa path   : Mesa Intel(R) Graphics (ARL), Mesa 26.2.4
#   both        : pixel (212 175 55), gl error none, exit 0
#
# Anything other than that afterwards is a regression, and minerva keeps the
# previous archive, so `minerva install` of mesa-26.2.4-1 puts it back.
set -uo pipefail

W=/home/athenadriauser/build-work
REPO=/home/athenadriauser/src/athenadria
RECIPES=/var/lib/minerva/recipes
PKGDIR=/var/cache/minerva/packages
LOG=$W/amd-install.log
SMOKE=$W/gl-smoke/gl-smoke

[ "$(id -u)" -eq 0 ] || { echo "run with sudo" >&2; exit 1; }

exec > >(tee -a "$LOG") 2>&1
echo
echo "######## $(date -u +%FT%TZ) AMD userspace: firmware and mesa"
say() { printf '\n== %s\n' "$*"; }

say "A   preflight"
fatal=0
declare -A ARCHIVE
for p in linux-firmware-amd mesa; do
    # Built archives live in the session's build output; fall back to the
    # package repository, which is where an exported copy would be.
    set -- "$W"/amd-packages/$p-[0-9]*.mnv.zst
    [ -e "$1" ] || set -- "$PKGDIR"/$p-[0-9]*.mnv.zst
    if [ ! -e "$1" ]; then echo "      !! no archive for $p"; fatal=1; continue; fi
    if [ "$#" -gt 1 ]; then
        echo "      !! $# archives match $p, refusing to guess"
        printf '         %s\n' "$@"; fatal=1; continue
    fi
    ARCHIVE[$p]=$1
    printf '      %-20s %s (%s)\n' "$p" "$(basename "$1")" "$(du -h "$1" | cut -f1)"
done

# Prove each archive is the one intended, from its contents. Snapshot the
# listing to a file and grep the file - `tar | grep -q` under pipefail reports
# 141 because grep exits at the first match, which has cost this project three
# false failures in one day.
LST=$(mktemp); trap 'rm -f "$LST"' EXIT
if [ -n "${ARCHIVE[linux-firmware-amd]:-}" ]; then
    tar -tf "${ARCHIVE[linux-firmware-amd]}" > "$LST"
    n_gpu=$(grep -c 'firmware/amdgpu/.*\.bin$' "$LST")
    n_uc=$(grep -c 'firmware/amd-ucode/microcode' "$LST")
    printf '      firmware archive     %s amdgpu blobs, %s microcode files\n' "$n_gpu" "$n_uc"
    [ "$n_gpu" -gt 600 ] && [ "$n_uc" -ge 5 ] \
        || { echo "      !! that is not the expected firmware set"; fatal=1; }
fi
if [ -n "${ARCHIVE[mesa]:-}" ]; then
    tar -tf "${ARCHIVE[mesa]}" > "$LST"
    for f in radeonsi_dri.so r600_dri.so r300_dri.so radeon_icd.x86_64.json iris_dri.so; do
        if [ "$(grep -c "$f" "$LST")" -gt 0 ]; then
            printf '      mesa archive         has %s\n' "$f"
        else
            printf '      mesa archive         !! MISSING %s\n' "$f"; fatal=1
        fi
    done
fi
[ -x "$SMOKE" ] || { echo "      !! $SMOKE is not built; compile it first:"; \
    echo "         gcc -O1 -o $SMOKE $W/gl-smoke/gl-smoke.c -lEGL -lGL"; fatal=1; }
[ "$fatal" -eq 0 ] || { echo; echo "!!!! preflight failed, nothing installed"; exit 1; }

say "B   recipe library"
for r in linux-firmware-amd mesa; do
    [ -f "$REPO/recipes/$r/recipe" ] \
        && install -Dm644 "$REPO/recipes/$r/recipe" "$RECIPES/$r/recipe" \
        && echo "      recorded $r"
done

say "C   installing"
failed=""
for p in linux-firmware-amd mesa; do
    minerva install "${ARCHIVE[$p]}" || { echo "!!!! $p FAILED"; failed="$failed $p"; break; }
done
ldconfig
[ -n "$failed" ] && { echo; echo "!!!! failed:$failed"; exit 1; }
printf '      packages now: %s\n' "$(minerva list | wc -l)"

say "D   did the AMD renderers land on disk?"
for f in /usr/lib/dri/radeonsi_dri.so /usr/lib/dri/r600_dri.so /usr/lib/dri/r300_dri.so \
         /usr/share/vulkan/icd.d/radeon_icd.x86_64.json /usr/lib/dri/iris_dri.so; do
    if [ -e "$f" ]; then printf '      %-52s %s KiB\n' "$f" "$(( $(stat -Lc%s "$f") / 1024 ))"
    else printf '      %-52s MISSING\n' "$f"; fi
done
# The firmware the kernel will ask for, counted against what is now installed.
printf '      /usr/lib/firmware/amdgpu: %s files\n' "$(ls /usr/lib/firmware/amdgpu 2>/dev/null | wc -l)"
printf '      /usr/lib/firmware/amd-ucode: %s files\n' "$(ls /usr/lib/firmware/amd-ucode 2>/dev/null | wc -l)"

say "E   does this machine still render? (the regression that would matter)"
echo "    --- NVIDIA path, expect RTX 5060 / 595.99.02 ---"
"$SMOKE" 2>&1 | sed 's/^/      /'; nv=$?
echo "    --- mesa path, expect Mesa Intel(R) Graphics (ARL) / Mesa 26.2.4 ---"
__EGL_VENDOR_LIBRARY_FILENAMES=/usr/share/glvnd/egl_vendor.d/50_mesa.json \
    "$SMOKE" 2>&1 | sed 's/^/      /'; me=$?
if [ "$nv" -eq 0 ] && [ "$me" -eq 0 ]; then
    echo "      both paths rendered the expected pixel - no regression"
else
    echo "      !! a driver path FAILED (nvidia=$nv mesa=$me)."
    echo "         Put the old mesa back with:"
    echo "           minerva install $PKGDIR/mesa-26.2.4-1.mnv.zst"
fi

say "F   the whole report, for a kernel that is not running yet"
# --kernel takes a path, so pm4 can be judged before it is booted.
if [ -f /boot/config-7.2.8-pm4 ]; then K=7.2.8-pm4
else K=/sources/pm4build/linux-7.2.8/.config; fi
python3 -I "$REPO/bin/athenadria-drivers" --kernel "$K" --cpu amd --gpu amd --family 25 2>&1 \
    | sed -n '/^cpu: amd/,$p' | sed 's/^/      /'

say "G   still consistent?"
minerva verify 2>&1 | grep -vE '^\s+(modified|missing|…)' | tail -5 | sed 's/^/      /' || true

echo
echo "== AMD userspace done."
echo
echo "   Still to do, in either order:"
echo "     - sudo bash /sources/pm4build/install-pm4.sh   (the kernel half)"
echo "     - re-export so a fresh install carries all this:"
echo "         sudo bash $W/install-readiness-1.sh"
echo "   Log: $LOG"
