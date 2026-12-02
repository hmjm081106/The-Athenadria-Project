#!/usr/bin/env bash
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
# Lock screen, themed to match the rice.
#
# Installed ONLY when root has a usable password - see guard-lockscreen.sh.
# Without one, PAM can never accept an unlock and this would strand the desktop.
export DISPLAY="${DISPLAY:-:0}"

SHOT="$HOME/Pictures/wallpapers/egypt_lockscreen.png"

# Refuse to run if the account cannot possibly authenticate, even if this script
# somehow gets invoked directly - cheap insurance against a lockout.
if [ "$(passwd -S "$(id -un)" 2>/dev/null | awk '{print $2}')" != "P" ]; then
    notify-send "Lock" "Refusing to lock: this account has no usable password" 2>/dev/null
    exit 1
fi

# The Julian date for the lock screen. Falls back to nothing rather than to a
# Gregorian date: no date at all is better than the wrong calendar.
JDATE=$(jdate +'%A, %-d %B' 2>/dev/null || true)

# i3lock-color's flags; plain i3lock rejects them, so fall back cleanly.
# i3lock-color marks its version as 2.13.c.N and does not always say "color";
# missing that sent it down the plain-i3lock path below, which shows the
# image unscaled in the top-left corner - cut off on a 2560x1600 panel.
if i3lock --version 2>&1 | grep -qiE "color|\.c\.[0-9]"; then
    ARGS=(
        # --nofork: i3lock daemonises by default, and a locker that forks away
        # cannot be supervised - under a systemd unit the parent exits, systemd
        # tears down the cgroup and the child locking the screen dies with it.
        --nofork
        --ignore-empty-password --show-failed-attempts
        --inside-color=0E1E3DCC   --ring-color=D4AF37FF
        --insidever-color=1B3A6BCC --ringver-color=2AACB8FF
        --insidewrong-color=9C3B2ECC --ringwrong-color=9C3B2EFF
        --line-uses-inside --keyhl-color=F2C744FF --bshl-color=2AACB8FF
        --separator-color=00000000
        --verif-color=EDE0C8FF --wrong-color=EDE0C8FF --time-color=EDE0C8FF
        --date-color=8FA0BCFF --layout-color=8FA0BCFF
        # Seconds, and --refresh-rate so they actually tick: without it the
        # clock only redraws on a keypress and the seconds sit frozen.
        # The date is JULIAN, like everywhere else on Athenadria. i3lock runs
        # --date-str through strftime, so the Julian text is worked out once
        # here and passed in literally; jdate emits no % so nothing is eaten.
        # (A lock held across midnight keeps the date it started with.)
        --clock --refresh-rate=1
        --time-str="%-I:%M:%S %p" --date-str="$JDATE"
        --radius=110 --ring-width=8
        # The lock image has its own ankh and LOCKED text in the centre, so
        # the ring sits two-thirds down, below them, over the pyramid band.
        --ind-pos="x+w/2:y+h*0.66"
    )
    [ -f "$SHOT" ] && ARGS+=(--image "$SHOT" --fill)
    exec i3lock "${ARGS[@]}"
fi

if [ -f "$SHOT" ]; then
    exec i3lock -n -i "$SHOT" -e -f
fi
exec i3lock -n -c 081022 -e -f
