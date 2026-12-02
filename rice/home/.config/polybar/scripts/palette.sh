#!/usr/bin/env bash
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
# Shared Gold & Lapis palette, drifting continuously between noon and midnight.
#
# The rice ships a .day/.night copy of every themed script, which means a colour
# tweak has to be made twice and silently drifts. Scripts source this instead,
# so they follow the theme with a single definition.
#
# CIRCADIAN: rather than snapping between two palettes at fixed hours, the
# colours are interpolated. t runs 0 (full day palette) to 1000 (full night),
# and the existing 15-minute timer re-runs the rice, which moves t along.
#
# The ramp is concentrated at dawn and dusk rather than spread linearly from
# noon to midnight. Linear interpolation sounds right and looks wrong: navy and
# gold are near-complementary, so the halfway mix is desaturated grey, and a
# linear t would park the desktop in that mud for hours either side of dawn and
# dusk. A smoothstep ramp keeps both palettes intact and makes the change an
# event you notice around sunrise and sunset. ATHENADRIA_RAMP sets its width in
# minutes (default 90).
#
# t now comes from the sun's real ALTITUDE, precomputed per minute by
# athenadria-sun and cached. The ramp therefore has no fixed width: it is as
# long as the sun actually takes to cross from +3 to -9 degrees, which varies
# with season and latitude. If that cache is missing, this falls back to a
# fixed ramp centred on cached sunrise/sunset, and failing that to 06:00/18:00.
#
# What this does NOT change: the .day/.night variant files are copied whole and
# stay stepped, and Firefox still needs a restart to pick up new chrome. Only
# what sources this file drifts - which is now most of the bar, the calendar
# and the holiday module.
#
# Set ATHENADRIA_CIRCADIAN=0 to go back to the two hard palettes.

# --- endpoints --------------------------------------------------------------
_DAY_BG_DARK="#F7E7C1"; _NIGHT_BG_DARK="#081022"
_DAY_BG="#F0D28C";      _NIGHT_BG="#0E1E3D"
_DAY_BG_LIGHT="#D9AF5C"; _NIGHT_BG_LIGHT="#1B3A6B"
_DAY_GOLD="#1B3A6B";    _NIGHT_GOLD="#D4AF37"
_DAY_GOLD_BRIGHT="#2E6FBF"; _NIGHT_GOLD_BRIGHT="#F2C744"
_DAY_TURQUOISE="#1E8B94"; _NIGHT_TURQUOISE="#2AACB8"
_DAY_CREAM="#0E1E3D";   _NIGHT_CREAM="#EDE0C8"
_DAY_CREAM_DIM="#5C6E8A"; _NIGHT_CREAM_DIM="#8FA0BC"
_DAY_RED="#8B3226";     _NIGHT_RED="#9C3B2E"

# --- t: 0 = full day palette, 1000 = full night (permille; no floats here) --
# smoothstep on x in 0..1000 -> 1000 * x^2 * (3 - 2x), integer arithmetic
_smoothstep() {
    local x="$1"
    [ "$x" -lt 0 ] && x=0
    [ "$x" -gt 1000 ] && x=1000
    echo $(( x * x * (3000 - 2 * x) / 1000000 ))
}

# Real sunrise and sunset when athenadria-sun has cached today's, else 06:00
# and 18:00. The cache is three lines - date, sunrise, sunset, in minutes past
# midnight - because this file is sourced several times a minute by the bar and
# cannot afford to compute solar position, or even to spawn python.
_palette_sun() {
    local cached rise set_
    # 2>/dev/null FIRST: redirections apply left to right, so a missing cache
    # would print its error before a later 2>/dev/null could suppress it
    { read -r cached; read -r rise; read -r set_; } 2>/dev/null < ~/.cache/athenadria/sun
    if [ "$cached" = "$1" ] && [ -n "$set_" ] && [ "$rise" != "polar" ]; then
        echo "$rise $set_"
    else
        echo "360 1080"
    fi
}

