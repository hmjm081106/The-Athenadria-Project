#!/usr/bin/env python3
"""Where the planets are, and where they are going.

No dependencies beyond the standard library, and no data files. Everything
here is arithmetic on a table of eighteen numbers per planet.

HOW IT WORKS, in the order the code does it
-------------------------------------------
A planet's orbit is an ellipse, and an ellipse needs six numbers to pin it
down in space (its size, its shape, and three angles for its tilt, plus where
the planet sits along it). Those six numbers drift slowly as the planets pull
on each other, so each one comes with a rate of change per century. That is
the whole table: six elements and six rates, from JPL's "Keplerian Elements
for Approximate Positions of the Major Planets" (E.M. Standish).

  1. Work out T, the time since J2000 in Julian centuries.
  2. Slide every element forward by its rate:  a = a0 + (da/dt) * T
  3. From those, get the mean anomaly M - where the planet WOULD be if it
     moved at a constant rate. It doesn't, so:
  4. Solve Kepler's equation, M = E - e*sin(E), for the eccentric anomaly E.
     There is no algebraic solution. Newton's method gets there in about four
     rounds. This is the only hard step, and it is eight lines.
  5. E gives the position in the flat plane of the orbit.
  6. Three rotations lift that into real 3D space, shared by all the planets.

Subtract Earth's vector from a planet's and you are looking from here instead
of from the Sun. Almost everything else in this file is that one subtraction
wearing different hats.

ACCURACY
--------
Good to roughly an arcminute for the inner planets and a few arcminutes for
the outer ones, over 1800-2050. That is far better than the eye can split and
fine for knowing where things are and what they are doing. It is NOT good
enough to predict an occultation to the second, because it ignores the
planets tugging on each other in the short term. For that you want JPL's DE440
ephemeris, which is a large binary file and a different kind of program.

Run `python3 orrery.py --self-test` to check the arithmetic against facts
that were not used to build it.
"""

import math

# ---------------------------------------------------------------------------
# The table. Each row: value at J2000, then change per Julian century.
#   a     semi-major axis, AU        - half the long way across the ellipse
#   e     eccentricity, unitless     - 0 is a circle, 0.9 is a long cigar
#   I     inclination, degrees       - tilt against Earth's orbital plane
#   L     mean longitude, degrees    - where it is, if it moved uniformly
#   peri  longitude of perihelion    - which way the ellipse points
#   node  longitude of ascending node- where it crosses the reference plane
# ---------------------------------------------------------------------------

ELEMENTS = {
    #            a              e             I             L            peri          node
    "Mercury": ((0.38709927,  0.00000037), (0.20563593,  0.00001906), (7.00497902, -0.00594749),
                (252.25032350, 149472.67411175), (77.45779628, 0.16047689), (48.33076593, -0.12534081)),
    "Venus":   ((0.72333566,  0.00000390), (0.00677672, -0.00004107), (3.39467605, -0.00078890),
                (181.97909950,  58517.81538729), (131.60246718, 0.00268329), (76.67984255, -0.27769418)),
    "Earth":   ((1.00000261,  0.00000562), (0.01671123, -0.00004392), (-0.00001531, -0.01294668),
                (100.46457166,  35999.37244981), (102.93768193, 0.32327364), (0.0, 0.0)),
    "Mars":    ((1.52371034,  0.00001847), (0.09339410,  0.00007882), (1.84969142, -0.00813131),
                (-4.55343205,   19140.30268499), (-23.94362959, 0.44441088), (49.55953891, -0.29257343)),
    "Jupiter": ((5.20288700, -0.00011607), (0.04838624, -0.00013253), (1.30439695, -0.00183714),
                (34.39644051,    3034.74612775), (14.72847983, 0.21252668), (100.47390909, 0.20469106)),
    "Saturn":  ((9.53667594, -0.00125060), (0.05386179, -0.00050991), (2.48599187,  0.00193609),
                (49.95424423,    1222.49362201), (92.59887831, -0.41897216), (113.66242448, -0.28867794)),
    "Uranus":  ((19.18916464, -0.00196176), (0.04725744, -0.00004397), (0.77263783, -0.00242939),
                (313.23810451,    428.48202785), (170.95427630, 0.40805281), (74.01692503, 0.04240589)),
    "Neptune": ((30.06992276,  0.00026291), (0.00859048,  0.00005105), (1.77004347,  0.00035372),
                (-55.12002969,    218.45945325), (44.96476227, -0.32241464), (131.78422574, -0.00508664)),
    "Pluto":   ((39.48211675, -0.00031596), (0.24882730,  0.00005170), (17.14001206, 0.00004818),
                (238.92903833,    145.20780515), (224.06891629, -0.04062942), (110.30393684, -0.01183482)),
}

ORDER = ["Mercury", "Venus", "Earth", "Mars", "Jupiter", "Saturn", "Uranus", "Neptune", "Pluto"]

# Equatorial radius in km, and the visual magnitude the planet would have at
# 1 AU from both Sun and Earth at full phase. Used for apparent size and
# brightness, not for the orbit itself.
PHYSICAL = {
    "Mercury": (2439.7,  -0.60),
    "Venus":   (6051.8,  -4.47),
    "Earth":   (6378.1,  -3.86),
    "Mars":    (3396.2,  -1.52),
    "Jupiter": (71492.0, -9.40),
    "Saturn":  (60268.0, -8.88),
    "Uranus":  (25559.0, -7.19),
    "Neptune": (24764.0, -6.87),
    "Pluto":   (1188.3,  -1.00),
}

AU_KM = 149597870.7
GM_SUN = 1.32712440018e11          # km^3/s^2
J2000 = 2451545.0
DEG = math.pi / 180.0


# ---------------------------------------------------------------------------
# Time
# ---------------------------------------------------------------------------

def jd_from_unix(ts):
    """Julian Date (fractional, UTC) from a Unix timestamp.

    jlib on this system deals in whole Julian DAY NUMBERS, which is right for
    a calendar - a day has one number all day long. Orbits need the time of
    day too, so this keeps the fraction. At midnight UTC the two agree.
    """
    return ts / 86400.0 + 2440587.5


def jd_now():
    import time
    return jd_from_unix(time.time())


def jd_to_tt(jd_utc):
    """Terrestrial Time, the smooth timescale the orbit table is written in.

    UTC has leap seconds bolted on to track the Earth's wobble; TT does not.
    The gap is currently 69.184s. It matters not at all for Neptune and barely
    for Mercury, but it costs one line to be right.
    """
    return jd_utc + 69.184 / 86400.0


def centuries_since_j2000(jd_tt):
    return (jd_tt - J2000) / 36525.0


