#!/usr/bin/env bash
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
. ~/.config/polybar/scripts/palette.sh
# Ethernet takes priority; fall back to wifi; else disconnected.
#
# WiFi runs its own wpa_supplicant@<iface> service and is NOT managed by
# NetworkManager (router-interop workaround), so its status is read via wpa_cli
# instead of nmcli. The interface is detected below, not hard-coded.
#
# Ethernet detection deliberately does NOT depend on nmcli: this machine uses
# systemd-networkd, so nmcli returns nothing and the branch never fired.
# Check the interface state directly, keeping nmcli as a fallback for hosts
# where NetworkManager does manage ethernet.

eth=""
for dev in /sys/class/net/*; do
    name=$(basename "$dev")
    case "$name" in
        en*|eth*) ;;
        *) continue ;;
    esac
    [ "$(cat "$dev/operstate" 2>/dev/null)" = "up" ] || continue
    ip -4 -o addr show "$name" 2>/dev/null | grep -q inet && { eth="$name"; break; }
done

if [ -z "$eth" ] && command -v nmcli >/dev/null 2>&1; then
    eth=$(nmcli -t -f DEVICE,TYPE,STATE device 2>/dev/null \
          | awk -F: '$2=="ethernet" && $3=="connected" {print $1; exit}')
fi

if [ -n "$eth" ]; then
    echo "%{F$C_GOLD_BRIGHT}󰈀 %{F-}%{F$C_CREAM}Ethernet%{F-}"
    exit 0
fi

# Find the wireless interface rather than hard-coding one: the name is bus-path
# derived (wlp6s0 here, wlp130s0 on the box this rice came from), so a fixed name
# reads a device that does not exist and the module is stuck on "disconnected".
wifi=""
for dev in /sys/class/net/*; do
    [ -d "$dev/wireless" ] && { wifi=$(basename "$dev"); break; }
done

ssid=""
ip4=""
if [ -n "$wifi" ]; then
    ssid=$(wpa_cli -i "$wifi" status 2>/dev/null | awk -F= '$1=="ssid"{print $2; exit}')
    ip4=$(ip -4 -o addr show "$wifi" 2>/dev/null | awk '{print $4}')
fi
if [ -n "$ssid" ] && [ -n "$ip4" ]; then
    echo "%{F$C_GOLD_BRIGHT}󰖩 %{F-}%{F$C_CREAM}${ssid}%{F-}"
else
    echo "%{F$C_CREAM_DIM}󰖪  disconnected%{F-}"
fi
