#!/usr/bin/env python3
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
"""Add file records to an installed package's manifest.

WHY THIS EXISTS

Six of minerva's own modules were never recorded by any package:

    cascade.py  diagnose.py  export.py  graph.py  rerecord.py  test_minerva.py

They were added to /usr/lib/minerva after athenadria-base was imported, and
nothing recorded them. `minerva export` ships only what a package's manifest
claims, so the cached athenadria-base archive does not contain them - which
means a fresh install gets a minerva whose cli.py cannot even be imported:

    ImportError: cannot import name 'cascade' from 'minerva'

Every subcommand - install, remove, list, verify, build - is gone with it.
The installer itself would still work, because stage 2 drives
minerva.transaction directly rather than the command line, so it would
produce a bootable Athenadria with a dead package manager. Nothing in 702
tests could see this: the tests run against the repo tree, where all 21
files exist.

WHY IT IS SEPARATE FROM rerecord.py

rerecord.py refuses a path that is not already in the manifest, on purpose -
re-recording a digest and claiming a new file are different acts and should
not be one command. This one is the mirror: it refuses a path that IS
already there. Between them, neither can do the other's job by accident.

THE LIMITS, WHICH ARE THE POINT

  * only the paths named on the command line are touched;
  * each must be absolute, exist, and be a regular file - not a symlink
    (which needs a link record, not a file record) and not a directory;
  * each must NOT already appear in the manifest, under any kind;
  * no path may be named twice;
  * all or nothing: if any check fails, the manifest is not written at all;
  * the manifest is rewritten atomically, preserving mode and ownership.

It will not adopt a directory tree, because adopting a tree is how a
modification gets laundered into the baseline and becomes invisible.

Usage: add-file-records.py <manifest> <path> [<path> ...]
"""
import hashlib
import os
import sys


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def read_manifest(path):
    """-> (lines, paths already claimed)."""
    with open(path, encoding="utf-8") as fh:
        lines = fh.read().splitlines()
    claimed = set()
    for line in lines:
        parts = line.split("\t", 2)
        if len(parts) == 3:
            claimed.add(parts[2])
    return lines, claimed


def check(wanted, claimed):
    """-> list of complaints, empty when every path may be added."""
    bad = []
    seen = set()
    for p in wanted:
        if not os.path.isabs(p):
            bad.append(f"{p}: not an absolute path")
        elif p in seen:
            bad.append(f"{p}: named twice")
        elif p in claimed:
            bad.append(f"{p}: already in the manifest - use rerecord.py to "
                       f"change a digest, not this")
        elif os.path.islink(p):
            bad.append(f"{p}: is a symlink; that needs a link record")
        elif os.path.isdir(p):
            bad.append(f"{p}: is a directory")
        elif not os.path.isfile(p):
            bad.append(f"{p}: is not a regular file that exists")
        else:
            try:
                with open(p, "rb"):
                    pass
            except OSError as exc:
                bad.append(f"{p}: unreadable: {exc}")
        seen.add(p)
    return bad


def main(argv):
    if len(argv) < 3:
        sys.exit(__doc__.strip().split("\n")[-1])
    manifest, wanted = argv[1], argv[2:]

    lines, claimed = read_manifest(manifest)
    bad = check(wanted, claimed)
    if bad:
        for b in bad:
            print(f"add-file-records: {b}", file=sys.stderr)
        print(f"add-file-records: nothing was changed", file=sys.stderr)
        return 1

    st = os.stat(manifest)
    added = []
    for p in wanted:
        digest = sha256(p)
        lines.append(f"f\t{digest}\t{p}")
        added.append((p, digest))

    tmp = manifest + ".adding"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    os.chmod(tmp, st.st_mode & 0o7777)
    try:
        os.chown(tmp, st.st_uid, st.st_gid)
    except PermissionError:
        pass            # not root: the test suite runs as a normal user
    os.replace(tmp, manifest)

    for p, digest in added:
        print(f"   added  {digest[:16]}...  {p}")
    print(f"   {len(added)} record(s) added to {manifest}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
