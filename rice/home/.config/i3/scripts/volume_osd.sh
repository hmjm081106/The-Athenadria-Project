#!/usr/bin/env bash
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
# Volume keys (XF86AudioRaiseVolume / Lower / Mute) with a dunst OSD.
# Referenced by the i3 config but never shipped in the rice package.
export DISPLAY="${DISPLAY:-:0}"

SINK=@DEFAULT_SINK@
STEP=5

command -v pactl >/dev/null 2>&1 || exit 1

# Delegate the actual change to volume_set.sh so the 0-100 clamp lives in one
# place; without it pactl happily amplifies past 100% into distortion.
case "${1:-}" in
    up|down|mute) "$HOME/.config/polybar/scripts/volume_set.sh" "$1" || exit 1 ;;
    *)    echo "usage: $0 [up|down|mute]" >&2; exit 1 ;;
esac

muted=$(pactl get-sink-mute "$SINK" 2>/dev/null | awk '{print $2}')
# One percentage per channel is printed; take the first.
vol=$(pactl get-sink-volume "$SINK" 2>/dev/null | grep -o '[0-9]\+%' | head -1 | tr -d '%')

if [ "$muted" = "yes" ]; then
    icon=audio-volume-muted; text="Muted"; bar=0
else
    if   [ "${vol:-0}" -le 33 ]; then icon=audio-volume-low
    elif [ "${vol:-0}" -le 66 ]; then icon=audio-volume-medium
    else                              icon=audio-volume-high
    fi
    text="${vol}%"; bar="$vol"
fi

# A fixed replace-id keeps the keys from stacking a queue of notifications, and
# dunst renders the hint as a progress bar.
notify-send -a "Volume" -i "$icon" -h string:x-dunst-stack-tag:volume \
    -h "int:value:$bar" "Volume" "$text" 2>/dev/null
exit 0
