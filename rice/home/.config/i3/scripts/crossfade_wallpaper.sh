#!/usr/bin/env bash
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
# Transition the desktop wallpaper from $1 to $2 with a "light spreading"
# radial reveal (centered on the sun for day, the bright star cluster for
# night) instead of a flat crossfade, then leave feh showing $2.
set -uo pipefail
export DISPLAY=${DISPLAY:-:0}

old_img="$1"
new_img="$2"
mode="${3:-day}"
frames="${4:-14}"

tmpdir=$(mktemp -d /tmp/wallpaper-crossfade.XXXXXX)
trap 'rm -rf "$tmpdir"' EXIT

screen_res=$(i3-msg -t get_tree | python3 -c "import json,sys; d=json.load(sys.stdin); print(d['rect']['width'], d['rect']['height'])")
screen_w=${screen_res% *}
screen_h=${screen_res#* }

python3 - "$old_img" "$new_img" "$mode" "$frames" "$tmpdir" "$screen_w" "$screen_h" <<'PYEOF'
import sys
from PIL import Image

old_path, new_path, mode, frames, tmpdir, sw, sh = sys.argv[1:8]
frames = int(frames)
sw, sh = int(sw), int(sh)

# Reveal origin as a fraction of screen size: the sun (day) / brightest star
# cluster (night) in each wallpaper, found once via a brightest-pixel scan.
CENTER = {
    "day": (0.660, 0.340),
    "night": (0.566, 0.424),
}
cx_frac, cy_frac = CENTER.get(mode, (0.5, 0.5))
cx, cy = cx_frac * sw, cy_frac * sh


def fill(im, w, h):
    scale = max(w / im.width, h / im.height)
    nw, nh = round(im.width * scale), round(im.height * scale)
    im = im.resize((nw, nh), Image.LANCZOS)
    x = (nw - w) // 2
    y = (nh - h) // 2
    return im.crop((x, y, x + w, y + h))


old = fill(Image.open(old_path).convert("RGB"), sw, sh)
new = fill(Image.open(new_path).convert("RGB"), sw, sh)

# Build a distance-from-center map once (0 at center, 255 at the farthest
# screen corner from it) using PIL's radial_gradient primitive as a fast,
# numpy-free way to get a per-pixel radial field.
maxd = max(
    ((cx - x) ** 2 + (cy - y) ** 2) ** 0.5
    for x in (0, sw)
    for y in (0, sh)
)
side = round(maxd * 2)
grad = Image.radial_gradient("L").resize((side, side), Image.BILINEAR)
left = round(side / 2 - cx)
top = round(side / 2 - cy)
distmap = grad.crop((left, top, left + sw, top + sh))

feather = 46  # softness of the reveal edge, in the same 0-255 distance units

for i in range(1, frames + 1):
    t = i / frames
    threshold = t * (255 + feather) - feather / 2
    lut = []
    for d in range(256):
        v = (threshold - d) / feather * 255 + 128
        lut.append(max(0, min(255, round(v))))
    alpha = distmap.point(lut)
    frame = Image.composite(new, old, alpha)
    frame.save(f"{tmpdir}/frame_{i:03d}.bmp")
PYEOF

for f in "$tmpdir"/frame_*.bmp; do
    feh --bg-center "$f" 2>/dev/null
done

# final authoritative set (also updates ~/.fehbg for session restore)
feh --bg-fill "$new_img"
