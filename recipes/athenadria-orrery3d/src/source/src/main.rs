//! orrery3d - the solar system, from Athenadria's own ephemeris.
//!
//! The positions come from src/kepler.rs, which is a transcription of
//! /usr/local/lib/athenadria/orrery.py and is proved identical to it by
//! `verify-kepler.py` (worst disagreement to date: 0.074 mm). Nothing here
//! invents any astronomy; it only draws what orrery already knew.
//!
//! TWO SCALES, AND WHY THERE HAS TO BE A LIE
//! -----------------------------------------
//! Distances are true: one astronomical unit is one world unit, so Neptune
//! really does sit 30 times further out than Earth.
//!
//! Sizes cannot be. Earth's radius is 4.3e-5 AU - at true scale every planet
//! is far smaller than one pixel and the screen is empty black. So the bodies
//! are drawn at the cube root of their real radius, scaled up: that keeps the
//! ORDER and a sense of the ratios (Jupiter is visibly the giant) while
//! keeping Mercury visible. Press T to see the honest version, once.
//!
//! MOONS
//! -----
//! Twenty-seven of them, and they are not all known to the same standard.
//! The four Galilean moons are computed and checked against JPL Horizons;
//! every other moon is drawn at its true orbital RATE and an arbitrary
//! phase, because orrery.py refuses to guess a phase it does not know and
//! this should not quietly do it instead. The panel says which is which for
//! whichever moon you are looking at. See src/moons.rs.
//!
//! TIME
//! ----
//! Dates are Julian throughout, in and out - the rest of Athenadria works
//! that way and there is no reason this should be the exception.

use bevy::input::mouse::{MouseMotion, MouseWheel};
use bevy::prelude::*;
use std::time::{SystemTime, UNIX_EPOCH};

mod kepler;
mod moons;
use kepler::{BODIES, axial_tilt_rad, heliocentric, orbit_path, period_days, spin_angle};
use moons::{MOONS, RING_INNER_R, RING_OUTER_R};

// --- scale ------------------------------------------------------------------
/// Visual radius = SIZE_K * (r_km / earth_r_km)^(1/3). Cube root because it
/// compresses a 60x range of real radii into a 4x range of drawn ones.
const SIZE_K: f32 = 0.030;
const SUN_SIZE: f32 = 0.085;
/// Moons get the same cube-root law as the planets, with a smaller constant
/// so they read as moons rather than as companions. Their DISTANCES are not
/// compressed at all - see src/moons.rs for why that costs nothing.
const SIZE_K_MOON: f32 = 0.010;
/// True-scale mode: AU per km, applied directly. Included so the exaggeration
/// is visible as a choice rather than hidden as a default.
const TRUE_SCALE: f32 = 1.0 / kepler::AU_KM as f32;

fn jd_now() -> f64 {
    let secs = SystemTime::now().duration_since(UNIX_EPOCH).unwrap().as_secs_f64();
    secs / 86400.0 + 2440587.5
}

#[derive(Resource)]
struct Sim {
    jd: f64,
    /// Simulated days per real second. Negative runs time backwards.
    rate: f64,
    paused: bool,
    /// Live mode: the clock is not simulated at all, it IS the system clock.
    /// The planets sit where they are at this moment, and creep as you watch.
    /// Touching any time control drops out of it.
    live: bool,
    true_size: bool,
    /// Moons are drawn for the planet you are following, and only then: at
    /// whole-system zoom they are far smaller than one pixel and all they do
    /// is smear the planet. M turns them off entirely.
    moons: bool,
    focus: Option<usize>,
    /// Set when the focus changes, so the camera swings round to the daylit
    /// face once rather than fighting the user's dragging afterwards.
    want_sunside: bool,
}

#[derive(Component)]
struct Body(usize);

/// Index into moons::MOONS.
#[derive(Component)]
struct MoonBody(usize);

/// Saturn's rings. One entity, carrying the tilt but not the spin: the ring
/// system is not attached to the planet's surface and must not turn with it.
#[derive(Component)]
struct Ring;

#[derive(Component)]
struct OrbitCam {
    /// Distance from the focus point, in AU.
    dist: f32,
    yaw: f32,
    pitch: f32,
}

#[derive(Component)]
struct HudTime;

#[derive(Component)]
struct HudBody;

#[derive(Component)]
struct HudKeys;

/// A name tag that follows its planet. These are UI text rather than text in
/// the scene: the label has to stay the same size and stay upright whatever
/// the camera does, which means projecting the planet's world position to the
/// screen each frame rather than placing anything in 3D.
#[derive(Component)]
struct Label(usize);

/// The same, for a moon. A separate component and a separate system rather
/// than one shared query: two queries writing Node in one system have to be
/// proved disjoint with Without<..> filters, and two systems need no proof.
#[derive(Component)]
struct MoonLabel(usize);

