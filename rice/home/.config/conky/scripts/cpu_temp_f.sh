#!/bin/sh
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
# CPU package temperature in Fahrenheit, plain text for conky.
#
# Delegates to cpu_temp_c.sh so the hwmon / thermal-zone probing lives in one
# place. The previous version of this script parsed `sensors -j` for a k10temp
# chip, which was wrong twice over on this machine: lm_sensors is not installed,
# and this is an Intel CPU (coretemp), not AMD. It only ever printed "N/A".
dir=$(dirname "$0")

c=$("$dir/cpu_temp_c.sh" 2>/dev/null)

# cpu_temp_c.sh prints "N/A" when it cannot find a sensor; pass that through
# rather than turning it into a bogus 32.
case "$c" in
    ''|*[!0-9]*) echo "N/A"; exit 0 ;;
esac

# C -> F, rounded to nearest instead of truncated
echo $(( (c * 18 + 5) / 10 + 32 ))
