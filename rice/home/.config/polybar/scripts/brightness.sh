#!/usr/bin/env bash
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
. ~/.config/polybar/scripts/palette.sh
DEV=/sys/class/backlight/intel_backlight
cur=$(cat "$DEV/brightness")
max=$(cat "$DEV/max_brightness")
pct=$((cur * 100 / max))

echo "%{F$C_GOLD_BRIGHT}󰖙 %{F-}%{F$C_CREAM}${pct}%%{F-}"
