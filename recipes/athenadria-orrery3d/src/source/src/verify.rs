//! Print what the Rust believes, so it can be diffed against orrery.py.
//!
//! The Python carries the self-tests and the JPL Horizons checks; this binary
//! exists so the Rust transcription can be proved identical rather than
//! assumed so. Run `verify-kepler.py` to do the comparison.
//!
//! Three sections, each one TSV line per row, tagged in the first field:
//!
//!   POS   body, jd, x, y, z            - heliocentric AU, at full precision
//!   TBL   moon, planet, diameter, orbit, period, albedo
//!                                      - the moon table, to catch a typo in
//!                                        27 rows of hand-copied data
//!   GAL   moon, jd, offset, reproj, x, y, z
//!                                      - the Galilean offset in arcsec, the
//!                                        same figure recovered from the 3D
//!                                        position, and that position

mod kepler;
mod moons;

fn main() {
    // Epochs chosen to stretch the model rather than flatter it: a century
    // either side of J2000, plus today, plus deliberately awkward fractions.
    let epochs: Vec<f64> = vec![
        2415020.5,   // 1900-01-01, the early edge of the linear fit
        2451545.0,   // J2000 exactly
        2461315.5,   // near today
        2488070.5,   // 2100, the late edge
        2451545.123456,
        2470000.654321,
        // the six frozen JPL Horizons points orrery.py checks the Galileans
        // against, so the 3D placement can be held to the same standard
        2461313.5, 2461317.5, 2461445.5, 2461447.5, 2461449.5,
    ];

    for jd in &epochs {
        for b in kepler::BODIES.iter() {
            match kepler::heliocentric(b, *jd) {
                Some(s) => println!("POS\t{}\t{:.9}\t{:.12}\t{:.12}\t{:.12}",
                                    b.name, jd, s.x, s.y, s.z),
                None => println!("POS\t{}\t{:.9}\tNOCONVERGE", b.name, jd),
            }
        }
    }

    for m in moons::MOONS.iter() {
        println!("TBL\t{}\t{}\t{:.6}\t{:.6}\t{:.6}\t{:.6}",
                 m.name, kepler::BODIES[m.planet].name, m.diameter_km,
                 m.orbit_km, m.period_days, m.albedo);
    }

    let jup = 4usize;
    let jup_r = kepler::BODIES[jup].radius_km;
    for jd in &epochs {
        let gal = moons::galilean_ru(*jd);
        let off = moons::galilean_offset_arcsec(*jd);
        let (Some(jp), Some(ep)) = (kepler::heliocentric(&kepler::BODIES[jup], *jd),
                                    kepler::heliocentric(&kepler::BODIES[2], *jd))
        else {
            println!("GAL\t-\t{:.9}\tNOCONVERGE", jd);
            continue;
        };
        let f = moons::frame(jup, [jp.x, jp.y, jp.z], [ep.x, ep.y, ep.z]);
        for (k, (name, r, u)) in gal.1.iter().enumerate() {
            let rel = moons::offset_au(&f, *r, *u, jup_r);
            let reproj = moons::reproject_arcsec(&f, rel, jup_r, gal.0);
            println!("GAL\t{}\t{:.9}\t{:.9}\t{:.9}\t{:.12}\t{:.12}\t{:.12}",
                     name, jd, off[k].1, reproj,
                     jp.x + rel[0], jp.y + rel[1], jp.z + rel[2]);
        }
    }
}
