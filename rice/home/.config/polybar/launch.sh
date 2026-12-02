#!/usr/bin/env bash
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
# Restart both polybar instances.
#
# The tail-mode modules (volume) run as long-lived children. killall polybar
# does NOT reap them, so every restart used to orphan one - they linger holding
# a `pactl subscribe` connection and the count grows with each reload. Kill the
# script children explicitly before restarting.

killall -q polybar
pkill -f "polybar/scripts/volume.sh"

# polybar can wedge on its own teardown (seen 2026-09-28: SIGTERM left an
# instance parked in futex_do_wait forever). Waiting on that unconditionally
# hangs the restart, so the bars never come back and every bar button goes
# dead. Give SIGTERM a few seconds, then stop being polite.
for _ in $(seq 1 20); do
    pgrep -u "$UID" -x polybar >/dev/null || break
    sleep 0.25
done
if pgrep -u "$UID" -x polybar >/dev/null; then
    echo "launch.sh: polybar did not exit on SIGTERM, killing" >&2
    killall -q -9 polybar
fi
while pgrep -u "$UID" -x polybar >/dev/null; do sleep 0.2; done

# A wedged instance leaves its IPC socket behind; polybar-msg will happily
# connect to the stale one and block forever.
RUNDIR="${XDG_RUNTIME_DIR:-/run/user/$UID}/polybar"
for sock in "$RUNDIR"/ipc.*.sock; do
    [ -S "$sock" ] || continue
    pid=${sock##*/ipc.}; pid=${pid%.sock}
    kill -0 "$pid" 2>/dev/null || rm -f "$sock"
done

polybar main -c ~/.config/polybar/config.ini &
polybar workspaces -c ~/.config/polybar/config.ini &

