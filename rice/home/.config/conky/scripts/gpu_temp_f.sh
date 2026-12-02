#!/bin/sh
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
# GPU temperature in Fahrenheit for the conky SYSTEM widget.
#
# Delegates to gpu_temp_c.sh, which knows not to wake a suspended NVIDIA card
# just to read a temperature and falls back to the iGPU's hwmon. The previous
# version called nvidia-smi directly with no power-state guard, so it would
# spin the discrete GPU up every 5 seconds just to draw this line.
dir=$(dirname "$0")

c=$("$dir/gpu_temp_c.sh" 2>/dev/null)

case "$c" in
    ''|*[!0-9]*) echo "N/A"; exit 0 ;;
esac

# C -> F, rounded to nearest instead of truncated
echo $(( (c * 18 + 5) / 10 + 32 ))
