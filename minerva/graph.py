# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
"""Questions only a measured dependency graph can answer.

Minerva records what each package actually links against, read out of the ELF
headers, rather than what a recipe claimed. That turns a few questions from
guesswork into lookups:

  why      - which package really pulls in this soname, and which file does it
  orphans  - library packages nothing links against, and whether removing one
             is provably safe rather than probably safe
  stale    - what has not been rebuilt in a long time, without asking upstream

`orphans --safe` exists because the database has one blind spot: it only knows
about packaged files. A file no package owns can still hold a DT_NEEDED on a
library, and deleting that library would break it with nothing in the database
to warn you. The deep scan walks real files to close that gap, and reports
RUNPATH-resolved references as their own category instead of as a surprise -
private libraries (systemd's libsystemd-shared, Firefox's libgkcodecs) always
look unresolved to a naive check.
"""

import json
import os
import stat
import time

from . import db, elf

SCAN_ROOTS = ("/usr/bin", "/usr/sbin", "/usr/lib", "/usr/lib64",
              "/usr/local/bin", "/usr/local/sbin", "/usr/local/lib", "/opt")


# -- why ---------------------------------------------------------------------

def _files_needing(paths, soname, root="/"):
    """Which of these files carry a DT_NEEDED on `soname`."""
    hits = []
    for path in paths:
        full = os.path.join(root.rstrip("/") or "/", path.lstrip("/"))
        try:
            if not elf.is_elf(full):
                continue
            obj = elf.read(full)
        except Exception:
            continue
        if obj and soname in getattr(obj, "needed", ()):
            hits.append(path)
    return hits


def why_data(soname, root="/"):
    """Who provides `soname` and who loads it, as plain data (no printing).

    Returns {soname, providers:[names], needers:{name: resolved}} where
    `resolved` is the package the loader's need was satisfied by, or
    db.UNOWNED / db.MISSING. `why()` formats this; so does Sentinel. One walk,
    one source of truth.
    """
    database = db.Database(root)
    providers, needers = [], {}
    for name in database.names():
        d = database.deps(name)
        if soname in d.provides:
            providers.append(name)
        if soname in d.needs:
            needers[name] = d.needs[soname]
    return {"soname": soname, "providers": sorted(providers), "needers": needers}


def why(soname, root="/", say=print):
    """Who provides `soname` and who loads it, measured not declared.

    The question behind "can I remove this": a library with a provider and
    no loaders is dead weight, and one with loaders and no provider is a
    system that will not start something.
    """
    data = why_data(soname, root)
    providers, needers = data["providers"], data["needers"]
    database = db.Database(root)          # for the per-loader file detail below

    say(f"{soname}")
    if providers:
        for p in sorted(providers):
            say(f"  provided by   {p}")
    else:
        say("  provided by   nothing installed  (it would resolve to an unowned "
            "file, or not at all)")

    if not needers:
        say("  loaded by     nothing installed")
        say("")
        say("  Nothing records a need for it. Check `minerva orphans --safe` "
            "before concluding it is removable: a dlopen() at runtime leaves "
            "no DT_NEEDED to measure.")
        return 0

    say(f"  loaded by     {len(needers)} package(s)")
    for name in sorted(needers):
        pkg = database.get(name)
        paths = pkg.paths() if pkg else []
        hits = _files_needing(paths, soname, root)
        resolved = needers[name]
        note = ""
        if resolved == db.MISSING:
            note = "   [UNRESOLVED - nothing provides it]"
        elif resolved == db.UNOWNED:
            note = "   [resolves to a file no package owns]"
        say(f"    {name}{note}")
        for h in hits[:6]:
            say(f"        {h}")
        if len(hits) > 6:
            say(f"        ... and {len(hits) - 6} more file(s)")
        if not hits:
            say("        (recorded as needed, but no packaged file carries the "
                "DT_NEEDED - likely inherited through another library)")
    return 0


# -- orphans -----------------------------------------------------------------

def _walk_elfs(root="/"):
    """Every real ELF under the scan roots, each visited once.

    De-duplication is by (device, inode) rather than by path: /usr/lib64 is a
    symlink to /usr/lib here, so a path-keyed set would hand back the same
    file twice under two names - and the second name is not the one the
    database recorded, which makes an owned file look unowned.
    """
    seen = set()
    for base in SCAN_ROOTS:
        full = os.path.join(root.rstrip("/") or "/", base.lstrip("/"))
        for dirpath, _dirnames, filenames in os.walk(full, followlinks=False):
            for fn in filenames:
                p = os.path.join(dirpath, fn)
                if os.path.islink(p):
                    continue
                try:
                    st = os.stat(p)
                except OSError:
                    continue
                key = (st.st_dev, st.st_ino)
                if key in seen:
                    continue
                seen.add(key)
                yield p


