#!/usr/bin/env python3
"""Generate Saturn's rings as a RADIAL STRIP texture.

SEPARATE FROM make_textures.py ON PURPOSE
-----------------------------------------
Everything in make_textures.py is an EQUIRECTANGULAR map - longitude across,
latitude down - wrapped onto a sphere. The rings are not a surface, and this
file is not that projection.

WHY A STRIP AND NOT A DISC
--------------------------
This started as a top-down 2048x2048 picture of the disc, on the assumption
that Bevy's annulus mesh UV-maps to its bounding square. It does not. From
bevy_mesh-0.16.1/src/primitives/dim2.rs:703 -

    // The first UV direction is radial and the second is angular;
    // i.e., a single UV rectangle is stretched around the annulus [...]
    // Lines of constant U map to circles, and lines of constant V map to
    // radial line segments.

      let inner_uv = [0., i as f32 / self.resolution as f32];
      let outer_uv = [1., i as f32 / self.resolution as f32];

So u runs 0 at the inner edge to 1 at the outer edge, and v runs around the
circle. A disc texture fed to that mapping is smeared around the ring instead
of forming bands - the Cassini Division would have come out as a spoke.

The strip is what that mapping actually wants: u is radius, v is angle, and
because the rings are radially symmetric nothing varies along v at all. It is
also about three hundred times smaller than the disc was, and sharper, since
every pixel of width now buys radial resolution instead of being spent on
corners of a square the mesh never samples.

WHAT IS REAL HERE
-----------------
The band edges are measured radii, in Saturn radii, from the published ring
nomenclature - the D, C, B and A rings, the Cassini Division, the Encke and
Keeler gaps, the Roche Division and the narrow F ring. Those numbers are the
whole point of drawing the rings at all, so RING_INNER/RING_OUTER are checked
against src/moons.rs rather than merely asked to agree with it, and the bands
are measured back out of the finished image before it is accepted.

The fine ringlet structure inside each band is NOT measured. It is a few sine
terms, there because a flat band looks like a plastic disc and Saturn's rings
visibly do not. Opacities are eyeballed to look like the thing, not derived
from optical depth.

Usage:
  make_rings.py                 write the texture (and run the checks)
  make_rings.py --preview FILE  also render a top-down disc PNG to look at
"""
import os
import re
import sys

import numpy as np
from PIL import Image

# Overridable so a build can generate into a staging tree rather than
# straight over the installed textures, which minerva owns.
OUT = os.environ.get("ORRERY3D_TEXTURES", "/usr/local/share/orrery3d/textures")

WIDTH = 4096                # radial resolution: u = 0 inner .. 1 outer
HEIGHT = 8                  # angular; nothing varies along it
RING_OUTER = 2.350          # MUST match RING_OUTER_R in src/moons.rs
RING_INNER = 1.110          # MUST match RING_INNER_R in src/moons.rs

# inner, outer, opacity, (r, g, b), what it is
BANDS = [
    (1.110, 1.236, 0.05, (176, 164, 148), "D ring - barely there at all"),
    (1.239, 1.450, 0.22, (186, 174, 156), "C ring, inner"),
    (1.450, 1.470, 0.04, (186, 174, 156), "Maxwell gap"),
    (1.470, 1.525, 0.26, (190, 178, 158), "C ring, outer"),
    (1.527, 1.951, 0.90, (232, 216, 188), "B ring - the bright one"),
    (1.951, 2.025, 0.07, (168, 158, 144), "Cassini Division"),
    (2.025, 2.210, 0.62, (214, 202, 180), "A ring, inner"),
    (2.210, 2.218, 0.10, (214, 202, 180), "Encke gap"),
    (2.218, 2.263, 0.58, (212, 200, 178), "A ring, outer"),
    (2.263, 2.267, 0.12, (212, 200, 178), "Keeler gap"),
    (2.267, 2.269, 0.50, (212, 200, 178), "A ring outer edge"),
    (2.269, 2.320, 0.02, (160, 150, 138), "Roche Division"),
    (2.320, 2.330, 0.34, (226, 214, 192), "F ring - narrow and bright"),
]

SAMPLES = 1 << 16           # radial profile resolution, then interpolated