fn main() {
    App::new()
        .add_plugins(DefaultPlugins.set(AssetPlugin {
            file_path: "/usr/local/share/orrery3d".into(),
            ..default()
        }).set(WindowPlugin {
            primary_window: Some(Window {
                title: "orrery3d".into(),
                resolution: bevy::window::WindowResolution::new(1600.0, 1000.0)
                    .with_scale_factor_override(1.0),
                ..default()
            }),
            ..default()
        }))
        .insert_resource(ClearColor(Color::srgb(0.004, 0.006, 0.016)))
        .insert_resource(AmbientLight {
            // Deliberately higher than physical. Real interplanetary space
            // has almost no fill light, so an unlit hemisphere renders pure
            // black - true, and unusable when the camera is behind a planet.
            color: Color::srgb(0.72, 0.76, 0.92),
            brightness: 52.0,
            ..default()
        })
        .insert_resource(Sim {
            jd: jd_now(),
            rate: 1.0,
            paused: false,
            live: true,
            true_size: false,
            moons: true,
            focus: None,
            want_sunside: false,
        })
        .add_systems(Startup, setup)
        .add_systems(
            Update,
            // Explicit order: time, then input, then the camera that reacts
            // to it, then everything that reads the resulting positions.
            (advance_time, controls, place_bodies, place_moons, place_rings, camera,
             draw_orbits, draw_moon_orbits, draw_spin, hud, labels, moon_labels).chain(),
        )
        .run();
}

/// Colours chosen from what the planets actually look like through a
/// telescope, not from a palette: Mars rust, Venus cloud-white, Uranus and
/// Neptune the methane blues, Jupiter's belts, Saturn's paler gold.
fn colour(i: usize) -> Color {
    match i {
        0 => Color::srgb(0.62, 0.58, 0.54), // Mercury, bare rock
        1 => Color::srgb(0.95, 0.90, 0.75), // Venus, cloud deck
        2 => Color::srgb(0.32, 0.52, 0.78), // Earth
        3 => Color::srgb(0.78, 0.38, 0.24), // Mars
        4 => Color::srgb(0.80, 0.70, 0.56), // Jupiter
        5 => Color::srgb(0.86, 0.79, 0.60), // Saturn
        6 => Color::srgb(0.68, 0.88, 0.90), // Uranus, pale methane cyan
        7 => Color::srgb(0.30, 0.48, 0.82), // Neptune, deeper blue
        _ => Color::srgb(0.72, 0.66, 0.60), // Pluto
    }
}

/// A moon's colour, straight off its measured albedo.
///
/// No textures for the moons: there are 27 of them, and inventing 27 surfaces
/// would be 27 more fictions to keep. The albedo in the table is a real
/// number, so it does the work instead - Enceladus comes out the brightest
/// thing in the system and Proteus darker than asphalt, which is the truth.
///
/// Some albedos in the table exceed 1. That is not an error: geometric albedo
/// compares a body to a flat diffuse disc, and a backscattering icy surface
/// beats one. Hence the divide by 1.4 rather than by 1.
///
/// The range is compressed into 0.34-0.86 because a 0.096 albedo rendered
/// literally is a black dot against black space.
fn moon_colour(albedo: f64) -> Color {
    let v = (0.34 + 0.52 * (albedo.clamp(0.0, 1.4) / 1.4).sqrt()) as f32;
    Color::srgb(v, v * 0.975, v * 0.93)
}

/// A planet's drawn radius BEFORE the visibility floor.
///
/// Moon orbits are measured against this and not against the floored value.
/// The floor exists to keep a distant planet findable at a wide zoom; letting
/// it inflate the moon system with it would fling the moons an absurd
/// distance out whenever you zoomed away.
fn planet_radius_drawn(i: usize, true_size: bool) -> f32 {
    if true_size {
        TRUE_SCALE * BODIES[i].radius_km as f32
    } else {
        SIZE_K * (BODIES[i].radius_km / 6378.1).powf(1.0 / 3.0) as f32
    }
}

/// How much to stretch a true offset in AU to match the drawn planet.
/// Exactly 1.0 in true-size mode, which is why the moons need no second
/// branch there: the law is already the honest one.
fn moon_stretch(i: usize, true_size: bool) -> f32 {
    planet_radius_drawn(i, true_size) / (BODIES[i].radius_km / kepler::AU_KM) as f32
}

