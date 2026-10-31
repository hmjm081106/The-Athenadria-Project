#!/bin/bash
# Add a REVERSIBLE "Victoria (test)" GRUB entry that boots Victoria + the full
# stack (eudev+dbus+elogind) from an initramfs, entirely in RAM, on your real
# hardware. It does NOT touch your encrypted root, your partitions, or your
# default boot entry. Your normal Athenadria still boots by default in 8s.
#
# REVIEW THIS, then run:   sudo bash install-victoria-test.sh
# To undo:                 sudo bash uninstall-victoria-test.sh
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "run with sudo"; exit 1; }

SRC=/home/athenadriauser/src/athenadria/victoria/victoria-hwtest.cpio.gz
ESP=/boot
GCFG="$ESP/grub/grub.cfg"

[ -f "$SRC" ]  || { echo "missing $SRC - run build-hwtest.sh first"; exit 1; }
[ -f "$GCFG" ] || { echo "missing $GCFG"; exit 1; }

# space check on the ESP
need=$(( $(stat -c%s "$SRC") / 1024 + 4096 ))
avail=$(df -k "$ESP" | awk 'NR==2{print $4}')
[ "$avail" -ge "$need" ] || { echo "not enough space on $ESP ($avail KiB free, need ~$need KiB)"; exit 1; }

# back up grub.cfg before touching it
cp -f "$GCFG" "$GCFG.before-victoria"
cp -f "$SRC" "$ESP/victoria-hwtest.cpio.gz"
echo "copied initramfs -> $ESP/victoria-hwtest.cpio.gz  (backed up grub.cfg)"

if grep -q 'Victoria (test' "$GCFG"; then
    echo "GRUB entry already present; left as-is."
else
    cat >> "$GCFG" <<'EOF'

menuentry "Victoria (test - initramfs in RAM, systemd untouched)" {
    linux  /athenadria/vmlinuz-7.2.8-pm6.efi console=tty0 rw
    initrd /victoria-hwtest.cpio.gz
}
EOF
    echo "added 'Victoria (test)' entry (default is still 0 = Athenadria)."
fi

echo
echo "DONE. Reboot. At the GRUB menu, pick 'Victoria (test...)'."
echo "Do nothing for 8s and it boots your normal Athenadria."
echo "Inside the test, shut down cleanly with:  kill -TERM 1"