def check_against_rust():
    """RING_INNER/RING_OUTER here and in moons.rs are one number each.

    Looked for in the dev tree and in the installed layout; skipped with a
    note if neither is there, because the installed copy of this script is
    meant to stay runnable.
    """
    here = os.path.dirname(os.path.abspath(__file__))
    for rel in ("src/moons.rs", "source/src/moons.rs"):
        path = os.path.join(here, rel)
        if os.path.isfile(path):
            break
    else:
        print("    (moons.rs not found; radii not cross-checked)")
        return
    text = open(path).read()
    for name, want in (("RING_INNER_R", RING_INNER), ("RING_OUTER_R", RING_OUTER)):
        m = re.search(rf"{name}:\s*f64\s*=\s*([0-9.]+)", text)
        if not m:
            sys.exit(f"make_rings: {name} not found in {path}")
        got = float(m.group(1))
        if abs(got - want) > 1e-9:
            sys.exit(f"make_rings: {name} is {got} in {path} but {want} here")
    print(f"    radii agree with {rel}")


def radius_of_u(u):
    """u in [0,1] -> radius in Saturn radii, the annulus mesh's own mapping."""
    return RING_INNER + u * (RING_OUTER - RING_INNER)


def profile():
    """Alpha and colour against radius, sampled finely enough that the Keeler
    gap - 35 km, about 0.0006 Saturn radii - still shows."""
    r = np.linspace(RING_INNER, RING_OUTER, SAMPLES)
    a = np.zeros(SAMPLES)
    rgb = np.zeros((SAMPLES, 3))
    for lo, hi, op, col, _what in BANDS:
        m = (r >= lo) & (r < hi)
        a[m] = op
        rgb[m] = col

    # Ringlets: a little structure inside the bands so they do not read as
    # printed plastic. Multiplicative, so a gap stays a gap. The envelope is
    # over the ringlets as well as the ringlets themselves - without it the
    # structure is perfectly even and reads as a vinyl record rather than as
    # rubble in orbit.
    env = 0.55 + 0.45 * np.sin(r * 37.0 + 0.4)
    fine = (1.0 + env * (0.085 * np.sin(r * 211.0 + 0.7)
                         + 0.050 * np.sin(r * 523.0 + 1.1)
                         + 0.030 * np.sin(r * 1277.0 + 2.3)
                         + 0.035 * np.sin(r * 89.0 + 0.2)))
    return r, np.clip(a * fine, 0.0, 1.0), rgb


def build_strip():
    r_prof, a_prof, rgb_prof = profile()

    u = (np.arange(WIDTH) + 0.5) / WIDTH
    r = radius_of_u(u)

    # np.interp does the antialiasing for free: a band edge that falls between
    # two pixels comes out part-way between the two opacities.
    alpha = np.interp(r, r_prof, a_prof, left=0.0, right=0.0)
    row = np.zeros((WIDTH, 4), dtype=np.uint8)
    for c in range(3):
        row[:, c] = np.interp(r, r_prof, rgb_prof[:, c],
                              left=0.0, right=0.0).astype(np.uint8)
    row[:, 3] = np.clip(alpha * 255.0, 0, 255).astype(np.uint8)
    return np.repeat(row[None, :, :], HEIGHT, axis=0)


