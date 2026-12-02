#!/usr/bin/env bash
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
# Date label for the bar - shown in the JULIAN calendar, which is Athenadria's
# own. Click-left opens the fullscreen Julian calendar. Nothing Gregorian is
# displayed anywhere on this system; `jdate --greg` converts when you ask.
#
# Only the DATE differs between the calendars; the time of day is identical,
# so the clock module is left alone.
. ~/.config/polybar/scripts/palette.sh

echo "%{F$C_TURQUOISE}󰃭 %{F-}%{F$C_CREAM}$(python3 ~/.config/polybar/scripts/julian.py label)%{F-}"
