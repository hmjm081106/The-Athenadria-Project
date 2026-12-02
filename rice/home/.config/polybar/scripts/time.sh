#!/usr/bin/env bash
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
# Clock for the centre of the bar, with the Julian Day beside it.
#
# The clock is an ordinary time of day - that part is the same in any
# calendar. The Julian Day is the other half: one continuous count of days
# since 4713 BC, where the FRACTION is the time of day, measured from noon
# rather than midnight. So .5 is midnight UTC, .0 is noon UTC. It is a date
# and a clock in a single number, and it is what the orrery runs on.
#
# Computed in pure bash. This runs once a second, and palette.sh is blunt
# about the cost of spawning python here - so JD is integer arithmetic on
# milli-days: unix_seconds * 1000 / 86400 + 2440587500, then a decimal point
# slid in three from the right. The +43200 is half of 86400: bash divides by
# truncating, orrery rounds, and without it the bar could show a JD a full
# digit behind the orrery - up to 43 seconds of disagreement between two
# clocks on the same desktop.
#
# One date call, not two, for the same reason.
. ~/.config/polybar/scripts/palette.sh

IFS='|' read -r CLOCK EPOCH < <(date '+%-I:%M:%S %p|%s')

JDM=$(( (EPOCH * 1000 + 43200) / 86400 + 2440587500 ))
JD="${JDM:0:-3}.${JDM: -3}"

printf '%%{F%s}󰥔 %%{F-}%%{F%s}%s%%{F-}  %%{F%s}JD %s%%{F-}\n' \
    "$C_GOLD" "$C_CREAM" "$CLOCK" "$C_CREAM_DIM" "$JD"
