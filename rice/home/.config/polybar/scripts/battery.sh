#!/usr/bin/env bash
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
. ~/.config/polybar/scripts/palette.sh
# The battery, for laptops. A desktop has no BAT*, prints nothing, and the
# module takes no room on the bar - so one rice serves both.
#
# Read from /sys directly rather than polybar's internal/battery: that module
# needs the battery and adapter named in the config (BAT0/ADP0 on the Lenovo,
# BAT1/AC elsewhere), and a wrong name leaves it blank on the very laptop it
# was meant for.

bat=""
for b in /sys/class/power_supply/BAT*; do
    [ -r "$b/capacity" ] && { bat="$b"; break; }
done
[ -n "$bat" ] || { echo ""; exit 0; }

cap=$(cat "$bat/capacity" 2>/dev/null)
status=$(cat "$bat/status" 2>/dev/null)
[ -n "$cap" ] || { echo ""; exit 0; }

# Nerd Font battery glyphs, empty to full in tenths.
levels=(󰂎 󰁺 󰁻 󰁼 󰁽 󰁾 󰁿 󰂀 󰂁 󰂂 󰁹)
icon=${levels[$(( cap / 10 ))]}
colour=$C_GOLD_BRIGHT

case "$status" in
    Charging)        icon=󰂄 ;;
    Full)            icon=󰁹 ;;
    "Not charging")  icon=󰂄 ;;   # plugged in, held below full by the firmware
    *)               [ "$cap" -le 15 ] && colour=$C_RED ;;
esac

echo "%{F$colour}$icon %{F-}%{F$C_CREAM}$cap%%{F-}"
