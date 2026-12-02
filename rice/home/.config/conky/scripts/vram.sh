#!/usr/bin/env bash
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
# VRAM usage for the conky SYSTEM widget, as "used / total GiB".
. ~/.config/conky/scripts/gpulib.sh

if [ -n "$GPU_SYS" ] && [ "$(nvidia_power_state)" = "suspended" ]; then
    echo "idle"; exit 0      # don't wake the card just to draw a widget
fi

if nvidia_awake; then
    used=$(nvidia_num memory.used)
    total=$(nvidia_num memory.total)
    if [ -n "$used" ] && [ -n "$total" ] && [ "$total" -gt 0 ]; then
        echo "$(mib_to_gib "$used") / $(mib_to_gib "$total") GiB"
        exit 0
    fi
fi

if d=$(amd_sys); then
    u=$(tr -d '[:space:]' < "$d/mem_info_vram_used"  2>/dev/null)
    t=$(tr -d '[:space:]' < "$d/mem_info_vram_total" 2>/dev/null)
    if is_num "$u" && is_num "$t" && [ "$t" -gt 0 ]; then
        # These are bytes, not MiB.
        echo "$(awk -v b="$u" 'BEGIN{printf "%.1f", b/1073741824}') / $(awk -v b="$t" 'BEGIN{printf "%.1f", b/1073741824}') GiB"
        exit 0
    fi
fi

# Intel has no dedicated VRAM - it carves out of system RAM, shown above.
echo "shared"
