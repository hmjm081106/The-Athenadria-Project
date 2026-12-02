#!/bin/bash
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
# Finish the outstanding Athenadria work that needs root, in one pass:
#
#     sudo bash ~/build-work/finish-athenadria.sh
#
#   1. select bfq on the root disk (runtime only, resets at boot)
#   2. deploy and build the athenadria-icon recipe, install it system wide
#   3. minerva export the 2 packages the repo cannot supply at the installed
#      version (linux-firmware-amd, mesa) - without this a fresh install comes
#      up without them. Skipped when the cached artifact is already current.
#   4. audit the WHOLE binary package cache by CONTENT: does each cached
#      archive hold the files that are actually installed?
#   5. rebuild the icon caches
#   6. re-run the readiness plan and REQUIRE 0 missing
#   7. minerva verify
#
# Idempotent: every step checks whether it has already been done. Nothing is
# deleted. It stops at the first failure rather than carrying on.
set -euo pipefail

REPO=/home/athenadriauser/src/athenadria
# minerva-entrypoint.py does `sys.path.insert(0,"/usr/lib")` - it loads the
# INSTALLED minerva, exactly like /usr/bin/minerva, so there is no repo-path
# advantage and the plain command is the honest thing to call. /usr/lib/minerva
# is in sync with the repo (only rerecord.py, a tool build/export never touch,
# differs), and it does have export.py.
MV=minerva
RECIPES=/var/lib/minerva/recipes

[ "$(id -u)" = 0 ] || { echo "needs root: sudo bash $0" >&2; exit 1; }
[ -d "$REPO" ] || { echo "no repo at $REPO" >&2; exit 1; }

step() { printf '\n=== %s ===\n' "$1"; }

step "1. I/O scheduler"
# The root disk is not always sda: a plain USB install sits straight on sda,
# but an installed system can have LUKS+LVM between the root filesystem and
# the physical disk (e.g. /dev/mapper/athenadria-root -> luks-... -> nvme0n1).
# `lsblk -s` walks that whole dependency chain; its last line is always the
# physical disk, on any of these layouts. findmnt's SOURCE for a btrfs
# subvolume carries a trailing "[/@]" that is not part of the device path, so
# strip it before resolving.
root_src=$(findmnt -no SOURCE / | sed 's/\[.*//')
root_src=$(readlink -f "$root_src")
disk=$(lsblk -snro NAME "$root_src" 2>/dev/null | tail -1)
sched="/sys/block/$disk/queue/scheduler"
if [ -z "$disk" ] || [ ! -e "$sched" ]; then
    echo "   could not resolve the root disk's scheduler path - skipped" >&2
else
    cur=$(sed -n 's/.*\[\([a-z-]*\)\].*/\1/p' "$sched")
    if [ "$cur" = bfq ]; then
        echo "   already bfq ($disk)"
    else
        modprobe bfq 2>/dev/null || true
        if grep -Fq bfq "$sched"; then
            echo bfq > "$sched"
            now=$(sed -n 's/.*\[\([a-z-]*\)\].*/\1/p' "$sched")
            echo "   $disk: $cur -> $now   (runtime only; resets at boot, by design)"
        else
            echo "   bfq not offered by this kernel - skipped" >&2
        fi
    fi
fi

step "2. athenadria-icon package"
if $MV info athenadria-icon >/dev/null 2>&1; then
    echo "   already installed"
else
    install -d "$RECIPES/athenadria-icon"
    install -m644 "$REPO"/recipes/athenadria-icon/recipe \
                  "$REPO"/recipes/athenadria-icon/README \
                  "$REPO"/recipes/athenadria-icon/athenadria-icon-1.0.tar.xz \
                  "$RECIPES/athenadria-icon/"
    echo "   recipe deployed, building"
    # minerva build takes the PATH TO THE RECIPE FILE, not the package name:
    # Recipe() does os.path.abspath(arg), so a bare name resolves against cwd.
    $MV build --install "$RECIPES/athenadria-icon/recipe"
    # prove it actually landed, rather than trusting the exit code
    n=$(find /usr/share/icons/hicolor -name 'athenadria.*' | wc -l)
    [ "$n" -ge 9 ] || { echo "   only $n icon files installed, expected >=9" >&2; exit 1; }
    echo "   $n files in hicolor"
fi

