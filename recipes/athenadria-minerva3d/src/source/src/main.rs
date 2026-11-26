//! minerva3d - Athenadria's own dependency graph, in three dimensions.
//!
//! Every edge here was measured from the ELF headers of installed files by
//! Minerva, not declared in a recipe. So this is not a picture of what the
//! system is supposed to link - it is a picture of what the dynamic loader
//! will actually go looking for.
//!
//! WHAT YOU ARE LOOKING AT
//! -----------------------
//! The axes mean nothing; there is no up. Only DISTANCE means something:
//! packages that link each other are pulled together, everything pushes
//! everything else apart, and the result settles into the shape the system
//! actually has. The heavily-linked core ends up in the middle because the
//! whole graph is pulling on it at once.
//!
//! Colour is role, judged purely by linkage:
//!   gold       core      - linked by twelve or more packages
//!   lapis      library   - linked by some, links few
//!   turquoise  leaf      - links others, nothing links it: apps and tools
//!   dim        orphan    - connected to nothing either way
//!
//! Size is in-degree: how many packages would break if it went away.

use bevy::input::mouse::{MouseMotion, MouseWheel};
use bevy::prelude::*;
use std::collections::HashSet;

mod graph;
use graph::{load, role, Graph, Role};

// Gold and lapis, the same palette as the rest of the rice.
const C_BG: Color = Color::srgb(0.016, 0.028, 0.062);
const C_CORE: Color = Color::srgb(0.831, 0.686, 0.216);
const C_LIB: Color = Color::srgb(0.255, 0.420, 0.639);
const C_LEAF: Color = Color::srgb(0.165, 0.675, 0.722);
const C_ORPHAN: Color = Color::srgb(0.420, 0.447, 0.522);
const C_TEXT: Color = Color::srgb(0.929, 0.878, 0.784);
const C_DIM: Color = Color::srgb(0.561, 0.627, 0.737);
const C_BREAK: Color = Color::srgb(0.851, 0.251, 0.212); // packages that would break
const C_GONE: Color = Color::srgb(0.420, 0.129, 0.125);  // the package being removed

#[derive(Resource)]
struct Gr(Graph);

/// Which reachability question the pinned package is answering right now.
#[derive(Default, Clone, Copy, PartialEq, Eq)]
enum Focus {
    /// Just the pinned package and its direct ties (the original behaviour).
    #[default]
    None,
    /// The pinned package and everything it transitively NEEDS.
    Tree,
    /// The pinned package and everything that would be rebuilt if it changed.
    Impact,
    /// Simulate removing the pinned package: it, and the packages that link it
    /// directly and would break - what `minerva remove` refuses over.
    Remove,
}

#[derive(Resource, Default)]
struct Sel {
    /// Node under the cursor, if any.
    hover: Option<usize>,
    /// Node clicked, which stays selected and highlights its ties.
    picked: Option<usize>,
    /// Hide everything not touching the picked node.
    isolate: bool,
    show_edges: bool,
    show_labels: bool,
    /// Dependency-tree / rebuild-impact mode for the pinned package.
    focus: Focus,
    /// The set lit up by the current focus: the pinned node plus its whole
    /// transitive tree. Recomputed only when `picked` or `focus` changes.
    lit: HashSet<usize>,
}

#[derive(Component)]
struct NodeId(usize);

#[derive(Component)]
struct OrbitCam {
    dist: f32,
    yaw: f32,
    pitch: f32,
}

#[derive(Component)]
struct InfoText;

#[derive(Component)]
struct HintText;

/// One of a fixed pool of floating name tags, reassigned each frame to
/// whichever packages are worth labelling. A pool is used rather than one
/// label per package because 251 pieces of UI text cost more than they are
/// worth when at most a couple of dozen can be read at once.
#[derive(Component)]
struct Tag(usize);

const TAG_POOL: usize = 44;

fn colour(r: Role) -> Color {
    match r {
        Role::Core => C_CORE,
        Role::Library => C_LIB,
        Role::Leaf => C_LEAF,
        Role::Orphan => C_ORPHAN,
    }
}

/// Radius from in-degree. Logarithmic: athenadria-base is linked by 227
/// packages and the median library by two, and a linear scale would make
/// everything except the core invisible.
fn radius(indeg: usize) -> f32 {
    0.30 + (indeg as f32 + 1.0).ln() * 0.34
}

