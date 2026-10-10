#!/bin/bash
# Replace /boot/grub/grub.cfg with the single-entry Athenadria menu.
# Reversible: the current file is backed up first and the path is printed.
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "run with sudo"; exit 1; }

NEW="$(dirname "$(readlink -f "$0")")/grub.cfg.new"
LIVE=/boot/grub/grub.cfg

[ -f "$NEW" ]  || { echo "missing $NEW"; exit 1; }
[ -f "$LIVE" ] || { echo "missing $LIVE - is /boot mounted?"; exit 1; }

# The menu is worthless if what it points at is not there. Check before, not after.
echo "== verifying the targets of the new entry exist"
fail=0
for f in /boot/athenadria/vmlinuz-7.2.8-pm3.efi \
         /boot/athenadria/initramfs-7.2.8-pm3.img; do
    if [ -s "$f" ]; then
        echo "   ok      $f ($(du -h "$f" | cut -f1))"
    else
        echo "   MISSING $f"; fail=1
    fi
done
[ "$fail" -eq 0 ] || { echo "refusing to install a menu pointing at missing files"; exit 1; }

# Confirm the running kernel is the one the single entry boots, so this cannot
# strand the machine on a kernel whose entry is about to be deleted.
if [ "$(uname -r)" != "7.2.8-pm3" ]; then
    echo "REFUSING: running $(uname -r), but the only entry would be 7.2.8-pm3."
    echo "Boot 7.2.8-pm3 first, confirm it is good, then run this."
    exit 1
fi

STAMP=$(date +%Y%m%d-%H%M%S)
BACKUP="/boot/grub/grub.cfg.bak-$STAMP"
cp -a "$LIVE" "$BACKUP"
echo "== backed up  $BACKUP"

install -m 644 "$NEW" "$LIVE"
echo "== installed  $LIVE"
echo
echo "entries now:"
grep '^menuentry' "$LIVE" | sed 's/^/   /'
echo
echo "To undo:  sudo cp -a $BACKUP $LIVE"
