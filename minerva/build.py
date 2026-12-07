# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
"""Building a package from a recipe.

Fetch -> verify -> extract -> prepare() -> build() -> stage() -> archive.

Sources are verified against their recorded digests before anything is
unpacked, and a build never writes to the live system: stage() installs into a
staging directory which becomes the package root.
"""

import errno
import fcntl
import hashlib
import json
import os
import shutil
import tarfile
import urllib.request
import zipfile

from . import diagnose, elf, pkg, provenance
from .recipe import Recipe, RecipeError

CACHE = "/var/cache/minerva/sources"
WORK = "/var/tmp/minerva"
OUTDIR = "/var/cache/minerva/packages"


def _is_url(s):
    """Whether a source entry is a URL to fetch rather than a local file."""
    return "://" in s


def _cache_path(cache, src):
    """Where a source is cached. Keyed on the whole URL, not the filename.

    Upstreams that name a release archive after the tag collide otherwise:
    every KhronosGroup repo tagged vulkan-sdk-<version> downloads under the
    same name, and the first one fetched would be served to the rest. The
    short digest separates them; the readable basename is kept underneath it.
    """
    base = os.path.basename(src.split("?")[0])
    key = hashlib.sha256(src.encode("utf-8")).hexdigest()[:12]
    return os.path.join(cache, key, base)


def fetch(recipe, cache=CACHE, say=print, verify=True):
    """Download or copy every source, verifying digests. Returns local paths.

    `verify=False` is for version bumps only: the recipe still carries the
    previous release's digest, so there is nothing to check against yet. The
    digest is recorded from what arrives and enforced on the subsequent build.
    """
    os.makedirs(cache, exist_ok=True)
    sums = recipe.sha256 if verify else []
    local = []
    for i, src in enumerate(recipe.sources):
        want = sums[i] if i < len(sums) else None
        dest = _cache_path(cache, src)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        if _is_url(src):
            # A bump has no digest to check yet, so a cached file cannot be
            # trusted to be the release being bumped to - fetch it again.
            stale = not verify
            if stale or not os.path.isfile(dest) or (want and pkg.hash_file(dest) != want):
                say(f"  fetching {os.path.basename(dest)}")
                tmp = dest + ".part"
                with urllib.request.urlopen(src, timeout=120) as r, open(tmp, "wb") as f:
                    shutil.copyfileobj(r, f)
                os.replace(tmp, dest)
        else:
            origin = src if os.path.isabs(src) else os.path.join(recipe.dir, src)
            if not os.path.isfile(origin):
                raise RecipeError(f"{recipe.name}: source not found: {src}")
            shutil.copy2(origin, dest)

        if want:
            got = pkg.hash_file(dest)
            if got != want:
                raise RecipeError(
                    f"{recipe.name}: digest mismatch for {os.path.basename(dest)}\n"
                    f"    expected {want}\n    got      {got}")
        local.append(dest)
    return local


def unpack(paths, workdir, say=print):
    """Extract each source into `workdir`, or copy it if it is not an archive.

    A source that is not an archive is a patch or a config file, and copying
    it is the right thing rather than an error.
    """
    for path in paths:
        name = os.path.basename(path)
        try:
            if tarfile.is_tarfile(path):
                say(f"  unpacking {name}")
                with tarfile.open(path) as tar:
                    tar.extractall(workdir, filter="tar")
                continue
            if zipfile.is_zipfile(path):
                say(f"  unpacking {name}")
                with zipfile.ZipFile(path) as z:
                    z.extractall(workdir)
                continue
        except (tarfile.TarError, zipfile.BadZipFile) as exc:
            raise RecipeError(f"cannot unpack {name}: {exc}") from exc
        shutil.copy2(path, os.path.join(workdir, name))




def _report_patches(patchlog, say):
    """Say which recipe patches applied, and which no longer needed to.

    A STALE line is the useful one: the defect that patch exists for is gone,
    so it is now either dead weight or actively overwriting something upstream
    has fixed.
    """
    try:
        with open(patchlog, encoding="utf-8") as fh:
            rows = [ln.rstrip("\n").split("\t", 1) for ln in fh if "\t" in ln]
    except OSError:
        return
    for state, label in rows:
        if state == "APPLIED":
            say(f"    patched: {label}")
        else:
            say(f"    STALE:   {label}")
            say(f"             the defect is gone - upstream looks fixed, "
                f"so this patch can probably be removed")