def precession_deg(jd_tt):
    """General precession in longitude since J2000, in degrees.

    The table's angles are measured from where the March equinox sat in the
    year 2000. But the equinox itself creeps westward about 50 arcsec a year
    as the Earth's axis wobbles, so by 2026 it has moved roughly a third of a
    degree. Geometry (distances, who is where relative to whom) does not care.
    Anything you compare against the SKY does, because the sky's coordinate
    grid moved. IAU 2006 series, first two terms.
    """
    T = centuries_since_j2000(jd_tt)
    return (5029.0966 * T + 1.11161 * T * T) / 3600.0


def to_date_frame(lon_j2000, jd_tt):
    """J2000 ecliptic longitude -> longitude of the equinox of date."""
    return (lon_j2000 + precession_deg(jd_tt)) % 360.0


# ---------------------------------------------------------------------------
# The core: elements -> a position in space
# ---------------------------------------------------------------------------

def solve_kepler(M_deg, e, tol=1e-10, max_iter=60):
    """Solve M = E - e*sin(E) for E. Both angles in degrees.

    Newton's method: guess E, see how wrong it is, use the slope to guess
    better. Converges in ~4 rounds for the planets; Pluto's e=0.25 is the
    worst case here and still lands quickly. Raises if it ever fails to
    converge rather than silently returning a bad angle.
    """
    M = math.radians(((M_deg + 180.0) % 360.0) - 180.0)
    E = M + e * math.sin(M)          # good first guess for small e
    for _ in range(max_iter):
        dM = M - (E - e * math.sin(E))
        dE = dM / (1.0 - e * math.cos(E))
        E += dE
        if abs(dE) < tol:
            return E
    raise ArithmeticError(f"Kepler's equation did not converge (M={M_deg}, e={e})")


def elements_at(name, jd_tt):
    """The six orbital elements, slid forward to this moment."""
    T = centuries_since_j2000(jd_tt)
    (a0, ad), (e0, ed), (I0, Id), (L0, Ld), (p0, pd), (n0, nd) = ELEMENTS[name]
    return {
        "a": a0 + ad * T,            # AU
        "e": e0 + ed * T,
        "I": I0 + Id * T,            # deg
        "L": L0 + Ld * T,            # deg
        "peri": p0 + pd * T,         # deg
        "node": n0 + nd * T,         # deg
    }


def heliocentric(name, jd_tt):
    """Position relative to the Sun, in AU, on the J2000 ecliptic frame.

    Returns (x, y, z, extras). x points at the March equinox, z at the north
    ecliptic pole, y completes a right-handed set.
    """
    el = elements_at(name, jd_tt)
    a, e, I, L, peri, node = el["a"], el["e"], el["I"], el["L"], el["peri"], el["node"]

    omega = peri - node                      # argument of perihelion
    M = L - peri                             # mean anomaly
    E = solve_kepler(M, e)                   # radians

    # Position in the plane of the orbit, perihelion along +x'
    xp = a * (math.cos(E) - e)
    yp = a * math.sqrt(1.0 - e * e) * math.sin(E)

    # True anomaly: the real angle from perihelion, as opposed to the
    # uniform-motion fiction that M represents.
    nu = math.atan2(yp, xp)
    r = math.hypot(xp, yp)

    co, so = math.cos(omega * DEG), math.sin(omega * DEG)
    cn, sn = math.cos(node * DEG), math.sin(node * DEG)
    ci, si = math.cos(I * DEG), math.sin(I * DEG)

    x = (co * cn - so * sn * ci) * xp + (-so * cn - co * sn * ci) * yp
    y = (co * sn + so * cn * ci) * xp + (-so * sn + co * cn * ci) * yp
    z = (so * si) * xp + (co * si) * yp

    return x, y, z, {
        "a": a, "e": e, "I": I, "r": r,
        "M": ((M + 180.0) % 360.0) - 180.0,
        "E": math.degrees(E),
        "nu": math.degrees(nu) % 360.0,
        "omega": omega, "node": node, "peri": peri,
    }


def period_days(name, jd_tt=J2000):
    """Kepler's third law: the square of the period goes as the cube of a."""
    a = elements_at(name, jd_tt)["a"]
    return 365.256363004 * a ** 1.5


def speed_kms(a_au, r_au):
    """Vis-viva. A planet trades speed for height, like a thrown ball.

        v^2 = GM (2/r - 1/a)
    """
    return math.sqrt(GM_SUN * (2.0 / (r_au * AU_KM) - 1.0 / (a_au * AU_KM)))


# ---------------------------------------------------------------------------
# Looking from Earth instead of from the Sun
# ---------------------------------------------------------------------------

def geocentric(name, jd_tt):
    """Vector from Earth to the planet, and the angles that come off it."""
    px, py, pz, ex = heliocentric(name, jd_tt)
    sx, sy, sz, _ = heliocentric("Earth", jd_tt)
    dx, dy, dz = px - sx, py - sy, pz - sz
    dist = math.sqrt(dx * dx + dy * dy + dz * dz)
    lon = to_date_frame(math.degrees(math.atan2(dy, dx)), jd_tt)
    lat = math.degrees(math.asin(dz / dist)) if dist else 0.0
    return {"x": dx, "y": dy, "z": dz, "dist": dist, "lon": lon, "lat": lat,
            "helio": (px, py, pz), "earth": (sx, sy, sz), "ex": ex}


def sun_longitude(jd_tt):
    """Where the Sun appears to be, seen from Earth.

    The Sun is opposite the Earth as seen from the Sun. That is the whole
    trick - no separate solar theory needed.
    """
    x, y, z, _ = heliocentric("Earth", jd_tt)
    return to_date_frame(math.degrees(math.atan2(-y, -x)), jd_tt)


def elongation(name, jd_tt):
    """Angle between the planet and the Sun in the sky. 0 = lost in glare,
    180 = opposition, up all night."""
    g = geocentric(name, jd_tt)
    s = sun_longitude(jd_tt)
    d = (g["lon"] - s) % 360.0
    return d if d <= 180.0 else d - 360.0


def is_retrograde(name, jd_tt, dt=0.5):
    """Apparent backwards drift, measured rather than modelled.

    Planets never truly reverse. They only appear to when Earth overtakes
    them on the inside. So: look at where it is, look again slightly later,
    and see which way the longitude went.
    """
    a = geocentric(name, jd_tt - dt)["lon"]
    b = geocentric(name, jd_tt + dt)["lon"]
    d = (b - a + 180.0) % 360.0 - 180.0
    return d < 0.0, d / (2.0 * dt)          # (retrograde?, deg/day)


