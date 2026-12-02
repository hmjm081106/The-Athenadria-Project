#!/usr/bin/env bash
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
# Toggle the pinned keybindings cheat sheet ($mod+Shift+/).
#
# The sheet is a second conky instance using ~/.config/conky/keybinds.conf
# (own_window_class = ConkyKeybinds). Referenced by the i3 config but never
# shipped in the rice package, so the binding did nothing.
export DISPLAY="${DISPLAY:-:0}"
CONF="$HOME/.config/conky/keybinds.conf"

[ -f "$CONF" ] || { notify-send "Keybinds" "keybinds.conf not found" 2>/dev/null; exit 1; }

# Match on the config path so the stats widget (conky.conf) is never touched.
if pgrep -f "conky -c $CONF" >/dev/null 2>&1; then
    pkill -f "conky -c $CONF"
else
    setsid conky -c "$CONF" >/dev/null 2>&1 &
fi
exit 0
