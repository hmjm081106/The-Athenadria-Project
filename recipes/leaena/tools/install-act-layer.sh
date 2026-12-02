#!/usr/bin/env bash
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
# Install Sentinel's act layer: the root apply-helper, the GUI askpass, and a
# tightly-scoped sudoers rule.  Run as root:
#
#     sudo bash recipes/leaena/tools/install-act-layer.sh
#
# What it grants: the named user may run ONE command as root -- the helper at
# /usr/lib/leaena/sentinel-apply -- and must type their password every time,
# with TWO exceptions, because tending the system is Leaena's job:
#   autofix <pkg>  Minerva, as root, refuses anything not provably a repair
#                  (only missing files or recompiled bytecode, never
#                  athenadria-base) -- see sentinel.repair_class.
#   update <pkg>   Minerva moves a package only to its BLESSED version, the one
#                  a root-owned, committed recipe names (LIFECYCLE.md), as a
#                  cascade that rolls back whole on failure. Nothing the user
#                  account can write decides what that version is.
# The helper itself only accepts whitelisted, validated verbs.
set -euo pipefail

[ "$(id -u)" -eq 0 ] || { echo "run with sudo"; exit 1; }

SRC="$(cd "$(dirname "$0")/../src" && pwd)"
DEST=/usr/lib/leaena
USERNAME="${SUDO_USER:-athenadriauser}"

install -d -m 0755 "$DEST"
install -m 0755 -o root -g root "$SRC/sentinel-apply" "$DEST/sentinel-apply"
install -m 0755 -o root -g root "$SRC/askpass"        "$DEST/askpass"

# sudoers rules -- validate in isolation before installing, so a typo can never
# wedge sudo. sudo applies the LAST matching rule, and /etc/sudoers commonly
# grants %wheel ALL *after* its @includedir, which out-ranks any NOPASSWD here
# (2026-11-08: autofix still asked for a password). A command-specific
# Defaults is applied to the command whichever rule grants it, so the autofix
# exemption holds regardless of order. The rule line keeps it explicit.
RULE="$USERNAME ALL=(root) /usr/lib/leaena/sentinel-apply"
AUTO="$USERNAME ALL=(root) NOPASSWD: LEAENA_AUTO"
TMP="$(mktemp)"
cat > "$TMP" <<SUDOERS
Cmnd_Alias LEAENA_AUTO = /usr/lib/leaena/sentinel-apply autofix *, \\
                        /usr/lib/leaena/sentinel-apply update *
$RULE
$AUTO
Defaults!LEAENA_AUTO !authenticate
SUDOERS
visudo -cf "$TMP"
install -m 0440 -o root -g root "$TMP" /etc/sudoers.d/leaena
rm -f "$TMP"

echo "Act layer installed:"
echo "  helper : $DEST/sentinel-apply   (root:root 0755)"
echo "  askpass: $DEST/askpass"
echo "  sudoers: /etc/sudoers.d/leaena  ->  $RULE"
echo "                                     $AUTO"
echo
echo "Leaena may now apply blessed updates and repairs for '$USERNAME', with the"
echo "password, one package at a time, through the helper -- and nothing else as"
echo "root. Provably safe repairs (autofix) and blessed updates (update) are hers"
echo "to do on her own and need no password."
