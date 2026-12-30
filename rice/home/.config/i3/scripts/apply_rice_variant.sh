#!/usr/bin/env bash
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
# Swap the entire rice (colors, icons, GTK theme) between the "night"
# (navy-dominant/gold-accent) and "day" (gold-dominant/navy-accent) variants.
# Called from daynight.sh whenever the wallpaper mode changes.
set -uo pipefail
export DISPLAY=${DISPLAY:-:0}

mode="${1:-}"
if [ "$mode" != "day" ] && [ "$mode" != "night" ]; then
    echo "usage: apply_rice_variant.sh day|night" >&2
    exit 1
fi

FILES=(
    ~/.config/i3/config
    ~/.config/polybar/config.ini
    ~/.config/polybar/scripts/brightness.sh
    ~/.config/polybar/scripts/calendar.sh
    ~/.config/polybar/scripts/wifi.sh
    ~/.config/polybar/scripts/bluetooth.sh
    ~/.config/picom/picom.conf
    ~/.config/rofi/config.rasi
    ~/.config/i3status/config
    ~/.config/alacritty/alacritty.toml
    ~/.config/dunst/dunstrc
    ~/.config/gtk-3.0/gtk.css
    ~/.config/gtk-3.0/settings.ini
    ~/.config/btop/btop.conf
    ~/.config/conky/conky.conf
    ~/.config/conky/keybinds.conf
)

# Firefox profiles are discovered, never named. This list used to hardcode
# e59k0ido.default-release, a profile that no longer exists - so for an
# unknown stretch the browser was simply left out of every rice switch while
# the script reported success. A glob cannot go stale that way. Both the XDG
# path and the legacy ~/.mozilla one are searched, and a profile is only
# added if athenadria-firefox-rice has actually seeded its variants.
for _chrome in ~/.config/mozilla/firefox/*/chrome ~/.mozilla/firefox/*/chrome; do
    [ -d "$_chrome" ] || continue
    for _sheet in userChrome.css userContent.css; do
        [ -f "$_chrome/$_sheet.day" ] || continue
        [ -f "$_chrome/$_sheet.night" ] || continue
        FILES+=("$_chrome/$_sheet")
    done
done

for f in "${FILES[@]}"; do
    variant="${f}.${mode}"
    if [ -f "$variant" ]; then
        cp "$variant" "$f"
    else
        echo "warning: missing $variant" >&2
    fi
done

# --- icons ---
ICON_SRC=~/.local/share/rice-icons/$mode
if [ -d "$ICON_SRC/sized" ]; then
    for sizedir in "$ICON_SRC"/sized/*/apps; do
        sz=$(basename "$(dirname "$sizedir")")
        mkdir -p ~/.local/share/icons/hicolor/"$sz"/apps
        cp "$sizedir"/*.png ~/.local/share/icons/hicolor/"$sz"/apps/ 2>/dev/null
    done
fi
if [ -d "$ICON_SRC/scalable" ]; then
    for catdir in "$ICON_SRC"/scalable/*/; do
        cat=$(basename "$catdir")
        mkdir -p ~/.local/share/icons/hicolor/scalable/"$cat"
        cp "$catdir"*.svg ~/.local/share/icons/hicolor/scalable/"$cat"/ 2>/dev/null
    done
fi
# A theme directory with a cache but NO index.theme is not a theme at all:
# GTK reports "the hicolor theme was not found", and because
# ~/.local/share/icons shadows /usr/share/icons, that breaks fallback for
# EVERY icon this directory does not itself contain. It is how Firefox lost
# the Athenadria mark - the mark is in the system hicolor, and the lookup
# never got there. /usr/share/icons/hicolor has no index.theme either, which
# is the deeper gap; this makes the user's copy a valid theme so the chain
# works regardless.
if [ ! -f ~/.local/share/icons/hicolor/index.theme ]; then
    python3 - <<'PYTHON'
import os
user = os.path.expanduser("~/.local/share/icons/hicolor")
system = "/usr/share/icons/hicolor"
ctxs = ["apps", "devices", "places", "mimetypes", "status", "actions",
        "categories", "emblems"]
dirs, blocks = [], []
for s in [16, 22, 24, 32, 48, 64, 128, 256, 512]:
    for c in ctxs:
        rel = f"{s}x{s}/{c}"
        if os.path.isdir(os.path.join(user, rel)) or os.path.isdir(os.path.join(system, rel)):
            dirs.append(rel)
            blocks.append(f"[{rel}]\nSize={s}\nContext={c.capitalize()}\nType=Threshold\n")
