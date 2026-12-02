#!/usr/bin/env bash
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
# Fullscreen calendar for the bar's date button. Toggles: a second click (or
# Escape) closes the one already open rather than stacking another.
export DISPLAY=${DISPLAY:-:0}

# already open? close it and stop. -x matches the process name exactly.
if pgrep -x rofi >/dev/null 2>&1 && [ -e "${XDG_RUNTIME_DIR:-/run/user/$UID}/calendar.open" ]; then
    rm -f "${XDG_RUNTIME_DIR:-/run/user/$UID}/calendar.open"
    pkill -x rofi
    exit 0
fi

. ~/.config/polybar/scripts/palette.sh
export C_GOLD_BRIGHT C_CREAM C_CREAM_DIM C_TURQUOISE C_BG_DARK

THEME=~/.config/rofi/calendar_full.rasi
CAL=$(python3 ~/.config/polybar/scripts/calendar_full.py)

# --- vertical placement -----------------------------------------------------
# rofi lays a listview out from the top, so on a 16in screen the calendar sat
# in the upper half with a third of the display empty under it. rofi has no
# "centre this vertically", so the top padding is worked out here instead.
#
# A month is not a fixed number of rows - 5 or 6 weeks, nought to three
# holidays - so this is computed per run rather than hardcoded.
ROWS=$(printf '%s\n' "$CAL" | wc -l)
FONT=$(sed -n 's/.*font: "JetBrains Mono \([0-9]\+\)".*/\1/p' "$THEME" | tail -1)
FONT=${FONT:-30}
SCREEN=$(xrandr --current 2>/dev/null |
         awk '/\*/ {split($1, a, "x"); print a[2]; exit}')
SCREEN=${SCREEN:-1080}

# Measured on this display: a JetBrains Mono row boxes to about 1.7px per
# point. Only the centring depends on it, so a few pixels out just shifts the
# block slightly - it cannot break the layout.
ROW=$(( FONT * 17 / 10 ))

# Spread the rows a little, but not past PAD_MAX, and never so far that a long
# month runs off the bottom.
PAD_MAX=18
PAD=$(( (SCREEN - 160 - ROWS * ROW) / (2 * ROWS) ))
[ "$PAD" -gt "$PAD_MAX" ] && PAD=$PAD_MAX
[ "$PAD" -lt 0 ] && PAD=0

TOP=$(( (SCREEN - ROWS * (ROW + 2 * PAD)) / 2 ))
[ "$TOP" -lt 40 ] && TOP=40

touch "${XDG_RUNTIME_DIR:-/run/user/$UID}/calendar.open"
printf '%s\n' "$CAL" | rofi -dmenu \
    -markup-rows \
    -no-custom \
    -p "" \
    -theme "$THEME" \
    -theme-str "window { padding: ${TOP}px 3em; } element { padding: ${PAD}px 0px; }" \
    >/dev/null
rm -f "${XDG_RUNTIME_DIR:-/run/user/$UID}/calendar.open"
