#!/usr/bin/env bash
. ~/.config/polybar/scripts/palette.sh
# Ethernet takes priority; fall back to wifi; else disconnected.
#
# WiFi (wlp130s0) runs its own wpa_supplicant@wlp130s0 service and is NOT
# managed by NetworkManager (router-interop workaround), so its status is
# read via wpa_cli instead of nmcli.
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

ssid=$(wpa_cli -i wlp130s0 status 2>/dev/null | awk -F= '$1=="ssid"{print $2; exit}')
ip4=$(ip -4 -o addr show wlp130s0 2>/dev/null | awk '{print $4}')
if [ -n "$ssid" ] && [ -n "$ip4" ]; then
    echo "%{F$C_GOLD_BRIGHT}󰖩 %{F-}%{F$C_CREAM}${ssid}%{F-}"
else
    echo "%{F$C_CREAM_DIM}󰖪  disconnected%{F-}"
fi