# Shapes that make a package a poor orphan candidate no matter what the
# linkage graph says.
PLUGIN_HINTS = ("_drv.so", ".node", "/plugins/", "/plugin/", "/modules/",
                "/security/", "cpython-", "/gtk-", "/gio/", "/gstreamer-",
                "/pkcs11/", "/sasl2/", "/vdpau/", "/dri/",
                # named by the host that dlopens them, never linked
                "libasound_module_", "/alsa-lib/",
                "libpixbufloader", "/gdk-pixbuf-",
                "/qt6/", "/qt5/", "/lib/enchant", "/babl-", "/gegl-")


def _ships_executables(pkg, root="/"):
    """A package with programs in it is a tool, not a spare library.

    Checking for a bin/ directory alone is not enough: an /opt-style install
    puts the program next to its own libraries, so Firefox would otherwise
    look like a pile of unlinked .so files.
    """
    prefix = root.rstrip("/") or "/"
    for path in pkg.paths():
        parts = path.strip("/").split("/")
        if "bin" in parts or "sbin" in parts or "libexec" in parts:
            return True
        if path.endswith(".so") or ".so." in path or path.endswith(".a"):
            continue
        try:
            st = os.lstat(os.path.join(prefix, path.lstrip("/")))
        except OSError:
            continue
        if stat.S_ISREG(st.st_mode) and st.st_mode & 0o111:
            return True
    return False


def _looks_like_plugins(pkg, sonames):
    """Modules loaded by name at runtime carry no DT_NEEDED, so the linkage
    graph can never show them as used. Absence of a linker reference says
    nothing about whether they are needed."""
    if any(h in s for s in sonames for h in PLUGIN_HINTS):
        return True
    for path in pkg.paths():
        if any(h in path for h in PLUGIN_HINTS):
            return True
    return False



def _classify_orphans(database, root):
    """Sort every installed package into candidates, tools and plugins.

    Three outcomes, because "nothing links this" means three different
    things. A package that ships programs is there to be run, so its
    libraries being unlinked says nothing - cryptsetup and sudo land there.
    A package whose libraries are loaded by name at runtime cannot show up
    in the linkage graph at all, so absence of a reference proves nothing
    about it. Only what is left is a candidate.
    """
    candidates, tools, plugins = {}, [], {}
    candidates, tools, plugins = {}, [], {}
    for name in database.names():
        d = database.deps(name)
        if not d.provides:
            continue                     # a leaf application is not an orphan
        if database.dependents(name):
            continue
        pkg = database.get(name)
        sonames = sorted(d.provides)
        if pkg and _ships_executables(pkg, root):
            # ships programs: it is there to be run, and its libraries being
            # unlinked says nothing. cryptsetup and sudo land here.
            tools.append(name)
        elif pkg and _looks_like_plugins(pkg, sonames):
            plugins[name] = sonames
        else:
            candidates[name] = sonames
    return candidates, tools, plugins


def _report_classification(candidates, tools, plugins, safe, say):
    """Print what was skipped and why, then the candidates themselves.

    Returns 0 when there is nothing further to do - no candidates at all, or
    candidates but no deep scan asked for - and None when the caller should
    carry on. `safe` is taken as a parameter rather than read from an
    enclosing scope, which is what broke when this was first extracted.
    """
    if tools:
        say(f"skipped {len(tools)} package(s) that ship programs - a tool is "
            f"not an orphan because its libraries are unlinked:")
        say(f"  {' '.join(sorted(tools))}")
        say("")
    if plugins:
        say(f"{len(plugins)} package(s) provide modules loaded by name at runtime. "
            f"The linkage graph CANNOT show these as used; absence of a reference "
            f"proves nothing:")
        for name in sorted(plugins):
            say(f"  {name}  ({len(plugins[name])} module(s))")
        say("")

    if not candidates:
        say("no orphaned library packages: every pure library is linked by "
            "something, or is a runtime-loaded module")
        return 0

    say(f"{len(candidates)} pure library package(s) that nothing installed links against:")
    for name in sorted(candidates):
        say(f"  {name}")
        for s in candidates[name][:4]:
            say(f"      provides {s}")
        if len(candidates[name]) > 4:
            say(f"      ... and {len(candidates[name]) - 4} more soname(s)")

    if not safe:
        say("")
        say("These are candidates, not conclusions. Re-run with --safe to walk "
            "real files, including ones no package owns, before removing any.")
        return 0
    return None