# The sun's ALTITUDE decides the palette, not the clock.
#
# Centring a fixed ramp on sunrise and sunset was an improvement on snapping
# at 06:00, but the width was still a guess: the time the sun takes to cross
# from daylight into darkness is not constant. In the reference city that band takes
# about 50 minutes at the solstices and 35 at the equinoxes, and much longer
# further north. athenadria-sun precomputes the altitude for every minute of
# the day and maps it to t, so the ramp's LENGTH now changes with the season
# on its own - which is the thing worth seeing.
#
# The table is 1440 four-character values on one line. Slicing it with
# parameter expansion costs no subprocess, which matters because this file is
# sourced several times a minute by the bar.
_palette_t_from_altitude() {
    local tdate ttable
    { read -r tdate; read -r ttable; } 2>/dev/null < ~/.cache/athenadria/solar_t
    [ "$tdate" = "$1" ] || return 1
    [ ${#ttable} -eq 5760 ] || return 1
    echo $(( 10#${ttable:$(( $2 * 4 )):4} ))
}

_palette_t() {
    local today hour minute minutes dawn dusk half sun
    # one date call: this runs on every source, several times a minute
    read -r today hour minute < <(date "+%F %-H %-M")
    minutes=$(( hour * 60 + minute ))

    # altitude table first; everything below is the fallback for when
    # athenadria-sun has not written today's yet
    _palette_t_from_altitude "$today" "$minutes" && return

    sun=$(_palette_sun "$today")
    dawn=${sun%% *}
    dusk=${sun##* }
    half=$(( ${ATHENADRIA_RAMP:-90} / 2 ))

    if [ "$minutes" -lt $(( dawn - half )) ]; then
        echo 1000                                   # before the dawn ramp
    elif [ "$minutes" -le $(( dawn + half )) ]; then
        # night -> day
        echo $(( 1000 - $(_smoothstep $(( (minutes - dawn + half) * 1000 / (2 * half) )) ) ))
    elif [ "$minutes" -lt $(( dusk - half )) ]; then
        echo 0                                      # full day
    elif [ "$minutes" -le $(( dusk + half )) ]; then
        # day -> night
        _smoothstep $(( (minutes - dusk + half) * 1000 / (2 * half) ))
    else
        echo 1000                                   # after the dusk ramp
    fi
}

# blend DAY_HEX NIGHT_HEX T  ->  #RRGGBB
blend() {
    local a="${1#\#}" b="${2#\#}" t="${3:-0}"
    [ "$t" -lt 0 ] && t=0
    [ "$t" -gt 1000 ] && t=1000
    printf "#%02X%02X%02X" \
        $(( 16#${a:0:2} + (16#${b:0:2} - 16#${a:0:2}) * t / 1000 )) \
        $(( 16#${a:2:2} + (16#${b:2:2} - 16#${a:2:2}) * t / 1000 )) \
        $(( 16#${a:4:2} + (16#${b:4:2} - 16#${a:4:2}) * t / 1000 ))
}

# --- resolve ----------------------------------------------------------------
if [ "${ATHENADRIA_CIRCADIAN:-1}" = "0" ]; then
    # stepped, the old behaviour
    if [ "$(cat ~/.cache/daynight_current 2>/dev/null)" = "day" ]; then
        C_T=0
    else
        C_T=1000
    fi
else
    C_T=$(_palette_t)
fi

C_BG_DARK=$(blend "$_DAY_BG_DARK" "$_NIGHT_BG_DARK" "$C_T")
C_BG=$(blend "$_DAY_BG" "$_NIGHT_BG" "$C_T")
C_BG_LIGHT=$(blend "$_DAY_BG_LIGHT" "$_NIGHT_BG_LIGHT" "$C_T")
C_GOLD=$(blend "$_DAY_GOLD" "$_NIGHT_GOLD" "$C_T")
C_GOLD_BRIGHT=$(blend "$_DAY_GOLD_BRIGHT" "$_NIGHT_GOLD_BRIGHT" "$C_T")
C_TURQUOISE=$(blend "$_DAY_TURQUOISE" "$_NIGHT_TURQUOISE" "$C_T")
C_CREAM=$(blend "$_DAY_CREAM" "$_NIGHT_CREAM" "$C_T")
C_CREAM_DIM=$(blend "$_DAY_CREAM_DIM" "$_NIGHT_CREAM_DIM" "$C_T")
C_RED=$(blend "$_DAY_RED" "$_NIGHT_RED" "$C_T")