/// A tidy, truncated list of shared-library names for the info panel, two
/// spaces in, one per line, with a "+N more" tail when there are too many.
fn soname_list(sos: &[String], max: usize) -> String {
    let mut s: String = sos.iter().take(max).map(|n| format!("  {n}\n")).collect();
    if sos.len() > max {
        s.push_str(&format!("  +{} more", sos.len() - max));
    } else {
        s.pop(); // trailing newline
    }
    s
}

/// When launched with MINERVA3D_FOCUS=<package>, open already pinned on that
/// package with its dependency tree lit -- the exact state a click produces,
/// so the viewer can be told which package to show. Leaena uses this to ask
/// the question and show the answer in one gesture. An unknown name is ignored
/// (the whole graph opens), which keeps the launcher honest and harmless.
fn focus_from_env(gr: Res<Gr>, mut sel: ResMut<Sel>) {
    let Ok(target) = std::env::var("MINERVA3D_FOCUS") else { return };
    if let Some(i) = gr.0.nodes.iter().position(|n| n.name == target) {
        sel.picked = Some(i);
        sel.focus = Focus::Tree;   // "everything it NEEDS" = what it depends on
    }
}

fn main() {
    let g = load();
    println!(
        "minerva3d: {} packages, {} linkage edges, from {}",
        g.nodes.len(),
        g.edges.len(),
        g.source
    );

    App::new()
        .add_plugins(DefaultPlugins.set(WindowPlugin {
            primary_window: Some(Window {
                title: "minerva3d".into(),
                resolution: bevy::window::WindowResolution::new(1600.0, 1000.0)
                    .with_scale_factor_override(1.0),
                ..default()
            }),
            ..default()
        }))
        .insert_resource(ClearColor(C_BG))
        .insert_resource(AmbientLight {
            color: Color::WHITE,
            brightness: 260.0,
            ..default()
        })
        .insert_resource(Gr(g))
        .insert_resource(Sel {
            show_edges: true,
            show_labels: true,
            ..default()
        })
        .add_systems(Startup, (setup, focus_from_env))
        .add_systems(
            Update,
            (controls, camera, pick, recompute, shade, draw_edges, info, labels).chain(),
        )
        .run();
}

fn setup(
    mut commands: Commands,
    gr: Res<Gr>,
    mut meshes: ResMut<Assets<Mesh>>,
    mut materials: ResMut<Assets<StandardMaterial>>,
) {
    let sphere = meshes.add(Sphere::new(1.0).mesh().ico(2).unwrap());

    for (i, n) in gr.0.nodes.iter().enumerate() {
        let c = colour(role(n));
        commands.spawn((
            Mesh3d(sphere.clone()),
            MeshMaterial3d(materials.add(StandardMaterial {
                base_color: c,
                emissive: LinearRgba::from(c) * 0.22,
                perceptual_roughness: 0.65,
                ..default()
            })),
            Transform::from_translation(Vec3::from(n.pos))
                .with_scale(Vec3::splat(radius(n.indeg))),
            NodeId(i),
        ));
    }

    commands.spawn((
        PointLight {
            intensity: 3.0e6,
            range: 500.0,
            shadows_enabled: false,
            ..default()
        },
        Transform::from_xyz(40.0, 60.0, 40.0),
    ));

    commands.spawn((
        Camera3d::default(),
        Transform::from_xyz(0.0, 30.0, 90.0).looking_at(Vec3::ZERO, Vec3::Y),
        OrbitCam { dist: 150.0, yaw: 0.0, pitch: 0.35 },
    ));

    commands
        .spawn((
            Node {
                position_type: PositionType::Absolute,
                top: Val::Px(16.0),
                left: Val::Px(16.0),
                flex_direction: FlexDirection::Column,
                row_gap: Val::Px(8.0),
                padding: UiRect::axes(Val::Px(16.0), Val::Px(13.0)),
                border: UiRect::all(Val::Px(1.0)),
                min_width: Val::Px(260.0),
                ..default()
            },
            BackgroundColor(Color::srgba(0.016, 0.028, 0.062, 0.86)),
            BorderColor(Color::srgba(0.831, 0.686, 0.216, 0.30)),
            BorderRadius::all(Val::Px(7.0)),
        ))
        .with_children(|p| {
            p.spawn((
                Text::new(""),
                TextFont { font_size: 14.0, ..default() },
                TextColor(C_TEXT),
                InfoText,
            ));
        });

    for k in 0..TAG_POOL {
        commands.spawn((
            Text::new(""),
            TextFont { font_size: 11.5, ..default() },
            TextColor(C_TEXT),
            Node { position_type: PositionType::Absolute, ..default() },
            Visibility::Hidden,
            Tag(k),
        ));
    }

    commands.spawn((
        Text::new(
            "drag look   scroll zoom   hover a package   click to pin it\n\
             d dependency tree   r rebuild impact   x simulate remove   e edges   l labels   i isolate   esc quit",
        ),
        TextFont { font_size: 11.5, ..default() },
        TextColor(C_DIM),
        Node {
            position_type: PositionType::Absolute,
            bottom: Val::Px(14.0),
            left: Val::Px(18.0),
            ..default()
        },
        HintText,
    ));
}

