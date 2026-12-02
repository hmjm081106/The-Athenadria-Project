#!/usr/bin/env python3
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
"""Draw the app icons for orrery3d and minerva3d, in the gold-and-lapis rice.

Each icon is a self-contained badge - it carries its own background - so it
reads on a light panel or a dark one. Day and night versions exist anyway,
because every other icon in this rice shifts with it.

TWO RENDERERS, ONE GEOMETRY
---------------------------
The PNGs are drawn with PIL rather than converted from the SVG. ImageMagick's
built-in SVG renderer (there is no rsvg-convert on this system) silently drops
gradients, misplaces `transform="rotate(...)"` and loses thin lines entirely -
the first attempt produced black discs with the orbits sitting outside the
badge. So every shape is computed ONCE as plain points here and then emitted
twice: as SVG polylines for scalable use, and drawn directly for the bitmaps.
Nothing depends on an SVG renderer agreeing with anything.

PNGs are drawn at 4x and downsampled, which is cheaper than finding an
antialiasing library and looks the same.

  orrery3d   the Sun, three tilted orbits, a planet on each
  minerva3d  a hub and its links: one heavily-linked node, things hanging off
"""
import math
import os
from PIL import Image, ImageDraw

NIGHT = dict(
    name="night", ground=(14, 30, 61), rim=(212, 175, 55), ink=(237, 224, 200),
    hot=(242, 199, 68), cool=(42, 172, 184), orbit=(143, 160, 188),
)
DAY = dict(
    name="day", ground=(240, 210, 140), rim=(27, 58, 107), ink=(14, 30, 61),
    hot=(217, 115, 30), cool=(30, 139, 148), orbit=(92, 110, 138),
)

S = 512
R = S / 2
SS = 4                      # supersample factor for the bitmaps


def rot(x, y, cx, cy, deg):
    t = math.radians(deg)
    dx, dy = x - cx, y - cy
    return cx + dx * math.cos(t) - dy * math.sin(t), cy + dx * math.sin(t) + dy * math.cos(t)


def ellipse_points(cx, cy, rx, ry, deg, n=96):
    pts = []
    for i in range(n + 1):
        a = i / n * math.tau
        x, y = cx + rx * math.cos(a), cy + ry * math.sin(a)
        pts.append(rot(x, y, cx, cy, deg))
    return pts


def orrery_shapes(p):
    """(polylines, discs) for the orrery badge."""
    lines, discs = [], []
    tilt = -16
    for i, (rx, ry) in enumerate(((112, 46), (160, 66), (205, 85))):
        lines.append((ellipse_points(R, R, rx, ry, tilt), p["orbit"], 6 - i, 0.75 - i * 0.12))
    for (rx, ry), ang, rad, col in (
        ((112, 46), 205, 17, p["cool"]),
        ((160, 66), 48, 21, p["ink"]),
        ((205, 85), 140, 15, p["hot"]),
    ):
        a = math.radians(ang)
        x, y = rot(R + rx * math.cos(a), R + ry * math.sin(a), R, R, tilt)
        discs.append((x, y, rad, col, None))
    discs.append((R, R, 46, p["hot"], p["rim"]))
    return lines, discs


def graph_shapes(p):
    lines, discs = [], []
    sats = []
    for i in range(8):
        a = math.radians(i * 45 + 12)
        d = 150 if i % 2 == 0 else 112
        sats.append((R + d * math.cos(a), R + d * math.sin(a), 20 if i % 2 == 0 else 15))
    for (x, y, _) in sats:
        lines.append(([(R, R), (x, y)], p["orbit"], 5, 0.55))
    for a, b in ((0, 1), (2, 3), (4, 5), (6, 7)):
        lines.append(([(sats[a][0], sats[a][1]), (sats[b][0], sats[b][1])],
                      p["orbit"], 3.5, 0.35))
    for i, (x, y, r) in enumerate(sats):
        discs.append((x, y, r, p["cool"] if i % 2 else p["ink"], None))
    discs.append((R, R, 52, p["hot"], p["rim"]))
    return lines, discs


def hexs(c):
    return "#%02X%02X%02X" % c


def to_svg(p, lines, discs):
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{S}" height="{S}" '
           f'viewBox="0 0 {S} {S}">',
           f'  <circle cx="{R}" cy="{R}" r="{R-10}" fill="{hexs(p["ground"])}"/>',
           f'  <circle cx="{R}" cy="{R}" r="{R-10}" fill="none" '
           f'stroke="{hexs(p["rim"])}" stroke-width="9" opacity="0.85"/>']
    for pts, col, w, op in lines:
        d = " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)
        out.append(f'  <polyline points="{d}" fill="none" stroke="{hexs(col)}" '
                   f'stroke-width="{w}" opacity="{op:.2f}" stroke-linecap="round"/>')
    for x, y, r, fill, stroke in discs:
        out.append(f'  <circle cx="{x:.1f}" cy="{y:.1f}" r="{r}" fill="{hexs(fill)}"/>')
        if stroke:
            out.append(f'  <circle cx="{x:.1f}" cy="{y:.1f}" r="{r}" fill="none" '
                       f'stroke="{hexs(stroke)}" stroke-width="5" opacity="0.6"/>')
    out.append("</svg>")
    return "\n".join(out)


def to_png(p, lines, discs, size):
    n = S * SS
    img = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    d = ImageDraw.Draw(img, "RGBA")
    k = SS

    d.ellipse([10 * k, 10 * k, (S - 10) * k, (S - 10) * k], fill=p["ground"] + (255,))
    d.ellipse([10 * k, 10 * k, (S - 10) * k, (S - 10) * k],
              outline=p["rim"] + (217,), width=int(9 * k))

    for pts, col, w, op in lines:
        d.line([(x * k, y * k) for x, y in pts],
               fill=col + (int(op * 255),), width=max(1, int(w * k)), joint="curve")

    for x, y, r, fill, stroke in discs:
        bb = [(x - r) * k, (y - r) * k, (x + r) * k, (y + r) * k]
        d.ellipse(bb, fill=fill + (255,))
        if stroke:
            d.ellipse(bb, outline=stroke + (153,), width=int(5 * k))

    return img.resize((size, size), Image.LANCZOS)


ICONS = {"orrery3d": orrery_shapes, "minerva3d": graph_shapes}
SIZES = (16, 22, 24, 32, 48, 64, 128, 256, 512)


def main(outroot="/var/lib/minerva/recipes/_icons"):
    for p in (NIGHT, DAY):
        for name, shapes in ICONS.items():
            lines, discs = shapes(p)
            d = os.path.join(outroot, p["name"])
            os.makedirs(os.path.join(d, "scalable"), exist_ok=True)
            with open(os.path.join(d, "scalable", f"{name}.svg"), "w") as f:
                f.write(to_svg(p, lines, discs))
            for s in SIZES:
                sd = os.path.join(d, f"{s}x{s}")
                os.makedirs(sd, exist_ok=True)
                to_png(p, lines, discs, s).save(os.path.join(sd, f"{name}.png"), optimize=True)
    print(f"  icons written to {outroot}")


if __name__ == "__main__":
    main()