fn setup(
    mut commands: Commands,
    assets: Res<AssetServer>,
    mut meshes: ResMut<Assets<Mesh>>,
    mut materials: ResMut<Assets<StandardMaterial>>,
) {
    // The Sun: emissive so it reads as the light source rather than a lit ball.
    commands.spawn((
        // A UV sphere, not an icosphere: an equirectangular map needs the
        // longitude/latitude parameterisation to land correctly, and an
        // icosphere has no such thing.
        Mesh3d(meshes.add(Sphere::new(SUN_SIZE).mesh().uv(48, 28))),
        MeshMaterial3d(materials.add(StandardMaterial {
            base_color_texture: Some(assets.load("textures/sun.png")),
            emissive: LinearRgba::new(5.0, 3.6, 1.4, 1.0),
            emissive_texture: Some(assets.load("textures/sun.png")),
            unlit: true,
            ..default()
        })),
        Transform::IDENTITY,
    ));

    // Light at the Sun's position, reaching past Pluto.
    commands.spawn((
        PointLight {
            // Tuned so the inner system is correctly exposed: illuminance at
            // 1 AU works out around 5000 lux, which is where Earth's texture
            // reads properly instead of clipping to white.
            //
            // Sunlight falls off as 1/r^2 over a 100x range here, so nothing
            // can expose Mercury and Neptune at once. The outer planets are
            // left genuinely dim and the ambient term carries them - which is
            // also the truth: Neptune really does get 1/900th of our light.
            intensity: 6.0e4,
            range: 400.0,
            shadows_enabled: false,
            ..default()
        },
        Transform::IDENTITY,
    ));

    for (i, b) in BODIES.iter().enumerate() {
        let r = SIZE_K * (b.radius_km / 6378.1).powf(1.0 / 3.0) as f32;
        commands.spawn((
            Mesh3d(meshes.add(Sphere::new(1.0).mesh().uv(40, 24))),
            MeshMaterial3d(materials.add(StandardMaterial {
                base_color_texture: Some(assets.load(
                    format!("textures/{}.png", b.name.to_lowercase()))),
                // White, so the texture supplies the colour unaltered. Any
                // tint here multiplies the map and bleaches it.
                base_color: Color::WHITE,
                perceptual_roughness: 0.92,
                ..default()
            })),
            Transform::from_scale(Vec3::splat(r)),
            Body(i),
        ));
    }

    for (i, m) in MOONS.iter().enumerate() {
        commands.spawn((
            Mesh3d(meshes.add(Sphere::new(1.0).mesh().uv(20, 12))),
            MeshMaterial3d(materials.add(StandardMaterial {
                base_color: moon_colour(m.albedo),
                perceptual_roughness: 0.95,
                ..default()
            })),
            Transform::from_scale(Vec3::splat(0.001)),
            Visibility::Hidden,
            MoonBody(i),
        ));
    }

    // Saturn's rings: a flat annulus, with every gap in the texture's alpha
    // rather than in the geometry. Uranus has rings too, standing nearly
    // upright with the planet, and Jupiter and Neptune have faint ones - none
    // of them are visible in a small telescope and none are drawn here.
    //
    // rings.png is a RADIAL STRIP, not a picture of the disc: this mesh maps
    // u across the radius and v around the circle, so the strip is read from
    // the inner edge at u=0 to the outer edge at u=1 and is constant along v.
    // See the note at the top of make_rings.py - a disc texture here comes
    // out smeared around the ring, with the Cassini Division as a spoke.
    commands.spawn((
        Mesh3d(meshes.add(
            Annulus::new(RING_INNER_R as f32, RING_OUTER_R as f32).mesh().resolution(160),
        )),
        MeshMaterial3d(materials.add(StandardMaterial {
            base_color_texture: Some(assets.load("textures/rings.png")),
            base_color: Color::WHITE,
            alpha_mode: AlphaMode::Blend,
            // A disc with no thickness. Without these two the underside is
            // culled and the rings disappear whenever the camera drops below
            // the ring plane, which is most of the time.
            cull_mode: None,
            double_sided: true,
            perceptual_roughness: 0.85,
            ..default()
        })),
        Transform::IDENTITY,
        Ring,
    ));

    for (i, m) in MOONS.iter().enumerate() {
        commands.spawn((
            Text::new(m.name),
            TextFont { font_size: 10.5, ..default() },
            TextColor(moon_colour(m.albedo).with_alpha(0.80)),
            Node { position_type: PositionType::Absolute, ..default() },
            Visibility::Hidden,
            MoonLabel(i),
        ));
    }

    for (i, b) in BODIES.iter().enumerate() {
        commands.spawn((
            Text::new(b.name),
            TextFont { font_size: 12.0, ..default() },
            TextColor(colour(i).with_alpha(0.85)),
            Node {
                position_type: PositionType::Absolute,
                ..default()
            },
            Label(i),
        ));
    }

    commands.spawn((
        Camera3d::default(),
        Transform::from_xyz(0.0, 26.0, 46.0).looking_at(Vec3::ZERO, Vec3::Y),
        OrbitCam { dist: 52.0, yaw: 0.0, pitch: 0.52 },
    ));

    // One panel, top left: the clock above, the selected body below. Giving
    // it a background and a border separates it from the scene instead of
    // leaving white text floating over whatever happens to be behind it.
    commands
        .spawn((
            Node {
                position_type: PositionType::Absolute,
                top: Val::Px(16.0),
                left: Val::Px(16.0),
                flex_direction: FlexDirection::Column,
                row_gap: Val::Px(9.0),
                padding: UiRect::axes(Val::Px(16.0), Val::Px(13.0)),
                border: UiRect::all(Val::Px(1.0)),
                min_width: Val::Px(214.0),
                ..default()
            },
            BackgroundColor(Color::srgba(0.016, 0.022, 0.045, 0.80)),
            BorderColor(Color::srgba(0.45, 0.55, 0.78, 0.22)),
            BorderRadius::all(Val::Px(7.0)),
        ))
        .with_children(|p| {
            p.spawn((
                Text::new(""),
                TextFont { font_size: 13.0, ..default() },
                TextColor(Color::srgb(0.58, 0.66, 0.84)),
                HudTime,
            ));
            p.spawn((
                Text::new(""),
                TextFont { font_size: 14.0, ..default() },
                TextColor(Color::srgb(0.88, 0.91, 0.97)),
                HudBody,
            ));
        });

    // Controls sit apart and dim, at the bottom. They are reference material,
    // not something to read every time you look at the screen.
    commands.spawn((
        Text::new("drag look    scroll zoom    1-9 follow    0 whole system\n\
                   space pause    , . speed    r reverse    n live    t true sizes\n\
                   m moons (shown for the planet you follow)    h hide    esc quit"),
        TextFont { font_size: 11.5, ..default() },
        TextColor(Color::srgba(0.52, 0.58, 0.72, 0.62)),
        Node {
            position_type: PositionType::Absolute,
            bottom: Val::Px(14.0),
            left: Val::Px(18.0),
            ..default()
        },
        HudKeys,
    ));
}

