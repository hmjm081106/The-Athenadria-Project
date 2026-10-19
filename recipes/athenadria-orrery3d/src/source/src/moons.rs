//! Moons, ported from /usr/local/lib/athenadria/orrery.py
//!
//! WHAT IS KNOWN AND WHAT IS NOT
//! -----------------------------
//! orrery.py is explicit that it does not know where a moon sits in its orbit
//! tonight, and refuses to guess, because "Io on the wrong side of Jupiter
//! looks exactly as plausible as Io on the right side". The one exception is
//! the four Galilean moons, which it computes properly and checks against
//! frozen JPL Horizons points.
//!
//! A 3D renderer has to put every moon SOMEWHERE, so this splits the two
//! cases and does not pretend they are the same thing:
//!
//!   * The Galileans get real positions. `galilean_ru` is a transcription of
//!     galilean_positions(), and `galilean_offset_arcsec` reproduces the
//!     Python's projected offset to better than 1e-9 arcsec. The 3D placement
//!     on top of that reprojects to within 1.63 arcsec of JPL Horizons -
//!     finer than the 1.92 arcsec the Python's own model differs from JPL by
//!     on the same points. See verify-kepler.py.
//!
//!   * Every other moon gets its TRUE orbital rate and an ARBITRARY phase.
//!     Watch Phobos lap Mars three times a day and that is real; believe the
//!     side of Mars it is on and you have been misled. The HUD says so for
//!     each moon rather than leaving it to this comment.
//!
//! SCALE
//! -----
//! A moon's distance from its planet is drawn TRUE IN PLANET RADII: the drawn
//! orbit is (orbit_km / planet_radius_km) * the planet's drawn radius. Io
//! really does sit 5.9 Jupiter-radii out, here as in the sky.
//!
//! That rule has a property worth having: in true-size mode the planet's
//! drawn radius IS its real radius, so the moon orbits become exactly true as
//! well, with no second branch. Sizes are still compressed by the same cube
//! root the planets use, for the same reason - Mimas is 198 km across and
//! would never be one pixel.

use crate::kepler::{AU_KM, BODIES, J2000};

/// Jupiter's polar radius in arcsec at 1 AU - the constant orrery.py uses to
/// turn Jupiter radii into an apparent angle.
pub const JUPITER_POLAR_ARCSEC_AT_1AU: f64 = 92.15;

pub struct Moon {
    pub name: &'static str,
    /// Index into kepler::BODIES.
    pub planet: usize,
    pub diameter_km: f64,
    pub orbit_km: f64,
    /// Sidereal period in days. Negative means it goes round backwards.
    pub period_days: f64,
    /// Geometric albedo - drives the drawn colour, so a dark moon looks dark.
    pub albedo: f64,
    pub note: &'static str,
}

