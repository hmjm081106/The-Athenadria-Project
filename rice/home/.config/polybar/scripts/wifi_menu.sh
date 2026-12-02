#!/usr/bin/env bash
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
# Click handler for the wifi module: scan, pick an SSID, join it.
#
# The rice left this module status-only because the Gentoo box it was authored on
# had no dmenu network front-end packaged. Athenadria drives wifi through
# wpa_supplicant directly, so talk to it over wpa_cli — and prompt for the
# passphrase in rofi, so the PSK is typed on the machine and never travels.

ROFI_CFG="$HOME/.config/rofi/config.rasi"
rofi_menu() { rofi -dmenu -i -theme "$ROFI_CFG" -p "$1"; }
# rofi -dmenu builds its list from stdin. The network list above is fed by a
# pipe, but a password prompt has nothing to pipe in - so without an explicit
# redirect rofi inherits the script's stdin (a terminal, or whatever polybar
# hands it) and either hits EOF and closes instantly or swallows keystrokes as
# menu input. Either way it returns empty and the prompt appears to vanish.
rofi_pass() { rofi -dmenu -password -theme "$ROFI_CFG" -p "$1" < /dev/null; }
note() { notify-send "Wi-Fi" "$1" 2>/dev/null; }

# ---- interface -------------------------------------------------------------
IFACE=""
for d in /sys/class/net/*; do
    [ -d "$d/wireless" ] && { IFACE=$(basename "$d"); break; }
done
[ -z "$IFACE" ] && { note "No wireless interface found"; exit 1; }

# NetworkManager, if it ever gets installed, owns the device; defer to it -- but
# ONLY when it actually manages THIS interface. On a box where wifi is handed to
# wpa_supplicant directly, NM reports the device "unmanaged"; deferring to it
# then yields an empty scan (NM won't touch the radio), so fall through to the
# wpa_cli path instead. nm_state is empty if NM isn't running or doesn't know it.
nm_state=$(nmcli -t -f DEVICE,STATE device status 2>/dev/null \
           | awk -F: -v d="$IFACE" '$1==d {print $2}')
if command -v nmcli >/dev/null 2>&1 && [ -n "$nm_state" ] && [ "$nm_state" != "unmanaged" ]; then
    sel=$(nmcli -t -f SIGNAL,SECURITY,SSID device wifi list --rescan yes \
          | awk -F: '$3 != "" {printf "%s  %s  %s\n", $3, $1"%", $2}' \
          | rofi_menu "Wi-Fi ($IFACE)")
    [ -z "$sel" ] && exit 0
    ssid=$(echo "$sel" | sed 's/  [0-9]*%  .*$//')
    if nmcli -t -f NAME connection show | grep -qxF "$ssid"; then
        nmcli connection up id "$ssid" >/dev/null 2>&1 \
            && note "Connected to $ssid" || note "Failed to connect to $ssid"
    else
        pass=$(rofi_pass "Passphrase for $ssid")
        if [ -n "$pass" ]; then
            nmcli device wifi connect "$ssid" password "$pass" >/dev/null 2>&1 \
                && note "Connected to $ssid" || note "Failed to connect to $ssid"
        else
            nmcli device wifi connect "$ssid" >/dev/null 2>&1 \
                && note "Connected to $ssid" || note "Failed to connect to $ssid"
        fi
    fi
    exit 0
fi

# ---- wpa_supplicant path ---------------------------------------------------
wpa() { wpa_cli -i "$IFACE" "$@" 2>/dev/null; }

if ! wpa status >/dev/null 2>&1; then
    note "wpa_supplicant is not running on $IFACE"
    exit 1
fi

rfkill unblock wifi 2>/dev/null
ip link set "$IFACE" up 2>/dev/null

# Kick off a fresh scan but do NOT block on a fixed delay: wpa_supplicant keeps
# the previous scan's results, so in the common case there is already a list to
# show and the menu can open instantly. Only wait when the cache is genuinely
# empty (first run after boot), and poll rather than sleeping a flat 2s.
wpa scan >/dev/null 2>&1 &

if [ "$(wpa scan_results | tail -n +2 | grep -c .)" -eq 0 ]; then
    for _ in $(seq 1 20); do
        sleep 0.25
        [ "$(wpa scan_results | tail -n +2 | grep -c .)" -gt 0 ] && break
    done
fi

# scan_results is tab separated: bssid / frequency / signal / flags / ssid.
# Keep the strongest entry per SSID and drop hidden ones. Sorting on the signal
# field works because it is negative dBm: -45 outranks -70 numerically.
mapfile -t nets < <(wpa scan_results | tail -n +2 | awk -F'\t' '
    $5 != "" && !seen[$5]++ {
        lock = ($4 ~ /WPA|WEP/) ? "󰌾" : "󰌿"
        printf "%s\t%s\t%s\n", $3, $5, lock
    }' | sort -k1,1 -rn)

if [ ${#nets[@]} -eq 0 ]; then
    note "No networks found"
    exit 0
fi

# Build the menu and the SSID lookup from the same list, so the selection maps
# back exactly instead of being re-parsed out of the rendered label (SSIDs are
# allowed to contain runs of spaces, dashes, anything).
declare -a labels=() ssids=()
for n in "${nets[@]}"; do
    IFS=$'\t' read -r sig ssid_f lock <<<"$n"
    labels+=("$(printf '%s  %s  %s dBm' "$lock" "$ssid_f" "$sig")")
    ssids+=("$ssid_f")
done

sel=$(printf '%s\n' "${labels[@]}" | rofi_menu "Wi-Fi ($IFACE)")
[ -z "$sel" ] && exit 0

ssid=""
for i in "${!labels[@]}"; do
    [ "${labels[$i]}" = "$sel" ] && { ssid="${ssids[$i]}"; break; }
done
[ -z "$ssid" ] && exit 0

# Already configured? Just switch to it.
id=$(wpa list_networks | tail -n +2 | awk -F'\t' -v s="$ssid" '$2 == s {print $1; exit}')

if [ -z "$id" ]; then
    id=$(wpa add_network | tr -d '[:space:]')
    [ -z "$id" ] && { note "Could not add network"; exit 1; }
    wpa set_network "$id" ssid "\"$ssid\"" >/dev/null

    # Re-read the flags for this SSID to decide whether a PSK is needed.
    secured=$(wpa scan_results | awk -F'\t' -v s="$ssid" '$5 == s && $4 ~ /WPA|WEP/ {print 1; exit}')
    if [ -n "$secured" ]; then
        pass=$(rofi_pass "Passphrase for $ssid")
        if [ -z "$pass" ]; then wpa remove_network "$id" >/dev/null; exit 0; fi
        # set_network ... psk hashes it inside wpa_supplicant; the plaintext is
        # never written to a file or a log by this script.
        if ! wpa set_network "$id" psk "\"$pass\"" | grep -q '^OK'; then
            note "Passphrase rejected (needs 8-63 characters)"
            wpa remove_network "$id" >/dev/null
            exit 1
        fi
    else
        wpa set_network "$id" key_mgmt NONE >/dev/null
    fi
fi

wpa select_network "$id" >/dev/null
note "Connecting to $ssid..."

# save_config only works when wpa_supplicant.conf has update_config=1; without
# it the join still works, it just won't survive a reboot.
wpa save_config >/dev/null

for _ in $(seq 1 20); do
    sleep 1
    if wpa status | grep -q '^wpa_state=COMPLETED'; then
        # Ask for a lease now rather than waiting on the next timer tick.
        if command -v dhcpcd >/dev/null 2>&1; then
            dhcpcd -n "$IFACE" >/dev/null 2>&1
        elif command -v udhcpc >/dev/null 2>&1; then
            udhcpc -i "$IFACE" -n -q >/dev/null 2>&1
        fi
        note "Connected to $ssid"
        polybar-msg action "#wifi.hook.0" >/dev/null 2>&1
        exit 0
    fi
done

note "Timed out joining $ssid"
exit 1