step "3. export the packages no recipe can supply"
[ -f /usr/lib/minerva/export.py ] || { echo "   installed minerva has no export.py" >&2; exit 1; }
CACHE=/var/cache/minerva/packages
# These two are rebuilt from the INSTALLED system rather than from a recipe,
# and this loop used to run unconditionally: 110 MB recompressed and written
# to the USB on every boot to produce files byte-identical to the ones already
# there. The export is only owed once the package has been (re)installed since
# its artifact was written, so the guard keys off db meta - the exact
# version-release, and the `installed` epoch.
#
# The guard may only ever SKIP work it can prove is already done. Anything
# missing, unreadable or not a plain integer therefore falls through to the
# export; it never skips on a value it did not understand.
for p in linux-firmware-amd mesa; do
    printf '   %-20s ' "$p"
    meta=/var/lib/minerva/db/$p/meta
    ver=''; rel=''; inst=''
    if [ -f "$meta" ]; then
        ver=$(sed -n 's/^version=//p' "$meta")
        rel=$(sed -n 's/^release=//p' "$meta")
        inst=$(sed -n 's/^installed=//p' "$meta")
    fi
    # a non-numeric or empty epoch must not reach the arithmetic test below,
    # which would abort the whole script under `set -e`
    case $inst in ''|*[!0-9]*) inst='' ;; esac
    art="$CACHE/$p-$ver-$rel.mnv.zst"
    if [ -n "$ver" ] && [ -n "$rel" ] && [ -n "$inst" ] && [ -f "$art" ] \
       && [ "$(stat -c %Y "$art")" -ge "$inst" ]; then
        echo "already current"
        continue
    fi
    if $MV export "$p" --quiet; then echo "exported"; else echo "FAILED" >&2; exit 1; fi
done

step "4. binary package cache audit"
# This was a timestamp rule - artifact older than the install that produced
# it - and on 2026-10-19 it was measured to be wrong in both directions:
#
#   * it cried wolf, because `minerva build` writes the artifact and THEN
#     records the install, so every freshly built package looks older than
#     its own install by a few seconds. orrery and orrery3d were both flagged
#     as shipping "an incomplete set" with all 36 of their digests matching.
#   * it never saw the real case. athenadria-base's build.py was edited in
#     place and its digest re-recorded, never reinstalled, so the artifact's
#     timestamp stayed newer than the install while the archive still held
#     the build.py from before the /usr/local lint fix. A fresh install from
#     this cache would have rejected six of Athenadria's own recipes.
#
# It now compares content. Three kinds of difference are not debt - caches
# the installer regenerates, records with no digest, and a path the archive
# carries as a symlink - each documented in audit_cache with the case that
# taught it. It still reports rather than exports: re-exporting
# athenadria-base means recompressing 2.9 GB, which is the operator's call.
audit=$(python3 -I "$REPO/bin/athenadria-packages" --audit-cache 2>&1) || true
printf '%s\n' "$audit" | sed 's/^/   /'

step "5. icon caches"
if command -v gtk-update-icon-cache >/dev/null; then
    gtk-update-icon-cache -f -t /usr/share/icons/hicolor >/dev/null 2>&1 || true
    echo "   hicolor cache rebuilt"
fi

step "6. readiness plan"
plan=$(mktemp); trap 'rm -f "$plan"' EXIT
python3 -I "$REPO/bin/athenadria-packages" --plan > "$plan" 2>&1 || true
sel=$(sed -n 's/^packages *\([0-9]*\) selected.*/\1/p' "$plan" | head -1)
if grep -Fq 'cannot supply at the installed version' "$plan"; then
    echo "   STILL MISSING packages:"
    sed -n '/cannot supply at the installed version/,/^$/p' "$plan" | sed 's/^/     /'
    exit 1
fi
echo "   $sel packages selected, 0 missing"

step "7. verify"
$MV verify 2>&1 | tail -3 | sed 's/^/   /'

printf '\nDone. Still outstanding and NOT done here:\n'
# 2026-10-19: the GRUB menu was collapsed to a SINGLE entry and the five
# retired kernels were deleted. The 2026-10-15 decision to keep a fallback
# rotation was reversed. Neither grub-rotate.py nor grub-one.sh is correct
# any more: both rebuild a menu pointing at kernels that no longer exist on
# disk. Adding a kernel is now a hand edit of /boot/grub/grub.cfg, which
# carries the live cmdline to copy. Do not re-add either script to this list.
printf '  - installer end-to-end rehearsal: needs ~25 GB, root has %s free\n' \
       "$(df -h / | awk 'NR==2{print $4}')"
printf '\nAfter building a NEW kernel (not needed otherwise):\n'
printf '  install the image + initramfs under /boot/athenadria/, then edit the\n'
printf '  single menuentry in /boot/grub/grub.cfg by hand - copy the kernel\n'
printf '  cmdline from the entry already there.\n'
printf '  Do NOT run grub-rotate.py or grub-one.sh: they rebuild a menu of\n'
printf '  kernels that were deleted on 2026-10-19.\n'