fn advance_time(mut sim: ResMut<Sim>, time: Res<Time>) {
    if sim.live {
        // Not an accumulation: reading the clock each frame means no drift
        // however long it is left running.
        sim.jd = jd_now();
    } else if !sim.paused {
        sim.jd += sim.rate * time.delta_secs_f64();
    }
}

/// Ecliptic coordinates are z-up; Bevy is y-up. Mapping (x, y, z) to
/// (x, z, -y) puts the ecliptic plane flat on screen with north up.
fn to_bevy(x: f64, y: f64, z: f64) -> Vec3 {
    Vec3::new(x as f32, z as f32, -y as f32)
}

fn place_bodies(
    sim: Res<Sim>,
    cam: Query<&OrbitCam>,
    mut q: Query<(&Body, &mut Transform)>,
) {
    let dist = cam.single().map(|c| c.dist).unwrap_or(50.0);
    // ~6 px tall in a 1000 px window at Bevy's default 45 deg vertical FOV.
    let floor = 0.0025 * dist;
    for (b, mut t) in q.iter_mut() {
        let e = &BODIES[b.0];
        if let Some(s) = heliocentric(e, sim.jd) {
            t.translation = to_bevy(s.x, s.y, s.z);
        }
        let r = if sim.true_size {
            // No floor here on purpose: the whole point of true scale is to
            // show that the planets really do vanish.
            TRUE_SCALE * e.radius_km as f32
        } else {
            (SIZE_K * (e.radius_km / 6378.1).powf(1.0 / 3.0) as f32).max(floor)
        };
        t.scale = Vec3::splat(r);

        // Tilt first, then spin about the body's own (tilted) axis. Doing it
        // the other way round would spin the planet about the ecliptic pole
        // and the tilt would be cosmetic.
        t.rotation = Quat::from_rotation_z(axial_tilt_rad(b.0) as f32)
            * Quat::from_rotation_y(spin_angle(b.0, sim.jd) as f32);
    }
}

fn draw_orbits(sim: Res<Sim>, mut gizmos: Gizmos) {
    for (i, b) in BODIES.iter().enumerate() {
        let c = colour(i).to_linear();
        // Dim the paths so the planets stay the brightest thing on screen.
        let faint = Color::srgba(c.red, c.green, c.blue, 0.30);
        let pts: Vec<Vec3> = orbit_path(b, sim.jd, 180)
            .into_iter()
            .map(|p| to_bevy(p[0], p[1], p[2]))
            .collect();
        gizmos.linestrip(pts, faint);
    }
}

fn controls(
    keys: Res<ButtonInput<KeyCode>>,
    mut sim: ResMut<Sim>,
    mut exit: EventWriter<AppExit>,
) {
    if keys.just_pressed(KeyCode::Escape) {
        exit.write(AppExit::Success);
    }
    if keys.just_pressed(KeyCode::Space) {
        sim.paused = !sim.paused;
        sim.live = false;
    }
    if keys.just_pressed(KeyCode::KeyT) {
        sim.true_size = !sim.true_size;
    }
    if keys.just_pressed(KeyCode::KeyM) {
        sim.moons = !sim.moons;
    }
    // N snaps back to the present AND re-enters live mode: "now" meaning a
    // single instant you then drift away from is much less useful than "now"
    // meaning now, continuously.
    if keys.just_pressed(KeyCode::KeyN) {
        sim.jd = jd_now();
        sim.live = true;
        sim.paused = false;
    }
    if keys.just_pressed(KeyCode::KeyR) {
        sim.rate = -sim.rate;
        sim.live = false;
    }
    // Time rate moves by factors, not steps: the useful range runs from
    // hours to centuries per second.
    if keys.just_pressed(KeyCode::Period) {
        sim.rate *= 2.0;
        sim.live = false;
    }
    if keys.just_pressed(KeyCode::Comma) {
        sim.rate /= 2.0;
        sim.live = false;
    }
    if keys.just_pressed(KeyCode::Digit0) {
        sim.focus = None;
    }
    for (k, i) in [
        (KeyCode::Digit1, 0), (KeyCode::Digit2, 1), (KeyCode::Digit3, 2),
        (KeyCode::Digit4, 3), (KeyCode::Digit5, 4), (KeyCode::Digit6, 5),
        (KeyCode::Digit7, 6), (KeyCode::Digit8, 7), (KeyCode::Digit9, 8),
    ] {
        if keys.just_pressed(k) {
            sim.focus = Some(i);
            sim.want_sunside = true;
        }
    }
}

