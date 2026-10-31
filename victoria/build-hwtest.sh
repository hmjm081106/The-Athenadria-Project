#!/bin/bash
# Repack the Victoria integration root as a HARDWARE-TEST initramfs: same stack
# (eudev+dbus+elogind under Victoria), but it reports the stack and drops to a
# shell on the screen instead of powering off, so you can see it booted clean.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$HERE/initramfs-int"
OUT="$HERE/victoria-hwtest.cpio.gz"
[ -d "$ROOT/usr/libexec" ] || { echo "run build-integration.sh first (need the assembled root)"; exit 1; }

cat > "$ROOT/etc/rc.proof" <<'PROOF'
export DBUS_SYSTEM_BUS_ADDRESS=unix:path=/run/dbus/system_bus_socket
echo
echo "================ VICTORIA on real hardware ================"
echo "PID 1: $(</proc/1/comm)"
victoriactl status
udevadm trigger --type=devices --action=add 2>/dev/null
udevadm settle --timeout=8
echo "udev devices: $(udevadm info --export-db 2>/dev/null | grep -c '^P:')"
for i in 1 2 3 4 5 6; do [ -S /run/dbus/system_bus_socket ] && break; sleep 1; done
dbus-send --system --print-reply --dest=org.freedesktop.DBus /org/freedesktop/DBus org.freedesktop.DBus.ListNames >/dev/null 2>&1 && echo "dbus: UP"
for i in 1 2 3 4 5 6 7 8; do loginctl list-seats 2>/dev/null | grep -q seat && break; sleep 1; done
echo "elogind seats:"; loginctl list-seats 2>&1 | head -4
echo "=========================================================="
echo "No error spew above  ->  Victoria booted CLEAN on real hardware."
echo "Shut down cleanly with:   kill -TERM 1    then reboot into Athenadria."
echo
exec /bin/bash -i
PROOF

( cd "$ROOT" && find . -print0 | cpio --null --quiet -o -H newc ) | gzip -9 > "$OUT"
ls -la "$OUT"
