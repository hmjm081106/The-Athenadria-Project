# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
"""Rebuild a .mnv.zst from what is already installed.

WHY THIS EXISTS

An installer needs a binary package for every package it installs. Of the 299
installed here, 132 had one: the rest were built before the cache existed, or
built straight into the system. The alternatives were both bad. Installing
only what the cache holds produces a system with no athenadria-base. Building
299 recipes on the target means compiling gcc, rust and blender on someone
else's machine, where a moved tarball aborts their install.

The db already holds everything a package is: its metadata, and every file it
owns with that file's sha256. So the package can be reconstructed from the
installed system instead of rebuilt from source. What ships is then a
byte-identical copy of a system that demonstrably boots and runs, rather than
a fresh build that might differ from the tested one.

WHY IT HARDLINKS INTO THE STAGE

/usr/libexec/git-core holds 146 names pointing at one 19.8 MiB inode. Copying
them would turn 140 MiB of git into 3 GiB, in the archive and again on every
machine that unpacks it. tarfile emits a hardlink entry for the second and
later names of an inode it has already seen, but only if the staged tree
still has them as links, so the stage is built with os.link and falls back to
copying only across filesystems.

WHY IT VERIFIES FIRST

Exporting a file whose content no longer matches the digest recorded for it
would ship a package that lies about itself, and `minerva verify` on the
installed result would fail for reasons nobody could trace. Every file is
hashed and compared before it goes in. Anything that does not match stops
that package, unless the operator overrides it.

Generated caches are the known exception: gschemas.compiled and
icon-theme.cache are rewritten by whatever installs a schema or an icon, so
they drift immediately and legitimately. They are not content, they are
derived state, and the installer regenerates them. See db.VOLATILE.

WHAT COUNTS AS A MISMATCH

Only a regular file whose content differs. That distinction is not invented
here: transaction.verify already draws it, and the first full export proved
why by refusing two packages for things that are not wrong at all.

    /dev/fuse        a character device. It has no content to hash, the db
                     recorded no digest for it, and devtmpfs creates it on
                     any running system. Carrying it would need root at both
                     ends to gain nothing. Left out, and reported.
    /usr/local/bin/  recorded as a regular file, and it was one; installing
    ivpn             ivpn later replaced it with a symlink to /usr/bin/ivpn.
                     Hashing it followed the link to a different program, so
                     it looked modified. The installed system really does
                     have a symlink there, so that is what gets exported.

The rule: export what is installed, refuse only when a file claims to be
content that it no longer is. Anything else is reported as a note so the
drift is visible instead of silent.
"""

import os
import shutil
import tempfile

from . import db, pkg

# Which files those are is db.VOLATILE: the same list verify needs, kept
# where the records are rather than duplicated here. Shipping a stale one is
# worse than shipping none, because the post-install step rebuilds them
# anyway.
REGENERATED = db.VOLATILE

# The commands that rebuild them, for the installer to run in the target.
REGENERATE_WITH = (
    ["glib-compile-schemas", "/usr/share/glib-2.0/schemas"],
    ["gtk-update-icon-cache", "-f", "-t", "/usr/share/icons/hicolor"],
    ["update-desktop-database", "/usr/share/applications"],
    ["ldconfig"],
)

RECIPE_DIR = "/var/lib/minerva/recipes"


class ExportError(Exception):
    """Raised when a package cannot be exported honestly."""


def _stage_parent(root):
    """Where to build the staging tree: beside the source, not in /tmp.

    _stage_one hardlinks each file into the stage and falls back to copying
    only when the link fails, which it always does across filesystems. The
    default temporary directory is /tmp, and on Athenadria /tmp is a tmpfs -
    so exporting athenadria-base staged it by COPY and pulled 7.3 GiB of
    installed files into RAM to produce a 2.8 GiB archive. Staging on the
    same filesystem as the source makes every one of those 62750 files a
    hardlink instead: no copy, no second tree, and the only space used is the
    archive itself.

    Returns None when there is no usable directory, which hands the choice
    back to tempfile and preserves the old behaviour rather than failing.
    """
    candidate = os.path.join(root, "var/tmp") if root != "/" else "/var/tmp"
    try:
        if os.path.isdir(candidate) and os.access(candidate, os.W_OK) and \
                os.stat(candidate).st_dev == os.stat(root).st_dev:
            return candidate
    except OSError:
        pass
    return None


class Result:
    """What came of exporting one package."""

    def __init__(self, name, archive=None, skipped=(), problems=(), inodes=0,
                 links=0, notes=()):
        self.name = name
        self.archive = archive
        self.skipped = list(skipped)
        self.problems = list(problems)
        self.inodes = inodes
        self.links = links
        # Drift that is real but not a reason to refuse: a device node left
        # out, a record whose kind no longer matches the disk, a file with no
        # recorded digest to compare against.
        self.notes = list(notes)

    @property
    def ok(self):
        return self.archive is not None


def recipe_text(name, entry, recipe_dir=RECIPE_DIR):
    """The recipe to embed, from the db record or the recipe tree.

    Prefers the copy the db kept with the package, because that is the one the
    package was actually built from; the tree's copy may have moved on.
    """
    if entry.recipe:
        return entry.recipe
    path = os.path.join(recipe_dir, name, "recipe")
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return ""


