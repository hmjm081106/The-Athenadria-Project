#!/bin/bash
# Finish the systemd-261 restore: put back the base files that
# "minerva remove eudev elogind" deleted because they were shared with
# athenadria-base (symlinks are removed unconditionally; .rules files that are
# byte-identical to eudev's match its digest and get removed too).
#
# Safe to run now: the packages are already gone, so this restore is the last
# word - nothing will delete these again. Idempotent.
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "run as root (sudo)."; exit 1; }

B=/var/backups/victoria-preinstall/1793240113
[ -d "$B" ] || { echo "backup set $B not found - aborting."; exit 1; }

n=0
while IFS= read -r f; do
    if [ ! -e "$f" ] && [ ! -L "$f" ]; then
        mkdir -p "$(dirname "$f")"
        cp -a "$B$f" "$f"
        echo "  restored $f"
        n=$((n+1))
    fi
done < <(cd "$B" && find . \( -type f -o -type l \) | sed 's#^\.##' | sort)
echo "restored $n missing file(s)."

ldconfig
echo
echo "=== verify ==="
printf '  libudev.so.1 -> '; readlink /usr/lib/libudev.so.1 || echo '(MISSING)'
printf '  libudev.so   -> '; readlink /usr/lib/libudev.so   || echo '(MISSING)'
printf '  60-persistent-storage.rules: '; [ -e /usr/lib/udev/rules.d/60-persistent-storage.rules ] && echo present || echo MISSING
printf '  64-btrfs.rules: ';            [ -e /usr/lib/udev/rules.d/64-btrfs.rules ] && echo present || echo MISSING
echo '  --- minerva verify athenadria-base (want: clean / no missing) ---'
minerva verify athenadria-base 2>&1 | tail -6