def measure(img):
    """Read the bands back out of the finished image.

    The point of the rings is that the gaps are where Cassini found them, so
    this measures the emitted pixels rather than trusting the arithmetic that
    produced them. Returns a list of failures.
    """
    alpha = img[0, :, 3].astype(float) / 255.0
    u = (np.arange(WIDTH) + 0.5) / WIDTH
    r = radius_of_u(u)
    bad = []

    def band_mean(lo, hi):
        m = (r >= lo) & (r < hi)
        return alpha[m].mean() if m.any() else float("nan")

    # 1. every band's mean opacity is what was asked for. The ringlets are
    #    multiplicative with a mean near 1, so a 10% tolerance is generous
    #    for a wide band and tight enough to catch a misplaced edge.
    for lo, hi, op, _col, what in BANDS:
        got = band_mean(lo, hi)
        width_px = (hi - lo) / (RING_OUTER - RING_INNER) * WIDTH
        if width_px < 4:
            continue                     # too narrow to average meaningfully
        if op > 0 and abs(got / op - 1.0) > 0.10:
            bad.append(f"{what}: mean alpha {got:.3f}, asked for {op:.2f}")

    # 2. the gaps are darker than the bands on either side of them. This is
    #    the check that a radial smear would fail outright.
    #
    #    Compared against the DECLARED neighbouring bands, not against a
    #    fixed window of radius: outside the Keeler gap sits a 0.002-radii
    #    bright sliver and then the near-empty Roche Division, so any window
    #    wide enough to average averages across both and reads darker than
    #    the gap. The neighbour is whatever BANDS says is next, however thin.
    for i, (lo, hi, _op, _col, what) in enumerate(BANDS):
        if "gap" not in what and "Division" not in what:
            continue
        if i == 0 or i + 1 >= len(BANDS):
            continue
        gap = band_mean(lo, hi)
        before = band_mean(BANDS[i - 1][0], BANDS[i - 1][1])
        after = band_mean(BANDS[i + 1][0], BANDS[i + 1][1])
        if not (gap < before and gap < after):
            bad.append(f"{what}: alpha {gap:.3f} is not darker than the bands "
                       f"beside it ({BANDS[i - 1][4]} {before:.3f}, "
                       f"{BANDS[i + 1][4]} {after:.3f})")

    # 3. the B ring is the brightest thing in the image, as it is in the sky.
    b_ring = band_mean(1.527, 1.951)
    if b_ring < max(band_mean(lo, hi) for lo, hi, _o, _c, w in BANDS
                    if "B ring" not in w):
        bad.append(f"the B ring ({b_ring:.3f}) is not the brightest band")

    # 4. nothing varies along v, or the mapping assumption has slipped again.
    if not np.array_equal(img[0], img[-1]):
        bad.append("the strip is not constant along v")

    return bad


def preview(img, path):
    """Reproject the strip into a top-down disc, so a person can look at it.

    Not installed and not used by the renderer: it exists so the thing can be
    checked by eye, which is the only way to judge whether it looks like
    Saturn rather than merely measuring correctly.
    """
    sz = 1024
    ax = (np.arange(sz) + 0.5) / (sz / 2.0) - 1.0
    d = np.hypot(*np.meshgrid(ax, ax, indexing="xy")) * RING_OUTER
    u = (d - RING_INNER) / (RING_OUTER - RING_INNER)
    idx = np.clip((u * WIDTH).astype(int), 0, WIDTH - 1)
    disc = img[0][idx]
    disc[..., 3] = np.where((d >= RING_INNER) & (d <= RING_OUTER),
                            disc[..., 3], 0)
    # over a dark background, the way it is seen against the sky
    bg = np.zeros((sz, sz, 3), dtype=float)
    a = disc[..., 3:4].astype(float) / 255.0
    flat = (disc[..., :3].astype(float) * a + bg * (1 - a)).astype(np.uint8)
    Image.fromarray(flat, "RGB").save(path)
    print(f"    preview -> {path}")


def build():
    print("  checking")
    check_against_rust()
    img = build_strip()

    bad = measure(img)
    for b in bad:
        print(f"    FAIL {b}")
    if bad:
        sys.exit(f"make_rings: {len(bad)} check(s) failed; nothing written")
    print(f"    {len(BANDS)} bands measured back out of the image, all correct")

    os.makedirs(OUT, exist_ok=True)
    path = os.path.join(OUT, "rings.png")
    Image.fromarray(img, "RGBA").save(path, optimize=True)
    print(f"  rings     {os.path.getsize(path) / 1024:>7.1f} KB   "
          f"{WIDTH}x{HEIGHT} radial strip   "
          f"{RING_INNER}-{RING_OUTER} Saturn radii   "
          f"{(RING_OUTER - RING_INNER) * 60268 / WIDTH:.0f} km/px")
    for lo, hi, op, _col, what in BANDS:
        print(f"    {lo:.3f} - {hi:.3f}  alpha {op:.2f}   {what}")

    if "--preview" in sys.argv:
        preview(img, sys.argv[sys.argv.index("--preview") + 1])


if __name__ == "__main__":
    build()
