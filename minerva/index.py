# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
"""System indexes for Minerva.

Two lookups underpin dependency measurement:

    soname  -> the file that provides it      (built by reading DT_SONAME)
    file    -> the package that owns it       (read from Minerva's database)

Both are built once per run. Asking the database about each file separately
would reread every package's file list thousands of times.

Paths are compared in canonical form. /lib, /lib64 and /bin are symlinks into
/usr here, so the loader may find a library as /lib/libz.so.1 while the
database records /usr/lib/libz.so.1. Parent directories are resolved and the
leaf is kept, the same rule `claim` uses when it records paths.
"""

import glob
import os

from . import db, elf

DEFAULT_LIBDIRS = ["/usr/lib", "/usr/lib64", "/lib", "/lib64", "/usr/local/lib"]


class System:
    """Where the dynamic loader would look, and what it would find there.

    Built once and reused, because resolving a soname means asking the same
    question of the same search path for every object on the system. Reads
    /etc/ld.so.conf, follows its includes, and maps each soname to the
    package owning the file it resolves to.
    """

    def __init__(self, root="/"):
        self.root = root.rstrip("/") or "/"
        self.database = db.Database(self.root)
        self._sonames = None
        self._owners = None
        self._pkgfiles = None

    def _abs(self, path):
        """Resolve a system path against the configured root."""
        if self.root == "/":
            return path
        return os.path.join(self.root, path.lstrip("/"))

    def _rel(self, real):
        """Inverse of _abs: a path on disk back to its system spelling."""
        if self.root == "/":
            return real
        return real[len(self.root):] or "/"

    def canonical(self, path):
        """Resolve symlinked parent directories, keep the final component."""
        real_parent = os.path.realpath(self._abs(os.path.dirname(path)))
        return self._rel(os.path.join(real_parent, os.path.basename(path)))

    # -- library search path ------------------------------------------------

    def library_dirs(self):
        """Directories the dynamic linker searches, from ld.so.conf plus the
        built-in defaults. Missing directories, and second spellings of one
        already listed (/lib is /usr/lib here), are dropped."""
        dirs, seen = [], set()

        def add(d):
            """Add one directory to the search path, keeping it unique and
            in order - the loader uses the first match, not the best."""
            if not d or not os.path.isdir(self._abs(d)):
                return
            real = os.path.realpath(self._abs(d))
            if real not in seen:
                seen.add(real)
                dirs.append(self._rel(real))

        def read_conf(path, depth=0):
            """Read an ld.so.conf and follow its includes.

            `depth` is bounded because an include that points at its own
            parent is a configuration someone can write, and the loader
            survives it by not recursing forever either.
            """
            if depth > 4:
                return
            try:
                with open(self._abs(path)) as f:
                    lines = f.read().splitlines()
            except OSError:
                return
            for line in lines:
                line = line.split("#", 1)[0].strip()
                if not line:
                    continue
                if line.startswith("include"):
                    pattern = line.split(None, 1)[1].strip()
                    if not pattern.startswith("/"):
                        pattern = os.path.join(os.path.dirname(path), pattern)
                    for inc in sorted(glob.glob(self._abs(pattern))):
                        read_conf(self._rel(inc), depth + 1)
                else:
                    add(line)

        for d in DEFAULT_LIBDIRS:
            add(d)
        read_conf("/etc/ld.so.conf")
        return dirs

    # -- soname -> providing file ------------------------------------------

    def soname_index(self):
        """Map (abi, soname) to the file providing it.

        The loader looks in each directory, in order, for a file *named* the
        soname, and only accepts one of the same word size and architecture.
        So filenames are indexed first, across every directory, and DT_SONAME
        is only a fallback for a library whose file is named something else.
        """
        if self._sonames is not None:
            return self._sonames
        libs = []
        for d in self.library_dirs():
            real = self._abs(d)
            try:
                names = sorted(os.listdir(real))
            except OSError:
                continue
            for name in names:
                full = os.path.join(real, name)
                if not os.path.isfile(full) or not elf.is_elf(full):
                    continue
                obj = elf.read(full)
                if obj is not None and obj.is_lib:
                    libs.append((obj, name, os.path.join(d, name)))
        index = {}
        for obj, name, path in libs:
            index.setdefault((obj.abi, name), path)
        for obj, name, path in libs:
            if obj.soname:
                index.setdefault((obj.abi, obj.soname), path)
        self._sonames = index
        return index

    def provider(self, soname, abi):
        """File the loader would use for `soname`, or None."""
        return self.soname_index().get((abi, soname))

    def native_abis(self):
        """ABIs this system can run: those of the libraries it has. A
        package may carry ELF files for other machines (VSCodium bundles
        arm64 helpers, firmware blobs are ELF) that can never load here."""
        return {abi for abi, _ in self.soname_index()}

    # -- file -> owning package --------------------------------------------

    def _load_packages(self):
        """Index which package owns which path, for soname resolution."""
        if self._owners is not None:
            return
        owners, pkgfiles = {}, {}
        for entry in self.database.all():
            owned = set()
            for kind, _, path in entry.records:
                if kind == db.DIR_MODE:
                    continue
                owned.add(path)
                owners[path] = entry.name
            pkgfiles[entry.name] = owned
        self._owners, self._pkgfiles = owners, pkgfiles

    def owner(self, path):
        """Package owning `path`, or None if nothing owns it.

        Tries the path as given, then its canonical spelling, then - for a
        symlink such as libfoo.so.1 that nobody recorded - the file it
        finally points at.
        """
        self._load_packages()
        for candidate in (path, self.canonical(path)):
            if candidate in self._owners:
                return self._owners[candidate]
        target = self._rel(os.path.realpath(self._abs(path)))
        return self._owners.get(target)

    def package_files(self, name):
        """Set of absolute paths owned by `name`."""
        self._load_packages()
        return self._pkgfiles.get(name, set())

    def packages(self):
        """Every package name this index knows a file for."""
        self._load_packages()
        return sorted(self._pkgfiles)

    def declared_depends(self, name):
        """What the recipe *claims* the package needs at run time, for
        comparison against what Minerva measures."""
        entry = self.database.get(name)
        if entry is None:
            return []
        return entry.meta.get("needs_run", "").split()
