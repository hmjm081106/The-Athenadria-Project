#!/usr/bin/env python3
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
"""Print a categorized, plain-English i3 keybindings cheat sheet."""

# (category, [(keys, description), ...])
CATEGORIES = [
    ("Apps", [
        ("Super+Enter", "Open terminal (Alacritty)"),
        ("Super+Shift+Enter", "Open terminal (fallback)"),
        ("Super+n", "Open file manager"),
        ("Super+b", "Open browser (Chrome)"),
        ("Super+m", "Open Blender"),
        ("Super+d", "App launcher (rofi)"),
        ("Super+Shift+d", "App launcher (dmenu fallback)"),
        ("Super+Shift+x", "Lock screen"),
        ("Super+Shift+/", "Toggle this cheat sheet"),
        ("Print", "Screenshot (full screen)"),
        ("Shift+Print", "Screenshot (select area)"),
        ("Super+Shift+v", "Clipboard history"),
    ]),
    ("Windows", [
        ("Super+q", "Close focused window"),
        ("Super+f", "Toggle fullscreen"),
        ("Super+Shift+Space", "Toggle floating / tiling"),
        ("Super+Space", "Switch focus: tiling <-> floating"),
        ("Super+a", "Focus parent container"),
        ("Super+h", "Split horizontally"),
        ("Super+v", "Split vertically"),
        ("Super+s", "Layout: stacking"),
        ("Super+w", "Layout: tabbed"),
        ("Super+e", "Layout: toggle split"),
    ]),
    ("Focus & Move", [
        ("Super+j/k/l/;  (or arrows)", "Focus left/down/up/right"),
        ("Super+Shift+j/k/l/;  (or arrows)", "Move window left/down/up/right"),
    ]),
    ("Workspaces", [
        ("Super+1..0", "Switch to workspace 1-10"),
        ("Super+Shift+1..0", "Move window to workspace 1-10"),
    ]),
    ("Resize Mode", [
        ("Super+r", "Enter resize mode"),
        ("j/k/l/;  (or arrows, in resize mode)", "Shrink/grow width & height"),
        ("Enter / Escape / Super+r", "Exit resize mode"),
    ]),
    ("System", [
        ("Super+Shift+c", "Reload i3 config"),
        ("Super+Shift+r", "Restart i3 (keeps layout)"),
        ("Super+Shift+e", "Exit i3 (ends X session)"),
    ]),
]


def main():
    for category, entries in CATEGORIES:
        print(category)
        print("=" * len(category))
        width = min(max((len(k) for k, _ in entries), default=0), 34)
        for key, label in entries:
            if len(key) <= width:
                print(f"  {key.ljust(width)}   {label}")
            else:
                print(f"  {key}")
                print(f"  {' ' * width}   {label}")
        print()


if __name__ == "__main__":
    main()
