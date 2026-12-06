//! Planet positions, ported line for line from /usr/local/lib/athenadria/orrery.py
//!
//! The Python is the reference implementation: it carries the self-tests and
//! was checked against JPL Horizons. This is a transcription of the same
//! arithmetic so the renderer can compute a position per frame without
//! spawning an interpreter, and `verify-kepler` exists to prove the two agree.
//!
//! The elements are Standish's linear-fit set: value at J2000 plus change per
//! Julian century. Good to a fraction of an arcminute across 1800-2050, which
//! is far finer than anything a screen can show.

pub const J2000: f64 = 2451545.0;
pub const AU_KM: f64 = 149_597_870.7;
/// Heliocentric gravitational constant, km^3/s^2 - for orbital speed.
pub const GM_SUN_KM3_S2: f64 = 1.327_124_400_18e11;

/// a, e, I, L, peri, node - each as (value at J2000, change per century).
pub struct Elements {
    pub name: &'static str,
    pub a: (f64, f64),
    pub e: (f64, f64),
    pub i: (f64, f64),
    pub l: (f64, f64),
    pub peri: (f64, f64),
    pub node: (f64, f64),
    /// Equatorial radius, km - for drawing, not for the orbit.
    pub radius_km: f64,
}

pub const BODIES: [Elements; 9] = [
    Elements { name: "Mercury", a: (0.38709927, 0.00000037), e: (0.20563593, 0.00001906),
               i: (7.00497902, -0.00594749), l: (252.25032350, 149472.67411175),
               peri: (77.45779628, 0.16047689), node: (48.33076593, -0.12534081), radius_km: 2439.7 },
    Elements { name: "Venus", a: (0.72333566, 0.00000390), e: (0.00677672, -0.00004107),
               i: (3.39467605, -0.00078890), l: (181.97909950, 58517.81538729),
               peri: (131.60246718, 0.00268329), node: (76.67984255, -0.27769418), radius_km: 6051.8 },
    Elements { name: "Earth", a: (1.00000261, 0.00000562), e: (0.01671123, -0.00004392),
               i: (-0.00001531, -0.01294668), l: (100.46457166, 35999.37244981),
               peri: (102.93768193, 0.32327364), node: (0.0, 0.0), radius_km: 6378.1 },
    Elements { name: "Mars", a: (1.52371034, 0.00001847), e: (0.09339410, 0.00007882),
               i: (1.84969142, -0.00813131), l: (-4.55343205, 19140.30268499),
               peri: (-23.94362959, 0.44441088), node: (49.55953891, -0.29257343), radius_km: 3396.2 },
    Elements { name: "Jupiter", a: (5.20288700, -0.00011607), e: (0.04838624, -0.00013253),
               i: (1.30439695, -0.00183714), l: (34.39644051, 3034.74612775),
               peri: (14.72847983, 0.21252668), node: (100.47390909, 0.20469106), radius_km: 71492.0 },
    Elements { name: "Saturn", a: (9.53667594, -0.00125060), e: (0.05386179, -0.00050991),
               i: (2.48599187, 0.00193609), l: (49.95424423, 1222.49362201),
               peri: (92.59887831, -0.41897216), node: (113.66242448, -0.28867794), radius_km: 60268.0 },
    Elements { name: "Uranus", a: (19.18916464, -0.00196176), e: (0.04725744, -0.00004397),
               i: (0.77263783, -0.00242939), l: (313.23810451, 428.48202785),
               peri: (170.95427630, 0.40805281), node: (74.01692503, 0.04240589), radius_km: 25559.0 },
    Elements { name: "Neptune", a: (30.06992276, 0.00026291), e: (0.00859048, 0.00005105),
               i: (1.77004347, 0.00035372), l: (-55.12002969, 218.45945325),
               peri: (44.96476227, -0.32241464), node: (131.78422574, -0.00508664), radius_km: 24764.0 },
    Elements { name: "Pluto", a: (39.48211675, -0.00031596), e: (0.24882730, 0.00005170),
               i: (17.14001206, 0.00004818), l: (238.92903833, 145.20780515),
               peri: (224.06891629, -0.04062942), node: (110.30393684, -0.01183482), radius_km: 1188.3 },
];

pub fn centuries_since_j2000(jd_tt: f64) -> f64 {
    (jd_tt - J2000) / 36525.0
}

