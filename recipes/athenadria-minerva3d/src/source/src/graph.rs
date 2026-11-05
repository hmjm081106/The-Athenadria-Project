//! Read Minerva's linkage graph and lay it out in three dimensions.
//!
//! The data is read straight from /var/lib/minerva/db rather than by shelling
//! out to minerva: the files are plain TSV, and reading them directly means
//! the viewer has no dependency on the package manager being runnable.
//!
//!     deps:  provides <soname>
//!            needs    <soname>  <package>
//!
//! Every edge is therefore MEASURED - taken from the ELF headers of installed
//! files - not declared in a recipe. A package appears here linked to another
//! because the dynamic loader really will go looking for it.

use std::collections::{HashMap, HashSet};
use std::fs;
use std::path::Path;

pub const DB: &str = "/var/lib/minerva/db";

pub struct Node {
    pub name: String,
    pub version: String,
    pub summary: String,
    pub provides: usize,
    /// The actual sonames this package provides, e.g. libfmt.so.11. `provides`
    /// is just this list's length, kept separately for the common quick read.
    pub provides_names: Vec<String>,
    pub files: usize,
    /// How many packages link THIS one: how load-bearing it is.
    pub indeg: usize,
    /// How many it reaches for itself.
    pub outdeg: usize,
    pub pos: [f32; 3],
}

pub struct Edge {
    pub from: usize,
    pub to: usize,
    /// How many distinct sonames carry this relationship. Linking through a
    /// dozen libraries is a heavier tie than linking through one.
    pub weight: usize,
    /// The sonames that carry it: exactly which shared libraries `from` loads
    /// out of `to`. `weight` is this list's length.
    pub sonames: Vec<String>,
}

pub struct Graph {
    pub nodes: Vec<Node>,
    pub edges: Vec<Edge>,
    /// Per node, the nodes it links TO (its direct dependencies). Following
    /// this to exhaustion is a package's whole dependency tree.
    pub fwd: Vec<Vec<usize>>,
    /// Per node, the nodes that link it (its direct dependents). Following
    /// this to exhaustion is everything a change to the package would reach -
    /// its rebuild impact.
    pub rev: Vec<Vec<usize>>,
    /// (from, to) -> index into `edges`, so a specific relationship can be
    /// looked up without scanning the edge list.
    pub edge_at: HashMap<(usize, usize), usize>,
}

impl Graph {
    /// The shared libraries `from` loads out of `to`, if it links it at all.
    pub fn edge_sonames(&self, from: usize, to: usize) -> Option<&[String]> {
        self.edge_at.get(&(from, to)).map(|&i| self.edges[i].sonames.as_slice())
    }

    /// Every node reachable from `start` along `fwd` (dependency tree) or
    /// `rev` (rebuild impact), the start included. Plain breadth-first over
    /// the measured edges; 344 nodes make it instant.
    pub fn closure(&self, start: usize, reverse: bool) -> std::collections::HashSet<usize> {
        let adj = if reverse { &self.rev } else { &self.fwd };
        let mut seen = HashSet::new();
        seen.insert(start);
        let mut stack = vec![start];
        while let Some(x) = stack.pop() {
            for &y in &adj[x] {
                if seen.insert(y) {
                    stack.push(y);
                }
            }
        }
        seen
    }
}

fn read_meta(dir: &Path) -> (String, String) {
    let mut version = String::new();
    let mut summary = String::new();
    if let Ok(s) = fs::read_to_string(dir.join("meta")) {
        for line in s.lines() {
            if let Some((k, v)) = line.split_once('=') {
                match k.trim() {
                    "version" => version = v.trim().to_string(),
                    "summary" => summary = v.trim().trim_matches('"').to_string(),
                    _ => {}
                }
            }
        }
    }
    (version, summary)
}

pub fn load() -> Graph {
    let mut names: Vec<String> = Vec::new();
    if let Ok(rd) = fs::read_dir(DB) {
        for e in rd.flatten() {
            if e.path().is_dir() {
                names.push(e.file_name().to_string_lossy().to_string());
            }
        }
    }
    names.sort();
    let index: HashMap<&str, usize> =
        names.iter().enumerate().map(|(i, n)| (n.as_str(), i)).collect();

    let mut provide_names: Vec<Vec<String>> = vec![Vec::new(); names.len()];
    let mut files = vec![0usize; names.len()];
    let mut pairs: HashMap<(usize, usize), Vec<String>> = HashMap::new();

    for (i, name) in names.iter().enumerate() {
        let dir = Path::new(DB).join(name);

        if let Ok(s) = fs::read_to_string(dir.join("files")) {
            files[i] = s.lines().count();
        }

        let Ok(deps) = fs::read_to_string(dir.join("deps")) else { continue };
        for line in deps.lines() {
            let mut f = line.split('\t');
            match (f.next(), f.next(), f.next()) {
                (Some("provides"), Some(so), _) => provide_names[i].push(so.to_string()),
                (Some("needs"), Some(so), Some(target)) if !target.is_empty() => {
                    if let Some(&j) = index.get(target) {
                        if j != i {
                            pairs.entry((i, j)).or_default().push(so.to_string());
                        }
                    }
                }
                _ => {}
            }
        }
    }

    let mut indeg = vec![0usize; names.len()];
    let mut outdeg = vec![0usize; names.len()];
    for (&(a, b), _) in pairs.iter() {
        outdeg[a] += 1;
        indeg[b] += 1;
    }

    let mut nodes: Vec<Node> = names
        .iter()
        .enumerate()
        .map(|(i, n)| {
            let (version, summary) = read_meta(&Path::new(DB).join(n));
            Node {
                name: n.clone(),
                version,
                summary,
                provides: provide_names[i].len(),
                provides_names: provide_names[i].clone(),
                files: files[i],
                indeg: indeg[i],
                outdeg: outdeg[i],
                pos: [0.0; 3],
            }
        })
        .collect();

    let edges: Vec<Edge> = pairs
        .into_iter()
        .map(|((a, b), sonames)| Edge { from: a, to: b, weight: sonames.len(), sonames })
        .collect();

    // adjacency for the reachability queries: fwd follows "needs", rev follows
    // "needed by". Built once here so the viewer never walks the edge list.
    let mut fwd = vec![Vec::new(); nodes.len()];
    let mut rev = vec![Vec::new(); nodes.len()];
    let mut edge_at = HashMap::new();
    for (i, e) in edges.iter().enumerate() {
        fwd[e.from].push(e.to);
        rev[e.to].push(e.from);
        edge_at.insert((e.from, e.to), i);
    }

    layout(&mut nodes, &edges);
    Graph { nodes, edges, fwd, rev, edge_at }
}

