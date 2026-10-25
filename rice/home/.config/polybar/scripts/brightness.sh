#!/usr/bin/env bash
. ~/.config/polybar/scripts/palette.sh
DEV=/sys/class/backlight/intel_backlight
cur=$(cat "$DEV/brightness")
max=$(cat "$DEV/max_brightness")
pct=$((cur * 100 / max))

echo "%{F$C_GOLD_BRIGHT}󰖙 %{F-}%{F$C_CREAM}${pct}%%{F-}"