fn camera(
    mut sim: ResMut<Sim>,
    mouse: Res<ButtonInput<MouseButton>>,
    mut motion: EventReader<MouseMotion>,
    mut wheel: EventReader<MouseWheel>,
    mut q: Query<(&mut OrbitCam, &mut Transform)>,
) {
    let Ok((mut cam, mut t)) = q.single_mut() else { return };

    if mouse.pressed(MouseButton::Left) {
        for m in motion.read() {
            cam.yaw -= m.delta.x * 0.006;
            cam.pitch = (cam.pitch + m.delta.y * 0.006).clamp(-1.52, 1.52);
        }
    } else {
        motion.clear();
    }

    for w in wheel.read() {
        // Multiplicative zoom: the same flick covers the inner system and the
        // outer one, which a linear step cannot.
        cam.dist = (cam.dist * (1.0 - w.y * 0.12)).clamp(0.05, 400.0);
    }

    if sim.want_sunside {
        sim.want_sunside = false;
        if let Some(i) = sim.focus {
            if let Some(st) = heliocentric(&BODIES[i], sim.jd) {
                let p = to_bevy(st.x, st.y, st.z);
                // Stand between the Sun and the planet: yaw to face along the
                // planet's sunward direction.
                cam.yaw = (-p.x).atan2(-p.z);
                cam.pitch = 0.32;
                // Frame it: far enough out to hold the moon system, since
                // that is now the reason to follow a planet at all. Jupiter
                // comes out at 33 radii, which puts all four Galileans on
                // screen at once. Clamped at 36 so Nereid, 222 radii out on
                // a wildly elliptical orbit, does not decide the zoom for
                // the whole of Neptune.
                let r = planet_radius_drawn(i, sim.true_size);
                let outer = MOONS.iter()
                    .filter(|m| m.planet == i)
                    .map(|m| m.orbit_km / BODIES[i].radius_km)
                    .fold(0.0f64, f64::max) as f32;
                let radii = (outer * 1.25).clamp(14.0, 36.0);
                cam.dist = (r * radii).max(0.02);
            }
        }
    }

    // The camera orbits whatever is focused, so following Mercury does not
    // mean chasing it across the screen.
    let centre = match sim.focus {
        Some(i) => heliocentric(&BODIES[i], sim.jd)
            .map(|s| to_bevy(s.x, s.y, s.z))
            .unwrap_or(Vec3::ZERO),
        None => Vec3::ZERO,
    };

    let o = Vec3::new(
        cam.dist * cam.pitch.cos() * cam.yaw.sin(),
        cam.dist * cam.pitch.sin(),
        cam.dist * cam.pitch.cos() * cam.yaw.cos(),
    );
    t.translation = centre + o;
    t.look_at(centre, Vec3::Y);
}

