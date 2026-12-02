#!/usr/bin/env bash
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
# Icon-only status; power state and pairing are managed via blueman (click).
if timeout 2 bluetoothctl show </dev/null | grep -q "Powered: yes"; then
    dev=$(timeout 2 bluetoothctl devices Connected </dev/null | head -n1 | cut -d' ' -f3-)
    if [ -n "$dev" ]; then
        echo "%{F#2AACB8}󰂯  ${dev}%{F-}"
    else
        echo "%{F#2AACB8}󰂯%{F-}"
    fi
else
    echo "%{F#8FA0BC}󰂯%{F-}"
fi
