#!/bin/bash
# Install the autostart installer into an Athenadria INSTALL MEDIUM root.
#
# This deliberately defaults to a staging directory and refuses to write to /.
# Arming this unit on a running system means that system launches a disk
# installer on its next boot. That is correct on install media and a disaster
# anywhere else, so the dangerous target has to be named out loud.
#
#   ./install-live-autostart.sh                      -> ./staging-root
#   ./install-live-autostart.sh --root /mnt/usb      -> that medium
#   ./install-live-autostart.sh --root / --i-mean-it -> this machine (don't)
set -euo pipefail

SRC="$(dirname "$(readlink -f "$0")")"
ROOT="$SRC/staging-root"
FORCE=0

while [ $# -gt 0 ]; do
    case "$1" in
        --root) ROOT="${2:?--root needs a path}"; shift 2 ;;
        --i-mean-it) FORCE=1; shift ;;
        *) echo "unknown argument: $1"; exit 1 ;;
    esac
done

ROOT="${ROOT%/}"
[ -n "$ROOT" ] && REAL="$ROOT" || REAL="/"

if [ "$REAL" = "/" ] || [ "$REAL" = "" ]; then
    if [ "$FORCE" -ne 1 ]; then
        cat <<'WHY'
REFUSING to install into /.

This arms a unit that launches a disk installer on the next boot. On install
media that is the point. On the machine you are using it means the next boot
starts partitioning. If that really is what you want, pass --i-mean-it.
WHY
        exit 1
    fi
    echo "!! installing autostart into the RUNNING system, as instructed."
fi

# Root is needed only to write somewhere we do not already own. Staging into
# a directory of your own should not demand sudo.
mkdir -p "$ROOT" 2>/dev/null || true
if [ ! -w "$ROOT" ] && [ "$(id -u)" -ne 0 ]; then
    echo "run with sudo: $ROOT is not writable by $(id -un)"
    exit 1
fi

install -d -m 755 "$ROOT/usr/local/bin" \
                  "$ROOT/etc/athenadria" \
                  "$ROOT/etc/systemd/system/multi-user.target.wants"

install -m 755 "$SRC/athenadria-install-boot"      "$ROOT/usr/local/bin/"
install -m 755 "$SRC/athenadria-guided"            "$ROOT/usr/local/bin/"
install -m 644 "$SRC/athenadria-install.service"   "$ROOT/etc/systemd/system/"

# The installer and detector themselves, if they are not already there.
for f in athenadria-install athenadria-drivers; do
    if [ -x "$SRC/../bin/$f" ]; then
        install -m 755 "$SRC/../bin/$f" "$ROOT/usr/local/bin/$f"
        echo "   installed  /usr/local/bin/$f"
    fi
done

# The marker. This is what makes the unit run, and it is the one file that must
# NOT reach the installed system.
: > "$ROOT/etc/athenadria/live-installer"
chmod 644 "$ROOT/etc/athenadria/live-installer"

# Enable by symlink, so this works on a mounted image with no running systemd.
ln -sf /etc/systemd/system/athenadria-install.service \
       "$ROOT/etc/systemd/system/multi-user.target.wants/athenadria-install.service"

echo
echo "== installed into $ROOT"
find "$ROOT" -type f -o -type l | sed "s|^$ROOT|   |" | sort
echo
echo "The marker /etc/athenadria/live-installer is what arms the unit."
echo "The installer must not copy it to the target root, or the installed"
echo "system will try to reinstall itself on every boot."
