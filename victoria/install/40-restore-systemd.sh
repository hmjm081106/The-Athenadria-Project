#!/bin/bash
# Undo the 2026-10-28 eudev/elogind --force install: restore the systemd-261
# base files it overwrote, then back the packages out of Minerva cleanly.
#
# Why this is safe:
#   - The originals are the byte-for-byte pre-install backup the install script
#     made at /var/backups/victoria-preinstall/1793240113/ (verified: that
#     userdbctl/loginctl are systemd ELF, login1.service is systemd's with
#     Exec=/bin/false, libudev.so.1 -> libudev.so.1.7.14).
#   - Current (drifted) copies are saved to /var/backups/victoria-restore-undo/
#     before anything is overwritten, so this is reversible.
#   - minerva remove only rmdir's EMPTY dirs (transaction.py:423-429) and only
#     deletes files whose digest it still owns (L417-419), so /etc/ssh, PAM, and
#     the restored base files are not at risk.
#
# Run as root. Nothing changes until you type 'yes' at each stage.
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "run as root (sudo)."; exit 1; }

B=/var/backups/victoria-preinstall/1793240113
[ -d "$B" ] || { echo "backup set $B not found - aborting."; exit 1; }
TS=$(date +%Y%m%d-%H%M%S)
UNDO=/var/backups/victoria-restore-undo/$TS

confirm(){ printf '\n>>> %s\n    type yes to proceed: ' "$1"; read -r a; [ "$a" = yes ] || { echo "    aborted - nothing changed in this stage."; exit 1; }; }

mapfile -t FILES < <(cd "$B" && find . \( -type f -o -type l \) | sed 's#^\.##' | sort)

echo "=== Stage A: restore ${#FILES[@]} systemd-261 base files from $B ==="
echo "    (current copies first saved to $UNDO)"
confirm "restore ${#FILES[@]} base files"
for f in "${FILES[@]}"; do
    if [ -e "$f" ] || [ -L "$f" ]; then
        mkdir -p "$UNDO$(dirname "$f")"
        cp -a "$f" "$UNDO$f"
    fi
    mkdir -p "$(dirname "$f")"
    # Replace by rename, not overwrite-in-place: a running binary (e.g. udevadm,
    # held by the live udevd) refuses a truncating cp with ETXTBSY, but rename(2)
    # just relinks the directory entry - the running process keeps its old inode
    # until reboot. Staging in the same dir keeps the mv on one filesystem.
    tmp="$(dirname "$f")/.victoria-restore.$$.tmp"
    rm -f "$tmp"
    cp -a "$B$f" "$tmp"
    mv -f "$tmp" "$f"
done
ldconfig
echo "    restored ${#FILES[@]} files; ran ldconfig."

echo "=== Stage B: back eudev + elogind out of Minerva ==="
echo "    (chrony left installed - it is inactive and harmless; remove separately if you want)"
confirm "minerva remove eudev elogind"
minerva remove eudev elogind
systemd-hwdb update
systemctl reset-failed || true
echo "    removed; rebuilt hwdb; cleared failed units."

echo "=== Stage C: verify ==="
printf '  udevadm   : '; udevadm --version
printf '  userdbctl : '; userdbctl --version 2>&1 | head -1
printf '  loginctl  : '; loginctl --version 2>&1 | head -1
printf '  busctl    : '; busctl --version 2>&1 | head -1
printf '  libudev   : /usr/lib/libudev.so.1 -> '; readlink /usr/lib/libudev.so.1
printf '  login1 Exec: '; grep -i '^Exec' /usr/share/dbus-1/system-services/org.freedesktop.login1.service || echo '(none)'
echo '  --- minerva verify athenadria-base ---'; minerva verify athenadria-base || true
echo '  --- systemctl --failed ---'; systemctl --failed --no-legend || echo '  (none)'
echo
echo "Expected: udevadm/userdbctl/loginctl/busctl all 261; libudev.so.1 -> libudev.so.1.7.14;"
echo "login1 Exec=/bin/false; base verify clean; no failed units."
echo "Undo copies saved at: $UNDO"
echo
echo "If all green, REBOOT to confirm item 1, then run item-7 cleanup."
