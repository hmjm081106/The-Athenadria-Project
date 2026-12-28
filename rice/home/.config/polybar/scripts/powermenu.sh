#!/usr/bin/env bash
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
# Power menu for the bar's 󰐥 button. Referenced by config.ini but missing from
# the rice package, so the button did nothing.
#
# Shutdown/reboot/logout ask for confirmation: the button sits immediately next
# to the app menu and a stray click should not take the desktop down.
#
# The power-profile entry appears only when the firmware exposes one. That is
# deliberate: it needs the Lenovo GameZone driver, which exists in 7.2.8-pm and
# not in the older kernels still in the GRUB menu. Booted into one of those,
# the entry is simply absent rather than broken.

ROFI_CFG="$HOME/.config/rofi/config.rasi"
rofi_menu() { rofi -dmenu -i -theme "$ROFI_CFG" -p "$1"; }

PROFILE=/sys/firmware/acpi/platform_profile
CHOICES=/sys/firmware/acpi/platform_profile_choices

confirm() {
    [ "$(printf 'No\nYes\n' | rofi_menu "$1?")" = "Yes" ]
}

note() {
    command -v notify-send >/dev/null 2>&1 && notify-send -a Power -u low "$1" "$2"
}

profile_menu() {
    local cur sel list=""
    cur=$(cat "$PROFILE" 2>/dev/null)
    # Plain circles rather than Nerd Font glyphs: this list is built from
    # whatever the firmware reports, so it has to render for names nobody
    # picked an icon for.
    for p in $(cat "$CHOICES" 2>/dev/null); do
        # "custom" is not a mode in its own right - it only means anything once
        # a fan/TDP curve has been defined through the tuning interface, so
        # picking it from a menu sets a mode with nothing behind it.
        [ "$p" = "custom" ] && continue
        if [ "$p" = "$cur" ]; then list+="●  $p"$'\n'; else list+="○  $p"$'\n'; fi
    done
    [ -n "$list" ] || return

    sel=$(printf '%s' "$list" | rofi_menu "Power profile")
    [ -n "$sel" ] || return
    sel=${sel##* }                       # strip the marker and spacing
    [ "$sel" = "$cur" ] && return        # nothing to do

    if printf '%s' "$sel" | sudo -n tee "$PROFILE" >/dev/null 2>&1; then
        note "Power profile" "now $(cat "$PROFILE" 2>/dev/null)"
    else
        note "Power profile" "could not switch to $sel"
    fi
}

# Build the top-level menu, labelling the profile entry with the current one.
# Suspend, reboot, power off: through whichever init is running (Vesta's own
# commands under Vesta, systemctl under systemd). Each is allowed without a
# password by /etc/sudoers.d/vesta-power, which the vesta package installs.
power() {
    if [ "$(cat /proc/1/comm 2>/dev/null)" = vesta ]; then
        case "$1" in
            suspend) sudo -n /usr/local/sbin/vesta-power suspend ;;
            *)       sudo -n "/usr/local/lib/vesta/bin/$1" ;;
        esac
    else
        sudo -n systemctl "$1"
    fi
}

menu='󰌾  Lock\n󱄄  Suspend\n'
if [ -r "$PROFILE" ]; then
    menu+="󰓅  Power profile  ($(cat "$PROFILE" 2>/dev/null))\n"
fi
menu+='󰗽  Log out\n󰜉  Reboot\n󰐥  Shut down\n'

choice=$(printf "$menu" | rofi_menu "Power")

case "$choice" in
    *Lock*)
        # i3lock is the rice's locker; fall back to a blank DPMS off if absent.
        if command -v i3lock >/dev/null 2>&1; then
            i3lock -c 081022 -e -f
        else
            xset dpms force off
        fi
        ;;
    *Suspend*)
        # Lock first so the screen is not left unlocked on resume.
        command -v i3lock >/dev/null 2>&1 && i3lock -c 081022 -e -f
        power suspend
        ;;
    *"Power profile"*)
        profile_menu
        ;;
    *"Log out"*)
        confirm "Log out" && i3-msg exit
        ;;
    *Reboot*)
        confirm "Reboot" && power reboot
        ;;
    *"Shut down"*)
        confirm "Shut down" && power poweroff
        ;;
esac
exit 0