def _lock_tag(workroot, tag):
    """Take the exclusive build lock for `tag`, or refuse if it is held.

    The workdir is wiped at the start of every build, so a second build of the
    same tag destroys the first one mid-compile (orcaslicer 2.5.3-2: Leaena's
    blessed update started while a manual build was running). The lock is a
    flock on <workroot>/<tag>.lock; the kernel drops it when the holder exits,
    however it exits, so a crashed build never leaves a stale lock behind.
    The file itself is left in place - unlinking it would race a new locker.
    Returns the open fd; closing it releases the lock.
    """
    os.makedirs(workroot, exist_ok=True)
    path = os.path.join(workroot, f"{tag}.lock")
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as exc:
        if exc.errno not in (errno.EWOULDBLOCK, errno.EAGAIN):
            os.close(fd)
            raise
        holder = os.pread(fd, 32, 0).decode(errors="replace").strip()
        os.close(fd)
        who = f" (pid {holder})" if holder.isdigit() else ""
        raise RecipeError(f"{tag} is already being built{who}; "
                          f"wait for it to finish")
    os.ftruncate(fd, 0)
    os.pwrite(fd, f"{os.getpid()}\n".encode(), 0)
    return fd


def build(recipe_path, outdir=OUTDIR, workroot=WORK, keep=False, say=print):
    """Build a recipe. Returns the path of the archive produced.

    Two builds of the same name-version-release cannot run at once; the second
    is refused with a RecipeError (see _lock_tag). Different tags do not block
    each other.
    """
    recipe = Recipe(recipe_path)
    tag = f"{recipe.name}-{recipe.version}-{recipe.release}"
    lock = _lock_tag(workroot, tag)
    try:
        return _build(recipe, tag, outdir, workroot, keep, say)
    finally:
        os.close(lock)


def _build(recipe, tag, outdir, workroot, keep, say):
    workdir = os.path.join(workroot, tag)
    stage = os.path.join(workdir, ".stage")

    shutil.rmtree(workdir, ignore_errors=True)
    os.makedirs(stage, exist_ok=True)

    say(f"building {tag}")
    sources = fetch(recipe, say=say)
    unpack(sources, workdir, say=say)

    logpath = os.path.join(workroot, f"{tag}.log")
    patchlog = os.path.join(workroot, f"{tag}.patches")
    os.makedirs(workroot, exist_ok=True)
    try:
        os.remove(patchlog)
    except OSError:
        pass
    try:
        with open(logpath, "w", encoding="utf-8") as log:
            if "prepare" in recipe.functions:
                say("  prepare()")
                recipe.run("prepare", workdir, stage, log=log, patch_log=patchlog)
                _report_patches(patchlog, say)
            if "build" in recipe.functions:
                say("  build()")
                recipe.run("build", workdir, stage, log=log)
            say("  stage()")
            recipe.run("stage", workdir, stage, log=log)
    except RecipeError:
        # Name the CLASS of failure. The exception already carries the tail;
        # this reads the whole log, where the first error usually is.
        try:
            with open(logpath, encoding="utf-8") as fh:
                diagnose.report(fh.read(), say=say)
        except OSError:
            pass
        raise

    if not any(os.scandir(stage)):
        raise RecipeError(f"{recipe.name}: stage() produced no files")

    # The info directory index is shared by every package with info pages and
    # is regenerated by install-info, so no package may own it. gpgme 2.2.0
    # was refused because `which` already claimed it.
    info_dir = os.path.join(stage, "usr/share/info/dir")
    if os.path.isfile(info_dir):
        os.unlink(info_dir)

    _lint(recipe, stage, say)

    # Record how this package was built -- recipe, source digests, toolchain
    # and build flags -- hashed into an input_id that two reproducible builds
    # share. deps is empty in v1; populate it later from the measured graph.
    env = {k: os.environ[k] for k in provenance.ENV_KEYS if k in os.environ}
    env.setdefault("MAKEFLAGS", f"-j{os.cpu_count() or 1}")
    prov_text = json.dumps(provenance.attest(recipe, env, deps={}), sort_keys=True)

    archive = pkg.create(stage, recipe.metadata(), recipe.text, outdir,
                         provenance_text=prov_text)
    say(f"  {os.path.basename(archive)}")
    if not keep:
        shutil.rmtree(workdir, ignore_errors=True)
    return archive


