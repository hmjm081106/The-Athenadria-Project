#!/usr/bin/env bash
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
# Screenshots, bound to Print (full) and Shift+Print (area) in the i3 config.
# Referenced but never shipped in the rice package.
export DISPLAY="${DISPLAY:-:0}"

DIR="$HOME/Pictures/screenshots"
mkdir -p "$DIR"
FILE="$DIR/$(date '+%Y-%m-%d_%H-%M-%S').png"

command -v maim >/dev/null 2>&1 || {
    notify-send "Screenshot" "maim is not installed" 2>/dev/null; exit 1; }

case "${1:-full}" in
    full) maim "$FILE" || exit 1 ;;
    # -s is interactive; a cancelled selection exits non-zero and leaves a
    # zero-byte file behind, so clean that up rather than notifying success.
    area) maim -s -b 2 -c 0.83,0.69,0.22,0.6 "$FILE" || { rm -f "$FILE"; exit 0; } ;;
    *)    echo "usage: $0 [full|area]" >&2; exit 1 ;;
esac

[ -s "$FILE" ] || { rm -f "$FILE"; exit 0; }

# Put it on the clipboard too, if xclip made it into the build.
if command -v xclip >/dev/null 2>&1; then
    xclip -selection clipboard -t image/png -i "$FILE" >/dev/null 2>&1
    notify-send -i "$FILE" "Screenshot" "Saved and copied\n$(basename "$FILE")" 2>/dev/null
else
    notify-send -i "$FILE" "Screenshot" "Saved\n$(basename "$FILE")" 2>/dev/null
fi
exit 0
