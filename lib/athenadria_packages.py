# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
"""Install Athenadria's package set into a target root.

Stage 2 of the installer. The disk stage leaves a mounted btrfs tree at
/mnt/athenadria; this fills it with the 299 packages that `minerva export`
reconstructed from the running system.

WHY IT DOES NOT PICK THE NEWEST ARCHIVE

/var/cache/minerva/packages holds 309 archives for 299 packages, because some
were built more than once. Two of the extras are *newer* than what is
installed:

    fmt         11.2.0-1  installed        12.2.0-1  built, never installed
    xorgproto   2025.1-1  installed        2026.1-1  built, never installed

Picking the newest would install two versions this system has never booted,
which is precisely what exporting from a working system was meant to avoid.
Selection is therefore by exact version-release match against the source
database, and an archive that matches nothing installed is ignored rather
than preferred.

WHY IT INSTALLS IN DEPENDENCY ORDER

Minerva measures dependencies from the binaries, so the source database
already records, for every package, which packages provide the sonames it
loads. That ordering is used here: it is measured truth from a system that
demonstrably runs, not a declaration anyone had to maintain.

Order matters less than it looks - extraction writes files, it does not link
them - but `Transaction.install` measures each package as it lands and warns
when a soname it needs has no provider yet. Installing in order keeps those
warnings meaningful: one that appears anyway is a real missing provider.

WHY athenadria-base IS PINNED FIRST

There is no valid topological order, and pretending otherwise would be a lie
the first run exposes. athenadria-base is a monolith: it provides libc.so.6
and ld-linux, which every other package needs, and it also *consumes*
libasound, libgtk-3, libQt6Qml and 44 more, because it bundles programs that
link them. Measured honestly, 47 packages need it and it needs them back,
and the strongly-connected component that grows from those is 78 packages of
the 299. Its position inside that component is arbitrary: the first run put
it at 78 of 299, behind packages that cannot run without it.

So it is pinned to the front, which is what every distribution does when it
bootstraps: the loader and libc land before anything that needs them. The
remaining cycles are reported rather than smoothed over, so a cycle that is
new - a genuine packaging mistake rather than this known monolith - is
visible instead of absorbed.

WHY ONE TRANSACTION PER PACKAGE

A transaction exists to undo a failed change. Rolling 299 packages back into
an empty directory is not a recovery, it is a slower way to arrive at an
empty directory, and holding every replaced file for the whole run would cost
gigabytes of backups for a tree that started empty. Each package therefore
commits on its own, and a failure stops the run with the target left exactly
as far along as it got, which is what the caller can actually report.
"""

import os
import subprocess
import sys
import tarfile

MINERVA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
if MINERVA not in sys.path:
    sys.path.insert(0, MINERVA)

from minerva import db, export, pkg, transaction  # noqa: E402

REPO_DIR = "/var/cache/minerva/packages"
TARGET = "/mnt/athenadria"

# Packages that must not be carried onto an installed system. The exported
# set is a copy of this USB, so anything specific to running from a USB
# stick comes with it unless it is named here.
#
# A machine's own private packages are named in EXCLUDE_FILE instead, one
# per line (# starts a comment): this file is published, and their names
# need not be.
EXCLUDE_FILE = "/etc/athenadria/installer-exclude"


def read_exclude(path=EXCLUDE_FILE):
    """Package names listed in `path`; none if it does not exist."""
    try:
        with open(path) as f:
            lines = [l.split("#", 1)[0].strip() for l in f]
    except FileNotFoundError:
        return ()
    return tuple(l for l in lines if l)


EXCLUDE = read_exclude()

# Pinned to the front of the install order, before the measured ordering is
# applied to everything else. athenadria-base holds ld-linux and libc, and is
# in a cycle with 47 packages, so its measured position is arbitrary. See the
# module docstring.
FIRST = ("athenadria-base",)

