#!/usr/bin/env python3
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
"""Recolour Adwaita's non-application icons into the rice, as SVG.

make_rice_icons.py handles APPLICATION icons, which are raster artwork. This
handles everything else - mimetypes (every file icon in the file manager),
devices, status, categories, emblems - which Adwaita ships as flat-filled
SVG.

Those are recoloured by rewriting the COLOUR LITERALS in the SVG source, not
by rasterising. There is no rsvg-convert on this system and ImageMagick's own
SVG renderer drops gradients and misplaces transforms, so anything that went
through it would come back wrong. Editing the text keeps them vector, keeps
them sharp at every size, and cannot go wrong in ways a renderer can.

The mapping is the same tritone used for app icons: measure each colour's
luminance, nudge it up the ramp by its saturation, and look up the result.
So Adwaita's blue folder and green tick land at different points on the
gold-lapis ramp rather than both collapsing to one midtone.

Symbolic icons are deliberately left alone: they are single-colour by design
and GTK already tints them to the widget's foreground, which the gtk.css
rice already sets.
"""
import os
import re
import shutil
import sys

SRC = "/usr/share/icons/Adwaita"
CATEGORIES = ("mimetypes", "devices", "status", "places", "categories", "emblems")

NIGHT = [
    (0.00, (9, 16, 34)), (0.30, (27, 58, 107)), (0.55, (143, 125, 60)),
    (0.78, (212, 175, 55)), (1.00, (242, 230, 200)),
]
# The day background is a WARM cream (#FBF2DC), so a warm light icon is
# invisible on it - the first attempt produced document paper at #f2e7d0
# against #FBF2DC and the icons simply disappeared, leaving only their fold
# lines. The light end of this ramp is therefore deliberately COOL: pale
# lapis-white, which separates from warm cream by hue even where it matches
# it in lightness. The stop at 0.84 exists so that anything near-white lands
# in that cool range instead of being dragged down toward gold by
# interpolation from the stop below.
DAY = [
    (0.00, (12, 26, 54)),
    (0.30, (31, 64, 116)),
    (0.52, (120, 92, 40)),
    (0.70, (198, 148, 48)),
    (0.84, (214, 224, 238)),
    (1.00, (244, 248, 254)),
]

HEX = re.compile(r"#([0-9a-fA-F]{6})\b|#([0-9a-fA-F]{3})\b")


def ramp(stops, t):
    for i in range(len(stops) - 1):
        t0, c0 = stops[i]
        t1, c1 = stops[i + 1]
        if t0 <= t <= t1:
            f = 0.0 if t1 == t0 else (t - t0) / (t1 - t0)
            return tuple(int(c0[k] + (c1[k] - c0[k]) * f) for k in range(3))
    return stops[-1][1]


def remap(colour, stops):
    r, g, b = colour
    lum = (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255.0
    sat = (max(r, g, b) - min(r, g, b)) / 255.0
    t = min(1.0, lum + sat * 0.10)
    return ramp(stops, t)


def rewrite(text, stops, cache):
    def sub(m):
        h = m.group(1) or "".join(c * 2 for c in m.group(2))
        if h not in cache:
            c = (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
            cache[h] = "#%02x%02x%02x" % remap(c, stops)
        return cache[h]
    return HEX.sub(sub, text)


def main():
    themes = {"night": ("AthenadriaGold", NIGHT), "day": ("AthenadriaLapis", DAY)}
    total = 0
    for mode, (theme, stops) in themes.items():
        cache = {}
        for cat in CATEGORIES:
            srcdir = os.path.join(SRC, "scalable", cat)
            if not os.path.isdir(srcdir):
                continue
            dstdir = os.path.join("/usr/share/icons", theme, "scalable", cat)
            os.makedirs(dstdir, exist_ok=True)
            for f in sorted(os.listdir(srcdir)):
                if not f.endswith(".svg"):
                    continue
                dst = os.path.join(dstdir, f)
                # never clobber an icon drawn by hand for this rice
                if os.path.exists(dst) and cat == "places":
                    continue
                try:
                    s = open(os.path.join(srcdir, f), encoding="utf-8").read()
                except OSError:
                    continue
                open(dst, "w", encoding="utf-8").write(rewrite(s, stops, cache))
                total += 1
        print(f"  {theme}: {len(cache)} distinct colours remapped")

    # a theme does not search a directory it has not declared
    for theme, _ in themes.values():
        p = os.path.join("/usr/share/icons", theme, "index.theme")
        s = open(p, encoding="utf-8").read()
        have = re.search(r"^Directories=(.*)$", s, re.M).group(1).split(",")
        new = [f"scalable/{c}" for c in CATEGORIES
               if os.path.isdir(os.path.join("/usr/share/icons", theme, "scalable", c))
               and f"scalable/{c}" not in have]
        if new:
            s = re.sub(r"^Directories=(.*)$", "Directories=" + ",".join(have + new),
                       s, count=1, flags=re.M)
            for d in new:
                s += (f"\n[{d}]\nSize=48\nMinSize=16\nMaxSize=512\n"
                      f"Context={d.split('/')[1].capitalize()}\nType=Scalable\n")
            open(p, "w", encoding="utf-8").write(s)
            print(f"  {theme}: declared {len(new)} directories")
        os.system(f"gtk-update-icon-cache -f -q /usr/share/icons/{theme} 2>/dev/null")

    print(f"  {total} svg icons written")


main()