def _deep_scan(database, candidates, root, say):
    """Walk real ELF files for references the database cannot see.

    The `--safe` pass. The database only knows about files packages own, so
    a library held by something unpackaged - or reached through a private
    RUNPATH - looks unreferenced. This reads every ELF object on the system
    instead, and returns the set of candidate packages something still
    needs.
    """
    # --- the deep pass ------------------------------------------------------
    wanted = {}
    for name, sonames in candidates.items():
        for s in sonames:
            wanted[s] = name

    # resolved paths, so a file reached through /usr/lib64 still matches the
    # /usr/lib path the database recorded
    owned = set()
    prefix = root.rstrip("/") or "/"
    for name in database.names():
        pkg = database.get(name)
        if not pkg:
            continue
        for rel in pkg.paths():
            owned.add(os.path.realpath(os.path.join(prefix, rel.lstrip("/"))))

    say("")
    say("scanning real files for references the database cannot see ...")
    used_by_unowned, used_via_runpath, scanned = {}, {}, 0
    for path in _walk_elfs(root):
        try:
            if not elf.is_elf(path):
                continue
            obj = elf.read(path)
        except Exception:
            continue
        if not obj:
            continue
        scanned += 1
        real = os.path.realpath(path)
        rel = "/" + os.path.relpath(real, prefix)
        for soname in getattr(obj, "needed", ()):
            if soname not in wanted:
                continue
            if getattr(obj, "runpath", None):
                used_via_runpath.setdefault(soname, []).append(rel)
            elif real not in owned:
                used_by_unowned.setdefault(soname, []).append(rel)

    say(f"  {scanned} ELF objects examined")

    blocked = set()
    if used_by_unowned:
        say("")
        say("  HELD BY UNOWNED FILES - do not remove these:")
        for s in sorted(used_by_unowned):
            blocked.add(wanted[s])
            say(f"    {s}  (provided by {wanted[s]})")
            for f in used_by_unowned[s][:3]:
                say(f"        loaded by {f}")

    if used_via_runpath:
        say("")
        say("  RUNPATH-resolved references (a known category, not a fault):")
        for s in sorted(used_via_runpath):
            say(f"    {s}  <- {len(used_via_runpath[s])} file(s) with their own "
                f"RUNPATH; they may resolve it privately")

    clear = sorted(set(candidates) - blocked)
    say("")
    if clear:
        say(f"  NO LINKER REFERENCE ({len(clear)}): {' '.join(clear)}")
        say("  Nothing on this system, packaged or not, carries a DT_NEEDED on "
            "what these provide. That is evidence, not permission.")
    else:
        say("  nothing came through the deep scan clear")
    say("  Residual risk: dlopen() at runtime leaves no DT_NEEDED and cannot be "
        "measured this way.")
    return 0


def orphans(root="/", safe=False, say=print):
    """Installed packages nothing else links against.

    An orphan is a candidate for removal, not a verdict: a package can be
    wanted for its programs rather than its libraries, and ELF linkage
    cannot see a script or a dlopen(). `safe` walks the real files too,
    including ones no package owns, before calling anything removable.
    """
    database = db.Database(root)
    candidates, tools, plugins = _classify_orphans(database, root)

    early = _report_classification(candidates, tools, plugins, safe, say)
    if early is not None:
        return early
    return _deep_scan(database, candidates, root, say)



# -- stale -------------------------------------------------------------------

def stale_data(root="/"):
    """Every installed package with the mtime of its newest file, oldest first.

    Returns a sorted list of (newest_mtime, name, version). `stale()` formats
    and truncates this; Sentinel reads the same list. A proxy for "when was
    this last built", which matters on a from-source system.
    """
    database = db.Database(root)
    prefix = root.rstrip("/")

    rows = []
    for name in database.names():
        pkg = database.get(name)
        if not pkg:
            continue
        newest = 0.0
        for path in pkg.paths():
            try:
                st = os.lstat(os.path.join(prefix or "/", path.lstrip("/")))
            except OSError:
                continue
            if st.st_mtime > newest:
                newest = st.st_mtime
        if newest:
            rows.append((newest, name, pkg.fullversion))

    rows.sort()
    return rows