# ---------------------------------------------------------------------------
# THE FHS SKELETON: THE SHAPE OF A ROOT THAT NO PACKAGE OWNS
#
# Stage 2 used to unpack 322 archives into a bare btrfs subvolume and leave a
# target that could not execute a single binary. Every package carries file
# CONTENTS; the shape of the root - which of /bin, /lib, /usr/lib64 are real
# directories and which are symlinks into /usr - is made by the LFS build
# itself, in section 7.5.1, and is recorded against no package at all. An
# audit of the live system against all 265764 recorded paths found 20 paths
# that nothing owns and that an installed system cannot do without.
#
# Nothing noticed because the failure is silent and total. The ELF interpreter
# of every dynamically linked program on this system is
# /lib64/ld-linux-x86-64.so.2, which athenadria-base installs as a symlink to
# ../lib/ld-linux-x86-64.so.2. That resolves only if /lib is a symlink to
# usr/lib. It was not: pulseaudio's archive carries a DIRECTORY member for
# /lib (it ships /lib/udev/rules.d/90-pulseaudio.rules), so /lib arrived as a
# real directory holding nothing but udev/, the loader was unreachable, and
# the first thing to run in the target - stage 3's chroot - failed with
# "No such file or directory" naming the program rather than the loader. The
# same thing happened at /usr/lib64, which glew carries as a directory member
# for its four GLEW files.
#
# So the skeleton has to exist BEFORE the first archive is unpacked, not
# after. Built first, the links are what those directory members land on:
# minerva's extractor writes each file beside its target and renames it into
# place, and both operations follow a symlinked parent, so /lib/udev/... and
# /usr/lib64/libGLEW.a resolve into /usr/lib where they belong, and tarfile's
# attempt to mkdir over the link fails harmlessly and leaves it alone. That is
# measured in tests/test_packages.py, both ways: with the skeleton the links
# survive and the files land in /usr/lib; without it the stray real
# directories come back.
#
# Deliberately NOT here: /boot and /home, which the disk stage creates and
# mounts; /dev, /etc, /run, /usr, /var and the rest, which packages do own;
# and /~, /build.log, /host-boot, /sources and /usr/var, which are debris of
# the machine Athenadria was built on and must not travel to an install.

# Real directories to make first, so no link below is ever left dangling.
# os.makedirs refuses to build a path through a dangling symlink, so a
# `lib -> usr/lib` made before usr/lib exists would break the very extraction
# it is meant to fix.
SKELETON_PARENTS = ("usr/bin", "usr/lib", "usr/sbin", "var")

# (link, target) in the order LFS makes them. Relative, except var/lock,
# which points into the tmpfs at /run and so cannot be.
SKELETON_LINKS = (
    ("bin", "usr/bin"),
    ("sbin", "usr/sbin"),
    ("lib", "usr/lib"),
    ("usr/lib64", "lib"),
    ("var/lock", "/run/lock"),
)

# (path, mode) for the directories nothing owns. The modes are the live
# system's own, read off it rather than chosen: /tmp and /var/tmp are 1777
# because the sticky bit is what stops users deleting each other's files.
# /proc and /sys read as 555 live, but that is the mode of the mounted
# filesystem's own root, not of the mount point underneath it, so they are
# made 0755 like every other mount point.
SKELETON_DIRS = (
    ("proc", 0o755), ("sys", 0o755), ("tmp", 0o1777), ("root", 0o755),
    ("mnt", 0o755), ("media", 0o755), ("srv", 0o755),
    ("var/tmp", 0o1777), ("var/local", 0o755), ("var/mail", 0o755),
    ("var/opt", 0o755),
)


class PackageError(Exception):
    """Raised for anything that should stop stage 2 before it writes."""


class Archive:
    """One archive in the repository, with what it claims to be."""

    def __init__(self, path, name, version, release):
        self.path = path
        self.name = name
        self.version = version
        self.release = release

    @property
    def fullversion(self):
        return f"{self.version}-{self.release}"

    def __repr__(self):
        return f"<{self.name} {self.fullversion}>"