fn hud(
    sim: Res<Sim>,
    keys: Res<ButtonInput<KeyCode>>,
    mut time_q: Query<&mut Text, (With<HudTime>, Without<HudBody>, Without<HudKeys>)>,
    mut body_q: Query<&mut Text, (With<HudBody>, Without<HudTime>, Without<HudKeys>)>,
    mut keys_q: Query<(&mut Visibility, &mut Text), (With<HudKeys>, Without<HudTime>, Without<HudBody>)>,
) {
    if let Ok(mut t) = time_q.single_mut() {
        let clock = if sim.live {
            "live - real time".to_string()
        } else if sim.paused {
            "paused".to_string()
        } else {
            let r = sim.rate.abs();
            let unit = if r >= 365.25 {
                format!("{:.4} years/s", r / 365.25)
            } else if r >= 1.0 {
                format!("{:.4} days/s", r)
            } else {
                format!("{:.4} hours/s", r * 24.0)
            };
            let unit = unit.trim_end_matches('0').trim_end_matches('.').to_string();
            if sim.rate < 0.0 { format!("-{unit}") } else { unit }
        };
        // Six decimals of a day is a tenth of a second: in live mode the
        // clock visibly runs (four decimals changed once every 8.6 s).
        *t = Text::new(format!("JD {:.6}    {}", sim.jd, clock));
    }

    if let Ok(mut t) = body_q.single_mut() {
        *t = Text::new(match sim.focus {
            None => "the whole system".to_string(),
            Some(i) => {
                let b = &BODIES[i];
                match heliocentric(b, sim.jd) {
                    None => format!("{}\n  (no solution)", b.name),
                    Some(st) => {
                        let per = period_days(b, sim.jd);
                        let (spin_h, tilt) = kepler::SPIN[i];
                        // Vis-viva: speed is set by where it is in the orbit,
                        // not by the orbit's size alone.
                        let v = (kepler::GM_SUN_KM3_S2
                            * (2.0 / (st.r * kepler::AU_KM) - 1.0 / (st.a * kepler::AU_KM)))
                            .sqrt();
                        // Every span in days, hours, minutes and seconds, the
                        // same way for every planet.
                        let back = if spin_h < 0.0 { "  retrograde" } else { "" };
                        let turn = format!("{}{}", kepler::dhms(spin_h / 24.0), back);
                        let day = kepler::dhms(kepler::solar_day_days(i, per));
                        let yr = format!("{}  ({:.2} of ours)",
                                         kepler::dhms(per), per / 365.256363004);
                        format!(
                            "{}\n\
                             \n  {:.4} AU from the Sun\
                             \n  {:.1} km across\
                             \n  moving {:.2} km/s\
                             \n\
                             \n  year      {}\
                             \n  day       {}  (sunrise to sunrise)\
                             \n  one turn  {}\
                             \n  tilt      {:.1} deg\
                             \n  a {:.4}   e {:.4}\
                             {}",
                            b.name, st.r, b.radius_km * 2.0,
                            v, yr, day, turn, tilt, st.a, st.e, moon_lines(i, sim.jd)
                        )
                    }
                }
            }
        });
    }

    if let Ok((mut vis, _)) = keys_q.single_mut() {
        if keys.just_pressed(KeyCode::KeyH) {
            *vis = if *vis == Visibility::Hidden { Visibility::Inherited } else { Visibility::Hidden };
        }
    }
}

/// Put each name tag just above its planet on screen.
///
/// Runs after `camera`, so it projects using the camera's position for THIS
/// frame; doing it before would leave every label a frame behind and visibly
/// lagging during a drag. A body behind the camera, or off the viewport,
/// gets its tag hidden rather than clamped to an edge, which would otherwise
/// pile every outer planet into one corner.
fn labels(
    sim: Res<Sim>,
    cam: Query<(&Camera, &GlobalTransform)>,
    mut tags: Query<(&Label, &mut Node, &mut Visibility)>,
) {
    let Ok((camera, cam_tf)) = cam.single() else { return };

    // Project everything first, then decide what to show. Zoomed out, the
    // inner four sit within a few pixels of each other and their names
    // overprint into nonsense, so a label is dropped when it would collide
    // with one already placed.
    //
    // Priority is outermost first. That is the opposite of what size would
    // suggest, but it is what keeps the picture readable: the outer planets
    // are the ones with room around them, and dropping Mercury at a wide zoom
    // costs nothing because you cannot see Mercury at a wide zoom either.
    let mut shots: Vec<(usize, Vec2, f32)> = Vec::new();
    for (tag, _, _) in tags.iter() {
        let b = &BODIES[tag.0];
        if let Some(st) = heliocentric(b, sim.jd) {
            let world = to_bevy(st.x, st.y, st.z);
            if let Ok(p) = camera.world_to_viewport(cam_tf, world) {
                shots.push((tag.0, p, b.name.len() as f32 * 6.8));
            }
        }
    }
    shots.sort_by(|a, b| b.0.cmp(&a.0));

    let mut placed: Vec<(Vec2, f32)> = Vec::new();
    let mut shown: Vec<usize> = Vec::new();
    for (i, p, w) in &shots {
        let clear = placed.iter().all(|(q, qw)| {
            (p.x - q.x).abs() > (w + qw) * 0.5 + 4.0 || (p.y - q.y).abs() > 14.0
        });
        if clear {
            placed.push((*p, *w));
            shown.push(*i);
        }
    }

    for (tag, mut node, mut vis) in tags.iter_mut() {
        match shots.iter().find(|(i, _, _)| *i == tag.0) {
            Some((_, p, w)) if shown.contains(&tag.0) => {
                *vis = Visibility::Inherited;
                node.left = Val::Px(p.x - w * 0.5);
                node.top = Val::Px(p.y - 20.0);
            }
            _ => *vis = Visibility::Hidden,
        }
    }
}


