#!/usr/bin/env python3
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
"""Refuse an install set in which two archives claim the same file.

    python3 -I tools/check-archive-overlap.py     exit 0 clean, 1 overlap/missing

The installer unpacks one cached archive per installed package, at the
installed version. If a package later took files over from another (curl
took 550 from athenadria-base on 2026-10-26), the live database knows, but the
OLDER archive still carries them, and stage 2 stops on the second package -
found only by running an install in a VM. `athenadria-packages --plan` checks
versions, not contents, so it cannot see this. Re-export the older package.
"""
import collections
import os
import subprocess
import sys
import tarfile

CACHE = "/var/cache/minerva/packages"

rows = subprocess.run(["minerva", "list"], capture_output=True,
                      text=True, check=True).stdout.splitlines()
owners = collections.defaultdict(list)
missing = []
for r in rows:
    p = r.split()
    if len(p) < 2:
        continue
    name, ver = p[0], p[1]
    path = os.path.join(CACHE, f"{name}-{ver}.mnv.zst")
    if not os.path.exists(path):
        missing.append(path)
        continue
    # MANIFEST is the second member: stream until it, never the whole archive.
    with subprocess.Popen(["zstd", "-dcq", path], stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL) as z:
        with tarfile.open(fileobj=z.stdout, mode="r|") as t:
            for m in t:
                if m.name == "MANIFEST":
                    for line in t.extractfile(m).read().decode().splitlines():
                        f = line.split("\t")
                        if f[0] != "d":            # type, hash/target, path
                            owners[f[-1]].append(name)
                    break
        z.kill()

dup = collections.Counter()
for who in owners.values():
    if len(who) > 1:
        dup[tuple(sorted(who))] += 1
for path in missing:
    print(f"  no archive: {path}")
for who, n in dup.most_common():
    print(f"  {n} file(s) claimed by {' + '.join(who)}")
print(f"  {len(owners)} paths across {len(rows)} packages, "
      f"{sum(dup.values())} claimed twice")
sys.exit(1 if dup or missing else 0)