fn controls(
    keys: Res<ButtonInput<KeyCode>>,
    mut sel: ResMut<Sel>,
    mut exit: EventWriter<AppExit>,
) {
    if keys.just_pressed(KeyCode::Escape) {
        exit.write(AppExit::Success);
    }
    if keys.just_pressed(KeyCode::KeyE) {
        sel.show_edges = !sel.show_edges;
    }
    if keys.just_pressed(KeyCode::KeyL) {
        sel.show_labels = !sel.show_labels;
    }
    if keys.just_pressed(KeyCode::KeyI) {
        sel.isolate = !sel.isolate;
    }
    // d and r toggle the two reachability views; pressing the active one again,
    // or the other, switches cleanly. They take effect once a package is pinned.
    if keys.just_pressed(KeyCode::KeyD) {
        sel.focus = if sel.focus == Focus::Tree { Focus::None } else { Focus::Tree };
    }
    if keys.just_pressed(KeyCode::KeyR) {
        sel.focus = if sel.focus == Focus::Impact { Focus::None } else { Focus::Impact };
    }
    if keys.just_pressed(KeyCode::KeyX) {
        sel.focus = if sel.focus == Focus::Remove { Focus::None } else { Focus::Remove };
    }
}

/// Fill `sel.lit` with the pinned package's transitive tree, in whichever
/// direction `focus` asks for. Guarded so the breadth-first walk runs only
/// when the pin or the mode actually changes, not every frame.
fn recompute(gr: Res<Gr>, mut sel: ResMut<Sel>, mut last: Local<Option<(Option<usize>, Focus)>>) {
    let key = (sel.picked, sel.focus);
    if *last == Some(key) {
        return;
    }
    *last = Some(key);
    sel.lit.clear();
    if let (Some(p), f) = key {
        match f {
            Focus::Tree => sel.lit = gr.0.closure(p, false),
            Focus::Impact => sel.lit = gr.0.closure(p, true),
            Focus::Remove => {
                // removal breaks exactly the packages that link it DIRECTLY;
                // the transitive ones keep their own files and only fail later
                // if their direct dependency is removed too. Plus the package
                // itself, which is the one going away.
                sel.lit.insert(p);
                sel.lit.extend(gr.0.rev[p].iter().copied());
            }
            Focus::None => {}
        }
    }
}