/// The same table as orrery.py's MOONS, in the same order, with Triton's
/// retrograde motion carried as a negative period rather than only as prose.
pub const MOONS: [Moon; 27] = [
    Moon { name: "Moon", planet: 2, diameter_km: 3474.8, orbit_km: 384400.0, period_days: 27.322, albedo: 0.12,
           note: "raises the tides; drifts 3.8 cm further out each year" },

    Moon { name: "Phobos", planet: 3, diameter_km: 22.5, orbit_km: 9376.0, period_days: 0.319, albedo: 0.071,
           note: "laps Mars three times a day, faster than Mars turns" },
    Moon { name: "Deimos", planet: 3, diameter_km: 12.4, orbit_km: 23463.0, period_days: 1.263, albedo: 0.068,
           note: "so small its gravity would barely hold you down" },

    Moon { name: "Io", planet: 4, diameter_km: 3643.0, orbit_km: 421700.0, period_days: 1.769, albedo: 0.63,
           note: "the most volcanic body known, squeezed by Jupiter's pull" },
    Moon { name: "Europa", planet: 4, diameter_km: 3122.0, orbit_km: 671000.0, period_days: 3.551, albedo: 0.67,
           note: "a salt-water ocean under an ice shell" },
    Moon { name: "Ganymede", planet: 4, diameter_km: 5268.0, orbit_km: 1070400.0, period_days: 7.155, albedo: 0.43,
           note: "largest moon in the solar system - bigger than Mercury" },
    Moon { name: "Callisto", planet: 4, diameter_km: 4821.0, orbit_km: 1882700.0, period_days: 16.689, albedo: 0.22,
           note: "the most cratered surface known; geologically dead" },

    Moon { name: "Titan", planet: 5, diameter_km: 5150.0, orbit_km: 1221870.0, period_days: 15.945, albedo: 0.22,
           note: "thick atmosphere, and lakes of liquid methane" },
    Moon { name: "Rhea", planet: 5, diameter_km: 1527.0, orbit_km: 527108.0, period_days: 4.518, albedo: 0.949,
           note: "" },
    Moon { name: "Iapetus", planet: 5, diameter_km: 1469.0, orbit_km: 3560820.0, period_days: 79.32, albedo: 0.15,
           note: "one hemisphere bright, the other nearly black" },
    Moon { name: "Dione", planet: 5, diameter_km: 1123.0, orbit_km: 377396.0, period_days: 2.737, albedo: 0.998,
           note: "" },
    Moon { name: "Tethys", planet: 5, diameter_km: 1062.0, orbit_km: 294619.0, period_days: 1.888, albedo: 1.229,
           note: "" },
    Moon { name: "Enceladus", planet: 5, diameter_km: 504.0, orbit_km: 238040.0, period_days: 1.370, albedo: 1.375,
           note: "jets water into space from cracks at its south pole" },
    Moon { name: "Mimas", planet: 5, diameter_km: 396.0, orbit_km: 185539.0, period_days: 0.942, albedo: 0.962,
           note: "one huge crater makes it look like the Death Star" },

    Moon { name: "Titania", planet: 6, diameter_km: 1578.0, orbit_km: 435910.0, period_days: 8.706, albedo: 0.35,
           note: "" },
    Moon { name: "Oberon", planet: 6, diameter_km: 1523.0, orbit_km: 583520.0, period_days: 13.463, albedo: 0.31,
           note: "" },
    Moon { name: "Umbriel", planet: 6, diameter_km: 1169.0, orbit_km: 266000.0, period_days: 4.144, albedo: 0.26,
           note: "" },
    Moon { name: "Ariel", planet: 6, diameter_km: 1158.0, orbit_km: 190900.0, period_days: 2.520, albedo: 0.53,
           note: "" },
    Moon { name: "Miranda", planet: 6, diameter_km: 471.0, orbit_km: 129390.0, period_days: 1.413, albedo: 0.32,
           note: "cliffs up to 20 km high - the tallest known anywhere" },

    Moon { name: "Triton", planet: 7, diameter_km: 2707.0, orbit_km: 354760.0, period_days: -5.877, albedo: 0.76,
           note: "orbits BACKWARDS - a Kuiper Belt object Neptune captured" },
    Moon { name: "Proteus", planet: 7, diameter_km: 420.0, orbit_km: 117647.0, period_days: 1.122, albedo: 0.096,
           note: "" },
    Moon { name: "Nereid", planet: 7, diameter_km: 340.0, orbit_km: 5513400.0, period_days: 360.14, albedo: 0.155,
           note: "wildly elliptical, taking almost a year for one lap" },

    Moon { name: "Charon", planet: 8, diameter_km: 1212.0, orbit_km: 19591.0, period_days: 6.387, albedo: 0.38,
           note: "half Pluto's width; they orbit a point in empty space between them" },
    Moon { name: "Hydra", planet: 8, diameter_km: 51.0, orbit_km: 64738.0, period_days: 38.20, albedo: 0.83,
           note: "" },
    Moon { name: "Nix", planet: 8, diameter_km: 49.0, orbit_km: 48694.0, period_days: 24.85, albedo: 0.56,
           note: "" },
    Moon { name: "Kerberos", planet: 8, diameter_km: 19.0, orbit_km: 57783.0, period_days: 32.17, albedo: 0.56,
           note: "" },
    Moon { name: "Styx", planet: 8, diameter_km: 16.0, orbit_km: 42656.0, period_days: 20.16, albedo: 0.65,
           note: "" },
];

/// Index into MOONS of the four whose phase is actually computed.
pub const GALILEAN: [usize; 4] = [3, 4, 5, 6];

