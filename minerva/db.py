"""Minerva's installed-package database.

One directory per installed package under /var/lib/minerva/db:

    <name>/meta    key=value metadata
    <name>/files   one record per installed path: mode<TAB>sha256<TAB>path
    <name>/recipe  the recipe the package was built from
    <name>/deps    measured dependencies, one record per line:
                       provides<TAB>soname
                       needs<TAB>soname<TAB>package   ("-" unowned, "?" missing)

Plain text on purpose. If Minerva is broken badly enough that it cannot read
its own database, the database should still be readable with cat and grep, and
repairable with a text editor. A package manager that can only be fixed by
itself is a trap.
"""

import os
import time

DB_ROOT = "/var/lib/minerva/db"

DIR_MODE = "d"
LINK_MODE = "l"

UNOWNED = "-"       # the soname resolves to a file no package owns
MISSING = "?"       # nothing on the system provides the soname

# Paths whose recorded digest is expected to go stale, and whose staleness
# means nothing.
#
# These are caches generated FROM other packages' files. Installing any
# package that ships a GSettings schema rewrites gschemas.compiled; anything
# that ships an icon rewrites the icon caches; anything with a library
# rewrites ld.so.cache. So the digest recorded when the owning package was
# installed is wrong the moment anything else is installed, by design.
#
# This lives here, next to the records themselves, because it is a fact about
# what a recorded digest is worth - not about installing or exporting. It is
# why `minerva verify` reported athenadria-base, the one package every
# install depends on, as permanently "2 modified": true, meaningless, and
# exactly the noise that teaches people to ignore a verifier.
VOLATILE = (
    "/usr/share/glib-2.0/schemas/gschemas.compiled",
    "/usr/share/icons/hicolor/icon-theme.cache",
    "/usr/share/icons/Adwaita/icon-theme.cache",
    "/usr/share/applications/mimeinfo.cache",
    "/etc/ld.so.cache",
)


class Entry:
    """One installed package."""

    def __init__(self, name, meta, records, recipe=None):
        self.name = name
        self.meta = meta
        self.records = records      # list of (kind, digest, path)
        self.recipe = recipe

    @property
    def version(self):
        return self.meta.get("version", "?")

    @property
    def release(self):
        return self.meta.get("release", "1")

    @property
    def fullversion(self):
        return f"{self.version}-{self.release}"

    def paths(self):
        return [p for _, _, p in self.records]

    def files(self):
        """Regular files only, with their digests."""
        return [(d, p) for k, d, p in self.records if k not in (DIR_MODE, LINK_MODE)]

    def links(self):
        """Symlinks, as (target, path). These carry no digest, so they are kept
        separate from files() - but they still have to be removed."""
        return [(d, p) for k, d, p in self.records if k == LINK_MODE]

    def directories(self):
        return [p for k, _, p in self.records if k == DIR_MODE]


class Deps:
    """A package's measured dependencies.

    `needs` maps each required soname to the package providing it, or to
    UNOWNED / MISSING. `measured` is False when the package has never been
    measured, which is not the same as needing nothing.
    """

    def __init__(self, provides=(), needs=None, measured=False):
        self.provides = set(provides)
        self.needs = dict(needs or {})
        self.measured = measured

    @property
    def packages(self):
        return sorted({p for p in self.needs.values() if p not in (UNOWNED, MISSING)})

    def with_provider(self, which):
        return sorted(s for s, p in self.needs.items() if p == which)