def index_repository(repo_dir=REPO_DIR, skipped=None):
    """Every readable archive in `repo_dir`, grouped by package name.

    An unreadable or non-Minerva file is skipped rather than fatal: the
    directory is a cache - a half-written download or a stray note should not
    stop an install. Pass a list as `skipped` to learn which files those were:
    it gets (filename, reason) appended for each one.

    The reason used to be thrown away, which left two different situations
    looking identical. An archive that is present but unreadable is reported
    by select() as a package the repository "cannot supply", word for word
    the same as one that is absent - and --apply refuses the install either
    way. Nothing said the file was sitting right there, corrupt. Recording
    the reason is also what ruled a read failure out when the plan raised a
    false alarm on 2026-10-18; see InstalledSnapshot for what that turned out
    to be.
    """
    if not os.path.isdir(repo_dir):
        raise PackageError(f"no package repository at {repo_dir}")
    found = {}
    for entry in sorted(os.listdir(repo_dir)):
        if not entry.endswith(".zst") and not entry.endswith(".xz") \
                and not entry.endswith(".gz"):
            continue
        path = os.path.join(repo_dir, entry)
        try:
            meta = pkg.Archive(path).meta
        except (ValueError, OSError, tarfile.TarError) as exc:
            # tarfile.ReadError derives from TarError, not from OSError, so a
            # file that is named like an archive but is not one slipped past
            # the first version of this and crashed the whole plan.
            if skipped is not None:
                skipped.append((entry, f"{type(exc).__name__}: {exc}"))
            continue
        name = meta.get("name")
        if not name:
            if skipped is not None:
                skipped.append((entry, "no name= in its MINERVA member"))
            continue
        found.setdefault(name, []).append(
            Archive(path, name, meta.get("version", ""),
                    meta.get("release", "1")))
    return found


class InstalledSnapshot:
    """Every installed package's record, read in one pass at one moment.

    select() compares what the database says is installed against what the
    repository holds. Those are two reads of a system that another process
    can be changing, and on 2026-10-18 they disagreed. plan() listed the
    repository first and then read the database lazily, package by package,
    inside select(). A build script running at the same time installed two
    packages in between, so the listing predated their new archives while the
    database read postdated their new install records. The plan reported both
    as missing, named them at their NEW versions, and advised `minerva
    export` - while both archives sat in the repository, correct and
    readable. --apply refuses an incomplete set, so this blocks an install
    rather than merely printing something wrong.

    Reading the database FIRST and listing the repository second cannot fail
    that way. An install adds an archive and never deletes the one it
    supersedes, so a database read that has gone stale can only name a
    version whose archive is still present. The reverse order has no such
    guarantee, because a listing goes stale by MISSING a file.

    This class is the "first" half: constructing it does the reads, so they
    happen where plan() puts it rather than wherever select() gets around to
    them. It answers names() and get() so select() needs no changes and keeps
    working against a live Database too.
    """

    def __init__(self, source_db, exclude=EXCLUDE):
        self.entries = {}
        for name in source_db.names():
            if name in exclude:
                continue
            entry = source_db.get(name)
            # None means the record vanished between names() and get(), which
            # is the same race in miniature; a package that is not there is
            # not installed.
            if entry is not None:
                self.entries[name] = entry

    def names(self):
        return sorted(self.entries)

    def get(self, name):
        return self.entries.get(name)


def quick_missing(repo_dir=REPO_DIR, source_root="/", exclude=EXCLUDE):
    """Installed packages with no archive NAMED for their installed version.

    The installer's check before it erases a disk. plan() learns each
    archive's version by opening it - 366 archives, ~7 GiB, about a minute -
    so asking it on the Install screen left the screen silent for that long.
    `minerva export` names every archive name-version-release.mnv.zst, so the
    file name answers the same question in well under a second.

    It is a precheck, not the authority: a file with the right name could
    still be unreadable, and stage 2 runs plan() in full and refuses an
    incomplete set. Returns [(name, "version-release"), ...].
    """
    if not os.path.isdir(repo_dir):
        raise PackageError(f"no package repository at {repo_dir}")
    files = set(os.listdir(repo_dir))
    installed = InstalledSnapshot(db.Database(source_root), exclude)
    missing = []
    for name in installed.names():
        entry = installed.get(name)
        if entry is None or name in exclude:
            continue
        full = f"{entry.version}-{entry.release}"
        if not any(f"{name}-{full}.mnv{ext}" in files
                   for ext in (".zst", ".xz", ".gz")):
            missing.append((name, full))
    return missing


