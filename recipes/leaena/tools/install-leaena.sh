#!/usr/bin/env bash
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
# Install Leaena as a real Minerva-tracked package: sync the recipe + art into
# the Minerva store, then build and install it. Run as root:
#
#     sudo bash recipes/leaena/tools/install-leaena.sh
#
# This installs only the FACE (the GTK script, the poses, a .desktop). It does
# NOT install the act layer -- the privileged helper that lets Leaena apply an
# upgrade -- because that grants a privilege and should be a conscious choice.
# Run tools/install-act-layer.sh separately when you want her able to repair.
#
# Prerequisites already on the system: `leaena-voice` (her voice) and a working
# `minerva sentinel` (her brain -- deploy the sentinel change first).
set -euo pipefail

[ "$(id -u)" -eq 0 ] || { echo "run with sudo"; exit 1; }

REPO="$(cd "$(dirname "$0")/.." && pwd)"
STORE=/var/lib/minerva/recipes/leaena

echo "== syncing recipe + source into the Minerva store =="
install -d "$STORE/src/poses" "$STORE/src/icons"
install -m644 "$REPO/recipe"        "$STORE/recipe"
install -m755 "$REPO/src/leaena"    "$STORE/src/leaena"
install -m755 "$REPO/src/leaena-sentinel" "$STORE/src/leaena-sentinel"
install -m755 "$REPO/src/leaena-summon" "$STORE/src/leaena-summon"
# leaena-blessed was folded into Minerva (`minerva sentinel blessed`) in 1.0-9.
rm -f "$STORE/src/leaena-blessed"
install -m644 "$REPO/src/poses/"*.png "$STORE/src/poses/"
# The recipe's stage() installs the app icon in eight hicolor sizes from
# src/icons; without this sync the build dies at the first missing leaena-16.png.
install -m644 "$REPO/src/icons/"*.png "$STORE/src/icons/"

echo "== building and installing (build is a no-op; stage installs) =="
minerva build "$STORE/recipe" --install

echo
echo "== verify it landed =="
minerva verify leaena || true

echo
echo "Installed. Launch now with:  leaena"
echo "It also autostarts under i3 at next login (exec --no-startup-id leaena)."
echo "If she is already running from a checkout, restart her so the installed"
echo "copy and its /usr/share/leaena/poses take over."