/// Brighten the packages in the focused tree and dim the rest, so the subgraph
/// stands out of the whole. Only rewrites materials when the focus changes.
fn shade(
    gr: Res<Gr>,
    sel: Res<Sel>,
    mut mats: ResMut<Assets<StandardMaterial>>,
    q: Query<(&NodeId, &MeshMaterial3d<StandardMaterial>)>,
    mut last: Local<Option<(Option<usize>, Focus)>>,
) {
    let key = (sel.picked, sel.focus);
    if *last == Some(key) {
        return;
    }
    *last = Some(key);
    let active = sel.focus != Focus::None && sel.picked.is_some();

    let removing = sel.focus == Focus::Remove;
    for (id, mh) in q.iter() {
        let Some(m) = mats.get_mut(&mh.0) else { continue };
        let base = colour(role(&gr.0.nodes[id.0]));
        if !active {
            // back to normal
            m.base_color = base;
            m.emissive = LinearRgba::from(base) * 0.22;
        } else if sel.picked == Some(id.0) {
            // the pinned package: gold normally, dark red when being removed
            let (c, glow, strength) = if removing {
                (C_GONE, C_BREAK, 0.35)
            } else {
                (C_CORE, C_CORE, 1.0)
            };
            m.base_color = c;
            m.emissive = LinearRgba::from(glow) * strength;
        } else if sel.lit.contains(&id.0) {
            // in the set: its own colour lit up, or red if it would break
            let c = if removing { C_BREAK } else { base };
            m.base_color = c;
            m.emissive = LinearRgba::from(c) * 0.85;
        } else {
            // outside the set: sink it into the background
            m.base_color = base.mix(&C_BG, 0.82);
            m.emissive = LinearRgba::BLACK;
        }
    }
}

fn camera(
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
        cam.dist = (cam.dist * (1.0 - w.y * 0.12)).clamp(3.0, 400.0);
    }

    t.translation = Vec3::new(
        cam.dist * cam.pitch.cos() * cam.yaw.sin(),
        cam.dist * cam.pitch.sin(),
        cam.dist * cam.pitch.cos() * cam.yaw.cos(),
    );
    t.look_at(Vec3::ZERO, Vec3::Y);
}

/// Hover and click, by projecting every node to the screen and taking the
/// nearest within its drawn radius. With 251 nodes a screen-space search is
/// far simpler than a raycast and quite fast enough.
fn pick(
    gr: Res<Gr>,
    mouse: Res<ButtonInput<MouseButton>>,
    windows: Query<&Window>,
    cam: Query<(&Camera, &GlobalTransform)>,
    mut sel: ResMut<Sel>,
) {
    let Ok(win) = windows.single() else { return };
    let Some(cursor) = win.cursor_position() else { return };
    let Ok((camera, cam_tf)) = cam.single() else { return };

    let mut best: Option<(usize, f32)> = None;
    for (i, n) in gr.0.nodes.iter().enumerate() {
        let world = Vec3::from(n.pos);
        let Ok(p) = camera.world_to_viewport(cam_tf, world) else { continue };
        let d = p.distance(cursor);
        // generous: a small node is only a few pixels across
        let reach = 14.0_f32.max(radius(n.indeg) * 9.0);
        if d < reach && best.map_or(true, |(_, bd)| d < bd) {
            best = Some((i, d));
        }
    }

    sel.hover = best.map(|(i, _)| i);
    if mouse.just_pressed(MouseButton::Right) {
        sel.picked = None;
        sel.isolate = false;
        sel.focus = Focus::None;
    }
    if mouse.just_pressed(MouseButton::Left) {
        if let Some(i) = sel.hover {
            sel.picked = Some(i);
        }
    }
}

fn draw_edges(gr: Res<Gr>, sel: Res<Sel>, mut gizmos: Gizmos) {
    if !sel.show_edges {
        return;
    }

    // In a focus view, draw the tree's own edges (both ends lit) in the colour
    // of what they point at, and fade everything else almost to nothing.
    if sel.focus != Focus::None && sel.picked.is_some() {
        for e in gr.0.edges.iter() {
            let inset = sel.lit.contains(&e.from) && sel.lit.contains(&e.to);
            if sel.isolate && !inset {
                continue;
            }
            let a = Vec3::from(gr.0.nodes[e.from].pos);
            let b = Vec3::from(gr.0.nodes[e.to].pos);
            let c = if inset && sel.focus == Focus::Remove {
                C_BREAK.with_alpha(0.9)
            } else if inset {
                colour(role(&gr.0.nodes[e.to])).with_alpha(0.85)
            } else {
                Color::srgba(0.30, 0.38, 0.52, 0.03)
            };
            gizmos.line(a, b, c);
        }
        return;
    }

    let focus = sel.picked.or(sel.hover);

    for e in gr.0.edges.iter() {
        let touches = focus.map_or(false, |f| e.from == f || e.to == f);
        if sel.isolate && sel.picked.is_some() && !touches {
            continue;
        }
        let a = Vec3::from(gr.0.nodes[e.from].pos);
        let b = Vec3::from(gr.0.nodes[e.to].pos);
        let c = if touches {
            // an edge in focus is drawn in the colour of what it points AT,
            // so a package's dependencies read as the kind of thing they are
            let r = role(&gr.0.nodes[e.to]);
            colour(r).with_alpha(0.95)
        } else if focus.is_some() {
            Color::srgba(0.35, 0.42, 0.56, 0.05)
        } else {
            Color::srgba(0.35, 0.45, 0.62, 0.11)
        };
        gizmos.line(a, b, c);
    }
}