def select(source_db, repo, exclude=EXCLUDE):
    """Choose one archive per installed package. Returns (chosen, missing).

    `chosen` is a list of Archive, `missing` a list of (name, fullversion)
    for installed packages the repository cannot supply at the installed
    version. Deliberately exact: see the module docstring.
    """
    chosen, missing = [], []
    for name in sorted(source_db.names()):
        if name in exclude:
            continue
        entry = source_db.get(name)
        if entry is None:
            continue
        want = (entry.version, entry.release)
        match = [a for a in repo.get(name, ())
                 if (a.version, a.release) == want]
        if match:
            chosen.append(match[0])
        else:
            missing.append((name, f"{want[0]}-{want[1]}"))
    return chosen, missing


def find_cycles(names, deps_of):
    """Every group of packages that transitively need each other.

    Tarjan's algorithm, iterative so a deep chain cannot blow the stack.
    Returns the groups of two or more, largest first, each sorted by name.
    Single packages are not cycles and are left out.

    This exists so a cycle is reported rather than silently broken. One known
    group - the 78 packages around the athenadria-base monolith - is expected;
    a second one appearing later is a packaging mistake worth seeing.
    """
    wanted = set(names)
    index, low, on_stack, stack = {}, {}, set(), []
    groups, counter = [], [0]

    for root in sorted(wanted):
        if root in index:
            continue
        # (node, iterator over its successors)
        work = [(root, iter(sorted(n for n in deps_of(root)
                                   if n in wanted and n != root)))]
        index[root] = low[root] = counter[0]
        counter[0] += 1
        stack.append(root)
        on_stack.add(root)
        while work:
            node, it = work[-1]
            advanced = False
            for nxt in it:
                if nxt not in index:
                    index[nxt] = low[nxt] = counter[0]
                    counter[0] += 1
                    stack.append(nxt)
                    on_stack.add(nxt)
                    work.append((nxt, iter(sorted(
                        n for n in deps_of(nxt) if n in wanted and n != nxt))))
                    advanced = True
                    break
                if nxt in on_stack:
                    low[node] = min(low[node], index[nxt])
            if advanced:
                continue
            work.pop()
            if work:
                low[work[-1][0]] = min(low[work[-1][0]], low[node])
            if low[node] == index[node]:
                group = []
                while True:
                    w = stack.pop()
                    on_stack.discard(w)
                    group.append(w)
                    if w == node:
                        break
                if len(group) > 1:
                    groups.append(sorted(group))
    groups.sort(key=lambda g: (-len(g), g[0]))
    return groups


def install_order(names, deps_of, first=FIRST):
    """`names` sorted so a package follows the packages it links against.

    `deps_of(name)` returns the package names that one needs. `first` names
    packages pinned to the front regardless of what the measurement says,
    for the bootstrap case documented in the module docstring.

    Cycles are real here and not a mistake: athenadria-base both provides
    libc and consumes libgtk-3. A cycle is broken by name order so the result
    is deterministic - an installer that picks a different order each run
    cannot be debugged from its log - and find_cycles() reports which groups
    were broken that way.
    """
    wanted = set(names)
    pinned = [n for n in first if n in wanted]
    order, state = [], {}

    def successors(name):
        return [n for n in sorted(deps_of(name))
                if n in wanted and n != name and n not in pinned]

    # The pinned packages first, in the order given.
    for name in pinned:
        state[name] = "done"
        order.append(name)

    # Iterative, like find_cycles, and for the same reason: a recursive walk
    # raised RecursionError on a 3000-long chain. 299 packages never come
    # close, but two traversals of the same graph should not have different
    # limits, and the one that is harder to reason about should not be the
    # one that breaks.
    for root in sorted(wanted):
        if state.get(root):
            continue
        work = [(root, iter(successors(root)))]
        state[root] = "open"
        while work:
            name, it = work[-1]
            advanced = False
            for need in it:
                mark = state.get(need)
                if mark is None:
                    state[need] = "open"
                    work.append((need, iter(successors(need))))
                    advanced = True
                    break
                # "open" means a cycle: the caller already in it finishes it.
            if advanced:
                continue
            work.pop()
            state[name] = "done"
            order.append(name)
    return order


