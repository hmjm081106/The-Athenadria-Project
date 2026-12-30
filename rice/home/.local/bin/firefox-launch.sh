#!/bin/bash
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
# Athenadria: reliable Firefox launcher for the i3 keybind ($mod+b), the
# rofi / "Leaena App Menu" click (firefox.desktop), and the day/night rice
# switcher's restart (apply_rice_variant.sh).
#
# Firefox in firejail (off until you set it up; see /usr/local/bin/firefox)
# needs the D-Bus session address. polybar
# (hence the app-menu click) and the rice systemd service both run WITHOUT it,
# so a plain launch from those contexts dies with "DBus user socket was not
# found" and no window appears. This launcher heals that: it imports the
# address from the running i3 process when it is missing, raises an existing
# Firefox window if there is one, and otherwise clears a stale profile lock and
# starts fresh.
#
# Safety: processes are killed only by EXACT name (pkill -x), never by
# command-line pattern -- a -f match would also match this script, which
# itself contains the word "firefox", and kill the launcher.

# 0. Repair the D-Bus session address if we were spawned without it. i3 always
#    holds the correct one (this box has no /run/user/1001/bus; the session bus
#    is the ad-hoc /tmp/dbus-* from "dbus-run-session -- i3").
if [ -z "$DBUS_SESSION_BUS_ADDRESS" ]; then
    i3pid="$(pgrep -x i3 | head -n1)"
    if [ -n "$i3pid" ] && [ -r "/proc/$i3pid/environ" ]; then
        addr="$(tr '\0' '\n' < "/proc/$i3pid/environ" | sed -n 's/^DBUS_SESSION_BUS_ADDRESS=//p')"
        [ -n "$addr" ] && export DBUS_SESSION_BUS_ADDRESS="$addr"
    fi
fi

# 1. Existing window? Raise it and stop.
if command -v i3-msg >/dev/null 2>&1; then
    case "$(i3-msg '[class="(?i)firefox"] focus' 2>/dev/null)" in
        *'"success":true'*) exit 0 ;;
    esac
fi

# 2. No visible window. Clear a stuck instance and any stale profile lock
#    (globbed across all profiles -- never name one, it rots).
if pgrep -x firefox-bin >/dev/null 2>&1; then
    pkill -x firefox-bin 2>/dev/null
    sleep 1
fi
rm -f "$HOME"/.config/mozilla/firefox/*/.parentlock \
      "$HOME"/.config/mozilla/firefox/*/lock 2>/dev/null

# 3. Fresh launch (any URL passed by the .desktop entry is forwarded).
exec /usr/local/bin/firefox "$@"