def stale(root="/", limit=25, say=print):
    """Installed packages ordered by the age of their newest file.

    A proxy for "when was this last built", which matters on a from-source
    system where nothing expires on its own.
    """
    rows = stale_data(root)
    now = time.time()
    say(f"{len(rows)} package(s) by age of their newest installed file "
        f"(oldest build first):")
    say("")
    for newest, name, version in rows[:limit]:
        days = int((now - newest) / 86400)
        stamp = time.strftime("%Y-%m-%d", time.localtime(newest))
        say(f"  {days:5d}d  {stamp}  {name:<28} {version}")
    if len(rows) > limit:
        say(f"  ... {len(rows) - limit} more; pass --limit to see further")
    say("")
    say("Age here is when the files were last written, so it tracks when a "
        "package was last built rather than whether upstream has moved. "
        "`minerva outdated` answers the other question.")
    return 0


# -- snapshots ---------------------------------------------------------------

HISTORY = "/var/lib/minerva/graph-history"


def snapshot(root="/"):
    """The whole measured graph, as plain data."""
    database = db.Database(root)
    out = {}
    for name in database.names():
        pkg = database.get(name)
        d = database.deps(name)
        out[name] = {
            "version": pkg.fullversion if pkg else "?",
            "provides": sorted(d.provides),
            "needs": dict(d.needs),
        }
    return out


def save_snapshot(root="/", label="", say=None):
    """Keep a snapshot. Cheap - a few hundred KB of text - and it is the only
    way to answer what the graph looked like before a change."""
    os.makedirs(HISTORY, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    path = os.path.join(HISTORY, f"{stamp}{'-' + label if label else ''}.json")
    try:
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"taken": time.time(), "label": label,
                       "graph": snapshot(root)}, fh)
    except OSError as exc:
        if say:
            say(f"  could not save graph snapshot: {exc}")
        return None
    return path


def _load_snapshots():
    """Every saved graph snapshot, as parsed JSON."""
    found = []
    try:
        names = sorted(os.listdir(HISTORY))
    except OSError:
        return found
    for fn in names:
        if not fn.endswith(".json"):
            continue
        try:
            with open(os.path.join(HISTORY, fn), encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            continue
        found.append((fn, data))
    return found


def diff(when=None, root="/", say=print):
    """What changed in the measured graph since a given snapshot."""
    snaps = _load_snapshots()
    if not snaps:
        say("no graph snapshots yet. One is taken before and after every "
            "`minerva cascade`, so the first will appear with the next upgrade.")
        return 0

    if when:
        matching = [x for x in snaps if x[0].startswith(when.replace("-", ""))]
        if not matching:
            say(f"no snapshot from {when}. Available:")
            for fn, data in snaps[-10:]:
                say(f"  {fn[:15]}   {data.get('label') or '(no label)'}")
            return 1
        chosen = matching[0]
    else:
        chosen = snaps[-1]

    fn, data = chosen
    then = data.get("graph", {})
    now = snapshot(root)
    taken = time.strftime("%Y-%m-%d %H:%M", time.localtime(data.get("taken", 0)))

    say(f"graph changes since {fn[:15]}  ({taken}"
        f"{', ' + data['label'] if data.get('label') else ''})")
    say("")

    added = sorted(set(now) - set(then))
    removed = sorted(set(then) - set(now))
    changed = []
    for name in sorted(set(now) & set(then)):
        a, b = then[name], now[name]
        if a.get("version") != b.get("version"):
            changed.append((name, a.get("version"), b.get("version")))

    if added:
        say(f"  installed ({len(added)}): {' '.join(added)}")
    if removed:
        say(f"  removed ({len(removed)}): {' '.join(removed)}")
    for name, before, after in changed:
        say(f"  {name}: {before} -> {after}")

    # the part declared metadata could never show
    edges = 0
    for name in sorted(set(now) & set(then)):
        a = set(then[name].get("needs", {}))
        b = set(now[name].get("needs", {}))
        gained, lost = sorted(b - a), sorted(a - b)
        if gained or lost:
            edges += 1
            say(f"  {name} linkage:")
            for s2 in gained:
                say(f"      + {s2}")
            for s2 in lost:
                say(f"      - {s2}")

    if not (added or removed or changed or edges):
        say("  nothing changed")
    else:
        say("")
        say(f"  {edges} package(s) changed what they actually link against.")
    return 0
