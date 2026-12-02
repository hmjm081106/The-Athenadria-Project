#!/usr/bin/env bash
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
# Volume step with an upper clamp, for the polybar volume module's scroll
# bindings and the XF86Audio keys.
#
# The rice bound these directly to `pactl set-sink-volume @DEFAULT_SINK@ +5%`,
# which has NO upper bound: PulseAudio happily applies software amplification
# far past 100% (it was reaching 300%), which clips and distorts rather than
# getting usefully louder. Clamp to 0-100 and compute the target explicitly.
SINK=@DEFAULT_SINK@
STEP=5
MAX=100

command -v pactl >/dev/null 2>&1 || exit 1

cur=$(pactl get-sink-volume "$SINK" 2>/dev/null | grep -o '[0-9]\+%' | head -1 | tr -d '%')
case "$cur" in ''|*[!0-9]*) exit 1 ;; esac

case "${1:-}" in
    up)
        new=$(( cur + STEP )); [ "$new" -gt "$MAX" ] && new=$MAX
        # Raising volume on a muted sink should unmute, or nothing is heard.
        pactl set-sink-mute "$SINK" 0 2>/dev/null
        ;;
    down)
        new=$(( cur - STEP )); [ "$new" -lt 0 ] && new=0
        ;;
    mute)
        pactl set-sink-mute "$SINK" toggle 2>/dev/null; exit 0 ;;
    *)
        echo "usage: $0 [up|down|mute]" >&2; exit 1 ;;
esac

pactl set-sink-volume "$SINK" "${new}%" 2>/dev/null
