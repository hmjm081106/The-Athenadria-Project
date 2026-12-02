#!/usr/bin/env bash
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
# Rofi-driven Bluetooth menu for the polybar bluetooth module (click-left).
#
# The rice's polybar config referenced this script but it was not included in
# the package, so left-click did nothing. Written to match the rice's theme by
# reusing the existing rofi config.

ROFI_CFG="$HOME/.config/rofi/config.rasi"
rofi_menu() { rofi -dmenu -i -theme "$ROFI_CFG" -p "$1"; }

powered() { bluetoothctl show 2>/dev/null | grep -q "Powered: yes"; }

if ! bluetoothctl list 2>/dev/null | grep -q .; then
    notify-send "Bluetooth" "No adapter found" 2>/dev/null
    exit 1
fi

if powered; then
    power_entry="󰂲  Turn Bluetooth off"
else
    power_entry="󰂯  Turn Bluetooth on"
fi

choice=$(printf '%s\n󰂱  Connect a device\n󰂭  Disconnect a device\n󰂳  Scan for devices\n' \
         "$power_entry" | rofi_menu "Bluetooth")

case "$choice" in
    *"Turn Bluetooth on"*)
        bluetoothctl power on >/dev/null 2>&1
        ;;
    *"Turn Bluetooth off"*)
        bluetoothctl power off >/dev/null 2>&1
        ;;
    *"Scan for devices"*)
        notify-send "Bluetooth" "Scanning for 10s..." 2>/dev/null
        bluetoothctl --timeout 10 scan on >/dev/null 2>&1
        notify-send "Bluetooth" "Scan complete" 2>/dev/null
        ;;
    *"Connect a device"*)
        mapfile -t devs < <(bluetoothctl devices 2>/dev/null | cut -d' ' -f2-)
        [ ${#devs[@]} -eq 0 ] && { notify-send "Bluetooth" "No known devices — scan first" 2>/dev/null; exit 0; }
        sel=$(printf '%s\n' "${devs[@]}" | rofi_menu "Connect")
        [ -z "$sel" ] && exit 0
        mac=${sel%% *}
        bluetoothctl pair "$mac" >/dev/null 2>&1
        bluetoothctl trust "$mac" >/dev/null 2>&1
        if bluetoothctl connect "$mac" >/dev/null 2>&1; then
            notify-send "Bluetooth" "Connected: ${sel#* }" 2>/dev/null
        else
            notify-send "Bluetooth" "Failed to connect: ${sel#* }" 2>/dev/null
        fi
        ;;
    *"Disconnect a device"*)
        mapfile -t devs < <(bluetoothctl devices Connected 2>/dev/null | cut -d' ' -f2-)
        [ ${#devs[@]} -eq 0 ] && { notify-send "Bluetooth" "Nothing connected" 2>/dev/null; exit 0; }
        sel=$(printf '%s\n' "${devs[@]}" | rofi_menu "Disconnect")
        [ -z "$sel" ] && exit 0
        bluetoothctl disconnect "${sel%% *}" >/dev/null 2>&1
        notify-send "Bluetooth" "Disconnected: ${sel#* }" 2>/dev/null
        ;;
esac

# Nudge polybar to refresh the module immediately.
if command -v polybar-msg >/dev/null 2>&1; then
    polybar-msg action "#bluetooth.hook.0" >/dev/null 2>&1
fi
exit 0
