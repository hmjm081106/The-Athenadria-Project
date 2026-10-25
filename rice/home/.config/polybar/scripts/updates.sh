#!/usr/bin/env bash
# Count for the 󰚰 module: packages with a newer upstream release.
#
# Reads Minerva's status file, which `minerva check` rewrites on its daily
# timer (minerva-check.timer). First line is the count.
#
# This script only ever reads that file: it must stay instant and must never
# touch the network, or a stalled connection would hang the whole bar.
STATUS=/var/cache/minerva/status
STALE_DAYS=3

# "?" rather than "0" whenever the answer isn't actually known - a reassuring
# zero from a missing or ancient check is exactly how this module hid 21
# pending updates after pacman was removed.
[ -r "$STATUS" ] || { echo "?"; exit 0; }
if [ -n "$(find "$STATUS" -mtime "+$STALE_DAYS" 2>/dev/null)" ]; then
    echo "?"
    exit 0
fi
n=$(head -1 "$STATUS")
case "$n" in ''|*[!0-9]*) echo "?" ;; *) echo "$n" ;; esac
