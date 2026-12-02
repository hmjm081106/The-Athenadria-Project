#!/bin/sh
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
# Pin Leaena to the bottom-right corner of the screen she is on, whatever
# its size and hers: 15 px in from the right edge, her bottom 30 px above
# the screen's - lined up with the two widgets. On a 1920x1080 screen that is
# 1660,630 - where the old fixed rule put her; on another screen a fixed
# spot can fall off the edge, and then i3 drops her in the middle. i3 runs
# this each time her window appears (the for_window rule in the i3 config).
sleep 0.2
i3-msg -t get_tree | python3 -c '
import json, subprocess, sys

def find(n, out=None):
    if n.get("type") == "output" and n.get("name") != "__i3":
        out = n
    if (n.get("window_properties") or {}).get("class") == "Leaena":
        return n, out
    for c in n.get("nodes", []) + n.get("floating_nodes", []):
        hit = find(c, out)
        if hit:
            return hit
    return None

hit = find(json.load(sys.stdin))
if hit and hit[1]:
    win, scr = hit[0]["rect"], hit[1]["rect"]
    x = scr["x"] + scr["width"] - win["width"] - 15
    y = scr["y"] + scr["height"] - win["height"] - 30
    subprocess.run(["i3-msg", "-q", "[class=\"Leaena\"] move position %d px %d px" % (x, y)])
'
