#!/usr/bin/env python3
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
"""Recolour every application icon into the gold-and-lapis rice.

WHY RECOLOUR RATHER THAN REDRAW
-------------------------------
Twenty-six applications cannot each be given a hand-drawn icon, and a menu of
twenty-six identical gold squares would be worse than the stock icons. So each
app's own artwork is kept - its silhouette, its layout, whatever makes it
recognisable at a glance - and only its COLOURS are replaced. GIMP still looks
like GIMP; it just looks like GIMP carved out of lapis and gilded.

The mapping is a tritone: luminance is measured, then used to pick a colour
along a ramp from deep lapis through gold to limestone. Dark parts of the
original become the dark end, light parts the light end, so contrast and
legibility survive. Alpha is carried through untouched, so nothing gains a
background it did not have.

Saturation is folded in slightly: strongly coloured areas lean toward gold and
near-grey areas stay neutral, which keeps logos from flattening into a
featureless smear.

orrery3d and minerva3d are excluded - they are drawn as vectors in this
palette already and recolouring them would only degrade them.
"""
import os
import subprocess
import sys

from PIL import Image

SKIP = {"orrery3d", "minerva3d"}
SIZES = (16, 22, 24, 32, 48, 64, 128, 256)

# luminance stop -> colour. Dark to light.
NIGHT = [
    (0.00, (9, 16, 34)),        # deep lapis, almost the window ground
    (0.30, (27, 58, 107)),      # lapis
    (0.55, (143, 125, 60)),     # old gold, the midtone
    (0.78, (212, 175, 55)),     # gold
    (1.00, (242, 230, 200)),    # limestone
]
DAY = [
    (0.00, (14, 30, 61)),       # lapis ink
    (0.30, (27, 58, 107)),
    (0.55, (120, 92, 40)),
    (0.78, (205, 150, 45)),
    (1.00, (250, 240, 215)),    # papyrus
]

# Flatpak keeps each app's icons inside its own export tree rather than in a
# shared hicolor, and /usr/local/share/icons/hicolor puts some icons directly
# under <size>/ with no apps/ subdirectory. Missing either meant Audacity,
# GIMP and Steam kept their stock artwork while everything else was recoloured.
# NOTE: ~/.local/share/icons/hicolor is deliberately NOT here. That is where
# the recoloured icons are INSTALLED, so including it made this read its own
# output: when BibleTime's first pass produced a blank image, the fallback
# dutifully found that same blank image and used it again.
ICON_DIRS = [
    "/usr/local/share/icons/hicolor",
    "/usr/share/icons/hicolor",
    "/usr/share/pixmaps",
    "/var/lib/flatpak/exports/share/icons",
    # Some apps keep their artwork in their own data directory and only
    # install a themed SVG. BibleTime does exactly this: its hicolor entry is
    # SVG-only, and ImageMagick rasterised it to an empty image.
    "/usr/share/bibletime/icons",
    "/var/lib/flatpak/app/com.valvesoftware.Steam/x86_64/stable/1ea2cc62d5d76d9122fb2980b3829555b8f5076a67a6bcd42c4a6f6becd33390/export/share/icons",
    "/var/lib/flatpak/app/com.valvesoftware.Steam/x86_64/stable/active/export/share/icons",
    "/var/lib/flatpak/app/org.gimp.GIMP/x86_64/stable/1d8b67528a880a58af27b0b445feb26797069b0eed0152a9d0dc15b12c9f6088/export/share/icons",
    "/var/lib/flatpak/app/org.gimp.GIMP/x86_64/stable/active/export/share/icons",
    # WiiUDownloader is a USER flatpak. Its exported icon is SVG-only, which
    # ImageMagick renders badly here, but its app-info carries a 256px PNG.
    "/home/athenadriauser/.local/share/flatpak/app/io.github.xpl0itu.wiiudownloader/x86_64/master/active/files/share/app-info/icons/flatpak",
]


def ramp_lut(stops):
    """256-entry lookup per channel, linearly interpolated between stops."""
    r, g, b = [], [], []
    for v in range(256):
        t = v / 255.0
        for i in range(len(stops) - 1):
            t0, c0 = stops[i]
            t1, c1 = stops[i + 1]
            if t0 <= t <= t1:
                f = 0.0 if t1 == t0 else (t - t0) / (t1 - t0)
                r.append(int(c0[0] + (c1[0] - c0[0]) * f))
                g.append(int(c0[1] + (c1[1] - c0[1]) * f))
                b.append(int(c0[2] + (c1[2] - c0[2]) * f))
                break
        else:
            r.append(stops[-1][1][0]); g.append(stops[-1][1][1]); b.append(stops[-1][1][2])
    return r, g, b


