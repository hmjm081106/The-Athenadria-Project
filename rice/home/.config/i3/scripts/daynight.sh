#!/usr/bin/env bash
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
# Switch between the day and night Egyptian wallpaper variants based on the
# current hour. Day: 06:00-17:59, Night: 18:00-05:59.
#
export DISPLAY=${DISPLAY:-:0}

# Keep the sunrise/sunset cache current. palette.sh centres its colour ramp on
# these, and the stepped variant files below switch on them too, so the two
# stay in step instead of the palette ramping at real dusk while the configs
# flip at a fixed 18:00.
_sun=~/.cache/athenadria/sun
if [ "$(head -1 "$_sun" 2>/dev/null)" != "$(date +%F)" ]; then
    /usr/local/bin/athenadria-sun --write-cache >/dev/null 2>&1 || true
fi

read -r _today _hour _minute < <(date "+%F %-H %-M")
_now=$(( _hour * 60 + _minute ))
_rise=360; _set=1080                      # fallback: 06:00 and 18:00
{ read -r _c; read -r _r; read -r _s; } 2>/dev/null < "$_sun"
if [ "$_c" = "$_today" ] && [ -n "$_s" ] && [ "$_r" != "polar" ]; then
    _rise=$_r; _set=$_s
fi

if [ "$_now" -ge "$_rise" ] && [ "$_now" -lt "$_set" ]; then
    mode="day"
else
    mode="night"
fi

day_wallpaper=~/Pictures/wallpapers/egypt_gold_lapis_day.png
night_wallpaper=~/Pictures/wallpapers/egypt_gold_lapis.png

if [ "$mode" = "day" ]; then
    new_wallpaper="$day_wallpaper"
else
    new_wallpaper="$night_wallpaper"
fi

previous_mode=$(cat ~/.cache/daynight_current 2>/dev/null)

if [ "$previous_mode" = "day" ]; then
    old_wallpaper="$day_wallpaper"
elif [ "$previous_mode" = "night" ]; then
    old_wallpaper="$night_wallpaper"
else
    old_wallpaper=""
fi

# Write the mode BEFORE anything is restarted: palette.sh decides day vs
# night by reading this file at runtime, and apply_rice_variant.sh restarts
# polybar (and with it volume.sh, which sources the palette once and then
# runs forever). Writing it afterwards left those components on the old
# mode's colors until the next restart.
echo "$mode" > ~/.cache/daynight_current

# Detect rice drift: a live Firefox chrome sheet not matching the current mode.
# apply_rice_variant.sh otherwise runs ONLY on a transition (below), so if a
# profile refresh/reseed rewrites a live sheet mid-mode it stays on the wrong
# variant until the next 06:00/18:00 flip (exactly what happened 2026-11-03).
# Any mismatch means re-assert. rice_variant is NOT a reliable signal here -- it
# read "day" while the live userChrome.css still imported the night sheet.
#
# Only the profile Firefox actually launches is on screen, so only its drift may
# trigger a re-assert -- an unused stub profile must not churn the whole desktop.
# Active profile = [Install*] Default= in profiles.ini (authoritative for a
# normal start), falling back to the legacy [Profile] flagged Default=1.
_ffdir=~/.config/mozilla/firefox
_active=$(awk '/^\[/{i=($0~/^\[Install/)} i&&/^Default=/{sub(/^Default=/,"");print;exit}' "$_ffdir/profiles.ini" 2>/dev/null)
[ -z "$_active" ] && _active=$(awk '/^\[/{p=($0~/^\[Profile/);pa=""} p&&/^Path=/{pa=$0;sub(/^Path=/,"",pa)} p&&/^Default=1/{print pa;exit}' "$_ffdir/profiles.ini" 2>/dev/null)
case "$_active" in /*) _chrome="$_active/chrome";; *) _chrome="$_ffdir/$_active/chrome";; esac

rice_drifted=""
if [ -n "$_active" ] && [ -d "$_chrome" ]; then
    for _s in userChrome.css userContent.css; do
        [ -f "$_chrome/$_s" ] && [ -f "$_chrome/$_s.$mode" ] || continue
        cmp -s "$_chrome/$_s" "$_chrome/$_s.$mode" || rice_drifted=yes
    done
fi

if [ "$mode" != "$previous_mode" ] && [ -n "$old_wallpaper" ]; then
    # Run the wallpaper crossfade and the rest of the rice swap at the same
    # time instead of back-to-back -- the crossfade takes a few seconds to
    # play out, but there's no reason the UI colors should wait for it.
    ~/.config/i3/scripts/crossfade_wallpaper.sh "$old_wallpaper" "$new_wallpaper" "$mode" &
    crossfade_pid=$!
    ~/.config/i3/scripts/apply_rice_variant.sh "$mode"
    wait "$crossfade_pid"
elif [ -n "$rice_drifted" ] || [ "$(cat ~/.cache/rice_variant 2>/dev/null)" != "$mode" ]; then
    # rice_variant is written only by apply_rice_variant.sh, so a fresh
    # install (no previous mode, no crossfade) lands here too: without this
    # its configs stayed on whichever variant the skeleton shipped while the
    # wallpaper and palette followed the clock - half day, half night.
    # Same mode as the previous run, but the rice drifted out of sync -- re-assert
    # it. No crossfade: the wallpaper is already correct for this mode. This runs
    # at most once per drift, since apply_rice_variant.sh brings the live sheets
    # back into step so the next tick sees no drift.
    feh --bg-fill "$new_wallpaper"
    ~/.config/i3/scripts/apply_rice_variant.sh "$mode"
else
    feh --bg-fill "$new_wallpaper"
fi



# The polybar-msg above fails when polybar is not running; that must not
# mark the whole unit as failed.
# --- the record -------------------------------------------------------------
# One line per run (the timer fires every 15 minutes): the Julian day, the
# clock time, t, and today's sunrise and sunset. After a month this is a
# record of how the desktop's colour tracked the daylight where you actually
# live - which is a thing that falls out for free, so it may as well be kept.
#
# Appended, never rotated here: a year of 15-minute samples is about 1.4 MB.
{
    _log=~/.cache/athenadria/circadian.log
    mkdir -p "$(dirname "$_log")"
    if [ ! -s "$_log" ]; then
        printf "# jdn\tlocal\tt\tsunrise\tsunset\n" > "$_log"
    fi
    _t=$( . ~/.config/polybar/scripts/palette.sh >/dev/null 2>&1; echo "$C_T" )
    _jdn=$( python3 -c "
import sys; sys.path.insert(0, '/usr/local/lib/athenadria')
from jlib import JDate
print(JDate.today().jdn)" 2>/dev/null )
    printf "%s\t%02d:%02d\t%s\t%s\t%s\n" \
        "${_jdn:-0}" "$_hour" "$_minute" "${_t:-0}" "$_rise" "$_set" >> "$_log"
} 2>/dev/null

exit 0