def _stage_one(kind, digest, path, stage, root, seen_inodes, counters,
               verify=True, problems=None, skipped=None, notes=None):
    """Put one recorded entry into the stage tree. Returns True if included."""
    src = os.path.join(root, path.lstrip("/"))
    dest = os.path.join(stage, path.lstrip("/"))

    if kind == pkg.KIND_DIR:
        os.makedirs(dest, exist_ok=True)
        try:
            st = os.stat(src)
            os.chmod(dest, st.st_mode & 0o7777)
        except OSError:
            pass
        return True

    os.makedirs(os.path.dirname(dest), exist_ok=True)

    def _link(target):
        """Create `dest` as a symlink to `target`, replacing what is there."""
        if os.path.lexists(dest):
            os.unlink(dest)
        os.symlink(target, dest)

    if kind == pkg.KIND_LINK:
        _link(digest)  # for links the manifest stores the target here
        return True

    # A regular file, according to the record. The disk gets the final say.
    if path in REGENERATED:
        skipped.append((path, "regenerated after install"))
        return False

    # lexists, not exists: a symlink to something absent is still installed,
    # and "missing" should mean the path itself is gone.
    if not os.path.lexists(src):
        problems.append((path, "missing from the installed system"))
        return False

    if os.path.islink(src):
        # Something replaced the file with a symlink after it was recorded.
        # Hashing it would follow the link to another program's content and
        # read as a modification. Export the link, which is what is there.
        target = os.readlink(src)
        _link(target)
        notes.append((path, f"recorded as a file, installed as a symlink "
                            f"to {target}; exported as the symlink"))
        return True

    if not os.path.isfile(src):
        # Device node, fifo or socket. No content, nothing to hash, and the
        # kernel or udev provides it on a running system.
        notes.append((path, "not a regular file (device node, fifo or "
                            "socket); left out"))
        return False

    if not digest:
        # Adopted from a source that kept no digests. Nothing to compare
        # against, but the content is real and belongs in the package.
        notes.append((path, "no digest was ever recorded; exported unverified"))
    elif verify:
        try:
            actual = pkg.hash_file(src)
        except OSError as exc:
            problems.append((path, f"unreadable: {exc}"))
            return False
        if actual != digest:
            problems.append((path, "content does not match its recorded digest"))
            return False

    st = os.lstat(src)
    key = (st.st_dev, st.st_ino)
    if st.st_nlink > 1 and key in seen_inodes:
        # Same inode as a file already staged: link to the staged copy so the
        # archive carries one payload and N names.
        try:
            os.link(seen_inodes[key], dest)
            counters["links"] += 1
            return True
        except OSError:
            pass  # fall through to a copy

    try:
        os.link(src, dest)
    except OSError:
        # Different filesystem, or a link limit. Copy, preserving mode.
        shutil.copy2(src, dest, follow_symlinks=False)
    counters["inodes"] += 1
    if st.st_nlink > 1:
        seen_inodes[key] = dest
    return True


def export(name, outdir, root="/", database=None, verify=True,
           allow_problems=False, recipe_dir=RECIPE_DIR, say=None):
    """Rebuild `name`'s archive into `outdir` from the installed files."""
    say = say or (lambda *_a: None)
    database = database or db.Database(root)
    entry = database.get(name)
    if entry is None:
        raise ExportError(f"{name} is not installed")

    meta = dict(entry.meta)
    meta.setdefault("name", name)
    if "version" not in meta:
        raise ExportError(f"{name} has no version in its db record")

    problems, skipped, notes = [], [], []
    counters = {"inodes": 0, "links": 0}
    seen_inodes = {}

    stage = tempfile.mkdtemp(prefix=f"minerva-export-{name}-",
                             dir=_stage_parent(root))
    try:
        # Directories first, so a file never precedes the directory holding it.
        records = sorted(entry.records,
                         key=lambda r: (r[0] != pkg.KIND_DIR, r[2]))
        for kind, digest, path in records:
            _stage_one(kind, digest, path, stage, root, seen_inodes, counters,
                       verify=verify, problems=problems, skipped=skipped,
                       notes=notes)

        if problems and not allow_problems:
            return Result(name, None, skipped, problems,
                          counters["inodes"], counters["links"], notes)

        archive = pkg.create(stage, meta, recipe_text(name, entry, recipe_dir),
                             outdir)
        say(f"  {name}: {os.path.basename(archive)}")
        return Result(name, archive, skipped, problems,
                      counters["inodes"], counters["links"], notes)
    finally:
        shutil.rmtree(stage, ignore_errors=True)


def export_all(outdir, root="/", database=None, names=None, verify=True,
               allow_problems=False, recipe_dir=RECIPE_DIR, say=None):
    """Export every installed package, or the named ones. Returns [Result]."""
    database = database or db.Database(root)
    wanted = list(names) if names else sorted(database.names())
    out = []
    for name in wanted:
        try:
            out.append(export(name, outdir, root=root, database=database,
                              verify=verify, allow_problems=allow_problems,
                              recipe_dir=recipe_dir, say=say))
        except ExportError as exc:
            out.append(Result(name, None, problems=[("-", str(exc))]))
    return out
