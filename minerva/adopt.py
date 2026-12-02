# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
"""Adopting packages that another package manager installed.

Athenadria's packages were installed by pacman before Minerva existed. Rather
than rebuild 200 packages to bring them under Minerva, adopt them: read what
pacman recorded and write it into Minerva's own database.

pacman stores three things per package that matter here:

    desc    %NAME%, %VERSION%
    files   %FILES%, one relative path per line
    mtree   gzip-compressed BSD mtree with a sha256digest per file

The mtree is the valuable part. It records the digest each file had *when it
was installed*, so adoption is not just a metadata copy - it is a system-wide
integrity check. Any file whose current contents differ from what pacman
recorded has been altered since install, by something that did not go through
a package manager. That is exactly how the NVIDIA installer deleted libglvnd's
headers, and it was only caught by luck.

Adopted packages carry origin=pacman and have no recipe, so Minerva knows what
they contain but cannot rebuild them. They convert to native packages one at a
time, as each one next needs an update.
"""

import gzip
import os

from . import db, pkg

PACMAN_LOCAL = "/var/lib/pacman/local"


def _unescape(path):
    """mtree escapes spaces and specials as octal, e.g. \\040 for a space."""
    if "\\" not in path:
        return path
    out, i = [], 0
    while i < len(path):
        if path[i] == "\\" and i + 3 < len(path) and path[i + 1:i + 4].isdigit():
            out.append(chr(int(path[i + 1:i + 4], 8)))
            i += 4
        else:
            out.append(path[i])
            i += 1
    return "".join(out)