fn info(gr: Res<Gr>, sel: Res<Sel>, mut q: Query<&mut Text, With<InfoText>>) {
    let Ok(mut text) = q.single_mut() else { return };

    let n = gr.0.nodes.len();
    let e = gr.0.edges.len();

    // a pinned package with a neighbour under the cursor: name the exact shared
    // libraries that tie them, and which way the dependency actually runs.
    if let (Some(p), Some(h)) = (sel.picked, sel.hover) {
        if p != h {
            let link = gr
                .0
                .edge_sonames(p, h)
                .map(|s| (p, h, s))
                .or_else(|| gr.0.edge_sonames(h, p).map(|s| (h, p, s)));
            if let Some((dep, prov, sos)) = link {
                if sos.is_empty() {
                    // a link minerva.db records but Minerva has not measured
                    *text = Text::new(format!(
                        "{}\n   needs\n  {}\n\n  (recorded in minerva.db;\n  no library detail)",
                        gr.0.nodes[dep].name, gr.0.nodes[prov].name,
                    ));
                    return;
                }
                *text = Text::new(format!(
                    "{}\n   needs\n  {}\n\n  through {} shared librar{}:\n{}",
                    gr.0.nodes[dep].name,
                    gr.0.nodes[prov].name,
                    sos.len(),
                    if sos.len() == 1 { "y" } else { "ies" },
                    soname_list(sos, 12),
                ));
                return;
            }
        }
    }

    let which = sel.picked.or(sel.hover);
    let body = match which {
        None => {
            let cores = gr.0.nodes.iter().filter(|x| role(x) == Role::Core).count();
            let orph = gr.0.nodes.iter().filter(|x| role(x) == Role::Orphan).count();
            format!(
                "Athenadria\n\n\
                 {n} packages\n\
                 {e} linkage edges\n\
                 from {}\n\n\
                 {cores} core    {orph} orphaned\n\n\
                 gold core   lapis library\n\
                 teal leaf   grey orphan",
                gr.0.source
            )
        }
        Some(i) => {
            let x = &gr.0.nodes[i];
            let r = match role(x) {
                Role::Core => "core",
                Role::Library => "library",
                Role::Leaf => "leaf",
                Role::Orphan => "orphan",
            };
            let pinned = if sel.picked == Some(i) { "  [pinned]" } else { "" };
            let mut s = format!("{}{}\n", x.name, pinned);
            if !x.version.is_empty() {
                s.push_str(&format!("  {}\n", x.version));
            }
            if !x.summary.is_empty() {
                let sum: String = x.summary.chars().take(46).collect();
                s.push_str(&format!("  {sum}\n"));
            }
            s.push_str(&format!(
                "\n  {r}\n\n  \
                 linked BY   {}\n  \
                 links TO    {}\n  \
                 provides    {} sonames\n  \
                 files       {}",
                x.indeg, x.outdeg, x.provides, x.files
            ));
            if !x.provides_names.is_empty() {
                s.push_str("\n\n  shared libraries:\n");
                s.push_str(&soname_list(&x.provides_names, 8));
            }
            if x.indeg > 0 {
                s.push_str(&format!(
                    "\n\n  {} package(s) would\n  break without it",
                    x.indeg
                ));
            }
            // the deep counts, when a reachability view is on
            let deep = sel.lit.len().saturating_sub(1);
            match sel.focus {
                Focus::Tree => s.push_str(&format!(
                    "\n\n  [d] DEPENDENCY TREE\n  needs {deep} packages\n  all the way down"
                )),
                Focus::Impact => s.push_str(&format!(
                    "\n\n  [r] REBUILD IMPACT\n  {deep} packages reach it\n  change it, rebuild them"
                )),
                Focus::Remove => {
                    s.push_str(&format!(
                        "\n\n  [x] SIMULATE REMOVE\n  removes {} file(s)",
                        x.files
                    ));
                    let brk = &gr.0.rev[i];
                    if brk.is_empty() {
                        s.push_str("\n  nothing links it -\n  safe to remove");
                    } else {
                        s.push_str(&format!("\n  {} package(s) break:\n", brk.len()));
                        let mut names: Vec<&str> =
                            brk.iter().map(|&d| gr.0.nodes[d].name.as_str()).collect();
                        names.sort_unstable();
                        for name in names.iter().take(8) {
                            s.push_str(&format!("  {name}\n"));
                        }
                        if names.len() > 8 {
                            s.push_str(&format!("  +{} more", names.len() - 8));
                        } else {
                            s.pop();
                        }
                    }
                }
                Focus::None => {}
            }
            s
        }
    };
    *text = Text::new(body);
}