for c in ctxs:
    rel = f"scalable/{c}"
    if os.path.isdir(os.path.join(user, rel)) or os.path.isdir(os.path.join(system, rel)):
        dirs.append(rel)
        blocks.append(f"[{rel}]\nSize=128\nMinSize=8\nMaxSize=512\nContext={c.capitalize()}\nType=Scalable\n")
os.makedirs(user, exist_ok=True)
open(os.path.join(user, "index.theme"), "w").write(
    "[Icon Theme]\nName=Hicolor\nComment=Fallback icon theme\nHidden=true\n"
    f"Directories={','.join(dirs)}\n\n" + "\n".join(blocks))
PYTHON
fi

gtk-update-icon-cache -f -t ~/.local/share/icons/hicolor >/dev/null 2>&1
rm -f ~/.cache/rofi3.druncache

# --- reload/restart live pieces ---
i3-msg reload >/dev/null 2>&1

if pgrep -x polybar >/dev/null 2>&1 || [ -f ~/.config/polybar/launch.sh ]; then
    ~/.config/polybar/launch.sh >/dev/null 2>&1 &
    disown
fi

# btop reads btop.conf and its theme once at startup, so a running instance
# would keep the old colours until it was restarted. It re-reads both on
# SIGUSR2 and keeps running (USR1 does something else), so a poke is enough. -x matches the process
# name exactly; -f would match this script's own command line.
if pgrep -x btop >/dev/null 2>&1; then
    pkill -USR2 -x btop
fi


# Firefox reads userChrome.css only at startup, so restarting is the only way
# the new rice can reach an open browser. SIGTERM lets it save the session
# first (browser.startup.page=3 restores the tabs). -x matches the process
# name exactly: the process is firefox-bin, and -f would match this script.
if pgrep -x firefox-bin >/dev/null 2>&1; then
    pkill -TERM -x firefox-bin
    for _ in $(seq 1 60); do
        pgrep -x firefox-bin >/dev/null 2>&1 || break
        sleep 0.25
    done
    if pgrep -x firefox-bin >/dev/null 2>&1; then
        echo "apply_rice_variant: firefox did not exit, killing" >&2
        pkill -KILL -x firefox-bin
        sleep 1
    fi
    # the profile lock outlives the process briefly; launching too early just
    # hands the arguments to the dying instance
    # wait for every profile's lock, not one named profile's
    for _ in $(seq 1 20); do
        _locked=""
        for _lock in "$HOME"/.config/mozilla/firefox/*/.parentlock \
                     "$HOME"/.mozilla/firefox/*/.parentlock; do
            [ -e "$_lock" ] && _locked=yes
        done
        [ -n "$_locked" ] || break
        sleep 0.25
    done
    # Via the launcher, not /usr/local/bin/firefox directly: this runs from a
    # systemd service with no DBUS_SESSION_BUS_ADDRESS, and Firefox in firejail
    # (once you set it up) dies without it ("DBus user socket was not found"). The launcher imports
    # the address from i3. See ~/.local/bin/firefox-launch.sh.
    setsid "$HOME/.local/bin/firefox-launch.sh" >/dev/null 2>&1 &
    disown
fi

if pgrep -x picom >/dev/null 2>&1; then
    pkill -x picom
    sleep 0.3
    picom --config ~/.config/picom/picom.conf >/dev/null 2>&1 &
    disown
fi

if pgrep -x dunst >/dev/null 2>&1; then
    pkill -x dunst
    sleep 0.2
    dunst >/dev/null 2>&1 &
    disown
fi

# The keybinds-cheat-sheet conky is shown/hidden by simply not running it
# (see keybinds_help.sh) -- restart each conky independently and only if it
# was already running, so a hidden cheat sheet doesn't get toggled back on.
if pgrep -f "^conky -c.*conky\.conf$" >/dev/null 2>&1; then
    pkill -f "^conky -c.*conky\.conf$"
    sleep 0.2
    conky -c ~/.config/conky/conky.conf >/dev/null 2>&1 &
    disown
fi

if pgrep -f "^conky -c.*keybinds\.conf$" >/dev/null 2>&1; then
    pkill -f "^conky -c.*keybinds\.conf$"
    sleep 0.2
    conky -c ~/.config/conky/keybinds.conf >/dev/null 2>&1 &
    disown
fi

echo "$mode" > ~/.cache/rice_variant
