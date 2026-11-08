#!/usr/bin/env bash
# Count for the 󰚰 module: BLESSED updates -- packages whose committed recipe is
# ahead of what is installed (LIFECYCLE.md). Upstream releases are not counted:
# they are news, not updates, until a recipe blesses them.
#
# Local only (it compares the recipe store with the package database), so it
# never touches the network; the timeout keeps a wedged minerva from holding
# the module.

# "?" rather than "0" whenever the answer isn't actually known - a reassuring
# zero from a failed read is exactly how this module once hid 21 pending
# updates after pacman was removed.
out=$(timeout 30 minerva sentinel blessed --json 2>/dev/null) || { echo "?"; exit 0; }
python3 -c '
import json, sys
d = json.loads(sys.argv[1])
# "?" too when a recipe could not be read: that package was not checked.
print("?" if d.get("error") or d.get("unreadable") else len(d.get("updates", [])))
' "$out" 2>/dev/null || echo "?"
