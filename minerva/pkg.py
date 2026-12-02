# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
"""Minerva package archives.

A built package is a compressed tar containing:

    MINERVA     format marker and key=value metadata
    MANIFEST    one record per path: kind<TAB>sha256<TAB>path
    root/...    the file tree, rooted at /

The manifest is generated from the staged tree rather than trusted from the
recipe, so what the archive claims to contain and what it actually contains
cannot drift apart.
"""

import hashlib
import io
import os
import tarfile

FORMAT = "minerva-1"
EXT = ".mnv"

KIND_FILE, KIND_DIR, KIND_LINK = "f", "d", "l"

# zstd matches the rest of Athenadria, but fall back rather than fail on a
# host whose Python lacks it.
_MODES = [("w:zst", ".zst"), ("w:xz", ".xz"), ("w:gz", ".gz")]


def hash_file(path):
    """`path`'s sha256, read in 1 MiB chunks so a 450 MiB package fits in
    memory."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def scan_stage(stage):
    """Walk a staged tree and produce (kind, digest, installed_path) records."""
    stage = stage.rstrip("/")
    records = []
    for dirpath, dirnames, filenames in os.walk(stage):
        dirnames.sort()
        for name in sorted(dirnames):
            full = os.path.join(dirpath, name)
            rel = "/" + os.path.relpath(full, stage)
            if os.path.islink(full):
                records.append((KIND_LINK, os.readlink(full), rel))
            else:
                records.append((KIND_DIR, "-", rel))
        for name in sorted(filenames):
            full = os.path.join(dirpath, name)
            rel = "/" + os.path.relpath(full, stage)
            if os.path.islink(full):
                records.append((KIND_LINK, os.readlink(full), rel))
            else:
                records.append((KIND_FILE, hash_file(full), rel))
    # Directories first so extraction order is sane, then files.
    records.sort(key=lambda r: (r[0] != KIND_DIR, r[2]))
    return records


def _meta_blob(meta):
    """The MINERVA member: key=value lines, sorted so two builds of the same
    tree produce the same bytes."""
    return "".join(f"{k}={meta[k]}\n" for k in sorted(meta)).encode("utf-8")


def _manifest_blob(records):
    """The MANIFEST member: kind, digest and path, one record per line."""
    return "".join(f"{k}\t{d}\t{p}\n" for k, d, p in records).encode("utf-8")


def create(stage, meta, recipe_text, outdir, provenance_text=None):
    """Build an archive from a staged tree. Returns the archive path.

    The archive is written under a temporary name and moved into place, so
    the final name never exists holding a partial archive. It used to be
    written straight to the final name, which meant that for as long as a
    build or an export ran - minutes, for the 2.9 GB base package - the cache
    held a file named exactly like a finished package whose contents were a
    truncated tarball. Anything reading the cache in that window, the
    installer's repository index above all, saw a corrupt archive and could
    only report the package as unsuppliable.

    A hard kill still leaves the temporary file behind, which is why its name
    cannot end in .zst, .xz or .gz: a reader scanning the cache by suffix
    must not mistake it for a package. Nothing sweeps those up, deliberately
    - a stale one is inert, and deleting files that match a pattern in a
    directory another build may be writing to is the more dangerous move.
    """
    records = scan_stage(stage)
    meta = dict(meta)
    meta["format"] = FORMAT
    meta["files"] = str(sum(1 for r in records if r[0] != KIND_DIR))

    base = f"{meta['name']}-{meta['version']}-{meta.get('release', '1')}{EXT}"
    os.makedirs(outdir, exist_ok=True)

    last = None
    for mode, suffix in _MODES:
        out = os.path.join(outdir, base + suffix)
        # The pid keeps two concurrent builds of the same package apart.
        tmp = f"{out}.part-{os.getpid()}"
        try:
            with tarfile.open(tmp, mode) as tar:
                _add_blob(tar, "MINERVA", _meta_blob(meta))
                _add_blob(tar, "MANIFEST", _manifest_blob(records))
                if recipe_text:
                    _add_blob(tar, "RECIPE", recipe_text.encode("utf-8"))
                if provenance_text:
                    _add_blob(tar, "PROVENANCE", provenance_text.encode("utf-8"))
                tar.add(stage, arcname="root", recursive=True)
            # Explicit, so an artifact's mode does not depend on the umask
            # the build happened to run under. Every existing artifact in the
            # cache is already 0644.
            os.chmod(tmp, 0o644)
            # Same directory, so this is a rename rather than a copy: the
            # final name goes from not existing to naming a complete archive,
            # with no state in between that a reader can observe.
            os.replace(tmp, out)
            return out
        except (tarfile.CompressionError, ValueError, RuntimeError) as exc:
            last = exc
        finally:
            # Runs for the fallback above, for the success path - where
            # os.replace has already moved the file, so there is nothing to
            # remove - and for anything not caught at all, KeyboardInterrupt
            # included. A partial archive is never left under either name.
            if os.path.lexists(tmp):
                os.unlink(tmp)
    raise RuntimeError(f"no usable compression available: {last}")


def _add_blob(tar, name, data):
    """Add `data` to the archive as a 0644 regular file called `name`."""
    info = tarfile.TarInfo(name)
    info.size = len(data)
    info.mode = 0o644
    tar.addfile(info, io.BytesIO(data))


def _install_filter(member, dest_path):
    """tarfile's "tar" filter, minus its stripping of setuid/setgid bits, and
    installing as root rather than as whoever built the archive.

    The "tar" filter blocks absolute paths and escapes out of the destination,
    which is worth keeping, but it also silently clears setuid and setgid.
    Every Minerva install went through it, so upgrading sudo, Xorg or
    unix_chkpwd would have produced copies that cannot do their job: sudo
    unable to become root, the desktop unable to start, every password
    rejected. Archives are built locally from staged trees, so the modes in
    them are the modes the recipe asked for.

    OWNERSHIP IS NOT THE BUILDER'S, IT IS ROOT'S.

    An archive is a tar of a staged tree, so every entry records the user who
    ran the build - athenadriauser, uid 1001. tarfile extracting as root
    honours that, by name, so a package's files landed owned by uid 1001.
    Mostly that is only wrong on paper. For a setuid program it is total:
    polkit's agent helper installed as `-rwsr-xr-x athenadriauser`, which is
    setuid to a normal user, and it refuses to run at all ("needs to be
    setuid root"). It was the first setuid file Minerva had ever shipped, so
    nothing had caught this before - the other 23 setuid binaries on this
    system predate Minerva and are root's already.

    Forcing uid/gid 0 here rather than chowning afterwards keeps it on the
    one path every extraction already goes through, and tarfile chowns before
    it chmods, so the setuid bit still lands. Below root this is a no-op:
    tarfile only chowns when euid is 0, so an unprivileged extraction into a
    staging prefix still produces the builder's own files.

    A package that genuinely needs a file owned by a service account cannot
    say so yet - there is no ownership field in a recipe. Where that comes up
    the recipe has to work in modes instead, the way polkit's does for
    /etc/polkit-1/rules.d.
    """
    checked = tarfile.tar_filter(member, dest_path)
    if checked is None:
        return None
    return checked.replace(mode=member.mode, uid=0, gid=0,
                           uname="root", gname="root", deep=False)


class Archive:
    """A built package on disk, read without extracting it.

    Construction reads only the three header members, so asking an archive
    what it contains costs no disk space and no temporary directory. The
    payload is touched only by extract() and modes().
    """

    def __init__(self, path):
        self.path = path
        self.meta = {}
        self.records = []
        self.recipe = None
        self.provenance = None
        self._read_headers()

    def _read_headers(self):
        """Read MINERVA, MANIFEST and RECIPE without extracting the payload.

        A file that is a tarball but not a Minerva package raises ValueError
        here, so an Archive object either describes a real package or does
        not exist.
        """
        with tarfile.open(self.path, "r:*") as tar:
            for name, setter in (("MINERVA", self._set_meta),
                                 ("MANIFEST", self._set_manifest),
                                 ("RECIPE", self._set_recipe),
                                 ("PROVENANCE", self._set_provenance)):
                try:
                    member = tar.extractfile(name)
                except KeyError:
                    continue
                if member is not None:
                    setter(member.read().decode("utf-8", "replace"))
        if self.meta.get("format") != FORMAT:
            raise ValueError(f"{self.path}: not a {FORMAT} package")

    def _set_meta(self, text):
        """Parse the MINERVA member into self.meta."""
        for line in text.splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                self.meta[k] = v

    def _set_manifest(self, text):
        """Parse the MANIFEST member into self.records."""
        for line in text.splitlines():
            parts = line.split("\t", 2)
            if len(parts) == 3:
                self.records.append(tuple(parts))

    def _set_recipe(self, text):
        """Keep the embedded recipe verbatim."""
        self.recipe = text

    def _set_provenance(self, text):
        """Keep the embedded provenance attestation (JSON) verbatim."""
        self.provenance = text

    @property
    def name(self):
        return self.meta.get("name")

    @property
    def fullversion(self):
        return f"{self.meta.get('version')}-{self.meta.get('release', '1')}"

    def paths(self):
        """Every path the archive would install."""
        return [p for _, _, p in self.records]

    def modes(self):
        """{installed path: st_mode} for the regular files in the payload."""
        out = {}
        with tarfile.open(self.path, "r:*") as tar:
            for member in tar:
                if member.isfile() and member.name.startswith("root/"):
                    out["/" + member.name[len("root/"):]] = member.mode
        return out

    def extract(self, root, paths=None):
        """Extract the payload into `root`. Returns paths written."""
        written = []
        wanted = None if paths is None else set(paths)
        with tarfile.open(self.path, "r:*") as tar:
            for member in tar:
                if not member.name.startswith("root/"):
                    continue
                target = "/" + member.name[len("root/"):]
                if not target or target == "/":
                    continue
                if wanted is not None and target not in wanted:
                    continue
                rel = member.name[len("root/"):]
                if member.isfile():
                    # Write beside the target, then rename over it. Writing
                    # into the existing file fails with "Text file busy" when
                    # it is a running program (conky, clipnotify), and a
                    # rename is atomic: nothing ever sees a half-written file.
                    # The running process keeps the old inode until it exits.
                    head, tail = os.path.split(rel)
                    tmp_rel = os.path.join(head, f".minerva-new.{os.getpid()}.{tail}")
                    tar.extract(member.replace(name=tmp_rel, deep=False),
                                path=root, set_attrs=True, filter=_install_filter)
                    os.replace(os.path.join(root, tmp_rel), os.path.join(root, rel))
                elif member.islnk():
                    # A hardlink: the second and later names of one inode.
                    # Made with os.link rather than handed to tarfile,
                    # because tarfile resolves linkname relative to the
                    # extraction path and the name was just rewritten to
                    # strip the "root/" prefix while linkname still carried
                    # it. tarfile then could not find the target and quietly
                    # extracted a FULL COPY of it instead - so an archive
                    # that correctly stored git's 146 names on one inode
                    # installed as 3 GiB of identical copies, undoing the
                    # whole reason export.py hardlinks into its stage.
                    src_rel = member.linkname
                    if src_rel.startswith("root/"):
                        src_rel = src_rel[len("root/"):]
                    src = os.path.join(root, src_rel)
                    dest = os.path.join(root, rel)
                    os.makedirs(os.path.dirname(dest), exist_ok=True)
                    if os.path.lexists(dest):
                        os.unlink(dest)
                    try:
                        os.link(src, dest)
                    except OSError:
                        # Across filesystems, or the target is not there yet.
                        # A copy is wrong but better than a missing file, and
                        # the manifest digest still has to match.
                        member.name = rel
                        tar.extract(member, path=root, set_attrs=True,
                                    filter=_install_filter)
                else:
                    member.name = rel
                    tar.extract(member, path=root, set_attrs=True, filter=_install_filter)
                written.append(target)
        return written
