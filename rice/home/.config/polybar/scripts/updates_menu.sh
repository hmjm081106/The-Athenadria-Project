#!/usr/bin/env bash
# Click handler for the 󰚰 module: list what upstream has released since we
# built, and upgrade on request.
#
# Upgrading is a source rebuild through Minerva, so it runs in a terminal where
# the build output is visible and sudo can ask for the password. Nothing is
# upgraded without picking it here first.
ROFI_CFG="$HOME/.config/rofi/config.rasi"
rofi_menu() { rofi -dmenu -i -theme "$ROFI_CFG" -p "$1"; }
STATUS=/var/cache/minerva/status
TERMINAL=alacritty

in_terminal() {
    # Keep the window open afterwards so the result can be read.
    setsid "$TERMINAL" -e bash -c "$1; echo; read -rp 'Press Enter to close'" &
}

if [ ! -r "$STATUS" ]; then
    notify-send "Updates" "No check has run yet - minerva-check.timer runs daily" 2>/dev/null
    exit 0
fi

checked=$(date -r "$STATUS" '+%a %d %b %H:%M')
mapfile -t rows < <(tail -n +2 "$STATUS" | awk -F'\t' 'NF == 3 {printf "󰚰  %s   %s  →  %s\n", $1, $2, $3}')

if [ "${#rows[@]}" -eq 0 ]; then
    printf 'Everything is current\n' | rofi_menu "Checked $checked" >/dev/null
    exit 0
fi

choice=$(printf '%s\n' "󰑓  Upgrade all (${#rows[@]})" "${rows[@]}" | rofi_menu "Checked $checked")
[ -n "$choice" ] || exit 0

case "$choice" in
    *"Upgrade all"*)
        confirm=$(printf 'No\nYes\n' | rofi_menu "Rebuild all ${#rows[@]} packages from source?")
        [ "$confirm" = "Yes" ] && in_terminal "sudo minerva upgrade"
        ;;
    *)
        name=$(printf '%s' "$choice" | awk '{print $2}')
        confirm=$(printf 'No\nYes\n' | rofi_menu "Upgrade $name?")
        [ "$confirm" = "Yes" ] && in_terminal "sudo minerva upgrade $name"
        ;;
esac
