#!/usr/bin/env bash
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
# CPU package temperature in Celsius, plain text for conky.
#
# The original script parsed `sensors -j` for a chip named k10temp, which is
# the AMD driver. This machine is an Intel Core Ultra 9, where the driver is
# coretemp. Read hwmon directly so no lm_sensors dependency is needed.

for h in /sys/class/hwmon/hwmon*; do
    [ -r "$h/name" ] || continue
    name=$(cat "$h/name" 2>/dev/null)
    case "$name" in
        coretemp|k10temp|zenpower)
            # temp1_input is the package/Tctl reading on both Intel and AMD.
            if [ -r "$h/temp1_input" ]; then
                milli=$(cat "$h/temp1_input" 2>/dev/null)
                [ -n "$milli" ] && { echo $(( milli / 1000 )); exit 0; }
            fi
            ;;
    esac
done

# Fallback: thermal zone flagged as the CPU package.
for z in /sys/class/thermal/thermal_zone*; do
    [ -r "$z/type" ] || continue
    case "$(cat "$z/type" 2>/dev/null)" in
        x86_pkg_temp|acpitz)
            milli=$(cat "$z/temp" 2>/dev/null)
            [ -n "$milli" ] && { echo $(( milli / 1000 )); exit 0; }
            ;;
    esac
done

echo "N/A"
