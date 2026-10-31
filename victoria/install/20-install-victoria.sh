#!/bin/bash
# Stage 3b - install Victoria itself onto the real root: the init binary, the
# control client, the confirmation tool, and the service catalog. Run with sudo.
# Installs to /sbin/victoria (NOT /sbin/init - systemd's symlink is untouched),
# so this changes nothing about how the box boots until a GRUB entry points
# init= at it (Stage 4). Nothing happens until you type 'yes'.
set -euo pipefail

[ "$(id -u)" = 0 ] || { echo "run with sudo."; exit 1; }
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"   # the victoria/ source dir

for f in victoria victoriactl victoria-online; do
    [ -f "$SRC/$f" ] || { echo "missing $SRC/$f (build victoria first)"; exit 1; }
done
[ -d "$SRC/sv.athenadria" ] || { echo "missing catalog $SRC/sv.athenadria"; exit 1; }
NSVC=$(ls -1 "$SRC"/sv.athenadria/*.conf | wc -l)

confirm() {
    echo; echo "=========================================================="
    echo "  ABOUT TO: $1"
    echo "=========================================================="
    printf "  Type 'yes' to proceed (anything else aborts): "
    read -r ans; [ "$ans" = "yes" ] || { echo "  aborted - nothing changed."; exit 1; }
}

echo "Will install:"
echo "    $SRC/victoria        -> /sbin/victoria   (= /usr/sbin/victoria)"
echo "    $SRC/victoriactl     -> /usr/bin/victoriactl"
echo "    $SRC/victoria-online -> /usr/local/bin/victoria-online"
echo "    $SRC/sv.athenadria/  -> /etc/victoria/sv/   ($NSVC services)"
echo "  (/sbin/init stays -> $(readlink /sbin/init))"

# sanity: the catalog's dbus user + machine-id must already exist on this root
MISSING=""
getent passwd messagebus >/dev/null 2>&1 || MISSING="$MISSING messagebus(user)"
[ -s /etc/machine-id ] || MISSING="$MISSING /etc/machine-id"
[ -n "$MISSING" ] && echo "  WARNING: dbus prerequisites missing:$MISSING"

confirm "install the Victoria binary + control tools + $NSVC-service catalog (systemd remains the default init)"

install -D -m0755 "$SRC/victoria"        /usr/sbin/victoria
install -D -m0755 "$SRC/victoriactl"     /usr/bin/victoriactl
install -D -m0755 "$SRC/victoria-online" /usr/local/bin/victoria-online
install -d -m0755 /etc/victoria/sv
install -m0644 "$SRC"/sv.athenadria/*.conf /etc/victoria/sv/

echo
echo "== done. Victoria installed at /sbin/victoria; catalog in /etc/victoria/sv ($NSVC)."
echo "   systemd is still PID 1 and still the default boot entry - nothing boots Victoria yet."
echo "   NEXT: run 30-add-grub-entry.sh to add a (non-default) Victoria boot entry."