/// Label the biggest things, plus whatever is under the cursor.
///
/// Labelling all 251 at once is unreadable at any zoom, so candidates are
/// ranked by how large they appear ON SCREEN - which folds together both
/// in-degree and nearness to the camera, so flying toward a cluster reveals
/// its names rather than keeping whatever was biggest overall. A greedy pass
/// then drops any tag that would overprint one already placed.
///
/// The hovered and pinned packages are always labelled, whatever their size,
/// and jump the queue so they are never the ones dropped.
fn labels(
    gr: Res<Gr>,
    sel: Res<Sel>,
    cam: Query<(&Camera, &GlobalTransform)>,
    mut tags: Query<(&Tag, &mut Node, &mut Visibility, &mut Text, &mut TextColor)>,
) {
    let mut slots: Vec<(usize, Vec2, Color)> = Vec::new();

    if sel.show_labels {
        if let Ok((camera, cam_tf)) = cam.single() {
            let eye = cam_tf.translation();

            let mut cand: Vec<(usize, Vec2, f32)> = Vec::new();
            for (i, n) in gr.0.nodes.iter().enumerate() {
                let world = Vec3::from(n.pos);
                let Ok(p) = camera.world_to_viewport(cam_tf, world) else { continue };
                // apparent size: radius over distance
                let apparent = radius(n.indeg) / eye.distance(world).max(0.001);
                cand.push((i, p, apparent));
            }

            // forced entries first, then by apparent size
            let forced: Vec<usize> = sel.picked.into_iter().chain(sel.hover).collect();
            cand.sort_by(|a, b| {
                let fa = forced.contains(&a.0);
                let fb = forced.contains(&b.0);
                fb.cmp(&fa).then(b.2.total_cmp(&a.2))
            });

            let mut placed: Vec<(Vec2, f32)> = Vec::new();
            for (i, p, apparent) in cand {
                if slots.len() >= TAG_POOL {
                    break;
                }
                let forced_here = forced.contains(&i);
                // below this it is a speck and its name is noise
                if !forced_here && apparent < 0.0055 {
                    continue;
                }
                let w = gr.0.nodes[i].name.len() as f32 * 6.2;
                let clear = placed.iter().all(|(q, qw)| {
                    (p.x - q.x).abs() > (w + qw) * 0.5 + 5.0 || (p.y - q.y).abs() > 13.0
                });
                if clear || forced_here {
                    placed.push((p, w));
                    let c = if forced_here {
                        C_CORE
                    } else {
                        colour(role(&gr.0.nodes[i])).mix(&C_TEXT, 0.55)
                    };
                    slots.push((i, p, c));
                }
            }
        }
    }

    for (tag, mut node, mut vis, mut text, mut colr) in tags.iter_mut() {
        match slots.get(tag.0) {
            Some((i, p, c)) => {
                let n = &gr.0.nodes[*i];
                *vis = Visibility::Inherited;
                node.left = Val::Px(p.x - n.name.len() as f32 * 3.1);
                node.top = Val::Px(p.y - 10.0 - radius(n.indeg) * 7.0);
                *text = Text::new(n.name.clone());
                *colr = TextColor(*c);
            }
            None => *vis = Visibility::Hidden,
        }
    }
}