/// Draw each planet's rotation axis and one meridian.
///
/// A sphere of one flat colour looks exactly the same spinning as it does
/// still, so the rotation has to be shown rather than merely performed. The
/// axis also makes the tilts legible at a glance - Uranus lying on its side
/// is the whole point of that number, and you cannot see it any other way
/// without texturing the planets.
///
/// Skipped in true-size mode, where the bodies are sub-pixel and the lines
/// would be all you could see.
fn draw_spin(
    sim: Res<Sim>,
    cam: Query<&OrbitCam>,
    q: Query<(&Body, &Transform)>,
    mut gizmos: Gizmos,
) {
    if sim.true_size {
        return;
    }
    let dist = cam.single().map(|c| c.dist).unwrap_or(50.0);
    // Only worth drawing when a planet is big enough on screen to read.
    for (b, t) in q.iter() {
        let r = t.scale.x;
        if r / dist < 0.004 {
            continue;
        }
        let axis = t.rotation * Vec3::Y;
        let c = colour(b.0).to_linear();

        // The axis, poking out both poles.
        gizmos.line(
            t.translation - axis * r * 1.8,
            t.translation + axis * r * 1.8,
            Color::srgba(c.red, c.green, c.blue, 0.75),
        );

        // The meridian line that used to be here is gone: with a real surface
        // the rotation is visible on its own, and the line only hid it.
    }
}


/// The moons of a planet, for the panel.
///
/// How far out in planet radii, how long a lap takes, and - the line that
/// matters - whether the place it is drawn in is real. The four Galileans get
/// their measured side of Jupiter and their offset in arcsec, the figure a
/// telescope would show. Everyone else is marked `rate only`, because that is
/// all that is known: orrery.py will not guess a phase, and neither will this.
fn moon_lines(planet: usize, jd: f64) -> String {
    let list: Vec<usize> = (0..MOONS.len()).filter(|&k| MOONS[k].planet == planet).collect();
    if list.is_empty() {
        return "\n\n  no moons".to_string();
    }
    let gal = moons::galilean_ru(jd);
    let off = moons::galilean_offset_arcsec(jd);
    let mut out = String::from("\n\n  moons");
    for k in list {
        let m = &MOONS[k];
        let (_u, r, real) = moons::moon_u_r(k, jd, &gal);
        let per = if m.period_days.abs() < 1.0 {
            format!("{:.1}h", m.period_days.abs() * 24.0)
        } else {
            format!("{:.2}d", m.period_days.abs())
        };
        let back = if m.period_days < 0.0 { " retro" } else { "" };
        let where_ = match moons::GALILEAN.iter().position(|&g| g == k) {
            Some(j) if real => {
                let a = off[j].1;
                format!("{:4.0}\" {}", a.abs(), if a > 0.0 { "E" } else { "W" })
            }
            _ => "rate only".to_string(),
        };
        out.push_str(&format!("\n   {:<9} {:5.1}r {:>6}{}  {}",
                              m.name, r, per, back, where_));
    }
    out
}

/// Put every moon where it belongs, and hide the ones that are not being
/// looked at.
///
/// The Galileans come from the same (r, u) the Python computes and the JPL
/// check covers; the rest get their true rate and a spread-out phase. Both go
/// through moons::offset_au, so the body and its drawn orbit cannot disagree
/// about which plane they are in.
fn place_moons(
    sim: Res<Sim>,
    cam: Query<&OrbitCam>,
    mut q: Query<(&MoonBody, &mut Transform, &mut Visibility)>,
) {
    let dist = cam.single().map(|c| c.dist).unwrap_or(50.0);
    // ~3 px in a 1000 px window: smaller than the planets' floor, so a moon
    // never swells to look like one.
    let floor = 0.0012 * dist;
    let gal = moons::galilean_ru(sim.jd);
    let Some(earth) = heliocentric(&BODIES[2], sim.jd) else { return };

    for (mb, mut t, mut vis) in q.iter_mut() {
        let m = &MOONS[mb.0];
        if !sim.moons || sim.focus != Some(m.planet) {
            *vis = Visibility::Hidden;
            continue;
        }
        let Some(p) = heliocentric(&BODIES[m.planet], sim.jd) else {
            *vis = Visibility::Hidden;
            continue;
        };
        let f = moons::frame(m.planet, [p.x, p.y, p.z], [earth.x, earth.y, earth.z]);
        let (u, r_radii, _real) = moons::moon_u_r(mb.0, sim.jd, &gal);
        let rel = moons::offset_au(&f, r_radii, u, BODIES[m.planet].radius_km);
        let k = moon_stretch(m.planet, sim.true_size);

        *vis = Visibility::Inherited;
        t.translation = to_bevy(p.x, p.y, p.z) + to_bevy(rel[0], rel[1], rel[2]) * k;
        let rad_km = m.diameter_km * 0.5;
        t.scale = Vec3::splat(if sim.true_size {
            TRUE_SCALE * rad_km as f32
        } else {
            (SIZE_K_MOON * (rad_km / 6378.1).powf(1.0 / 3.0) as f32).max(floor)
        });
    }
}