def find_source(name, avoid=None):
    """Largest available raster for an icon name; falls back to an SVG."""
    best = None
    best_px = 0
    for root in ICON_DIRS:
        if not os.path.isdir(root):
            continue
        for dirpath, _, files in os.walk(root):
            for f in files:
                stem, ext = os.path.splitext(f)
                # exact name, or the last dotted component: BibleTime's entry
                # is info.bibletime.BibleTime but its own PNG is bibletime.png
                if stem != name and stem.lower() != name.split(".")[-1].lower():
                    continue
                p = os.path.join(dirpath, f)
                if avoid and os.path.abspath(p) == os.path.abspath(avoid):
                    continue
                if ext.lower() == ".png":
                    try:
                        w, _ = Image.open(p).size
                    except Exception:            # noqa: BLE001
                        continue
                    if w > best_px:
                        best, best_px = p, w
                elif ext.lower() == ".svg" and best_px == 0:
                    best = p
    return best


def is_blank(img):
    """True if effectively nothing is drawn: under 2% of pixels visible."""
    a = img.split()[3]
    data = a.get_flattened_data() if hasattr(a, "get_flattened_data") else list(a.getdata())
    nz = sum(1 for v in data if v > 8)
    return nz / float(img.size[0] * img.size[1]) < 0.02


def load_rgba(path):
    if path.lower().endswith(".svg"):
        # ImageMagick's SVG support here is poor (no rsvg-convert on this
        # system): it drops gradients and misplaces transforms. Acceptable
        # for recolouring, where only the silhouette has to survive, but it
        # is why a PNG source is always preferred above.
        out = "/tmp/_rice_svg.png"
        subprocess.run(["magick", "-background", "none", path,
                        "-resize", "256x256", out],
                       capture_output=True, check=False)
        if not os.path.exists(out):
            return None
        img = Image.open(out).convert("RGBA")
        os.unlink(out)
        return img
    try:
        return Image.open(path).convert("RGBA")
    except Exception:                            # noqa: BLE001
        return None


def recolour(img, lut):
    r, g, b = img.split()[:3]
    a = img.split()[3]
    # perceptual luminance, then a nudge from saturation so coloured areas
    # move up the ramp toward gold instead of collapsing to the midtone
    grey = Image.merge("RGB", (r, g, b)).convert("L")
    px = grey.load()
    rp, gp, bp = r.load(), g.load(), b.load()
    w, h = grey.size
    for y in range(h):
        for x in range(w):
            mx = max(rp[x, y], gp[x, y], bp[x, y])
            mn = min(rp[x, y], gp[x, y], bp[x, y])
            sat = (mx - mn) / 255.0
            v = px[x, y] + int(sat * 26)
            px[x, y] = 255 if v > 255 else v
    lr, lg, lb = lut
    out = Image.merge("RGB", (grey.point(lr), grey.point(lg), grey.point(lb)))
    out.putalpha(a)
    return out


def main(names):
    outroot = "/home/athenadriauser/.local/share/rice-icons"
    luts = {"night": ramp_lut(NIGHT), "day": ramp_lut(DAY)}
    done, missing, blank = [], [], []

    for name in sorted(set(names)):
        if name in SKIP:
            continue
        src = find_source(name)
        if not src:
            missing.append(name)
            continue
        img = load_rgba(src)
        if img is None:
            missing.append(name)
            continue

        # ImageMagick fails on some SVGs by producing a fully transparent
        # image rather than an error. That is how BibleTime ended up with a
        # 143-byte blank icon that looked fine in every file listing and
        # showed as nothing in the menu. Check, and fall back to any other
        # source for the same name rather than shipping an empty icon.
        if is_blank(img):
            alt = find_source(name, avoid=src)
            img = load_rgba(alt) if alt else None
            if img is None or is_blank(img):
                blank.append(name)
                continue
        if max(img.size) < 128:
            img = img.resize((128, 128), Image.LANCZOS)

        for mode, lut in luts.items():
            rc = recolour(img, lut)
            for s in SIZES:
                d = os.path.join(outroot, mode, "sized", f"{s}x{s}", "apps")
                os.makedirs(d, exist_ok=True)
                rc.resize((s, s), Image.LANCZOS).save(
                    os.path.join(d, f"{name}.png"), optimize=True)
        done.append(name)

    print(f"  recoloured {len(done)}")
    if blank:
        print(f"  BLANK after every fallback, left alone: {', '.join(blank)}")
    if missing:
        print(f"  no source found for {len(missing)}: {', '.join(missing)}")
    return done


if __name__ == "__main__":
    main(sys.argv[1:])