/// Saturn's rings, in Saturn radii: inner edge of the D ring to just past
/// the F ring. The gaps live in the texture's alpha, not in the geometry.
pub const RING_INNER_R: f64 = 1.110;
pub const RING_OUTER_R: f64 = 2.350;

// --- the Galilean ephemeris -------------------------------------------------

/// Earth-Jupiter distance in AU, and each moon's (radius in Jupiter radii,
/// orbital longitude u in degrees from superior conjunction).
///
/// Transcribed from orrery.py's galilean_positions(). Meeus's low-accuracy
/// method: good to a couple of arcsec, which is what the Python's own JPL
/// check measures.
pub fn galilean_ru(jd_tt: f64) -> (f64, [(&'static str, f64, f64); 4]) {
    let d = jd_tt - J2000;
    let v = 172.74 + 0.00111588 * d;
    let m = 357.529 + 0.9856003 * d;
    let n = 20.020 + 0.0830853 * d + 0.329 * v.to_radians().sin();
    let jn = 66.115 + 0.9025179 * d - 0.329 * v.to_radians().sin();
    let a = 1.915 * m.to_radians().sin() + 0.020 * (2.0 * m).to_radians().sin();
    let b = 5.555 * n.to_radians().sin() + 0.168 * (2.0 * n).to_radians().sin();
    let k = jn + a - b;
    let big_r = 1.00014 - 0.01671 * m.to_radians().cos() - 0.00014 * (2.0 * m).to_radians().cos();
    let r = 5.20872 - 0.25208 * n.to_radians().cos() - 0.00611 * (2.0 * n).to_radians().cos();
    let dist = (r * r + big_r * big_r - 2.0 * r * big_r * k.to_radians().cos()).sqrt();
    let psi = (big_r / dist * k.to_radians().sin()).asin().to_degrees();

    // Light travel time to Jupiter: the moons are seen where they were.
    let t = d - dist / 173.0;
    let mut u1 = 163.8067 + 203.4058643 * t + psi - b;
    let mut u2 = 358.4108 + 101.2916334 * t + psi - b;
    let mut u3 = 5.7129 + 50.2345179 * t + psi - b;
    let mut u4 = 224.8151 + 21.4879801 * t + psi - b;
    let g = 331.18 + 50.310482 * t;
    let h = 87.45 + 21.569231 * t;
    u1 += 0.473 * (2.0 * (u1 - u2)).to_radians().sin();
    u2 += 1.065 * (2.0 * (u2 - u3)).to_radians().sin();
    u3 += 0.165 * g.to_radians().sin();
    u4 += 0.843 * h.to_radians().sin();
    let r1 = 5.9057 - 0.0244 * (2.0 * (u1 - u2)).to_radians().cos();
    let r2 = 9.3966 - 0.0882 * (2.0 * (u2 - u3)).to_radians().cos();
    let r3 = 14.9883 - 0.0216 * g.to_radians().cos();
    let r4 = 26.3627 - 0.1939 * h.to_radians().cos();

    (dist, [("Io", r1, u1), ("Europa", r2, u2), ("Ganymede", r3, u3), ("Callisto", r4, u4)])
}

/// The projected east-west offset in arcsec, positive east - orrery.py's
/// `offset_arcsec`, and the number its JPL check is against.
pub fn galilean_offset_arcsec(jd_tt: f64) -> [(&'static str, f64); 4] {
    let (dist, moons) = galilean_ru(jd_tt);
    let scale = JUPITER_POLAR_ARCSEC_AT_1AU / dist;
    let mut out = [("", 0.0); 4];
    for (i, (name, r, u)) in moons.iter().enumerate() {
        out[i] = (name, -r * u.to_radians().sin() * scale);
    }
    out
}

// --- small vector helpers ---------------------------------------------------
// Plain f64 arrays rather than Bevy's Vec3: the positions are computed in the
// same double precision the Python uses, and only converted to f32 for drawing.

fn unit(v: [f64; 3]) -> [f64; 3] {
    let n = (v[0] * v[0] + v[1] * v[1] + v[2] * v[2]).sqrt();
    [v[0] / n, v[1] / n, v[2] / n]
}

fn cross(a: [f64; 3], b: [f64; 3]) -> [f64; 3] {
    [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]
}

fn dot(a: [f64; 3], b: [f64; 3]) -> f64 {
    a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
}

/// A planet's spin axis in the ecliptic frame, under the same convention the
/// renderer tilts the planet with: the tilt is taken in the +x direction.
/// Using the planet's own axis rather than the ecliptic pole is what puts
/// Uranus's moons round its equator - which is to say nearly vertical.
pub fn spin_axis(planet: usize) -> [f64; 3] {
    let tilt = crate::kepler::SPIN[planet].1.to_radians();
    unit([tilt.sin(), 0.0, tilt.cos()])
}

/// The frame a moon system is built in, all unit vectors in the ecliptic:
/// `toward` points from the planet to superior conjunction (directly away
/// from Earth, projected into the orbit plane), `side` is the in-plane
/// perpendicular, and `east` is sky east - increasing ecliptic longitude.
pub struct Frame {
    pub toward: [f64; 3],
    pub side: [f64; 3],
    pub east: [f64; 3],
    /// +1 or -1, set so that the drawn position's east component comes out
    /// with the sign orrery.py gives it rather than mirrored.
    pub sign: f64,
}

pub fn frame(planet: usize, planet_pos: [f64; 3], earth_pos: [f64; 3]) -> Frame {
    let los = unit([planet_pos[0] - earth_pos[0],
                    planet_pos[1] - earth_pos[1],
                    planet_pos[2] - earth_pos[2]]);
    let n = spin_axis(planet);
    let away = [-los[0], -los[1], -los[2]];
    let k = dot(away, n);
    let toward = unit([away[0] - k * n[0], away[1] - k * n[1], away[2] - k * n[2]]);
    let side = unit(cross(n, toward));
    let east = unit(cross([0.0, 0.0, 1.0], los));
    let sign = if dot(side, east) > 0.0 { -1.0 } else { 1.0 };
    Frame { toward, side, east, sign }
}

/// Where a moon sits relative to its planet, in AU on the ecliptic frame,
/// given its orbital longitude from superior conjunction and its radius in
/// planet radii.
pub fn offset_au(f: &Frame, r_planet_radii: f64, u_deg: f64, planet_radius_km: f64) -> [f64; 3] {
    let (c, s) = (u_deg.to_radians().cos(), u_deg.to_radians().sin());
    let scale = r_planet_radii * planet_radius_km / AU_KM;
    [scale * (c * f.toward[0] + f.sign * s * f.side[0]),
     scale * (c * f.toward[1] + f.sign * s * f.side[1]),
     scale * (c * f.toward[2] + f.sign * s * f.side[2])]
}

/// Project a moon's offset back onto sky east, in arcsec. This is the whole
/// verification: if the 3D placement is right, this reproduces the number
/// orrery.py's galilean_positions() reports.
pub fn reproject_arcsec(f: &Frame, offset: [f64; 3], planet_radius_km: f64, dist_au: f64) -> f64 {
    let radii = dot(offset, f.east) * AU_KM / planet_radius_km;
    radii * JUPITER_POLAR_ARCSEC_AT_1AU / dist_au
}

/// A non-Galilean moon's orbital longitude. The RATE is real; the phase is
/// not, and is only spread out so the moons of one planet do not all line up
/// in a row. Anything that reads this must say so - see the module note.
pub fn arbitrary_u(m: usize, jd_tt: f64) -> f64 {
    let mn = &MOONS[m];
    // A stable per-moon offset from the name, so it does not change between
    // runs the way a random seed would.
    let seed: u32 = mn.name.bytes().map(|b| b as u32).sum();
    let phase0 = (seed % 360) as f64;
    phase0 + 360.0 * (jd_tt - J2000) / mn.period_days
}

/// Orbital longitude for any moon: computed for the Galileans, spread for
/// the rest. Returns (u in degrees, radius in planet radii, true_phase).
pub fn moon_u_r(m: usize, jd_tt: f64, gal: &(f64, [(&'static str, f64, f64); 4])) -> (f64, f64, bool) {
    let mn = &MOONS[m];
    if let Some(k) = GALILEAN.iter().position(|&g| g == m) {
        let (_, r, u) = gal.1[k];
        return (u, r, true);
    }
    let r = mn.orbit_km / BODIES[mn.planet].radius_km;
    (arbitrary_u(m, jd_tt), r, false)
}
