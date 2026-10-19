#!/usr/bin/env python3
"""Prove the Rust port of the orbit maths matches orrery.py exactly.

orrery.py is the reference: it holds the self-tests and was checked against
JPL Horizons. The Rust in src/kepler.rs and src/moons.rs is a transcription
made so the renderer can compute positions per frame without an interpreter.
A transcription is worth nothing unless it is checked, so this runs both over
the same epochs and reports the largest disagreement.

Five checks, in order of how much they would hurt to get wrong:

1. PLANET POSITIONS, to 1e-9 AU - about 150 metres, far below the fit's own
   accuracy and far below one screen pixel at any zoom.

2. THE MOON TABLE, exactly. 27 rows of diameters, orbital radii, periods and
   albedos were copied by hand, and a typo in one of them would be invisible
   on screen and wrong forever. Triton's period is allowed to be NEGATIVE in
   the Rust where the Python has it positive: the Rust uses the sign to carry
   the retrograde orbit the Python only mentions in prose. Nothing else may
   differ in sign.

3. THE GALILEAN OFFSETS, to 1e-9 arcsec. Pure transcription, so it should be
   bit-for-bit but for rounding.

4. THE 3D PLACEMENT reprojected back onto sky east, against those same
   offsets, to 1 arcsec. This one cannot be exact and should not be expected
   to be: the Python's formula is a PROJECTION and drops the out-of-plane
   term, so rebuilding a 3D position in Jupiter's equatorial plane and
   flattening it again recovers the offset only to the size of what was
   dropped. 1 arcsec is half the 1.92 arcsec the Python's own model differs
   from JPL by.

5. THE 3D PLACEMENT against JPL HORIZONS directly, at the frozen reference
   points, to the same 3 arcsec tolerance orrery.py holds itself to. This is
   the check that matters: it says the moons are drawn where they are, not
   merely where the transcription agrees they are.
"""
import subprocess
import sys

sys.path.insert(0, "/usr/local/lib/athenadria")
import orrery as O                                          # noqa: E402

TOL_AU = 1e-9
TOL_ARCSEC = 1e-9
TOL_REPROJ = 1.0
TOL_JPL = 3.0

out = subprocess.run(["./target/release/verify-kepler"],
                     capture_output=True, text=True, check=True).stdout

rows = {"POS": [], "TBL": [], "GAL": []}
for line in out.strip().split("\n"):
    f = line.split("\t")
    if f[0] not in rows:
        print(f"  FAIL: unknown row: {line}")
        sys.exit(1)
    if "NOCONVERGE" in line:
        print(f"  FAIL: {line}")
        sys.exit(1)
    rows[f[0]].append(f[1:])

fails = []


def report(label, got, tol, unit, where=""):
    ok = got <= tol
    print(f"  {'ok  ' if ok else 'FAIL'} {label:<44} {got:>11.4g} {unit:<7} "
          f"(tol {tol:g}){('  [' + where + ']') if where else ''}")
    if not ok:
        fails.append(label)


# 1. planet positions ---------------------------------------------------------
worst, where, n = 0.0, "", 0
for name, jd, rx, ry, rz in rows["POS"]:
    jd = float(jd)
    px, py, pz, _ = O.heliocentric(name, jd)
    d = max(abs(float(rx) - px), abs(float(ry) - py), abs(float(rz) - pz))
    n += 1
    if d > worst:
        worst, where = d, f"{name} at JD {jd}"
print(f"\n1. Planet positions - {n} compared")
report("worst disagreement with orrery.py", worst, TOL_AU, "AU", where)
print(f"       ({worst * O.AU_KM * 1000:.3f} mm)")

# 2. the moon table -----------------------------------------------------------
print(f"\n2. The moon table - {len(rows['TBL'])} rows")
py_moons = {}
for planet, lst in O.MOONS.items():
    for name, diam, orbit, period, _note, albedo in lst:
        py_moons[name] = (planet, diam, orbit, period, albedo)

RETROGRADE_IN_RUST = {"Triton"}
mismatch, signflip = [], []
seen = set()
for name, planet, diam, orbit, period, albedo in rows["TBL"]:
    seen.add(name)
    if name not in py_moons:
        mismatch.append(f"{name}: not in orrery.py")
        continue
    wp, wd, wo, wper, wa = py_moons[name]
    if planet != wp:
        mismatch.append(f"{name}: planet {planet} != {wp}")
    for label, got, want in (("diameter", float(diam), wd),
                             ("orbit", float(orbit), wo),
                             ("albedo", float(albedo), wa),
                             ("period", abs(float(period)), abs(wper))):
        if abs(got - want) > 1e-6:
            mismatch.append(f"{name}: {label} {got} != {want}")
    if float(period) < 0.0 and wper > 0.0:
        signflip.append(name)
missing = sorted(set(py_moons) - seen)

report("rows disagreeing with orrery.py's MOONS", len(mismatch), 0, "rows")
for m in mismatch:
    print(f"         {m}")
report("moons in orrery.py but not in the Rust", len(missing), 0, "moons",
       ", ".join(missing))
report("unexpected retrograde sign flips", len(set(signflip) - RETROGRADE_IN_RUST),
       0, "moons")
print(f"       period sign carried as retrograde: {', '.join(sorted(signflip)) or 'none'}")

# 3-5. the Galileans ----------------------------------------------------------
want_off = {}
for name, jd, off, reproj, x, y, z in rows["GAL"]:
    jd = float(jd)
    if jd not in want_off:
        want_off[jd] = {m["name"]: m["offset_arcsec"]
                        for m in O.galilean_positions(jd)}

worst_t, where_t = 0.0, ""
worst_r, where_r = 0.0, ""
for name, jd, off, reproj, x, y, z in rows["GAL"]:
    jd = float(jd)
    w = want_off[jd][name]
    d = abs(float(off) - w)
    if d > worst_t:
        worst_t, where_t = d, f"{name} at JD {jd}"
    d = abs(float(reproj) - w)
    if d > worst_r:
        worst_r, where_r = d, f"{name} at JD {jd}"

print(f"\n3. Galilean offsets - {len(rows['GAL'])} compared")
report("worst disagreement with orrery.py", worst_t, TOL_ARCSEC, "arcsec", where_t)

print("\n4. The 3D placement, reprojected onto sky east")
report("worst departure from the projected offset", worst_r, TOL_REPROJ,
       "arcsec", where_r)

print("\n5. The 3D placement against frozen JPL Horizons points")
got3d = {}
for name, jd, off, reproj, x, y, z in rows["GAL"]:
    got3d[(float(jd), name)] = float(reproj)
worst_j, where_j, checked = 0.0, "", 0
for jd, moon, want in O.GALILEAN_REFERENCE:
    key = (jd, moon)
    if key not in got3d:
        continue
    checked += 1
    d = abs(got3d[key] - want)
    if d > worst_j:
        worst_j, where_j = d, f"{moon} at JD {jd}"
report(f"worst error vs JPL, {checked} points", worst_j, TOL_JPL, "arcsec", where_j)
print("       orrery.py's own worst on the same points: 1.92 arcsec")

print()
if fails:
    print(f"  FAIL - {len(fails)} check(s) failed: {', '.join(fails)}")
    sys.exit(1)
print("  PASS - the Rust and the Python agree, and the moons are where JPL puts them")