def _lint(recipe, stage, say):
    """Reject staged trees with defects this system has actually suffered."""
    problems = []

    # Config under /usr/etc means the build ignored --sysconfdir=/etc. Six
    # packages on this system did exactly that, so edits to /etc are silently
    # ignored by bluez, cups and others.
    stray = os.path.join(stage, "usr/etc")
    if os.path.isdir(stray):
        problems.append("installs configuration into /usr/etc "
                        "(pass --sysconfdir=/etc)")

    # Files under /usr/local mean the build ignored --prefix=/usr. Minerva owns
    # /usr; /usr/local is for things it does not manage, so a package landing
    # there installs software nothing can find. A single stray `#` mid-line in
    # a recipe's meson invocation is enough to cause it, by commenting out the
    # --prefix that followed.
    # Athenadria's own tools are the exception and say so with
    # options=(local): orrery, orrery3d, julian, rice, holidays and minerva3d
    # belong in /usr/local because they are this system's software, not part
    # of the packaged base. An accident cannot declare itself, so only the
    # declaration is believed.
    local = os.path.join(stage, "usr/local")
    if os.path.isdir(local) and "local" not in recipe.arrays["options"]:
        count = sum(len(f) for _r, _d, f in os.walk(local))
        if count:
            problems.append(f"installs {count} file(s) under /usr/local "
                            "(the build ignored --prefix=/usr; "
                            "add options=(local) if intended)")

    # A shared library with no headers and no pkg-config file cannot be built
    # against - that is how libx264 became unusable here.
    libdir = os.path.join(stage, "usr/lib")
    if os.path.isdir(libdir):
        shared = [f for f in os.listdir(libdir) if ".so" in f]
        if shared:
            has_headers = os.path.isdir(os.path.join(stage, "usr/include"))
            has_pc = os.path.isdir(os.path.join(libdir, "pkgconfig"))
            if not has_headers and not has_pc and "nodev" not in recipe.arrays["options"]:
                noun = "library" if len(shared) == 1 else "libraries"
                problems.append(
                    f"ships {len(shared)} shared {noun} but no headers or "
                    ".pc file (add options=(nodev) if intended)")

    # A RUNPATH pointing into the build tree makes a binary that works on the
    # machine that built it and nowhere else. It happens whenever a package is
    # built against dependencies in a scratch prefix instead of installed ones,
    # which is the only way to build a new dependency chain without root.
    leaked = _leaked_runpaths(stage)
    if leaked:
        shown = ", ".join(sorted(leaked)[:3])
        problems.append(f"{len(leaked)} file(s) carry a RUNPATH into the "
                        f"build tree ({shown})")

    if problems:
        raise RecipeError(recipe.name + ": " + "; ".join(problems))
    say("  lint ok")


def _leaked_runpaths(stage):
    """Staged files whose RUNPATH names a directory that will not exist.

    Only absolute entries are judged. `$ORIGIN`-relative ones are correct by
    construction, and a path under /usr, /lib or /opt is a real install
    location. Anything else - the stage itself, /var/tmp/minerva, a scratch
    prefix under /tmp or /home - is a reference to the build machine.
    """
    bad = set()
    for root, _dirs, files in os.walk(stage):
        for name in files:
            path = os.path.join(root, name)
            if os.path.islink(path) or not os.path.isfile(path):
                continue
            try:
                binary = elf.read(path)
            except Exception:
                continue          # not an ELF, or unreadable: not our business
            if binary is None:
                continue
            for entry in getattr(binary, "runpath", ()) or ():
                if not entry.startswith("/"):
                    continue
                if entry.split("/")[1] in ("usr", "lib", "lib64", "opt"):
                    continue
                bad.add("/" + os.path.relpath(path, stage))
    return bad