class Database:
    def __init__(self, root="/"):
        self.root = root.rstrip("/") or "/"
        self.path = self._abs(DB_ROOT)

    def _abs(self, p):
        return p if self.root == "/" else os.path.join(self.root, p.lstrip("/"))

    def ensure(self):
        os.makedirs(self.path, exist_ok=True)

    # -- reading ------------------------------------------------------------

    def names(self):
        try:
            return sorted(d for d in os.listdir(self.path)
                          if os.path.isdir(os.path.join(self.path, d)))
        except OSError:
            return []

    def installed(self, name):
        return os.path.isdir(os.path.join(self.path, name))

    def get(self, name):
        base = os.path.join(self.path, name)
        if not os.path.isdir(base):
            return None
        meta = {}
        try:
            with open(os.path.join(base, "meta"), encoding="utf-8") as f:
                for line in f:
                    line = line.rstrip("\n")
                    if "=" in line:
                        k, v = line.split("=", 1)
                        meta[k] = v
        except OSError:
            pass
        records = []
        try:
            with open(os.path.join(base, "files"), encoding="utf-8") as f:
                for line in f:
                    parts = line.rstrip("\n").split("\t", 2)
                    if len(parts) == 3:
                        records.append((parts[0], parts[1], parts[2]))
        except OSError:
            pass
        recipe = None
        rp = os.path.join(base, "recipe")
        if os.path.isfile(rp):
            with open(rp, encoding="utf-8", errors="replace") as f:
                recipe = f.read()
        return Entry(name, meta, records, recipe)

    def deps(self, name):
        path = os.path.join(self.path, name, "deps")
        provides, needs = [], {}
        try:
            with open(path, encoding="utf-8") as f:
                for line in f:
                    parts = line.rstrip("\n").split("\t")
                    if parts[0] == "provides" and len(parts) == 2:
                        provides.append(parts[1])
                    elif parts[0] == "needs" and len(parts) == 3:
                        needs[parts[1]] = parts[2]
        except OSError:
            return Deps()
        return Deps(provides, needs, measured=True)

    def dependents(self, name):
        """Installed packages whose measured needs `name` satisfies, as
        {package: [sonames]}."""
        found = {}
        for other in self.names():
            if other == name:
                continue
            sonames = self.deps(other).with_provider(name)
            if sonames:
                found[other] = sonames
        return found

    def all(self):
        return [self.get(n) for n in self.names()]

    def owner(self, path):
        """Which package owns `path`. Linear, but the database is small and
        this avoids a second index that could disagree with the first."""
        path = os.path.normpath(path)
        for name in self.names():
            entry = self.get(name)
            if path in entry.paths():
                return name
        return None

    def conflicts(self, paths, ignoring=None):
        """Paths in `paths` already owned by a package other than `ignoring`."""
        wanted = set(paths)
        found = {}
        for name in self.names():
            if name == ignoring:
                continue
            for p in self.get(name).paths():
                if p in wanted:
                    found[p] = name
        return found

    # -- writing ------------------------------------------------------------

    def record(self, name, meta, records, recipe=None):
        self.ensure()
        base = os.path.join(self.path, name)
        os.makedirs(base, exist_ok=True)
        meta = dict(meta)
        meta.setdefault("installed", str(int(time.time())))
        with open(os.path.join(base, "meta"), "w", encoding="utf-8") as f:
            for k in sorted(meta):
                f.write(f"{k}={meta[k]}\n")
        with open(os.path.join(base, "files"), "w", encoding="utf-8") as f:
            for kind, digest, path in records:
                f.write(f"{kind}\t{digest}\t{path}\n")
        if recipe is not None:
            with open(os.path.join(base, "recipe"), "w", encoding="utf-8") as f:
                f.write(recipe)

    def record_deps(self, name, measurement):
        """Store a deps.Measurement for an installed package."""
        base = os.path.join(self.path, name)
        needs = {}
        for soname in measurement.needed:
            if soname in measurement.unresolved:
                needs[soname] = MISSING
            else:
                _, owner = measurement.providers.get(soname, (None, None))
                if owner == name:
                    continue      # found through the package's own files
                needs[soname] = owner or UNOWNED
        tmp = os.path.join(base, "deps.tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            for soname in sorted(measurement.provided):
                f.write(f"provides\t{soname}\n")
            for soname in sorted(needs):
                f.write(f"needs\t{soname}\t{needs[soname]}\n")
        os.replace(tmp, os.path.join(base, "deps"))

    def forget(self, name):
        import shutil
        base = os.path.join(self.path, name)
        if os.path.isdir(base):
            shutil.rmtree(base)
