# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
"""Dependency measurement.

The rule Minerva is built on: a package's dependencies are not declared, they
are measured. After a package's files exist, Minerva reads the ELF objects
among them, collects the sonames they require, and resolves each one to the
package that provides it.

Anything a package requires that nothing provides is a defect, and so is a
soname that resolves to a file no package owns. Both have already bitten this
system: libglvnd's headers were deleted by the NVIDIA installer, and
libx264.so sat on disk owned by nothing, with no headers and no .pc file.
"""

import os

from . import elf


class Measurement:
    """What scanning a set of files found."""

    def __init__(self):
        self.scanned = 0          # ELF objects examined
        self.needed = set()       # sonames required, after self-provision
        self.provided = set()     # sonames this package itself provides
        self.depends = set()      # packages that provide what is needed
        self.unresolved = set()   # sonames nothing on the system provides
        self.unowned = {}         # soname -> file that no package owns
        self.providers = {}       # soname -> (file, package or None)

    def as_dict(self):
        """The measurement as plain data, for the database to write."""
        return {
            "scanned": self.scanned,
            "depends": sorted(self.depends),
            "unresolved": sorted(self.unresolved),
            "unowned": {k: v for k, v in sorted(self.unowned.items())},
            "provided": sorted(self.provided),
        }


def _expand_runpath(entry, origin):
    """Resolve $ORIGIN in a RUNPATH, which means the object's own directory.

    Without this, rust's RUNPATH of $ORIGIN/../lib resolves to nothing and
    every library it finds that way measures as unowned.

    The result is deliberately NOT normalised. os.path.normpath would turn
    /a/link/../lib into /a/lib, but the kernel resolves the symlink first and
    may land somewhere else entirely, so normalising would answer a different
    question than the loader asks."""
    for token in ("$ORIGIN", "${ORIGIN}"):
        entry = entry.replace(token, origin)
    return entry


def measure_files(system, files, staged_root=None):
    """Measure the dependencies of an arbitrary set of files.

    `staged_root`, when given, is the prefix of a staged build directory. Files
    are read from under it, but paths are reported as they will appear once
    installed, so a package can be measured before it is merged.
    """
    m = Measurement()

    def on_disk(path):
        """Whether `path` exists, cached - the same soname is looked up
        hundreds of times across one measurement."""
        if staged_root:
            return os.path.join(staged_root, path.lstrip("/"))
        return system._abs(path)

    native = system.native_abis()
    objects = []
    for path in files:
        real = on_disk(path)
        if not os.path.isfile(real) or os.path.islink(real):
            continue
        if not elf.is_elf(real):
            continue
        obj = elf.read(real)
        if obj is None or obj.abi not in native:
            continue          # not loadable on this machine
        objects.append((path, real, obj))
        m.scanned += 1
        if obj.soname:
            m.provided.add(obj.soname)
        # A library without DT_SONAME is still linkable by filename. PIE
        # executables are ET_DYN too, so only names that look like libraries.
        if obj.is_lib and not obj.soname and ".so" in os.path.basename(path):
            m.provided.add(os.path.basename(path))

    for path, real, obj in objects:
        origin = os.path.dirname(real)
        for soname in obj.needed:
            if soname in m.provided:
                continue          # satisfied from within the package itself
            m.needed.add(soname)

            # A RUNPATH on the object takes precedence over the system path.
            found = None
            for entry in obj.runpath:
                expanded = _expand_runpath(entry, origin)
                if expanded == entry:
                    # Absolute: it names the installed system, but a staged
                    # package may be pointing into its own not-yet-installed
                    # tree, so look there first.
                    bases = [on_disk(entry)]
                    if staged_root:
                        bases.append(system._abs(entry))
                else:
                    bases = [expanded]
                for base in bases:
                    candidate = os.path.join(base, soname)
                    if os.path.isfile(candidate):
                        found = candidate
                        break
                if found:
                    break

            if found is not None:
                if staged_root and found.startswith(staged_root.rstrip("/") + "/"):
                    m.needed.discard(soname)
                    continue      # RUNPATH into the package's own tree
                found = system._rel(found)
            else:
                found = system.provider(soname, obj.abi)
                if found is None:
                    m.unresolved.add(soname)
                    continue

            pkg = system.owner(found)
            m.providers[soname] = (found, pkg)
            if pkg:
                m.depends.add(pkg)
            else:
                m.unowned[soname] = found

    return m


def measure_package(system, name):
    """Measure an installed package, excluding self-dependency."""
    files = system.package_files(name)
    m = measure_files(system, files)
    m.depends.discard(name)
    return m