/// Solve M = E - e sin E by Newton's method. Angles in degrees in, radians out.
/// Returns None if it fails to converge, rather than a quietly wrong angle.
pub fn solve_kepler(m_deg: f64, e: f64) -> Option<f64> {
    let m = (((m_deg + 180.0).rem_euclid(360.0)) - 180.0).to_radians();
    let mut big_e = m + e * m.sin();
    for _ in 0..60 {
        let d_m = m - (big_e - e * big_e.sin());
        let d_e = d_m / (1.0 - e * big_e.cos());
        big_e += d_e;
        if d_e.abs() < 1e-10 {
            return Some(big_e);
        }
    }
    None
}

pub struct State {
    pub x: f64,
    pub y: f64,
    pub z: f64,
    pub r: f64,
    pub a: f64,
    pub e: f64,
}

/// Heliocentric position in AU on the J2000 ecliptic frame.
/// x points at the March equinox, z at the north ecliptic pole.
pub fn heliocentric(b: &Elements, jd_tt: f64) -> Option<State> {
    let t = centuries_since_j2000(jd_tt);
    let a = b.a.0 + b.a.1 * t;
    let e = b.e.0 + b.e.1 * t;
    let inc = b.i.0 + b.i.1 * t;
    let l = b.l.0 + b.l.1 * t;
    let peri = b.peri.0 + b.peri.1 * t;
    let node = b.node.0 + b.node.1 * t;

    let omega = peri - node;
    let m = l - peri;
    let big_e = solve_kepler(m, e)?;

    let xp = a * (big_e.cos() - e);
    let yp = a * (1.0 - e * e).sqrt() * big_e.sin();
    let r = xp.hypot(yp);

    let (co, so) = (omega.to_radians().cos(), omega.to_radians().sin());
    let (cn, sn) = (node.to_radians().cos(), node.to_radians().sin());
    let (ci, si) = (inc.to_radians().cos(), inc.to_radians().sin());

    Some(State {
        x: (co * cn - so * sn * ci) * xp + (-so * cn - co * sn * ci) * yp,
        y: (co * sn + so * cn * ci) * xp + (-so * sn + co * cn * ci) * yp,
        z: (so * si) * xp + (co * si) * yp,
        r,
        a,
        e,
    })
}

/// One full orbit as a closed loop of points, for drawing the path.
/// Sampled in eccentric anomaly so the spacing stays even around the ellipse
/// instead of bunching at perihelion the way equal time steps would.
pub fn orbit_path(b: &Elements, jd_tt: f64, steps: usize) -> Vec<[f64; 3]> {
    let t = centuries_since_j2000(jd_tt);
    let a = b.a.0 + b.a.1 * t;
    let e = b.e.0 + b.e.1 * t;
    let inc = b.i.0 + b.i.1 * t;
    let peri = b.peri.0 + b.peri.1 * t;
    let node = b.node.0 + b.node.1 * t;
    let omega = peri - node;

    let (co, so) = (omega.to_radians().cos(), omega.to_radians().sin());
    let (cn, sn) = (node.to_radians().cos(), node.to_radians().sin());
    let (ci, si) = (inc.to_radians().cos(), inc.to_radians().sin());

    (0..=steps)
        .map(|k| {
            let big_e = (k as f64 / steps as f64) * std::f64::consts::TAU;
            let xp = a * (big_e.cos() - e);
            let yp = a * (1.0 - e * e).sqrt() * big_e.sin();
            [
                (co * cn - so * sn * ci) * xp + (-so * cn - co * sn * ci) * yp,
                (co * sn + so * cn * ci) * xp + (-so * sn + co * cn * ci) * yp,
                (so * si) * xp + (co * si) * yp,
            ]
        })
        .collect()
}

/// The sidereal year in days: one full circuit against the stars.
///
/// From the mean motion - how fast the mean longitude L advances, the same
/// rate that moves the planet in heliocentric() - not from Kepler's third
/// law on `a`. The third law with Earth's constant ignores each planet's own
/// mass and the drift of the fitted `a`, and comes out minutes wrong (Earth
/// 365 d 6 h 12 min 25 s); the mean motion gives 365 d 6 h 9 min 10 s.
/// jd_tt is kept for the callers: the fitted rate is constant in time.
pub fn period_days(b: &Elements, _jd_tt: f64) -> f64 {
    36525.0 * 360.0 / b.l.1
}


