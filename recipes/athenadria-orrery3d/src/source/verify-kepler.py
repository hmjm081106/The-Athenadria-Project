#!/usr/bin/env python3
"""Prove the Rust port of the orbit maths matches orrery.py exactly.

orrery.py is the reference: it holds the self-tests and was checked against
JPL Horizons. The Rust in src/kepler.rs is a transcription made so the
renderer can compute positions per frame without an interpreter. A
transcription is worth nothing unless it is checked, so this runs both over
the same epochs and reports the largest disagreement.

Tolerance is 1e-9 AU, which is about 150 metres - far below the fit's own
accuracy and far below one screen pixel at any sane zoom. Anything larger
means the port is wrong, not that the model is imprecise.
"""
import subprocess, sys
sys.path.insert(0, "/usr/local/lib/athenadria")
import orrery as O

TOL_AU = 1e-9

out = subprocess.run(["./target/release/verify-kepler"],
                     capture_output=True, text=True, check=True).stdout

worst, worst_at, n = 0.0, "", 0
for line in out.strip().split("\n"):
    parts = line.split("\t")
    if len(parts) != 5:
        print(f"  FAIL: {line}")
        sys.exit(1)
    name, jd = parts[0], float(parts[1])
    rx, ry, rz = (float(v) for v in parts[2:])
    px, py, pz, _ = O.heliocentric(name, jd)
    d = max(abs(rx - px), abs(ry - py), abs(rz - pz))
    n += 1
    if d > worst:
        worst, worst_at = d, f"{name} at JD {jd}"

print(f"  compared {n} positions")
print(f"  worst disagreement: {worst:.3e} AU ({worst * O.AU_KM * 1000:.3f} mm)  [{worst_at}]")
if worst > TOL_AU:
    print(f"  FAIL: exceeds {TOL_AU:.0e} AU")
    sys.exit(1)
print("  PASS - the Rust and the Python agree")
