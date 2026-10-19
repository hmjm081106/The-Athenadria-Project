#!/usr/bin/env python3
"""Local apparent solar time - what a sundial in the garden would read.

Clock time is a convention. Everyone inside a timezone agrees to pretend the
Sun crosses their meridian at the same moment, and twice a year the whole
thing shifts by an hour. Solar time is the thing the convention approximates:
noon is when the Sun is actually highest, here, today.

Two corrections separate the two.

LONGITUDE. A timezone is a wide stripe, but the Sun crosses one meridian at a
time - four minutes per degree. the reference city sits about 12.6 degrees west of the
meridian its timezone is named for, so the Sun gets there about 50 minutes
after the clock says noon.

THE EQUATION OF TIME. Even on your own meridian, the Sun runs fast and slow
across the year by up to a quarter of an hour, for two reasons that happen to
be unrelated. Earth's orbit is an ellipse, so it does not travel at a constant
rate. And the ecliptic is tilted against the equator, so even perfectly
uniform motion along it would project unevenly onto the lines we measure time
by. Added together they make a lopsided figure-eight: the Sun is about 14
minutes behind the clock in mid-February and 16 minutes ahead in early
November, and the two agree on only four days a year.

The Sun's position comes from orrery, so this cannot disagree with it. The
location comes from athenadria-sun, for the same reason.

Checked against the equation of time's four turning points: -14.2 min mid-Feb,
+3.6 mid-May, -6.6 late-Jul, +16.4 early-Nov. All within 0.1 minute, and the
extremes land on 11 February and 3 November, which is where they belong.
"""

import datetime
import importlib.machinery
import importlib.util
import math
import os
import sys
import time

sys.path.insert(0, "/usr/local/lib/athenadria")
import orrery as O                                            # noqa: E402

_SUN_TOOL = "/usr/local/bin/athenadria-sun"


def _load(name, path):
    loader = importlib.machinery.SourceFileLoader(name, path)
    spec = importlib.util.spec_from_loader(name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def location():
    """(latitude, longitude, how we know). Asks athenadria-sun rather than
    keeping a second copy of the config-then-timezone fallback."""
    try:
        sun = _load("athenadria_sun", _SUN_TOOL)
        lat, lon, src = sun.find_location()
        if lat is not None:
            return lat, lon, src
    except Exception:
        pass
    return None, None, "unknown"


def equation_of_time(jd_tt):
    """Apparent solar time minus mean solar time, in minutes.

    The Sun's MEAN longitude minus its APPARENT right ascension. One degree
    of that difference is four minutes of time.
    """
    T = O.centuries_since_j2000(jd_tt)
    L0 = (O.elements_at("Earth", jd_tt)["L"] + 180.0 + O.precession_deg(jd_tt)) % 360.0
    lam = O.sun_longitude(jd_tt)
    eps = 23.439291 - 0.0130042 * T                  # obliquity of the ecliptic
    alpha = math.degrees(math.atan2(
        math.cos(math.radians(eps)) * math.sin(math.radians(lam)),
        math.cos(math.radians(lam)))) % 360.0
    return (((L0 - alpha + 180.0) % 360.0) - 180.0) * 4.0


def solar_now(ts=None, lon=None):
    """What the sundial reads, and how far that is from the clock.

    Returns a dict, or None if we have no longitude - without one there is no
    such thing as local solar time and a guess would be worse than silence.
    """
    ts = time.time() if ts is None else ts
    if lon is None:
        _, lon, _ = location()
    if lon is None:
        return None

    jd_utc = ts / 86400.0 + 2440587.5
    jd_tt = O.jd_to_tt(jd_utc)
    eot = equation_of_time(jd_tt)

    utc_minutes = ((jd_utc + 0.5) % 1.0) * 1440.0
    solar_minutes = (utc_minutes + lon * 4.0 + eot) % 1440.0

    local = datetime.datetime.fromtimestamp(ts)
    utc_offset_min = local.astimezone().utcoffset().total_seconds() / 60.0
    clock_minutes = local.hour * 60 + local.minute + local.second / 60.0
    diff = ((solar_minutes - clock_minutes + 720.0) % 1440.0) - 720.0

    return {
        "minutes": solar_minutes,
        "hh": int(solar_minutes // 60),
        "mm": int(solar_minutes % 60),
        "eot_minutes": eot,
        "vs_clock_minutes": diff,          # negative: sundial behind the clock
        "longitude": lon,
        "utc_offset_min": utc_offset_min,
        # When the Sun crosses the meridian, as the LOCAL CLOCK reads it.
        # The bare formula gives UTC; without the timezone offset this showed
        # solar noon at 17:40 in the reference city, which is 12:40 local - right answer,
        # wrong clock.
        "noon_minutes": ((720.0 - lon * 4.0 - eot) + utc_offset_min) % 1440.0,
    }


def describe(s):
    """One plain line about how the sundial and the clock disagree."""
    d = s["vs_clock_minutes"]
    if abs(d) < 1:
        return "the sundial agrees with the clock"
    return (f"{abs(d):.0f} min {'behind' if d < 0 else 'ahead of'} the clock")


if __name__ == "__main__":
    s = solar_now()
    if s is None:
        print("no location known - set ~/.config/athenadria/location to \"LAT LON\"",
              file=sys.stderr)
        sys.exit(1)
    if "--line" in sys.argv:
        print(f"{s['hh']:02d}:{s['mm']:02d}")
    else:
        lat, lon, src = location()
        noon = s["noon_minutes"]
        print(f"  solar time      {s['hh']:02d}:{s['mm']:02d}   ({describe(s)})")
        print(f"  clock time      {datetime.datetime.now():%H:%M}")
        print(f"  equation of time {s['eot_minutes']:+.1f} min")
        print(f"  solar noon      {int(noon // 60):02d}:{int(noon % 60):02d} by the clock")
        print(f"  longitude       {lon:.2f}°  (from {src})")