def audit_cache(source_root="/", repo_dir=REPO_DIR, exclude=EXCLUDE):
    """Does the cache hold, for each installed package, what is installed?

    Returns a list of (name, fullversion, status, detail), status being one
    of "ok", "owed", "absent" or "unreadable". Reads archive headers only -
    no payload is decompressed - so it costs about as much as indexing the
    repository.

    This replaced a timestamp rule: artifact older than the install that
    produced it. That rule was the wrong proxy twice over, and both ways were
    measured on 2026-10-19 rather than argued.

      * It cried wolf. `minerva build` writes the artifact and THEN records
        the install, so a freshly built package's artifact is ALWAYS a few
        seconds older than its install epoch - 11 s for orrery, 1 s for
        orrery3d. Both were flagged as shipping "an incomplete set" while
        every one of their 36 digests matched.
      * It missed the real thing. athenadria-base's build.py was edited and
        its digest re-recorded, never reinstalled, so its artifact stayed
        "newer than the install" and looked fine - while the cached archive
        still carried the build.py from before the /usr/local lint fix. A
        fresh install from this cache would have rejected six of
        Athenadria's own recipes.

    Comparing content instead of times answers the question the installer
    actually asks. Three kinds of difference are NOT debt, and each one is a
    case the first full export already had to reason about:

      * db.VOLATILE - caches regenerated after install (gschemas.compiled,
        the icon theme caches). Export leaves them out on purpose and the
        installer regenerates them in the target.
      * a record with no digest. /dev/fuse is a character device: no content
        to hash, nothing recorded, devtmpfs makes it on any running system.
      * a path the archive carries as a symlink. /usr/local/bin/ivpn was
        recorded as a regular file and ivpn later replaced it with a link to
        /usr/bin/ivpn; export ships what is installed, which is the link.
    """
    source = db.Database(source_root)
    installed = InstalledSnapshot(source, exclude)
    findings = []
    for name in installed.names():
        entry = installed.get(name)
        want = f"{entry.version}-{entry.release}"
        art = os.path.join(repo_dir, f"{name}-{want}{pkg.EXT}.zst")
        if not os.path.isfile(art):
            findings.append((name, want, "absent", ["no archive at this version"]))
            continue
        try:
            archive = pkg.Archive(art)
        except (ValueError, OSError, tarfile.TarError) as exc:
            findings.append((name, want, "unreadable",
                             [f"{type(exc).__name__}: {exc}"]))
            continue
        have = {path: (kind, digest) for kind, digest, path in archive.records}
        differ = []
        for kind, digest, path in entry.records:
            if kind != pkg.KIND_FILE or not digest or path in db.VOLATILE:
                continue
            got = have.get(path)
            if got is None:
                differ.append(f"{path} (not in the archive)")
            elif got[0] == pkg.KIND_LINK:
                continue
            elif got[1] != digest:
                differ.append(path)
        findings.append((name, want, "owed" if differ else "ok", differ))
    return findings