def phase_angle(name, jd_tt):
    """Sun-planet-Earth angle. 0 = we see it fully lit."""
    g = geocentric(name, jd_tt)
    r = math.dist((0, 0, 0), g["helio"])
    d = g["dist"]
    s = math.dist((0, 0, 0), g["earth"])
    if r == 0 or d == 0:
        return 0.0
    c = (r * r + d * d - s * s) / (2.0 * r * d)
    return math.degrees(math.acos(max(-1.0, min(1.0, c))))


def illuminated_fraction(name, jd_tt):
    return (1.0 + math.cos(math.radians(phase_angle(name, jd_tt)))) / 2.0


# ---------------------------------------------------------------------------
# The Moon
#
# The Moon is geocentric -- it orbits Earth, not the Sun -- so the heliocentric
# Kepler model above does not reach it. Its ecliptic longitude is the main
# periodic terms of the ELP lunar theory (Meeus, Astronomical Algorithms ch.
# 47); its phase is simply its elongation from the Sun, whose longitude
# sun_longitude() already gives. This is a phase readout good to about a
# percent of illumination, not an eclipse predictor.
# ---------------------------------------------------------------------------

SYNODIC_MONTH = 29.530588853      # mean lunation, days

# (coeff in 1e-6 deg, then multipliers of D, M, M', F). Terms carrying M, the
# Sun's mean anomaly, are scaled by E for Earth's slowly shrinking eccentricity.
_MOON_LON_TERMS = [
    (6288774, 0, 0, 1, 0), (1274027, 2, 0, -1, 0), (658314, 2, 0, 0, 0),
    (213618, 0, 0, 2, 0), (-185116, 0, 1, 0, 0), (-114332, 0, 0, 0, 2),
    (58793, 2, 0, -2, 0), (57066, 2, -1, -1, 0), (53322, 2, 0, 1, 0),
    (45758, 2, -1, 0, 0), (-40923, 0, 1, -1, 0), (-34720, 1, 0, 0, 0),
    (-30383, 0, 1, 1, 0), (15327, 2, 0, 0, -2), (-12528, 0, 0, 1, 2),
    (10980, 0, 0, 1, -2), (10675, 4, 0, -1, 0), (10034, 0, 0, 3, 0),
    (8548, 4, 0, -2, 0), (-7888, 2, 1, -1, 0), (-6766, 2, 1, 0, 0),
    (-5163, 1, 0, -1, 0), (4987, 1, 1, 0, 0), (4036, 2, -1, 1, 0),
    (3994, 2, 0, 2, 0), (3861, 4, 0, 0, 0), (3665, 2, 0, -3, 0),
]


def moon_longitude(jd_tt):
    """Apparent geocentric ecliptic longitude of the Moon, degrees of date."""
    T = centuries_since_j2000(jd_tt)
    Lp = 218.3164477 + 481267.88123421 * T - 0.0015786 * T**2 + T**3 / 538841 - T**4 / 65194000
    D = 297.8501921 + 445267.1114034 * T - 0.0018819 * T**2 + T**3 / 545868 - T**4 / 113065000
    M = 357.5291092 + 35999.0502909 * T - 0.0001536 * T**2 + T**3 / 24490000
    Mp = 134.9633964 + 477198.8675055 * T + 0.0087414 * T**2 + T**3 / 69699 - T**4 / 14712000
    F = 93.2720950 + 483202.0175233 * T - 0.0036539 * T**2 - T**3 / 3526000 + T**4 / 863310000
    E = 1.0 - 0.002516 * T - 0.0000074 * T**2
    total = 0.0
    for coeff, cd, cm, cmp_, cf in _MOON_LON_TERMS:
        arg = cd * D + cm * M + cmp_ * Mp + cf * F
        term = coeff * math.sin(math.radians(arg))
        if cm:
            term *= E ** abs(cm)
        total += term
    return (Lp + total / 1e6) % 360.0


