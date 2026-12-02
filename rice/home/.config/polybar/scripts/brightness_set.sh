#!/usr/bin/env bash
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
# Scroll handler for the polybar brightness module.
# Referenced by config.ini but missing from the rice package.
#
# Resolves the backlight device the same way brightness.sh does rather than
# assuming intel_backlight - see the note there.
STEP=5

DEV=""
for d in /sys/class/backlight/intel_backlight \
         /sys/class/backlight/amdgpu_bl* \
         /sys/class/backlight/nvidia_wmi_ec_backlight \
         /sys/class/backlight/*; do
    [ -r "$d/brightness" ] && { DEV=$(basename "$d"); break; }
done
[ -n "$DEV" ] || exit 0

case "$1" in
    up)   brightnessctl -d "$DEV" set "${STEP}%+" >/dev/null 2>&1 ;;
    down) brightnessctl -d "$DEV" set "${STEP}%-" >/dev/null 2>&1 ;;
    *)    exit 1 ;;
esac

# Refresh the ipc module immediately rather than waiting for its next poll.
if command -v polybar-msg >/dev/null 2>&1; then
    polybar-msg action "#brightness.hook.0" >/dev/null 2>&1
fi
exit 0
