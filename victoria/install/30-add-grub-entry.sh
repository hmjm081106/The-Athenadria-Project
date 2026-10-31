#!/bin/bash
# Stage 4 - add a NON-DEFAULT GRUB entry that boots the real encrypted root with
# Victoria as init. Run with sudo. It clones entry 0's exact kernel line (so the
# LUKS/LVM/btrfs UUIDs stay correct) and only appends `init=/sbin/victoria`,
# reusing the existing initramfs - dracut still unlocks the disk and mounts the
# root, then hands off to Victoria. systemd stays `default=0`: the way back in is
# simply picking the top menu entry. grub.cfg is HAND-WRITTEN here, so we edit it
# directly and never run grub-mkconfig. Nothing happens until you type 'yes'.
set -euo pipefail

[ "$(id -u)" = 0 ] || { echo "run with sudo."; exit 1; }
GRUB=/boot/grub/grub.cfg
[ -f "$GRUB" ] || { echo "no $GRUB"; exit 1; }
[ -x /usr/sbin/victoria ] || { echo "/sbin/victoria not installed - run 20-install-victoria.sh first"; exit 1; }

TITLE="Athenadria - Victoria init (systemd is still the default)"
if grep -qF "$TITLE" "$GRUB"; then echo "Victoria entry already present - nothing to do."; exit 0; fi

LINUX=$(grep -m1 -E '^[[:space:]]*linux[[:space:]]'  "$GRUB" || true)
INITRD=$(grep -m1 -E '^[[:space:]]*initrd[[:space:]]' "$GRUB" || true)
[ -n "$LINUX" ] && [ -n "$INITRD" ] || { echo "could not read entry 0's linux/initrd lines"; exit 1; }
VLINUX="$LINUX init=/sbin/victoria"

TS=$(date +%s); BAK="$GRUB.bak.$TS"

confirm() {
    echo; echo "=========================================================="
    echo "  ABOUT TO: $1"
    echo "=========================================================="
    printf "  Type 'yes' to proceed (anything else aborts): "
    read -r ans; [ "$ans" = "yes" ] || { echo "  aborted - nothing changed."; exit 1; }
}

echo "Backup:   $BAK"
echo "Default:  stays 0 (systemd) - unchanged"
echo "New entry to APPEND:"
echo "  menuentry \"$TITLE\" {"
echo "   $VLINUX"
echo "   $INITRD"
echo "  }"
confirm "back up grub.cfg and append the (non-default) Victoria boot entry"

cp -a "$GRUB" "$BAK"
cat >> "$GRUB" <<EOF

menuentry "$TITLE" {
   $VLINUX
   $INITRD
}
EOF

echo
echo "== done. Added a non-default 'Victoria init' entry; systemd stays default=0."
echo "   grub.cfg backup: $BAK"
echo
echo "   SAFE ORDER before trusting Victoria:"
echo "     1. Reboot ONCE into the default (systemd) entry - confirm the box still"
echo "        boots after the eudev/elogind swap. If it doesn't, restore with:"
echo "            cp -a $BAK $GRUB   (and restore /var/backups/victoria-preinstall/<ts>)"
echo "     2. Then reboot and pick the 'Victoria init' entry."
echo "        Add 'victoria.rescue' to that entry's kernel line (press 'e' in GRUB)"
echo "        for a root console shell if the desktop does not come up."
echo "     3. Once up:  victoria-online   (confirms Victoria is PID 1 + healthy)"
echo "     Worst case, the way back is always: reboot -> top menu entry (systemd)."