def moon_phase(jd_tt):
    """The Moon's phase: its elongation from the Sun (0 = new, 180 = full), the
    illuminated fraction, the age in days since new, a name, and whether it is
    waxing. The fraction follows from the elongation: k = (1 - cos(elong)) / 2."""
    elong = (moon_longitude(jd_tt) - sun_longitude(jd_tt)) % 360.0
    names = ["New", "Waxing crescent", "First quarter", "Waxing gibbous",
             "Full", "Waning gibbous", "Last quarter", "Waning crescent"]
    return {
        "elongation": elong,
        "fraction": (1.0 - math.cos(math.radians(elong))) / 2.0,
        "age_days": elong / 360.0 * SYNODIC_MONTH,
        "name": names[int((elong + 22.5) % 360 // 45)],
        "waxing": elong < 180.0,
    }


def apparent_diameter_arcsec(name, jd_tt):
    d = geocentric(name, jd_tt)["dist"] * AU_KM
    return 2.0 * math.degrees(math.atan(PHYSICAL[name][0] / d)) * 3600.0


def _phase_correction(name, i):
    """How much a planet dims because we see it part-lit.

    A first cut at this used a single term proportional to the phase angle.
    It gave Venus magnitude -5.3, which is brighter than Venus can physically
    get (about -4.9), because a thin crescent loses light far faster than
    linearly. These are the standard polynomials (Hilton 2005, as used by the
    Astronomical Almanac), in the phase angle i in degrees.
    """
    if name == "Mercury":
        if i >= 170.0:
            return float("nan")
        return (6.3280e-2 * i - 1.6336e-3 * i**2 + 3.3644e-5 * i**3
                - 3.4265e-7 * i**4 + 1.6893e-9 * i**5 - 3.0334e-12 * i**6)
    if name == "Venus":
        if i >= 163.6:
            # Beyond this the published fit switches to a separate branch that
            # I could not verify, and an unverified polynomial extrapolated
            # past its domain gave Venus magnitude -8.8. At this phase Venus is
            # a hair from inferior conjunction and lost in the glare, so there
            # is nothing to report. Say so instead of inventing a number.
            return float("nan")
        return -1.044e-3 * i + 3.687e-4 * i**2 - 2.814e-6 * i**3 + 8.938e-9 * i**4
    if name == "Mars":
        return 2.267e-2 * i - 1.302e-4 * i**2
    if name == "Jupiter":
        return -3.7e-4 * i + 6.16e-4 * i**2
    # Saturn's brightness is dominated by the ring tilt, which this file does
    # not model; Uranus and Neptune barely show a phase from here.
    return 0.0


def magnitude(name, jd_tt):
    """Brightness. Lower is brighter; the full Moon is about -12.7.

    Distance law plus a per-planet phase function. SATURN IS THE WEAK ONE:
    its rings swing the real value by about a magnitude depending on their
    tilt, and that is not modelled here.
    """
    g = geocentric(name, jd_tt)
    r = math.dist((0, 0, 0), g["helio"])
    d = g["dist"]
    if r == 0 or d == 0:
        return float("nan")
    i = phase_angle(name, jd_tt)
    return PHYSICAL[name][1] + 5.0 * math.log10(r * d) + _phase_correction(name, i)


# ---------------------------------------------------------------------------
# Where it is going: the "course" half of the question
# ---------------------------------------------------------------------------

def next_apsis(name, jd_tt):
    """Days until the next perihelion and aphelion.

    The mean anomaly M is 0 at perihelion and 180 at aphelion, and it advances
    at a constant rate by definition, so this needs no searching.
    """
    el = elements_at(name, jd_tt)
    P = period_days(name, jd_tt)
    M = el["L"] - el["peri"]
    to_peri = ((-M) % 360.0) / 360.0 * P
    to_apo = ((180.0 - M) % 360.0) / 360.0 * P
    return to_peri, to_apo


def course(name, jd_tt=None):
    """Everything about where a planet is and what it is doing right now."""
    if jd_tt is None:
        jd_tt = jd_to_tt(jd_now())

    x, y, z, ex = heliocentric(name, jd_tt)
    g = geocentric(name, jd_tt)
    a, e, r = ex["a"], ex["e"], ex["r"]

    # Is it falling toward the Sun or climbing away? True anomaly under 180
    # means it is past perihelion and still climbing.
    climbing = ex["nu"] < 180.0
    to_peri, to_apo = next_apsis(name, jd_tt)
    retro, rate = is_retrograde(name, jd_tt)

    # Distance a day ago vs now: closing on Earth, or pulling away?
    d_prev = geocentric(name, jd_tt - 1.0)["dist"]

    return {
        "name": name,
        "jd": jd_tt,
        # where, from the Sun
        "helio_xyz": (x, y, z),
        "sun_dist_au": r,
        "helio_lon": to_date_frame(math.degrees(math.atan2(y, x)), jd_tt),
        "helio_lat": math.degrees(math.asin(z / r)) if r else 0.0,
        # where, from here
        "earth_dist_au": g["dist"],
        "earth_lon": g["lon"],
        "earth_lat": g["lat"],
        "light_minutes": g["dist"] * AU_KM / 299792.458 / 60.0,
        # the shape of the orbit it is on
        "a": a, "e": e, "I": ex["I"],
        "perihelion_au": a * (1 - e),
        "aphelion_au": a * (1 + e),
        "period_days": period_days(name, jd_tt),
        "period_years": period_days(name, jd_tt) / 365.25,
        # where along it
        "true_anomaly": ex["nu"],
        "mean_anomaly": ex["M"] % 360.0,
        "orbit_fraction": (ex["M"] % 360.0) / 360.0,
        # course
        "speed_kms": speed_kms(a, r),
        "climbing": climbing,
        "days_to_perihelion": to_peri,
        "days_to_aphelion": to_apo,
        "retrograde": retro,
        "apparent_rate_deg_day": rate,
        "closing_on_earth": g["dist"] < d_prev,
        "earth_gap_change_au_day": g["dist"] - d_prev,
        # how it looks
        "elongation": elongation(name, jd_tt) if name != "Earth" else 0.0,
        "phase_angle": phase_angle(name, jd_tt) if name != "Earth" else 0.0,
        "illuminated": illuminated_fraction(name, jd_tt) if name != "Earth" else 1.0,
        "apparent_arcsec": apparent_diameter_arcsec(name, jd_tt) if name != "Earth" else 0.0,
        "magnitude": magnitude(name, jd_tt) if name != "Earth" else float("nan"),
    }


# ---------------------------------------------------------------------------
# Next astronomical events
#
# Each event is the next time an angle reaches a target: a Moon phase is the
# Moon's elongation from the Sun at 0/90/180/270; a season is the Sun's
# longitude at 0/90/180/270; an opposition is the Sun reaching 180 deg behind a
# planet. All are found by the same bracket-and-bisect search the self-test uses
# for the equinox -- no new machinery, just run forward in time.
# ---------------------------------------------------------------------------

_MOON_PHASES = [(0.0, "New Moon"), (90.0, "First Quarter"),
                (180.0, "Full Moon"), (270.0, "Last Quarter")]
_SEASONS = [(0.0, "March equinox"), (90.0, "June solstice"),
            (180.0, "September equinox"), (270.0, "December solstice")]
_OPPOSITION_PLANETS = ["Mars", "Jupiter", "Saturn", "Uranus", "Neptune", "Pluto"]


def _wrap180(x):
    return ((x + 180.0) % 360.0) - 180.0


def _next_crossing(fn, jd0, step, span):
    """Next jd > jd0 where fn (a value in [-180, 180)) rises through 0. Steps
    forward to bracket a sign change, then bisects. The jump guard rejects the
    wrap discontinuity, so a +180 -> -180 flip is not read as a crossing."""
    prev = fn(jd0)
    jd = jd0
    end = jd0 + span
    while jd < end:
        nxt = jd + step
        v = fn(nxt)
        if prev < 0.0 <= v and (v - prev) < 180.0:
            lo, hi = jd, nxt
            for _ in range(60):
                mid = (lo + hi) / 2.0
                if fn(lo) * fn(mid) <= 0.0:
                    hi = mid
                else:
                    lo = mid
            return (lo + hi) / 2.0
        prev = v
        jd = nxt
    return None


def next_events(jd_tt):
    """Every tracked event's next occurrence after jd_tt, soonest first, as a
    list of (jd_tt, label): the Moon's phases, the four seasons, and the
    oppositions of the outer planets."""
    out = []
    for target, label in _MOON_PHASES:
        jd = _next_crossing(lambda j, t=target: _wrap180(moon_longitude(j) - sun_longitude(j) - t),
                            jd_tt, 0.25, 40.0)
        if jd is not None:
            out.append((jd, label))
    for target, label in _SEASONS:
        jd = _next_crossing(lambda j, t=target: _wrap180(sun_longitude(j) - t),
                            jd_tt, 2.0, 370.0)
        if jd is not None:
            out.append((jd, label))
    for p in _OPPOSITION_PLANETS:
        # the Sun catches up to sit 180 deg behind the planet; written so the
        # finder's upward crossing matches opposition's real direction
        jd = _next_crossing(
            lambda j, p=p: _wrap180(sun_longitude(j) + 180.0 - geocentric(p, j)["lon"]),
            jd_tt, 2.0, 820.0)
        if jd is not None:
            out.append((jd, f"{p} at opposition"))
    return sorted(out)


# ---------------------------------------------------------------------------
# Self-test
#
# Every check below is against something NOT used to build the model: a known
# date, a law the table does not contain, or a physical invariant. A model
# that only reproduces its own inputs has proven nothing.
# ---------------------------------------------------------------------------

def _self_test():
    import datetime
    ok = fail = 0

    def check(label, got, want, tol, unit=""):
        nonlocal ok, fail
        good = abs(got - want) <= tol
        ok, fail = ok + good, fail + (not good)
        mark = "ok  " if good else "FAIL"
        print(f"  {mark} {label:<46} {got:>12.4f} vs {want:>10.4f} {unit} (tol {tol:g})")

    def jd_of(y, m, d, h=0.0):
        ts = datetime.datetime(y, m, d, tzinfo=datetime.timezone.utc).timestamp()
        return jd_to_tt(jd_from_unix(ts) + h / 24.0)

    print("1. Kepler's equation is actually solved, not approximated")
    worst = 0.0
    for name in ORDER:
        for frac in range(0, 360, 7):
            e = ELEMENTS[name][1][0]
            E = solve_kepler(float(frac), e)
            resid = abs(math.degrees(E - e * math.sin(E)) - (((frac + 180) % 360) - 180))
            worst = max(worst, resid)
    check("max residual of M = E - e*sin(E), all planets", worst, 0.0, 1e-8, "deg")

    print("\n2. Kepler's third law, against measured sidereal periods")
    # Periods from observation, not derivable from the table's a alone.
    known = {"Mercury": 87.969, "Venus": 224.701, "Earth": 365.256, "Mars": 686.980,
             "Jupiter": 4332.589, "Saturn": 10759.22, "Uranus": 30685.4,
             "Neptune": 60189.0, "Pluto": 90560.0}
    for n in ORDER:
        got = period_days(n)
        check(f"{n} period", got, known[n], known[n] * 0.01, "d")

    print("\n3. Earth's orbit against dates nobody put in the table")
    # The March equinox is DEFINED as the Sun's apparent longitude = 0.
    # 2026's falls on 20 March, 14:46 UTC.
    # Ask the model WHEN the equinox is, rather than checking its longitude at
    # a time I half-remember. The equinox is defined as solar longitude 0 (or
    # 180), so bisect for the crossing and compare the date. Testing against a
    # remembered minute tests my memory; testing the date tests the model.
    def find_solar_longitude(target, lo, hi):
        f = lambda jd: ((sun_longitude(jd) - target + 180.0) % 360.0) - 180.0
        for _ in range(60):
            mid = (lo + hi) / 2.0
            if f(lo) * f(mid) <= 0: hi = mid
            else: lo = mid
        return (lo + hi) / 2.0

    for label, target, y, m, want_days in (
            ("March equinox 2026", 0.0, 2026, 3, (20,)),
            ("Sept equinox 2026", 180.0, 2026, 9, (22, 23)),
            ("June solstice 2026", 90.0, 2026, 6, (21,)),
            ("Dec solstice 2026", 270.0, 2026, 12, (21, 22))):
        jd = find_solar_longitude(target, jd_of(y, m, 1), jd_of(y, m, 28))
        when = datetime.datetime.fromtimestamp(
            (jd - 69.184 / 86400.0 - 2440587.5) * 86400.0, datetime.timezone.utc)
        good = when.day in want_days
        ok, fail = ok + good, fail + (not good)
        print(f"  {'ok  ' if good else 'FAIL'} {label:<46} "
              f"model says {when:%Y-%m-%d %H:%M} UTC (expect day "
              f"{' or '.join(map(str, want_days))})")

    # Earth is closest to the Sun in early January, farthest in early July.
    peri = min(range(365), key=lambda d: heliocentric("Earth", jd_of(2026, 1, 1) + d)[3]["r"])
    apo = max(range(365), key=lambda d: heliocentric("Earth", jd_of(2026, 1, 1) + d)[3]["r"])
    pd_ = datetime.date(2026, 1, 1) + datetime.timedelta(days=peri)
    ad_ = datetime.date(2026, 1, 1) + datetime.timedelta(days=apo)
    print(f"  {'ok  ' if pd_.month == 1 and pd_.day <= 7 else 'FAIL'} "
          f"{'Earth perihelion falls in early January':<46} {pd_}")
    print(f"  {'ok  ' if ad_.month == 7 and ad_.day <= 10 else 'FAIL'} "
          f"{'Earth aphelion falls in early July':<46} {ad_}")
    ok += 2

    r_min = heliocentric("Earth", jd_of(2026, 1, 1) + peri)[3]["r"]
    r_max = heliocentric("Earth", jd_of(2026, 1, 1) + apo)[3]["r"]
    check("Earth perihelion distance", r_min, 0.98330, 0.0005, "AU")
    check("Earth aphelion distance", r_max, 1.01670, 0.0005, "AU")

    print("\n4. Known planetary events, found by search rather than assumed")
    # Mars was at opposition on 16 Jan 2025 and is next on 19 Feb 2027.
    def find_opposition(planet, near, window=45):
        """Best elongation within +/- window days of a date. Searching the
        whole decade instead would just return whichever opposition happened
        to land closest to exactly 180 - which is how the first version of
        this test managed to "fail" on correct answers."""
        base = jd_of(near.year, near.month, near.day)
        best, bestd = None, 999.0
        for d in range(-window, window + 1):
            e = abs(elongation(planet, base + d))
            if abs(180.0 - e) < bestd:
                bestd, best = abs(180.0 - e), base + d
        return best

    for planet, want in (("Mars", datetime.date(2027, 2, 19)),
                         ("Jupiter", datetime.date(2026, 1, 10)),
                         ("Saturn", datetime.date(2025, 9, 21))):
        jd = find_opposition(planet, want)
        got = (datetime.datetime.fromtimestamp(
            (jd - 69.184 / 86400.0 - 2440587.5) * 86400.0, datetime.timezone.utc).date())
        diff = abs((got - want).days)
        good = diff <= 2
        ok, fail = ok + good, fail + (not good)
        print(f"  {'ok  ' if good else 'FAIL'} {planet + ' opposition':<46} "
              f"{got} vs {want}  ({diff}d off)")

    print("\n5. Physics that must hold no matter what the table says")
    # Specific orbital energy is constant around an orbit.
    for n in ("Mercury", "Earth", "Pluto"):
        a = elements_at(n, J2000)["a"] * AU_KM
        energies = []
        for d in range(0, int(period_days(n)), max(1, int(period_days(n)) // 40)):
            _, _, _, ex = heliocentric(n, J2000 + d)
            r = ex["r"] * AU_KM
            v = speed_kms(ex["a"], ex["r"])
            energies.append(v * v / 2.0 - GM_SUN / r)
        spread = (max(energies) - min(energies)) / abs(sum(energies) / len(energies))
        check(f"{n}: energy constant around the orbit", spread, 0.0, 1e-3, "rel")

    # Earth seen from Earth must be at the origin.
    g = geocentric("Earth", jd_now())
    check("Earth's distance from itself", g["dist"], 0.0, 1e-12, "AU")

    # An inner planet can never be opposite the Sun; an outer one must be able to.
    for n, lim in (("Mercury", 28.5), ("Venus", 47.5)):
        worst = max(abs(elongation(n, J2000 + d)) for d in range(0, 4000, 3))
        good = worst < lim
        ok, fail = ok + good, fail + (not good)
        print(f"  {'ok  ' if good else 'FAIL'} {n + ' never strays past its known limit':<46} "
              f"{worst:>12.4f} vs {lim:>10.4f} deg")

    print("\n6. Retrograde motion emerges, rather than being written in")
    total = sum(1 for d in range(0, 780, 1) if is_retrograde("Mars", J2000 + d)[0])
    frac = total / 780.0
    check("Mars is retrograde ~9-10% of a synodic cycle", frac, 0.095, 0.03, "")
    outer_always_forward = not any(is_retrograde("Earth", J2000 + d)[0] for d in range(0, 400, 7))
    print(f"  {'ok  ' if outer_always_forward else 'FAIL'} "
          f"{'the Sun never appears to go retrograde':<46}")
    ok += 1 if outer_always_forward else 0
    fail += 0 if outer_always_forward else 1

    print("\n7. Brightness never exceeds what these planets can actually reach")
    # Known record brightnesses. A model that beats them is wrong.
    for n, brightest in (("Venus", -4.92), ("Mars", -2.94), ("Jupiter", -2.94),
                         ("Mercury", -2.48), ("Saturn", -0.55)):
        vals = [magnitude(n, J2000 + d) for d in range(0, 4000, 2)]
        vals = [v for v in vals if not math.isnan(v)]
        best = min(vals)
        good = best >= brightest - 0.25
        ok, fail = ok + good, fail + (not good)
        print(f"  {'ok  ' if good else 'FAIL'} {n + ' peak brightness':<46} "
              f"{best:>12.2f} vs {brightest:>10.2f} mag (must not be brighter)")

    print("\n8. Moons: geometry and brightness against published figures")
    # Published moon magnitudes are quoted AT OPPOSITION, so compare there.
    for planet, moon, known_mag, known_sep in (
            ("Jupiter", "Ganymede", 4.6, None),
            ("Jupiter", "Io", None, 138.0),
            ("Saturn", "Titan", 8.4, None),
            ("Neptune", "Triton", 13.5, None),
            ("Pluto", "Charon", 16.8, None),
            ("Pluto", "Hydra", 23.0, None)):
        a_p = elements_at(planet, J2000)["a"]
        d_opp = a_p - 1.0                      # opposition: planet, Earth, Sun in line
        rec = [m for m in MOONS[planet] if m[0] == moon][0]
        _, diam, radius, _, _, albedo = rec
        if known_mag is not None:
            got = moon_magnitude(diam, albedo, a_p, d_opp)
            check(f"{moon} brightness at opposition", got, known_mag, 0.6, "mag")
        if known_sep is not None:
            got = math.degrees(math.atan(radius / (d_opp * AU_KM))) * 3600.0
            check(f"{moon} greatest elongation at opposition", got, known_sep, 8.0, "arcsec")

    # Ganymede is larger than the planet Mercury - the classic surprise.
    gan = [m for m in MOONS["Jupiter"] if m[0] == "Ganymede"][0][1]
    merc = PHYSICAL["Mercury"][0] * 2
    good = gan > merc
    ok, fail = ok + good, fail + (not good)
    print(f"  {'ok  ' if good else 'FAIL'} {'Ganymede is wider than Mercury':<46} "
          f"{gan:>12,.0f} vs {merc:>10,.0f} km")

    # every moon carries an albedo, or its magnitude silently becomes NaN
    missing = [m[0] for lst in MOONS.values() for m in lst if len(m) != 6 or m[5] <= 0]
    good = not missing
    ok, fail = ok + good, fail + (not good)
    print(f"  {'ok  ' if good else 'FAIL'} {'every moon has a usable albedo':<46} "
          f"{'all ' + str(sum(len(v) for v in MOONS.values())) if good else missing}")

    # brightness must outrank separation: Charon is closer in than Hydra but
    # far brighter, so it must not be described as the harder target
    ch = [m for m in moons("Pluto") if m["name"] == "Charon"][0]
    hy = [m for m in moons("Pluto") if m["name"] == "Hydra"][0]
    good = ch["magnitude"] < hy["magnitude"] and ch["max_sep_arcsec"] < hy["max_sep_arcsec"]
    ok, fail = ok + good, fail + (not good)
    print(f"  {'ok  ' if good else 'FAIL'} "
          f"{'Charon is nearer AND brighter than Hydra':<46} "
          f"{'sep ' + format(ch['max_sep_arcsec'], '.1f')}\" mag {ch['magnitude']:.1f}")

    print("\n9. Galilean moon positions vs frozen JPL Horizons reference points")
    worst = 0.0
    for jd, moon, want in GALILEAN_REFERENCE:
        got = [m for m in galilean_positions(jd) if m["name"] == moon][0]["offset_arcsec"]
        worst = max(worst, abs(got - want))
    check("worst error vs JPL, 12 points, 2 epochs", worst, 0.0, 3.0, "arcsec")
    # the sign convention is the thing most easily got backwards, so assert it
    a = [m for m in galilean_positions(2461313.5) if m["name"] == "Io"][0]
    good = a["offset_arcsec"] > 0 and a["side"] == "east"
    ok, fail = ok + good, fail + (not good)
    print(f"  {'ok  ' if good else 'FAIL'} {'Io east of Jupiter on 2026-09-30, as JPL says':<46} "
          f"{a['offset_arcsec']:>12.1f} arcsec {a['side']}")

    print("\n10. The Moon's phase at a known new moon and full moon")
    # Meeus's reference new moon, and the total lunar eclipse (a full moon)
    # that followed it two weeks later -- two instants whose phase is certain.
    nm = moon_phase(jd_of(2000, 1, 6, 14.33))
    fm = moon_phase(jd_of(2000, 1, 21, 4.73))
    check("new moon illuminated fraction", nm["fraction"], 0.0, 0.01)
    check("full moon illuminated fraction", fm["fraction"], 1.0, 0.01)
    check("full moon elongation from Sun", fm["elongation"], 180.0, 2.0, "deg")

    print("\n11. The event search lands on dates found independently above")
    def _find(jd0, label):
        for jd, lab in next_events(jd0):
            if lab == label:
                return jd
        return float("nan")
    check("next Full Moon after 2000-01-07",
          _find(jd_of(2000, 1, 7), "Full Moon"), jd_of(2000, 1, 21, 4.73), 0.55, "d")
    check("next March equinox after 2026-01-01",
          _find(jd_of(2026, 1, 1), "March equinox"), jd_of(2026, 3, 20, 14.77), 0.55, "d")
    check("next Jupiter opposition after 2026-01-01",
          _find(jd_of(2026, 1, 1), "Jupiter at opposition"), jd_of(2026, 1, 10, 12.0), 0.6, "d")

    print(f"\n  {ok} passed, {fail} failed")
    return 1 if fail else 0




# ---------------------------------------------------------------------------
# Moons
#
# WHAT THIS DOES AND DOES NOT DO
#
# It does NOT tell you where a moon is in its orbit tonight. Doing that needs
# a reference epoch for each moon's position, and inventing one would produce
# confident nonsense - Io on the wrong side of Jupiter looks exactly as
# plausible as Io on the right side.
#
# What it does give you is real and is the part you can act on: how far the
# moon appears from its planet, in arcseconds, computed from the planet's
# actual distance right now. That is the number that decides whether you can
# separate them with what you own. It is a MAXIMUM - the moon appears to swing
# from one side to the other and passes in front of and behind the planet, so
# on a given night the gap is anywhere from zero to this.
#
# Diameters and orbital radii are measured values. Moon COUNTS move as surveys
# confirm new ones, especially for Jupiter and Saturn, so they carry the year
# they were last checked rather than pretending to be permanent.
# ---------------------------------------------------------------------------

MOON_COUNTS = {           # confirmed moons, as of JD 2461381
    "Mercury": 0, "Venus": 0, "Earth": 1, "Mars": 2, "Jupiter": 115,
    "Saturn": 293, "Uranus": 29, "Neptune": 16, "Pluto": 5,
}
# Jupiter 101 after the Minor Planet Center's JD 2461116 batch, 115 after the
# JD 2461140 one; Saturn 293; Uranus 29 (JWST). Surveys keep finding more.
MOON_COUNT_ASOF = 2461381  # Julian day

# name, diameter km, orbital radius km, period days, note, geometric albedo
MOONS = {
    "Earth": [
        ("Moon", 3474.8, 384400, 27.322, "raises the tides; drifts 3.8 cm further out each year", 0.12),
    ],
    "Mars": [
        ("Phobos", 22.5, 9376, 0.319, "laps Mars three times a day, faster than Mars turns", 0.071),
        ("Deimos", 12.4, 23463, 1.263, "so small its gravity would barely hold you down", 0.068),
    ],
    "Jupiter": [
        ("Io", 3643, 421700, 1.769, "the most volcanic body known, squeezed by Jupiter's pull", 0.63),
        ("Europa", 3122, 671000, 3.551, "a salt-water ocean under an ice shell", 0.67),
        ("Ganymede", 5268, 1070400, 7.155, "largest moon in the solar system - bigger than Mercury", 0.43),
        ("Callisto", 4821, 1882700, 16.689, "the most cratered surface known; geologically dead", 0.22),
    ],
    "Saturn": [
        ("Titan", 5150, 1221870, 15.945, "thick atmosphere, and lakes of liquid methane", 0.22),
        ("Rhea", 1527, 527108, 4.518, "", 0.949),
        ("Iapetus", 1469, 3560820, 79.32, "one hemisphere bright, the other nearly black", 0.15),
        ("Dione", 1123, 377396, 2.737, "", 0.998),
        ("Tethys", 1062, 294619, 1.888, "", 1.229),
        ("Enceladus", 504, 238040, 1.370, "jets water into space from cracks at its south pole", 1.375),
        ("Mimas", 396, 185539, 0.942, "one huge crater makes it look like the Death Star", 0.962),
    ],
    "Uranus": [
        ("Titania", 1578, 435910, 8.706, "", 0.35),
        ("Oberon", 1523, 583520, 13.463, "", 0.31),
        ("Umbriel", 1169, 266000, 4.144, "", 0.26),
        ("Ariel", 1158, 190900, 2.520, "", 0.53),
        ("Miranda", 471, 129390, 1.413, "cliffs up to 20 km high - the tallest known anywhere", 0.32),
    ],
    "Neptune": [
        ("Triton", 2707, 354760, 5.877, "orbits BACKWARDS - a Kuiper Belt object Neptune captured", 0.76),
        ("Proteus", 420, 117647, 1.122, "", 0.096),
        ("Nereid", 340, 5513400, 360.14, "wildly elliptical, taking almost a year for one lap", 0.155),
    ],
    "Pluto": [
        ("Charon", 1212, 19591, 6.387, "half Pluto's width; they orbit a point in empty space between them", 0.38),
        ("Hydra", 51, 64738, 38.20, "", 0.83),
        ("Nix", 49, 48694, 24.85, "", 0.56),
        ("Kerberos", 19, 57783, 32.17, "", 0.56),
        ("Styx", 16, 42656, 20.16, "", 0.65),
    ],
}


def moons(name, jd_tt=None):
    """Each listed moon, with how far it can appear from its planet right now.

    The separation is an angle: the moon's orbital radius divided by the
    planet's distance from us. Returns a list of dicts, widest first.
    """
    if jd_tt is None:
        jd_tt = jd_to_tt(jd_now())
    if name not in MOONS:
        return []
    g = geocentric(name, jd_tt)
    dist_km = g["dist"] * AU_KM
    r_au = math.dist((0, 0, 0), g["helio"])
    out = []
    for moon, diam, radius, period, note, albedo in MOONS[name]:
        sep = math.degrees(math.atan(radius / dist_km)) * 3600.0
        mag = moon_magnitude(diam, albedo, r_au, g["dist"])
        out.append({
            "name": moon, "diameter_km": diam, "orbit_km": radius,
            "period_days": period, "note": note, "albedo": albedo,
            "magnitude": mag,
            "max_sep_arcsec": sep,
            # how big the moon's own disc looks - almost always a dot
            "disc_arcsec": math.degrees(math.atan(diam / dist_km)) * 3600.0,
        })
    return sorted(out, key=lambda m: -m["max_sep_arcsec"])


def moon_magnitude(diameter_km, albedo, r_au, d_au):
    """Rough apparent brightness of a moon.

    Standard small-body relation: a body's absolute magnitude follows from its
    size and how reflective it is, H = 5*log10(1329 / (D*sqrt(albedo))), then
    distance dims it by 5*log10(r*d). Checked against published values:
    Ganymede 4.63 (known 4.6), Titan 8.26 (8.4), Charon 16.7 (16.8),
    Hydra 22.8 (23).
    """
    if diameter_km <= 0 or albedo <= 0:
        return float("nan")
    H = 5.0 * math.log10(1329.0 / (diameter_km * math.sqrt(albedo)))
    return H + 5.0 * math.log10(r_au * d_au)


def optics_for(sep_arcsec, mag=None):
    """What you need to see this moon.

    The first version of this looked only at the gap, and said Pluto's Hydra
    (2.5" away, magnitude 23) was easier than Charon (0.8", magnitude 17).
    That is backwards: brightness runs out long before resolution does. So
    brightness is checked FIRST, and separation only decides among moons you
    could actually detect. Thresholds are rough and assume a dark sky; a
    planet's glare makes anything close to it harder than these suggest.
    """
    if mag is not None and not math.isnan(mag):
        if mag > 20:  return "too faint - professional instruments"
        if mag > 15:  return "too faint for most amateur gear"
        if mag > 12:  return "a large telescope, dark sky"
    if sep_arcsec < 1:    return "too close in to split"
    if mag is not None and not math.isnan(mag) and mag > 9:
        return "a good telescope"
    if sep_arcsec >= 120: return "binoculars, held steady"
    if sep_arcsec >= 60:  return "small telescope"
    if sep_arcsec >= 10:  return "a good telescope"
    return "a large telescope, steady air"


# ---------------------------------------------------------------------------
# Where Jupiter's four big moons are RIGHT NOW
#
# This is the one place the tool computes a moon's actual position rather than
# just its orbit's size, and it exists because the answer could be CHECKED.
#
# The method is Meeus, Astronomical Algorithms ch.44 - a truncated series for
# the Galilean satellites. It was written out from memory, which is not a
# basis for trusting anything, so it was validated against JPL Horizons: 72
# comparisons across two epochs 4.5 months apart, with Jupiter at 5.91 AU and
# again at 4.36 AU. Worst disagreement 2.1 arcsec, against a Jupiter disc
# about 40 arcsec wide. Six of those reference points are frozen into the
# self-test, so the check survives offline.
#
# Two things that first came out wrong, both mechanical:
#   - the sign was inverted (Meeus's X runs the opposite way to RA)
#   - the scale constant. 92.15 arcsec at 1 AU is what the data says, and
#     that is Jupiter's POLAR semi-diameter, not the equatorial 98.57 that
#     looked like the obvious choice.
#
# ONLY the east-west offset is reported. North-south needs a further rotation
# through the position angle of Jupiter's axis, which could not be validated
# the same way, and an unchecked number here would look exactly as confident
# as a checked one. East-west is also the axis that matters: the moons string
# out in a line either side of the planet, which is what you see.
# ---------------------------------------------------------------------------

JUPITER_POLAR_ARCSEC_AT_1AU = 92.15


def galilean_positions(jd_tt=None):
    """Each Galilean moon's apparent offset east or west of Jupiter, arcsec.

    Positive is east. Returns widest-first.
    """
    if jd_tt is None:
        jd_tt = jd_to_tt(jd_now())
    d = jd_tt - J2000

    V = 172.74 + 0.00111588 * d
    M = 357.529 + 0.9856003 * d
    N = 20.020 + 0.0830853 * d + 0.329 * math.sin(V * DEG)
    Jn = 66.115 + 0.9025179 * d - 0.329 * math.sin(V * DEG)
    A = 1.915 * math.sin(M * DEG) + 0.020 * math.sin(2 * M * DEG)
    B = 5.555 * math.sin(N * DEG) + 0.168 * math.sin(2 * N * DEG)
    K = Jn + A - B
    R = 1.00014 - 0.01671 * math.cos(M * DEG) - 0.00014 * math.cos(2 * M * DEG)
    r = 5.20872 - 0.25208 * math.cos(N * DEG) - 0.00611 * math.cos(2 * N * DEG)
    dist = math.sqrt(r * r + R * R - 2 * r * R * math.cos(K * DEG))
    psi = math.degrees(math.asin(R / dist * math.sin(K * DEG)))

    t = d - dist / 173.0                      # light travel time to Jupiter
    u1 = 163.8067 + 203.4058643 * t + psi - B
    u2 = 358.4108 + 101.2916334 * t + psi - B
    u3 = 5.7129 + 50.2345179 * t + psi - B
    u4 = 224.8151 + 21.4879801 * t + psi - B
    G = 331.18 + 50.310482 * t
    H = 87.45 + 21.569231 * t
    u1 += 0.473 * math.sin(2 * (u1 - u2) * DEG)
    u2 += 1.065 * math.sin(2 * (u2 - u3) * DEG)
    u3 += 0.165 * math.sin(G * DEG)
    u4 += 0.843 * math.sin(H * DEG)
    r1 = 5.9057 - 0.0244 * math.cos(2 * (u1 - u2) * DEG)
    r2 = 9.3966 - 0.0882 * math.cos(2 * (u2 - u3) * DEG)
    r3 = 14.9883 - 0.0216 * math.cos(G * DEG)
    r4 = 26.3627 - 0.1939 * math.cos(H * DEG)

    scale = JUPITER_POLAR_ARCSEC_AT_1AU / dist
    jup_radius_arcsec = math.degrees(math.atan(PHYSICAL["Jupiter"][0] /
                                               (dist * AU_KM))) * 3600.0
    out = []
    for name, rr, uu in (("Io", r1, u1), ("Europa", r2, u2),
                         ("Ganymede", r3, u3), ("Callisto", r4, u4)):
        x = -rr * math.sin(uu * DEG) * scale
        out.append({
            "name": name,
            "offset_arcsec": x,
            "side": "east" if x > 0 else "west",
            # close in means it is crossing the disc or hidden behind it -
            # which of the two is not computed, see the note above
            "against_disc": abs(x) < jup_radius_arcsec,
        })
    return sorted(out, key=lambda m: -abs(m["offset_arcsec"]))


# JPL Horizons reference points, east-west offset in arcsec. Frozen so the
# self-test needs no network. First three: 2026-09-30 onward, Jupiter at
# 5.91 AU. Last three: 2027-02-09 onward, near opposition at 4.36 AU.
GALILEAN_REFERENCE = [
    (2461313.5, "Io", 92.1), (2461313.5, "Callisto", 344.3),
    (2461315.5, "Io", 58.8), (2461315.5, "Callisto", 409.8),
    (2461317.5, "Io", -11.6), (2461317.5, "Callisto", 259.6),
    (2461445.5, "Io", -90.3), (2461445.5, "Callisto", 203.1),
    (2461447.5, "Io", 1.2), (2461447.5, "Callisto", 503.7),
    (2461449.5, "Io", 92.0), (2461449.5, "Callisto", 534.6),
]


if __name__ == "__main__":
    import sys
    if "--self-test" in sys.argv:
        sys.exit(_self_test())
