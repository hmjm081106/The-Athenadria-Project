#!/usr/bin/env bash
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
# Event-driven volume readout for the polybar volume module (tail = true).
#
# config.ini originally used `internal/pulseaudio`, but polybar on Athenadria
# was built WITHOUT pulseaudio support, so that module silently failed to load
# and the speaker icon was simply absent from the bar.
#
# Replacing it with a polled custom/script fixed the icon but introduced a
# visible lag: at `interval = 2` the label could be two seconds stale after a
# volume change. Polling faster wastes CPU and still lags. Instead, block on
# `pactl subscribe` and reprint the moment PulseAudio reports a change - which
# covers every source of change (scroll, click, the XF86Audio keys, and other
# applications), the same way internal/pulseaudio would have.
. ~/.config/polybar/scripts/palette.sh

SINK=@DEFAULT_SINK@

print_volume() {
    if ! pactl info >/dev/null 2>&1; then
        echo "%{F$C_CREAM_DIM}󰝟%{F-}"
        return
    fi

    local muted vol icon
    muted=$(pactl get-sink-mute "$SINK" 2>/dev/null | awk '{print $2}')
    # One percentage per channel is printed; -m1 caps lines, not matches, so
    # take the first explicitly or the comparisons below see "70\n70".
    vol=$(pactl get-sink-volume "$SINK" 2>/dev/null | grep -o '[0-9]\+%' | head -1 | tr -d '%')

    if [ -z "$vol" ]; then
        echo "%{F$C_CREAM_DIM}󰝟%{F-}"       # no sink yet, or no card
    elif [ "$muted" = "yes" ]; then
        echo "%{F$C_CREAM_DIM}󰝟  muted%{F-}"
    else
        if   [ "$vol" -le 33 ]; then icon="󰕿"
        elif [ "$vol" -le 66 ]; then icon="󰖀"
        else                         icon="󰕾"
        fi
        echo "%{F$C_GOLD_BRIGHT}${icon} %{F-}%{F$C_CREAM}${vol}%%{F-}"
    fi
}

command -v pactl >/dev/null 2>&1 || { echo "%{F$C_CREAM_DIM}󰝟%{F-}"; exit 0; }

# Outer loop so the module recovers if PulseAudio restarts or isn't up yet -
# `pactl subscribe` exits when the server goes away, and without this the bar
# would freeze on a stale value until polybar itself was restarted.
while true; do
    print_volume
    if pactl info >/dev/null 2>&1; then
        pactl subscribe 2>/dev/null | while read -r ev; do
            case "$ev" in
                *"on sink"*|*"on server"*) print_volume ;;
            esac
        done
    fi
    sleep 2
done
