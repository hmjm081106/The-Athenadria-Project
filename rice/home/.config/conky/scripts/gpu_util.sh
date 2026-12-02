#!/usr/bin/env bash
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
# GPU utilisation for the conky SYSTEM widget. conky.conf appends the % sign,
# so print a bare number. Never prints anything that isn't a number.
. ~/.config/conky/scripts/gpulib.sh

if [ -n "$GPU_SYS" ] && [ "$(nvidia_power_state)" = "suspended" ]; then
    echo 0; exit 0          # genuinely idle, reported without waking the card
fi

if nvidia_awake; then
    u=$(nvidia_num utilization.gpu)
    [ -n "$u" ] && { echo "$u"; exit 0; }
fi

if d=$(amd_sys); then
    v=$(tr -d '[:space:]' < "$d/gpu_busy_percent" 2>/dev/null)
    is_num "$v" && { echo "$v"; exit 0; }
fi

# Intel exposes no comparable busy-percent knob without intel_gpu_top (which
# needs perf access); report 0 rather than inventing a number.
echo 0