def plan(target=TARGET, repo_dir=REPO_DIR, source_root="/", exclude=EXCLUDE,
         skipped=None):
    """What stage 2 would install, in order.

    Returns (ordered, missing, unmeasured, cycles). Reads only; writes
    nothing. `unmeasured` names packages with no measured dependencies, whose
    place in the order is therefore alphabetical rather than derived.
    `cycles` are the dependency groups the ordering had to break. Pass a list
    as `skipped` to also collect the repository files that could not be read.
    """
    source = db.Database(source_root)
    # The database is read HERE, in full, BEFORE the repository is listed.
    # The order is the fix for a real false alarm and is not interchangeable:
    # see InstalledSnapshot. Do not move this below index_repository.
    installed = InstalledSnapshot(source, exclude)
    repo = index_repository(repo_dir, skipped=skipped)
    chosen, missing = select(installed, repo, exclude)

    by_name = {a.name: a for a in chosen}

    # No try/except here on purpose. db.deps already returns an empty Deps for
    # a package with no deps file, so the only thing a blanket catch can hide
    # is a mistake in this code - and it hid one: `packages` is a property,
    # and calling it as a method raised TypeError, which the catch turned into
    # "no dependencies" for every package. The install order came out
    # alphabetical, with athenadria-base - which provides libc - at position
    # 11 of 299, and nothing said a word.
    def deps_of(name):
        return source.deps(name).packages

    ordered = [by_name[n] for n in install_order(by_name.keys(), deps_of)
               if n in by_name]
    unmeasured = sorted(n for n in by_name if not source.deps(n).measured)
    cycles = find_cycles(by_name.keys(), deps_of)
    return ordered, missing, unmeasured, cycles


def check_target(target=TARGET):
    """Refuse a target that is not a mounted, empty-enough filesystem."""
    if not os.path.isdir(target):
        raise PackageError(f"{target} does not exist; run the disk stage first")
    if not os.path.ismount(target):
        raise PackageError(f"{target} is not a mount point; run the disk "
                           f"stage first")
    if os.path.isdir(os.path.join(target, "var/lib/minerva/db")) and \
            os.listdir(os.path.join(target, "var/lib/minerva/db")):
        raise PackageError(f"{target} already has an installed package "
                           f"database; it is not a fresh target")
    # The disk stage creates these; their absence means it did not finish.
    for sub in ("home",):
        if not os.path.ismount(os.path.join(target, sub)):
            raise PackageError(f"{target}/{sub} is not mounted; the disk "
                               f"stage did not finish")
    return True


def skeleton_plan(target=TARGET):
    """What the skeleton needs in `target`. Reads only, writes nothing.

    Returns a list of (state, kind, path, detail). `state` is "ok" for what
    is already right, "make" for what is missing, and "conflict" for a path
    that exists as the wrong kind of thing - a real directory where a symlink
    belongs, which is exactly the damage this function exists to prevent.
    A conflict is reported, never repaired: by the time one appears, files
    have been unpacked into the wrong tree and only an operator can say
    whether they are duplicates or the only copy.
    """
    out = []

    def rel(p):
        return os.path.join(target, p)

    for p in SKELETON_PARENTS:
        full = rel(p)
        if os.path.islink(full) or not os.path.isdir(full):
            out.append(("make" if not os.path.lexists(full) else "conflict",
                        "dir", p, "0755"))
        else:
            out.append(("ok", "dir", p, "0755"))

    for link, dest in SKELETON_LINKS:
        full = rel(link)
        if os.path.islink(full):
            got = os.readlink(full)
            out.append(("ok" if got == dest else "conflict", "link", link,
                        dest if got == dest else f"{dest}, but points to {got}"))
        elif os.path.lexists(full):
            what = "a directory" if os.path.isdir(full) else "a file"
            out.append(("conflict", "link", link,
                        f"{dest}, but {link} is already {what}"))
        else:
            out.append(("make", "link", link, dest))

    for p, mode in SKELETON_DIRS:
        full = rel(p)
        if os.path.islink(full) or (os.path.lexists(full)
                                    and not os.path.isdir(full)):
            out.append(("conflict", "dir", p, f"{mode:04o}, but it is not a "
                                              f"directory"))
        elif os.path.isdir(full):
            out.append(("ok", "dir", p, f"{mode:04o}"))
        else:
            out.append(("make", "dir", p, f"{mode:04o}"))

    return out


