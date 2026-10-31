#!/bin/bash
# Stage 3a - install the replacement daemons (eudev, elogind, chrony) onto the
# REAL root, system-wide. Run with sudo. Reviewed before you run it; it does
# nothing until you type 'yes'.
#
# These three are the only binaries the Victoria catalog launches that are not
# already on the system. eudev's udevadm/libudev collide with what base ships,
# so we install --force (Minerva reassigns ownership of just those files and
# keeps its own rollback backups). We ALSO copy every file about to be
# overwritten into /var/backups/victoria-preinstall/<ts>/ so systemd - which
# stays the default boot entry - has a byte-for-byte way back.
set -euo pipefail

[ "$(id -u)" = 0 ] || { echo "run with sudo."; exit 1; }

# .mnv.zst packages: pass their directory as $1, or default to the scratch build dir.
PKGDIR="${1:-/tmp/pkgs}"
EUDEV=$(ls "$PKGDIR"/eudev-*.mnv.zst 2>/dev/null | head -1 || true)
ELOGIND=$(ls "$PKGDIR"/elogind-*.mnv.zst 2>/dev/null | head -1 || true)
CHRONY=$(ls "$PKGDIR"/chrony-*.mnv.zst 2>/dev/null | head -1 || true)
for v in EUDEV ELOGIND CHRONY; do
    [ -n "${!v}" ] && [ -f "${!v}" ] || { echo "missing $v package in $PKGDIR"; exit 1; }
done

TS=$(date +%s)
BKP="/var/backups/victoria-preinstall/$TS"

confirm() {
    echo
    echo "=========================================================="
    echo "  ABOUT TO: $1"
    echo "=========================================================="
    printf "  Type 'yes' to proceed (anything else aborts): "
    read -r ans
    [ "$ans" = "yes" ] || { echo "  aborted - nothing changed."; exit 1; }
}

echo "Packages:"
printf '  %s\n' "$EUDEV" "$ELOGIND" "$CHRONY"
echo "Files that already exist and WILL be overwritten (backed up to $BKP):"
FILES_HIT=0
for pkg in "$EUDEV" "$ELOGIND" "$CHRONY"; do
    while read -r f; do
        [ -e "$f" ] && [ ! -d "$f" ] && { echo "    $f"; FILES_HIT=$((FILES_HIT+1)); }
    done < <(zstd -dc "$pkg" | tar -tf - | sed -n 's#^root/#/#p')
done
[ "$FILES_HIT" = 0 ] && echo "    (none - all new files)"

confirm "back up $FILES_HIT file(s), then 'minerva install --force' eudev + elogind + chrony system-wide"

echo "== backing up overwritten files -> $BKP =="
mkdir -p "$BKP"
for pkg in "$EUDEV" "$ELOGIND" "$CHRONY"; do
    while read -r f; do
        if [ -e "$f" ] && [ ! -d "$f" ]; then
            mkdir -p "$BKP$(dirname "$f")"
            cp -a "$f" "$BKP$f"
        fi
    done < <(zstd -dc "$pkg" | tar -tf - | sed -n 's#^root/#/#p')
done
echo "   backed up $FILES_HIT file(s)."

echo "== installing (minerva install --force) =="
minerva install --force "$EUDEV" "$ELOGIND" "$CHRONY"

echo
echo "== done. Installed: eudev, elogind, chrony."
echo "   Backups of replaced files: $BKP"
echo "   Verify nothing else drifted:  minerva verify"
echo "   NEXT: run 20-install-victoria.sh"