/// Saturn's rings: at the planet, in the planet's equatorial plane, and NOT
/// turning with it. The rings are in orbit, not painted on the surface, so
/// taking the spin would be wrong by a factor of about 1500.
///
/// Drawn whatever is focused, unlike the moons. At a wide zoom the rings are
/// what makes Saturn identifiable at a glance, which is the whole reason to
/// have them.
fn place_rings(
    sim: Res<Sim>,
    cam: Query<&OrbitCam>,
    mut q: Query<&mut Transform, With<Ring>>,
) {
    let Ok(mut t) = q.single_mut() else { return };
    let sat = 5usize;
    let Some(s) = heliocentric(&BODIES[sat], sim.jd) else { return };
    t.translation = to_bevy(s.x, s.y, s.z);
    // The rings take the planet's VISIBILITY FLOOR as well as its radius,
    // which the moon orbits deliberately do not. The floor swells a distant
    // planet to a few pixels so it stays findable; without the same
    // treatment the sphere would grow straight through its own rings and
    // swallow them at any wide zoom, which is exactly where they are the
    // thing that identifies Saturn.
    let dist = cam.single().map(|c| c.dist).unwrap_or(50.0);
    let r = if sim.true_size {
        planet_radius_drawn(sat, true)
    } else {
        planet_radius_drawn(sat, false).max(0.0025 * dist)
    };
    t.scale = Vec3::splat(r);
    // An Annulus meshes in the XY plane, so stand it up into XZ first and
    // then apply the same tilt the planet gets.
    t.rotation = Quat::from_rotation_z(axial_tilt_rad(sat) as f32)
        * Quat::from_rotation_x(-std::f32::consts::FRAC_PI_2);
}

/// The focused planet's moon orbits, as closed loops.
///
/// Built from moons::offset_au over a full turn of u rather than from a
/// circle primitive, so the path is guaranteed to lie in exactly the plane
/// the moons are placed in. Two derivations of the same plane is two things
/// that can drift apart.
fn draw_moon_orbits(sim: Res<Sim>, mut gizmos: Gizmos) {
    if !sim.moons {
        return;
    }
    let Some(i) = sim.focus else { return };
    let Some(p) = heliocentric(&BODIES[i], sim.jd) else { return };
    let Some(earth) = heliocentric(&BODIES[2], sim.jd) else { return };
    let f = moons::frame(i, [p.x, p.y, p.z], [earth.x, earth.y, earth.z]);
    let centre = to_bevy(p.x, p.y, p.z);
    let k = moon_stretch(i, sim.true_size);
    let gal = moons::galilean_ru(sim.jd);

    for m in 0..MOONS.len() {
        if MOONS[m].planet != i {
            continue;
        }
        let (_u, r_radii, real) = moons::moon_u_r(m, sim.jd, &gal);
        // A measured orbit is drawn a little brighter than a guessed phase:
        // the LINE is true in both cases, but only one of them has a moon
        // standing in a known place on it.
        let a = if real { 0.22 } else { 0.11 };
        let pts: Vec<Vec3> = (0..=96)
            .map(|step| {
                let u = step as f64 / 96.0 * 360.0;
                let rel = moons::offset_au(&f, r_radii, u, BODIES[i].radius_km);
                centre + to_bevy(rel[0], rel[1], rel[2]) * k
            })
            .collect();
        gizmos.linestrip(pts, Color::srgba(0.58, 0.66, 0.84, a));
    }
}

/// Moon name tags.
///
/// A separate system from `labels` on purpose: two queries writing Node in
/// one system have to be proved disjoint with Without<..> filters, and two
/// systems need no proof at all. Collision is resolved among the moons only -
/// they are only ever shown zoomed in on one planet, where nothing else is
/// near enough to overprint.
fn moon_labels(
    cam: Query<(&Camera, &GlobalTransform)>,
    bodies: Query<(&MoonBody, &Transform, &Visibility)>,
    mut tags: Query<(&MoonLabel, &mut Node, &mut Visibility), Without<MoonBody>>,
) {
    let Ok((camera, cam_tf)) = cam.single() else { return };

    let mut shots: Vec<(usize, Vec2, f32)> = Vec::new();
    for (mb, t, vis) in bodies.iter() {
        if *vis == Visibility::Hidden {
            continue;
        }
        if let Ok(p) = camera.world_to_viewport(cam_tf, t.translation) {
            shots.push((mb.0, p, MOONS[mb.0].name.len() as f32 * 6.0));
        }
    }
    // Widest orbit first: the outer moons have the room, and losing an inner
    // label costs least because the inner moons are the crowded ones.
    shots.sort_by(|a, b| MOONS[b.0].orbit_km.total_cmp(&MOONS[a.0].orbit_km));

    let mut placed: Vec<(Vec2, f32)> = Vec::new();
    let mut shown: Vec<usize> = Vec::new();
    for (i, p, w) in &shots {
        let clear = placed.iter().all(|(q, qw)| {
            (p.x - q.x).abs() > (w + qw) * 0.5 + 4.0 || (p.y - q.y).abs() > 12.0
        });
        if clear {
            placed.push((*p, *w));
            shown.push(*i);
        }
    }

    for (tag, mut node, mut vis) in tags.iter_mut() {
        match shots.iter().find(|(i, _, _)| *i == tag.0) {
            Some((_, p, w)) if shown.contains(&tag.0) => {
                *vis = Visibility::Inherited;
                node.left = Val::Px(p.x - w * 0.5);
                node.top = Val::Px(p.y - 17.0);
            }
            _ => *vis = Visibility::Hidden,
        }
    }
}
