#!/usr/bin/env python3
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
"""Copy the desktop rice out of a live home and into the repository.

WHY THIS EXISTS

The installer ships the rice by copying it from the INSTALLING USER'S HOME
(athenadria_system.HOME_SKELETON). That works, but it means the only copy of
the i3, polybar, rofi, alacritty, dunst, picom, conky and fastfetch
configuration is on one machine's root filesystem. The repository carries the
generators and both icon themes, and has never carried the configs those
generators sit underneath. If this disk died, the rice died with it.

So this snapshots them into the repo under rice/home/, where git keeps them
and GitHub holds them off-machine with everything else.

It deliberately reuses athenadria_system's own allowlist, exclude pattern and
secret audit rather than re-deciding any of them:

  * HOME_SKELETON      what counts as the rice, already agreed
  * SKELETON_EXCLUDE   drops the 23 .pre-* and .bak backups, which are this
                       machine's history and not configuration
  * audit_skeleton     refuses outright if anything looks like a secret

That last one matters more here than in the installer. The installer writes
to a disk the user owns; this writes to a git repository that is pushed to
GitHub. A secret reaching the image is bad, a secret reaching a remote is
worse and cannot be taken back.

    tools/export-home-rice.py --plan     what it would copy (default)
    tools/export-home-rice.py --apply    write it into rice/home/
"""

import argparse
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(REPO, "lib"))

import athenadria_system as S     # noqa: E402

DEST = os.path.join(REPO, "rice", "home")


def wanted_files(source_home):
    """Every file that should be copied, as (absolute source, relative dest).

    Mirrors audit_skeleton's walk exactly - same allowlist, same exclude - so
    that what is audited and what is copied cannot drift apart.
    """
    out = []
    present, _ = S.skeleton_sources(source_home)
    for rel in present:
        full = os.path.join(source_home, rel)
        if os.path.isdir(full):
            for dirpath, _dirnames, filenames in os.walk(full):
                for name in filenames:
                    path = os.path.join(dirpath, name)
                    if S.SKELETON_EXCLUDE.search(path):
                        continue
                    out.append((path, os.path.relpath(path, source_home)))
        else:
            if not S.SKELETON_EXCLUDE.search(full):
                out.append((full, rel))
    return sorted(out, key=lambda p: p[1])


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--home", default=os.path.expanduser("~"),
                    help="the home to read from (default: yours)")
    ap.add_argument("--apply", action="store_true",
                    help="actually write into rice/home/")
    args = ap.parse_args()

    present, absent = S.skeleton_sources(args.home)
    print(f"source      {args.home}")
    print(f"allowlist   {len(present)} of {len(S.HOME_SKELETON)} paths present")
    if absent:
        print(f"            absent: {', '.join(absent)}")

    # The audit runs before anything is written, and a hit stops the whole
    # run. Filtering the offending file out instead would leave the allowlist
    # wrong and the next secret to be found by someone else.
    suspect = S.audit_skeleton(args.home)
    if suspect:
        print(f"\nREFUSING: {len(suspect)} file(s) look like secrets")
        for rel, why in suspect:
            print(f"  {rel}\n    {why}")
        print("\nFix HOME_SKELETON in lib/athenadria_system.py rather than "
              "filtering these out.")
        return 1
    print("audit       no file looks like a secret")

    files = wanted_files(args.home)
    total = sum(os.path.getsize(src) for src, _ in files)
    print(f"files       {len(files)} ({total / 1024:.0f} KiB)")

    if not args.apply:
        print(f"\nwould write into {DEST}")
        for _src, rel in files[:12]:
            print(f"  {rel}")
        if len(files) > 12:
            print(f"  ... and {len(files) - 12} more")
        print("\n--apply writes it")
        return 0

    # Replaced wholesale, not merged: a file deleted from the live rice must
    # disappear from the snapshot too, or the repo slowly fills with configs
    # that no longer exist and nobody can tell which are live.
    if os.path.isdir(DEST):
        shutil.rmtree(DEST)
    for src, rel in files:
        dst = os.path.join(DEST, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(src, dst)
    print(f"\nwrote {len(files)} files into {DEST}")
    print("`git add rice/` and commit to put it on the remote")
    return 0


if __name__ == "__main__":
    sys.exit(main())
