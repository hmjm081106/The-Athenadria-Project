#!/usr/bin/env bash
# Install Sentinel's act layer: the root apply-helper, the GUI askpass, and a
# tightly-scoped sudoers rule.  Run as root:
#
#     sudo bash recipes/leaena/tools/install-act-layer.sh
#
# What it grants: the named user may run ONE command as root -- the helper at
# /usr/lib/leaena/sentinel-apply -- and must type their password every time
# (no NOPASSWD). The helper itself only accepts whitelisted, validated verbs.
set -euo pipefail

[ "$(id -u)" -eq 0 ] || { echo "run with sudo"; exit 1; }

SRC="$(cd "$(dirname "$0")/../src" && pwd)"
DEST=/usr/lib/leaena
USERNAME="${SUDO_USER:-athenadriauser}"

install -d -m 0755 "$DEST"
install -m 0755 -o root -g root "$SRC/sentinel-apply" "$DEST/sentinel-apply"
install -m 0755 -o root -g root "$SRC/askpass"        "$DEST/askpass"

# sudoers rule -- validate in isolation before installing, so a typo can never
# wedge sudo. A single rule line is valid sudoers syntax for `visudo -cf`.
RULE="$USERNAME ALL=(root) /usr/lib/leaena/sentinel-apply"
TMP="$(mktemp)"
printf '%s\n' "$RULE" > "$TMP"
visudo -cf "$TMP"
install -m 0440 -o root -g root "$TMP" /etc/sudoers.d/leaena
rm -f "$TMP"

echo "Act layer installed:"
echo "  helper : $DEST/sentinel-apply   (root:root 0755)"
echo "  askpass: $DEST/askpass"
echo "  sudoers: /etc/sudoers.d/leaena  ->  $RULE"
echo
echo "Leaena may now apply upgrades for '$USERNAME', with the password, one"
echo "package at a time, through the helper -- and nothing else as root."