def parse_mtree(path):
    """Yield (kind, digest, installed_path) from a pacman mtree.

    kind follows pkg.KIND_*; digest is the sha256 for files, the target for
    symlinks, and '-' for directories.
    """
    try:
        with gzip.open(path, "rt", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
    except (OSError, EOFError):
        return

    defaults = {}
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#"):
            continue

        parts = line.split()
        if parts[0] == "/set":
            for kv in parts[1:]:
                if "=" in kv:
                    k, v = kv.split("=", 1)
                    defaults[k] = v
            continue
        if parts[0] == "/unset":
            for k in parts[1:]:
                defaults.pop(k, None)
            continue

        name = parts[0]
        if not name.startswith("./"):
            continue
        attrs = dict(defaults)
        for kv in parts[1:]:
            if "=" in kv:
                k, v = kv.split("=", 1)
                attrs[k] = v

        rel = _unescape(name[1:])          # "./usr/bin/x" -> "/usr/bin/x"
        # pacman's own metadata (.PKGINFO, .BUILDINFO, .MTREE) is not part of
        # the installed system.
        if rel.startswith("/."):
            continue

        kind = attrs.get("type", "file")
        if kind == "dir":
            yield pkg.KIND_DIR, "-", rel
        elif kind == "link":
            yield pkg.KIND_LINK, _unescape(attrs.get("link", "")), rel
        else:
            yield pkg.KIND_FILE, attrs.get("sha256digest", ""), rel


def claim(name, paths, version="0", summary="", root="/", origin="claimed",
          dry_run=False, only_unowned=False, say=print):
    """Record existing files as a package, without installing anything.

    For software that no package manager put there. Two uses: taking ownership
    of hand-installed trees like /opt/go, and - the reason this exists -
    letting Minerva own pacman so that it can remove it cleanly. pacman is not
    in pacman's own database, so it cannot uninstall itself.

    Digests are computed from what is on disk now. That is a baseline, not a
    guarantee the files are pristine: nothing recorded what they looked like
    when they were installed.
    """
    database = db.Database(root)

    def on_disk(p):
        """Whether `p` exists, resolving a symlinked parent directory."""
        return p if root == "/" else os.path.join(root, p.lstrip("/"))

    def canonical(p):
        """Resolve symlinked parent directories, keep the final component.

        On this system /lib, /bin and /sbin are symlinks into /usr, so the same
        file is reachable as /lib/firmware/x and /usr/lib/firmware/x. Recording
        whichever spelling the caller happened to use makes `owns` answer
        "unowned" for the other one. The parent is resolved but the leaf is not,
        so a symlink is still recorded as a symlink rather than its target.
        """
        base = on_disk(p)
        parent = os.path.dirname(base)
        try:
            real_parent = os.path.realpath(parent)
        except OSError:
            return p
        resolved = os.path.join(real_parent, os.path.basename(base))
        if root != "/" and resolved.startswith(root):
            resolved = resolved[len(root):] or "/"
        return resolved

    # Claiming a whole tree must not take files another package already owns.
    # Without this, `claim athenadria-base /usr` would steal every file from
    # all 224 packages, and removing it would take the system with it.
    taken = set()
    if only_unowned:
        for other in database.names():
            if other == name:
                continue
            taken.update(database.get(other).paths())

    records, seen = [], set()
    skipped_owned = 0

    def add(raw):
        """Record one mtree line as a (kind, digest, path) record."""
        nonlocal skipped_owned
        path = canonical(raw)
        if path in seen:
            return
        if path in taken:
            skipped_owned += 1
            return
        seen.add(path)
        live = on_disk(raw)
        if os.path.islink(live):
            records.append((pkg.KIND_LINK, os.readlink(live), path))
        elif os.path.isdir(live):
            records.append((pkg.KIND_DIR, "-", path))
        elif os.path.isfile(live):
            records.append((pkg.KIND_FILE, pkg.hash_file(live), path))

    for raw in paths:
        path = "/" + raw.strip("/") if not raw.startswith("/") else raw.rstrip("/")
        live = on_disk(path)
        if os.path.isdir(live) and not os.path.islink(live):
            add(path)
            for dirpath, dirnames, filenames in os.walk(live):
                rel = dirpath[len(root):] if root != "/" else dirpath
                for d in sorted(dirnames):
                    add(os.path.join(rel, d))
                for f in sorted(filenames):
                    add(os.path.join(rel, f))
        elif os.path.lexists(live):
            add(path)
        else:
            say(f"  not found, skipped: {path}")

    if skipped_owned:
        say(f"  left {skipped_owned} path(s) with their existing owners")

    records.sort(key=lambda r: (r[0] != pkg.KIND_DIR, r[2]))
    meta = {"name": name, "version": version, "release": "1",
            "origin": origin, "summary": summary}
    if not dry_run:
        database.record(name, meta, records, recipe=None)
    return records


def _field(path, key):
    """One %KEY% field out of a pacman desc file."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            inside = False
            for line in f:
                line = line.rstrip("\n")
                if line.startswith("%") and line.endswith("%"):
                    inside = line == key
                    continue
                if inside and line:
                    return line
    except OSError:
        pass
    return None


def _files_section(path):
    """The paths listed in a pacman files file.

    The fallback when a package has no mtree: a file list with no digests,
    which is still worth owning even though nothing can be verified.
    """
    out = []
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            inside = False
            for line in f:
                line = line.rstrip("\n")
                if line.startswith("%") and line.endswith("%"):
                    inside = line == "%FILES%"
                    continue
                if inside and line:
                    out.append("/" + line)
    except OSError:
        pass
    return out


class Report:
    """What an adoption run found, including what it refused to touch.

    `altered` and `absent` are the valuable part: adoption is the first time
    anything compares the whole system against what was installed, so these
    are the files that drifted long before Minerva existed.
    """
    def __init__(self):
        self.adopted = []      # (name, version, file_count)
        self.skipped = []      # already known to Minerva
        self.altered = {}      # name -> [paths whose digest no longer matches]
        self.absent = {}       # name -> [paths recorded but not on disk]
        self.no_mtree = []     # packages with no digests to check against
        self.partial = {}      # name -> count of owned paths the mtree omits

    @property
    def files(self):
        """How many paths were adopted in total."""
        return sum(n for _, _, n in self.adopted)


def adopt(root="/", names=None, pkgdb=PACMAN_LOCAL, check=True,
          dry_run=False, say=print):
    """Import pacman's packages into Minerva's database."""
    database = db.Database(root)
    base = pkgdb if root == "/" else os.path.join(root, pkgdb.lstrip("/"))
    report = Report()

    try:
        entries = sorted(os.listdir(base))
    except OSError:
        say(f"no pacman database at {base}")
        return report

    def on_disk(p):
        """Whether `p` is present on disk, for the integrity report."""
        return p if root == "/" else os.path.join(root, p.lstrip("/"))

    for entry in entries:
        desc = os.path.join(base, entry, "desc")
        name = _field(desc, "%NAME%")
        if not name or (names and name not in names):
            continue
        if database.installed(name):
            report.skipped.append(name)
            continue

        version = _field(desc, "%VERSION%") or "0"
        if "-" in version:
            ver, _, rel = version.rpartition("-")
        else:
            ver, rel = version, "1"

        # %FILES% is authoritative for what the package owns; mtree only
        # supplies digests. They can disagree: cairo's mtree lists 712 paths
        # including GLib binaries it does not own, while its %FILES% lists 280.
        # That package was built from a dirty staging directory, and trusting
        # the mtree would make Minerva claim files belonging to glib.
        owned = _files_section(os.path.join(base, entry, "files"))
        mtree = os.path.join(base, entry, "mtree")
        digests = {}
        if os.path.isfile(mtree):
            for kind, digest, path in parse_mtree(mtree):
                digests[path] = (kind, digest)
        else:
            report.no_mtree.append(name)

        stray = 0
        records = []
        for raw in owned:
            is_dir = raw.endswith("/")
            path = raw.rstrip("/") or "/"
            if path in digests:
                kind, digest = digests[path]
            else:
                if digests:
                    stray += 1
                live = on_disk(path)
                if os.path.islink(live):
                    kind, digest = pkg.KIND_LINK, os.readlink(live)
                elif is_dir or os.path.isdir(live):
                    kind, digest = pkg.KIND_DIR, "-"
                else:
                    kind, digest = pkg.KIND_FILE, ""
            records.append((kind, digest, path))
        if stray:
            report.partial[name] = stray

        if check:
            altered, absent = [], []
            for kind, digest, path in records:
                if kind != pkg.KIND_FILE or not digest:
                    continue
                live = on_disk(path)
                if not os.path.isfile(live):
                    absent.append(path)
                elif pkg.hash_file(live) != digest:
                    altered.append(path)
            if altered:
                report.altered[name] = altered
            if absent:
                report.absent[name] = absent

        meta = {
            "name": name,
            "version": ver,
            "release": rel,
            "origin": "pacman",
            "summary": _field(desc, "%DESC%") or "",
        }
        for key, field in (("url", "%URL%"), ("license", "%LICENSE%")):
            v = _field(desc, field)
            if v:
                meta[key] = v

        if not dry_run:
            database.record(name, meta, records, recipe=None)
        report.adopted.append((name, f"{ver}-{rel}",
                               sum(1 for k, _, _ in records if k != pkg.KIND_DIR)))

    return report
