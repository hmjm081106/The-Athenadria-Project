#!/usr/bin/env python3
"""Generate equirectangular surface maps for the planets.

WHY PROCEDURAL AND NOT PHOTOGRAPHS
----------------------------------
Real maps exist and look better, but they come with licences, downloads and a
dependency on somebody else's server still being there in a year. At the zoom
an orrery is actually used at, a planet is between six pixels and a thumbnail,
and what the eye needs is: is it banded or mottled, what colour, does it have
poles, and - above all - IS IT TURNING. Procedural maps answer all of that and
belong to the system that drew them.

The one honest loss is Earth: these continents are not the real continents.
Anything else would mean shipping a photograph.

METHOD
------
PIL's effect_noise is Gaussian noise generated in C, which is the only thing
fast enough to do per-pixel work from Python here. Everything is built by
stacking blurred noise at several scales (cheap fractal turbulence), using it
to pick between colours, and warping band boundaries so they are not ruled
lines. Textures are seamless in longitude: the left and right edges are
cross-faded so there is no visible join where the map wraps.
"""
import math, os, random
from PIL import Image, ImageChops, ImageEnhance, ImageFilter, ImageOps

W, H = 1024, 512
OUT = "/usr/local/share/orrery3d/textures"


def noise(w, h, scale, seed):
    """One octave of value noise. `scale` divides the resolution: bigger
    scale means bigger, smoother blobs.

    Generated small and scaled UP, rather than generated large and blurred
    down. Blurring Gaussian noise with a big radius averages it to flat grey -
    a radius of 48 on a 1024px map left essentially no variation at all, and
    the autocontrast afterwards amplified nothing but a corner artifact. Every
    planet came out a single flat colour because of it.
    """
    random.seed(seed)
    sw, sh = max(3, w // scale), max(2, h // scale)
    n = Image.effect_noise((sw, sh), 64)
    n = n.resize((w, h), Image.BICUBIC)
    return ImageOps.autocontrast(n)


def turbulence(w, h, seed, octaves=((64, 1.0), (22, 0.5), (8, 0.26), (3, 0.12))):
    """Octaves of value noise, combined by weighted average.

    Averaged, not summed: ImageChops.add clips at 255, and four summed octaves
    drove nearly every pixel to white.
    """
    acc = None
    total = 0.0
    for i, (scale, amp) in enumerate(octaves):
        n = noise(w, h, scale, seed + i * 977)
        if acc is None:
            acc, total = n, amp
        else:
            acc = Image.blend(acc, n, amp / (total + amp))
            total += amp
    return ImageOps.autocontrast(acc)


def seamless(img):
    """Cross-fade the two vertical edges so the map wraps without a seam."""
    w, h = img.size
    band = max(8, w // 24)
    left = img.crop((0, 0, band, h))
    right = img.crop((w - band, 0, w, h))
    mask = Image.linear_gradient("L").resize((band, h))
    blended = Image.composite(left, right, mask)
    out = img.copy()
    out.paste(blended, (w - band, 0))
    return out


def colourise(grey, ramp):
    """Map a greyscale field through a list of (stop 0-1, (r,g,b))."""
    lut_r, lut_g, lut_b = [], [], []
    for v in range(256):
        t = v / 255.0
        for i in range(len(ramp) - 1):
            t0, c0 = ramp[i]
            t1, c1 = ramp[i + 1]
            if t0 <= t <= t1:
                f = 0.0 if t1 == t0 else (t - t0) / (t1 - t0)
                lut_r.append(int(c0[0] + (c1[0] - c0[0]) * f))
                lut_g.append(int(c0[1] + (c1[1] - c0[1]) * f))
                lut_b.append(int(c0[2] + (c1[2] - c0[2]) * f))
                break
        else:
            lut_r.append(ramp[-1][1][0]); lut_g.append(ramp[-1][1][1]); lut_b.append(ramp[-1][1][2])
    return Image.merge("RGB", (grey.point(lut_r), grey.point(lut_g), grey.point(lut_b)))


def banded(seed, bands, warp=26, detail=0.55):
    """Gas giant: horizontal belts, warped sideways so they swirl.

    Real belts are zonal jets - they run parallel to the equator and shear
    against each other. Drawing straight stripes and then displacing each row
    by a slowly varying amount gives the same look for almost no work.
    """
    col = Image.new("RGB", (1, H))
    for y in range(H):
        t = y / (H - 1)
        for i in range(len(bands) - 1):
            t0, c0 = bands[i]
            t1, c1 = bands[i + 1]
            if t0 <= t <= t1:
                f = 0.0 if t1 == t0 else (t - t0) / (t1 - t0)
                col.putpixel((0, y), tuple(int(c0[k] + (c1[k] - c0[k]) * f) for k in range(3)))
                break
    img = col.resize((W, H))

    # sideways displacement per row
    disp = noise(8, H, 6, seed).resize((1, H))
    out = Image.new("RGB", (W, H))
    for y in range(H):
        d = int((disp.getpixel((0, y)) - 128) / 128.0 * warp)
        row = img.crop((0, y, W, y + 1))
        out.paste(ImageChops.offset(row, d, 0), (0, y))

    # fine mottling on top
    t = turbulence(W, H, seed + 31).filter(ImageFilter.GaussianBlur(1.2))
    out = Image.blend(out, colourise(t, [(0.0, (0, 0, 0)), (1.0, (255, 255, 255))]), detail * 0.18)
    # Lit and viewed at an angle, gentle belts wash out to a flat ball. The
    # real contrast between Jupiter's belts and zones is strong; push it back
    # up so the banding survives the lighting.
    return ImageEnhance.Contrast(out).enhance(1.45)


def rocky(seed, ramp, craters=0):
    img = colourise(turbulence(W, H, seed), ramp)
    if craters:
        d = Image.new("L", (W, H), 0)
        px = d.load()
        random.seed(seed + 7)
        for _ in range(craters):
            cx, cy = random.randrange(W), random.randrange(40, H - 40)
            r = random.randint(3, 13)
            for yy in range(max(0, cy - r), min(H, cy + r)):
                for xx in range(cx - r, cx + r):
                    dx, dy = xx - cx, yy - cy
                    if dx * dx + dy * dy <= r * r:
                        px[xx % W, yy] = 210
        d = d.filter(ImageFilter.GaussianBlur(1.4))
        img = Image.composite(ImageOps.autocontrast(img).point(lambda v: int(v * 0.72)), img, d)
    return img


def polar_caps(img, extent=0.055, colour=(246, 248, 252), softness=16):
    """White caps top and bottom, with a ragged edge."""
    m = Image.new("L", (W, H), 0)
    px = m.load()
    rag = noise(W, H, 10, 99)
    for y in range(H):
        t = min(y, H - 1 - y) / (H - 1)
        if t < extent * 1.9:
            base = max(0, min(255, int((extent * 1.9 - t) / (extent * 1.9) * 300)))
            for x in range(W):
                px[x, y] = max(0, min(255, base - (rag.getpixel((x, y)) - 128)))
    m = m.filter(ImageFilter.GaussianBlur(softness / 8))
    return Image.composite(Image.new("RGB", (W, H), colour), img, m)


def build():
    os.makedirs(OUT, exist_ok=True)
    made = []

    # --- Mercury: airless, cratered, grey with a faint warm cast
    made.append(("mercury", polar_caps(rocky(11, [
        (0.0, (62, 58, 56)), (0.45, (116, 110, 104)), (0.75, (150, 143, 134)),
        (1.0, (186, 178, 168))], craters=190), extent=0.012, softness=6)))

    # --- Venus: unbroken sulphuric cloud, cream to ochre
    made.append(("venus", banded(23, [
        (0.0, (214, 190, 140)), (0.22, (238, 220, 170)), (0.5, (246, 232, 190)),
        (0.78, (232, 208, 158)), (1.0, (208, 184, 136))], warp=40, detail=0.9)))

    # --- Earth: ocean, land, cloud. The continents are invented.
    land = turbulence(W, H, 57)
    # Sea level sits at 0.66, not halfway. Averaged octaves cluster around the
    # middle of the range, so a midpoint threshold put almost the whole globe
    # above water. Earth is 71% ocean and it should look it.
    earth = colourise(land, [
        (0.0, (6, 20, 56)), (0.30, (12, 44, 96)), (0.55, (18, 72, 124)),
        (0.645, (26, 96, 150)), (0.665, (198, 184, 140)),
        (0.70, (58, 106, 48)), (0.84, (38, 82, 36)),
        (0.93, (104, 96, 74)), (1.0, (226, 226, 220))])
    # Cloud cover. The threshold matters more than it looks: turbulence is
    # autocontrasted to span the full range, so cutting at the midpoint makes
    # most of the planet cloud and buries the oceans entirely - which is
    # exactly what happened the first time. Earth is about 2/3 cloudy seen
    # from space, but that cloud is thin and broken, not an opaque shell, so
    # the mask is both higher-threshold and capped well below solid white.
    cloud = turbulence(W, H, 71, octaves=((30, 1.0), (12, 0.5), (5, 0.25)))
    earth = Image.composite(Image.new("RGB", (W, H), (248, 250, 252)), earth,
                            cloud.point(lambda v: min(190, max(0, v - 188) * 3)))
    made.append(("earth", polar_caps(earth, extent=0.016)))

    # --- Mars: iron oxide, dark basalt plains, big caps
    made.append(("mars", polar_caps(rocky(89, [
        (0.0, (86, 40, 26)), (0.35, (142, 72, 42)), (0.6, (178, 98, 58)),
        (0.82, (202, 126, 82)), (1.0, (224, 162, 118))], craters=70), extent=0.022)))

    # --- Jupiter: the belts and zones, and a red spot
    jup = banded(103, [
        (0.0, (168, 150, 128)), (0.12, (206, 190, 164)), (0.22, (150, 116, 86)),
        (0.33, (224, 208, 180)), (0.44, (166, 128, 94)), (0.52, (232, 216, 190)),
        (0.60, (158, 120, 88)), (0.72, (218, 202, 176)), (0.84, (148, 116, 90)),
        (1.0, (176, 160, 138))], warp=34, detail=0.75)
    spot = Image.new("L", (W, H), 0)
    sx, sy, sw, sh = int(W * 0.63), int(H * 0.63), 92, 46
    for y in range(sy - sh, sy + sh):
        for x in range(sx - sw, sx + sw):
            if ((x - sx) / sw) ** 2 + ((y - sy) / sh) ** 2 <= 1.0:
                spot.putpixel((x % W, y), 235)
    spot = spot.filter(ImageFilter.GaussianBlur(7))
    jup = Image.composite(Image.new("RGB", (W, H), (196, 104, 72)), jup, spot)
    made.append(("jupiter", jup))

    # --- Saturn: the same machinery, softer and paler
    made.append(("saturn", banded(131, [
        (0.0, (186, 168, 136)), (0.18, (228, 212, 176)), (0.36, (206, 186, 148)),
        (0.54, (236, 222, 190)), (0.72, (210, 190, 152)), (1.0, (192, 174, 142))],
        warp=22, detail=0.45)))

    # --- Uranus: nearly featureless methane cyan
    made.append(("uranus", banded(149, [
        (0.0, (150, 198, 206)), (0.5, (186, 226, 230)), (1.0, (154, 200, 208))],
        warp=10, detail=0.18)))

    # --- Neptune: deeper blue, with the faint dark spot
    nep = banded(167, [
        (0.0, (36, 64, 136)), (0.4, (58, 96, 178)), (0.6, (74, 116, 196)),
        (1.0, (40, 70, 142))], warp=16, detail=0.3)
    made.append(("neptune", nep))

    # --- Pluto: mottled nitrogen ice, light and dark terrain
    made.append(("pluto", rocky(181, [
        (0.0, (74, 62, 58)), (0.4, (132, 112, 100)), (0.62, (186, 166, 148)),
        (0.84, (218, 204, 186)), (1.0, (238, 230, 216))], craters=40)))

    # --- the Sun: granulation, not a flat disc
    sun = colourise(turbulence(W, H, 211, octaves=((24, 1.0), (9, 0.6), (3, 0.3))),
                    [(0.0, (236, 150, 30)), (0.5, (252, 198, 70)), (1.0, (255, 240, 170))])
    made.append(("sun", sun))

    for name, img in made:
        img = seamless(img)
        path = os.path.join(OUT, f"{name}.png")
        img.save(path, optimize=True)
        print(f"  {name:<9} {os.path.getsize(path) // 1024:>5} KB")


build()