/// Sidereal rotation period in HOURS, and axial tilt in degrees.
///
/// A negative period means the body turns backwards relative to its orbit.
/// Three of the nine do, and the reasons are among the better puzzles in the
/// solar system: Venus turns backwards so slowly that its day is longer than
/// its year, Uranus is tipped 98 degrees so it rolls along its orbit rather
/// than spinning upright, and Pluto and Charon are locked facing each other.
///
/// Tilt is measured against the body's orbital plane. Values from the IAU
/// working group on cartographic coordinates.
///
/// The HUD shows these to the second, so they are the best measured values,
/// not rounded ones. The rocky planets are known far better than a second;
/// the giants have no surface to time, so theirs come from radio bursts,
/// aurorae or ring waves and are uncertain by seconds (Jupiter) to minutes
/// (Saturn, Neptune).
pub const SPIN: [(f64, f64); 9] = [
    (1407.5088,   0.034),   // Mercury - 58.6462 d, nearly upright
    (-5832.5424,  177.36),  // Venus - 243.0226 d retrograde (Margot 2021), the slowest in the system
    (23.9344696,  23.44),   // Earth - 23 h 56 min 4.09 s, one turn against the stars
    (24.6229622,  25.19),   // Mars - 24 h 37 min 22.66 s, a day remarkably like ours
    (9.9249167,   3.13),    // Jupiter - System III, 9 h 55 min 29.7 s; it bulges visibly for it
    (10.5606,     26.73),   // Saturn - 10 h 33 min 38 s, from its ring waves (Mankovich 2019)
    (-17.247864,  97.77),   // Uranus - 17 h 14 min 52 s (Hubble aurorae, 2025), on its side and retrograde
    (16.11,       28.32),   // Neptune - 16 h 6 min 36 s (Voyager radio)
    (-153.29352,  122.53),  // Pluto - 6.38723 d, tidally locked to Charon
];

/// Rotation angle about the body's own axis, in radians, at a given moment.
/// Zero at J2000; the absolute phase is not meaningful here, the RATE is.
pub fn spin_angle(i: usize, jd_tt: f64) -> f64 {
    let (period_h, _) = SPIN[i];
    // Whole turns are taken off HERE, in f64. The caller hands this to the
    // GPU as an f32, and the raw angle since J2000 is huge (Jupiter: about
    // 150 000 rad), where an f32 can only step by about 1 degree - more than
    // Jupiter turns in a real minute, so in live mode the planets sat frozen
    // and then jumped. A fraction of one turn keeps every step visible.
    let turns = (jd_tt - J2000) * 24.0 / period_h;
    turns.rem_euclid(1.0) * std::f64::consts::TAU
}

/// The solar day in Earth days: sunrise to sunrise, as someone standing on
/// the planet would count it. It is not the time for one turn (SPIN): while
/// the planet turns it also moves along its orbit, so the Sun drifts across
/// its sky. 1/solar = 1/turn - 1/year, with a retrograde turn negative.
/// Earth: 23 h 56 min 4 s per turn, 24 h sunrise to sunrise. Mercury: 58.6
/// days per turn, but 176 days from one sunrise to the next.
pub fn solar_day_days(i: usize, year_days: f64) -> f64 {
    let turn_days = SPIN[i].0 / 24.0;
    1.0 / (1.0 / turn_days - 1.0 / year_days).abs()
}

/// A span of time as days, hours, minutes and seconds: "365 d 6 h 9 min 10 s".
/// Under two days it is counted in hours, the way a day is spoken of:
/// "24 h 0 min 0 s" for Earth, "24 h 39 min 35 s" for Mars.
pub fn dhms(days: f64) -> String {
    let total = (days.abs() * 86400.0).round() as u64;
    let (mut d, mut rest) = (total / 86400, total % 86400);
    if d < 2 {
        rest += d * 86400;
        d = 0;
    }
    let (h, m, s) = (rest / 3600, rest % 3600 / 60, rest % 60);
    if d > 0 {
        format!("{d} d {h} h {m} min {s} s")
    } else {
        format!("{h} h {m} min {s} s")
    }
}

pub fn axial_tilt_rad(i: usize) -> f64 {
    SPIN[i].1.to_radians()
}
