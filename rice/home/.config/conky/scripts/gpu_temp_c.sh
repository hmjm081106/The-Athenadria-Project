#!/usr/bin/env bash
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
# GPU temperature in Celsius for the conky SYSTEM widget.
# Prefers the discrete NVIDIA GPU, falls back to the iGPU's hwmon.
. ~/.config/conky/scripts/gpulib.sh

if [ -n "$GPU_SYS" ] && [ "$(nvidia_power_state)" = "suspended" ]; then
    # Don't wake the card for a temperature reading; use the iGPU below.
    :
elif nvidia_awake; then
    c=$(nvidia_num temperature.gpu)
    [ -n "$c" ] && { echo "$c"; exit 0; }
fi

for h in /sys/class/hwmon/hwmon*; do
    [ -r "$h/name" ] || continue
    case "$(cat "$h/name" 2>/dev/null)" in
        i915|xe|amdgpu)
            milli=$(tr -d '[:space:]' < "$h/temp1_input" 2>/dev/null)
            is_num "$milli" && { echo $(( milli / 1000 )); exit 0; }
            ;;
    esac
done

echo "N/A"
