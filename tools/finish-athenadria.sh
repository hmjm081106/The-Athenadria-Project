#!/bin/bash
# Finish the outstanding Athenadria work that needs root, in one pass:
#
#     sudo bash ~/build-work/finish-athenadria.sh
#
#   1. select bfq on the USB root (runtime only, resets at boot)
#   2. deploy and build the athenadria-icon recipe, install it system wide
#   3. minerva export the 2 packages the repo cannot supply at the installed
#      version (linux-firmware-amd, mesa) - without this a fresh install comes
#      up without them. Skipped when the cached artifact is already current.
#   4. audit the WHOLE binary package cache: one artifact per installed
#      package, no older than the install that produced it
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
cur=$(sed -n 's/.*\[\([a-z-]*\)\].*/\1/p' /sys/block/sda/queue/scheduler)
if [ "$cur" = bfq ]; then
    echo "   already bfq"
else
    modprobe bfq 2>/dev/null || true
    if grep -Fq bfq /sys/block/sda/queue/scheduler; then
        echo bfq > /sys/block/sda/queue/scheduler
        now=$(sed -n 's/.*\[\([a-z-]*\)\].*/\1/p' /sys/block/sda/queue/scheduler)
        echo "   $cur -> $now   (runtime only; resets at boot, by design)"
    else
        echo "   bfq not offered by this kernel - skipped" >&2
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
# The check I wrongly believed step 3 was doing. Step 3 only ever looks at two
# names; this looks at every installed package and answers the question the
# installer actually depends on: is there exactly one artifact per package, at
# the installed version, no older than the install that produced it?
#
# Read-only and cheap - it stats, it does not hash, so it is not a substitute
# for `minerva verify`. It reports rather than exports: re-exporting an
# arbitrary package here could mean recompressing the 2.9 GB athenadria-base
# unattended, which is the operator's call, not this script's.
cur=0; miss=0; stale=0; nometa=0; bad=''
for d in /var/lib/minerva/db/*/; do
    p=$(basename "$d")
    ver=''; rel=''; inst=''
    if [ -f "$d/meta" ]; then
        ver=$(sed -n 's/^version=//p' "$d/meta")
        rel=$(sed -n 's/^release=//p' "$d/meta")
        inst=$(sed -n 's/^installed=//p' "$d/meta")
    fi
    case $inst in ''|*[!0-9]*) inst='' ;; esac
    if [ -z "$ver" ] || [ -z "$rel" ] || [ -z "$inst" ]; then
        nometa=$((nometa+1)); bad="$bad\n     no usable meta   $p"; continue
    fi
    art="$CACHE/$p-$ver-$rel.mnv.zst"
    if [ ! -f "$art" ]; then
        miss=$((miss+1)); bad="$bad\n     no artifact      $p-$ver-$rel"
    elif [ "$(stat -c %Y "$art")" -lt "$inst" ]; then
        stale=$((stale+1)); bad="$bad\n     older than install $p-$ver-$rel"
    else
        cur=$((cur+1))
    fi
done
echo "   $cur current, $miss missing, $stale stale, $nometa without usable meta"
if [ -n "$bad" ]; then
    printf '   the installer would ship an incomplete set:%b\n' "$bad"
    printf '   fix with:  sudo minerva export <name>   (per package listed)\n'
fi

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
# The GRUB collapse to a single entry was DECLINED on 2026-10-15 - the user
# wants the fallback menu. It was replaced by grub-rotate.py, which keeps the
# running kernel as "Athenadria" plus 4 named backups. That only needs running
# after you BUILD AND BOOT a new kernel, not after an ordinary reboot, so it
# is not listed as outstanding here. Do not re-add grub-one.sh to this list.
printf '  - installer end-to-end rehearsal: needs ~25 GB, this USB has %s free\n' \
       "$(df -h / | awk 'NR==2{print $4}')"
printf '\nAfter building and booting a NEW kernel (not needed otherwise):\n'
printf '  sudo python3 -I /sources/pm5build/grub-rotate.py\n'
