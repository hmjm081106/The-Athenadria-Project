#!/usr/bin/env bash
# Click handler for the 󰚰 module: Athenadria's system update (LIFECYCLE.md).
#
# Offers only BLESSED updates -- versions a recipe already names, vetted and
# committed -- and applies them with `minerva update`, each as an atomic
# cascade. Upstream releases are listed for information and cannot be
# installed from here: adopting one is a deliberate recipe bump (`minerva
# upgrade` is that maintainer tool), never a click on the bar.
#
# Updating rebuilds from source, so it runs in a terminal where the build
# output is visible and sudo can ask for the password.
ROFI_CFG="$HOME/.config/rofi/config.rasi"
rofi_menu() { rofi -dmenu -i -theme "$ROFI_CFG" -p "$1"; }
STATUS=/var/cache/minerva/status          # last `minerva check` (upstream)
TERMINAL=alacritty

in_terminal() {
    # Keep the window open afterwards so the result can be read.
    setsid "$TERMINAL" -e bash -c "$1; echo; read -rp 'Press Enter to close'" &
}

json=$(timeout 30 minerva sentinel blessed --json 2>/dev/null)
mapfile -t rows < <(python3 -c '
import json, sys
d = json.loads(sys.argv[1])
for u in d.get("updates", []):
    print("󰚰  %s   %s  →  %s" % (u["name"], u["current"], u["blessed"]))
' "$json" 2>/dev/null)

# Recipes that could not be read: those packages were NOT checked.
mapfile -t blind < <(python3 -c '
import json, sys
for n in json.loads(sys.argv[1]).get("unreadable", []):
    print("   NOT CHECKED: %s (recipe unreadable, restore from the repo)" % n)
' "$json" 2>/dev/null)

# Upstream, for information only.
news=()
if [ -r "$STATUS" ]; then
    mapfile -t news < <(tail -n +2 "$STATUS" | awk -F'\t' \
        'NF == 3 {printf "   upstream: %s %s → %s (not blessed)\n", $1, $2, $3}')
fi

if [ "${#rows[@]}" -eq 0 ]; then
    if [ "${#blind[@]}" -eq 0 ]; then head="Athenadria is current and stable"
    else head="Every package that could be checked is current"; fi
    printf '%s\n' "$head" "${blind[@]}" "${news[@]}" \
        | rofi_menu "Blessed updates" >/dev/null
    exit 0
fi

choice=$(printf '%s\n' "󰑓  Update all (${#rows[@]})" "${rows[@]}" "${blind[@]}" "${news[@]}" \
         | rofi_menu "Blessed updates")
[ -n "$choice" ] || exit 0

case "$choice" in
    *"Update all"*)
        confirm=$(printf 'No\nYes\n' | rofi_menu "Apply all ${#rows[@]} blessed updates?")
        [ "$confirm" = "Yes" ] && in_terminal "sudo minerva update"
        ;;
    *upstream:*|*"NOT CHECKED"*)
        exit 0                                # information, not an action
        ;;
    *)
        name=$(printf '%s' "$choice" | awk '{print $2}')
        confirm=$(printf 'No\nYes\n' | rofi_menu "Update $name to its blessed version?")
        [ "$confirm" = "Yes" ] && in_terminal "sudo minerva update $name"
        ;;
esac