def make_skeleton(target=TARGET, dry_run=True, say=None):
    """Build the FHS skeleton in `target`. Returns the paths it created.

    Must run before the first archive is unpacked; see the module comment on
    THE FHS SKELETON for what goes wrong when it does not. Idempotent, so a
    re-run after a failed install is safe. Raises PackageError on a conflict
    rather than deleting anything.
    """
    say = say or (lambda *_a: None)
    steps = skeleton_plan(target)

    bad = [s for s in steps if s[0] == "conflict"]
    if bad:
        lines = "\n".join(f"  {kind} {path}: expected {detail}"
                          for _, kind, path, detail in bad)
        raise PackageError(
            f"{target} already has {len(bad)} skeleton path(s) of the wrong "
            f"kind:\n{lines}\n"
            f"Packages have been unpacked into a root without a skeleton. "
            f"Nothing here is safe to delete automatically - a real directory "
            f"where a link belongs may hold the only copy of a file.")

    todo = [s for s in steps if s[0] == "make"]
    if not todo:
        say(f"  skeleton already correct ({len(steps)} paths)")
        return []

    made = []
    for _, kind, path, detail in todo:
        full = os.path.join(target, path)
        if dry_run:
            say(f"  would make  {kind:4} {path}  {detail}")
            made.append(path)
            continue
        if kind == "link":
            os.symlink(detail, full)
        else:
            mode = int(detail, 8)
            os.makedirs(full, exist_ok=True)
            # makedirs applies the umask; the sticky bit on /tmp survives
            # only an explicit chmod.
            os.chmod(full, mode)
        say(f"  {kind:4} {path}  {detail}")
        made.append(path)
    return made


def total_bytes(archives):
    """How much archive has to be read, for a progress figure that is real."""
    return sum(os.path.getsize(a.path) for a in archives)


def install_all(archives, target=TARGET, dry_run=True, say=None, force=False):
    """Install `archives` into `target`, in the order given.

    dry_run defaults to True: a caller that forgets to say what it wants
    gets the harmless behaviour.
    """
    say = say or (lambda *_a: None)
    if dry_run:
        for i, a in enumerate(archives, 1):
            say(f"  [{i}/{len(archives)}] would install {a.name} "
                f"{a.fullversion}")
        return []

    # Before anything is unpacked, not after: the archives carry directory
    # members for /lib and /usr/lib64 that land ON these links.
    make_skeleton(target, dry_run=False, say=say)

    database = db.Database(target)
    database.ensure()
    done = []
    for i, a in enumerate(archives, 1):
        size = os.path.getsize(a.path) / (1024 * 1024)
        say(f"  [{i}/{len(archives)}] {a.name} {a.fullversion}  "
            f"({size:.1f} MiB)")
        tx = transaction.Transaction(root=target, verbose=False)
        try:
            tx.install(a.path, force=force)
            tx.commit()
        except Exception as exc:                # noqa: BLE001
            raise PackageError(
                f"{a.name} {a.fullversion} failed to install: {exc}\n"
                f"  {len(done)} of {len(archives)} packages were installed "
                f"before this") from exc
        done.append(a)
    return done


def regenerate_commands(target=TARGET):
    """The cache-rebuild commands export left for the installer, as argv.

    export.py leaves gschemas.compiled and the icon caches out of every
    archive because any install rewrites them. They have to be rebuilt once
    the whole set is in place, and inside the target, using the target's own
    tools - the host's may be a different version.
    """
    return [["chroot", target] + list(argv)
            for argv in export.REGENERATE_WITH]


def regenerate(target=TARGET, dry_run=True, say=None):
    """Rebuild the left-out caches in the target. Returns [(argv, rc)]."""
    say = say or (lambda *_a: None)
    out = []
    for argv in regenerate_commands(target):
        if dry_run:
            say(f"  would run  {' '.join(argv)}")
            out.append((argv, None))
            continue
        p = subprocess.run(argv, capture_output=True, text=True)
        # A missing tool here is not fatal: a target without gtk has no icon
        # cache to rebuild. A tool that runs and fails is reported.
        say(f"  {'ok  ' if p.returncode == 0 else 'rc=' + str(p.returncode)}"
            f"  {' '.join(argv)}")
        if p.returncode != 0 and p.stderr.strip():
            say(f"       {p.stderr.strip().splitlines()[0]}")
        out.append((argv, p.returncode))
    return out