/// Fruchterman-Reingold in 3D.
///
/// Every node pushes every other away; every edge pulls its two ends
/// together; the whole thing cools over time so it settles instead of
/// oscillating. The result is not meaningful in its axes - there is no "up" -
/// but distance is: things that link each other end up near each other, and
/// the heavily-linked core ends up in the middle because everything is
/// pulling on it at once.
///
/// 251 nodes is small enough that the naive O(n^2) repulsion is fine; it runs
/// in well under a second and avoids needing a spatial index.
fn layout(nodes: &mut [Node], edges: &[Edge]) {
    let n = nodes.len();
    if n == 0 {
        return;
    }

    // deterministic start: a Fibonacci sphere, so the same system always
    // produces the same picture and it is not scrambled run to run
    let golden = std::f32::consts::PI * (3.0 - 5f32.sqrt());
    for (i, node) in nodes.iter_mut().enumerate() {
        let t = i as f32 / n as f32;
        let y = 1.0 - t * 2.0;
        let r = (1.0 - y * y).max(0.0).sqrt();
        let th = golden * i as f32;
        node.pos = [th.cos() * r * 50.0, y * 50.0, th.sin() * r * 50.0];
    }

    // Wider spacing so a focused package stands clear of the cluster rather
    // than being buried in it (was 60).
    let area = 100.0f32;
    let k = area / (n as f32).cbrt();
    let mut temp = area * 0.12;
    let iterations = 320;

    let mut disp = vec![[0.0f32; 3]; n];

    for _ in 0..iterations {
        for d in disp.iter_mut() {
            *d = [0.0; 3];
        }

        // repulsion, every pair
        for i in 0..n {
            for j in (i + 1)..n {
                let d = [
                    nodes[i].pos[0] - nodes[j].pos[0],
                    nodes[i].pos[1] - nodes[j].pos[1],
                    nodes[i].pos[2] - nodes[j].pos[2],
                ];
                let dist2 = d[0] * d[0] + d[1] * d[1] + d[2] * d[2];
                let dist = dist2.sqrt().max(0.05);
                let f = k * k / dist;
                for a in 0..3 {
                    let u = d[a] / dist * f;
                    disp[i][a] += u;
                    disp[j][a] -= u;
                }
            }
        }

        // attraction along edges, scaled by how many sonames carry the tie
        for e in edges {
            let d = [
                nodes[e.from].pos[0] - nodes[e.to].pos[0],
                nodes[e.from].pos[1] - nodes[e.to].pos[1],
                nodes[e.from].pos[2] - nodes[e.to].pos[2],
            ];
            let dist = (d[0] * d[0] + d[1] * d[1] + d[2] * d[2]).sqrt().max(0.05);
            let w = 1.0 + (e.weight as f32).ln();
            let f = dist * dist / k * w;
            for a in 0..3 {
                let u = d[a] / dist * f;
                disp[e.from][a] -= u;
                disp[e.to][a] += u;
            }
        }

        for i in 0..n {
            let m = (disp[i][0] * disp[i][0] + disp[i][1] * disp[i][1] + disp[i][2] * disp[i][2])
                .sqrt()
                .max(1e-6);
            let step = m.min(temp);
            for a in 0..3 {
                nodes[i].pos[a] += disp[i][a] / m * step;
            }
        }
        temp *= 0.985;
    }

    // centre it on the origin so the camera has something to orbit
    let mut c = [0.0f32; 3];
    for node in nodes.iter() {
        for a in 0..3 {
            c[a] += node.pos[a];
        }
    }
    for a in 0..3 {
        c[a] /= n as f32;
    }
    for node in nodes.iter_mut() {
        for a in 0..3 {
            node.pos[a] -= c[a];
        }
    }
}

/// What kind of thing a package is, judged by its linkage alone.
#[derive(PartialEq, Clone, Copy)]
pub enum Role {
    /// Linked by a great many things: the floor the system stands on.
    Core,
    /// Linked by several, links few: a library.
    Library,
    /// Links others, nothing links it: an application or tool.
    Leaf,
    /// Connected to nothing either way.
    Orphan,
}

pub fn role(n: &Node) -> Role {
    if n.indeg == 0 && n.outdeg == 0 {
        Role::Orphan
    } else if n.indeg >= 12 {
        Role::Core
    } else if n.indeg > 0 {
        Role::Library
    } else {
        Role::Leaf
    }
}

pub fn unique_roles(nodes: &[Node]) -> HashSet<usize> {
    nodes.iter().enumerate().filter(|(_, n)| role(n) == Role::Core).map(|(i, _)| i).collect()
}
