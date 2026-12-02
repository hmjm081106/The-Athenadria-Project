#!/bin/sh
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
# rebuild-all.sh - prove the repo can reconstruct every package ABOVE the
# stage-0 seed: build each non-seed recipe from the committed recipe + its
# pinned source, in dependency order, into throwaway directories.
#
# This does NOT install anything and does NOT touch the live system. It is a
# buildability proof: a clean clone + pinned sources should build the whole
# set. See PACKAGING.md "Reproducibility". A full run is long (hours) and is
# best done in a throwaway VM from a fresh clone.
#
#   rebuild-all.sh --plan     print the dependency build order and stop
#   rebuild-all.sh            build every non-seed recipe, in order (build-only)
#   rebuild-all.sh --out DIR  put built archives + work under DIR
#                             (default: a tmp dir under the current directory)
set -eu

REPO="$(cd "$(dirname "$0")/.." && pwd)"
RECIPES="$REPO/recipes"
# The stage-0 seed - packages with no recipe here (see STAGE0.sha256sums).
SEEDS="athenadria-base blender libreoffice go node jdk21 jdk25 openssh linux-firmware fakeroot nvidia-src"

PLAN_ONLY=0
OUT=""
while [ $# -gt 0 ]; do
    case "$1" in
        --plan) PLAN_ONLY=1 ;;
        --out) shift; OUT="$1" ;;
        *) echo "unknown arg: $1" >&2; exit 2 ;;
    esac
    shift
done
[ -n "$OUT" ] || OUT="$(pwd)/rebuild-out.$$"

export MINERVA_RECIPES="$RECIPES" MINERVA_SEEDS="$SEEDS" \
       MINERVA_OUT="$OUT" MINERVA_PLAN_ONLY="$PLAN_ONLY"

python3 - <<'PY'
import os, sys, traceback
sys.path.insert(0, "/usr/lib")          # the installed Minerva
from minerva import build, cascade

recdir = os.environ["MINERVA_RECIPES"]
seeds  = set(os.environ["MINERVA_SEEDS"].split())
outdir = os.environ["MINERVA_OUT"]
plan_only = os.environ["MINERVA_PLAN_ONLY"] == "1"

names = sorted(d for d in os.listdir(recdir)
               if os.path.isfile(os.path.join(recdir, d, "recipe")) and d not in seeds)
order = cascade._build_order(names)
print(f">> {len(order)} non-seed recipes, in dependency order "
      f"({len(seeds)} seeds excluded)")

if plan_only:
    for i, n in enumerate(order, 1):
        print(f"{i:4}  {n}")
    sys.exit(0)

# Build-only, non-root, non-destructive: writable source cache + work/out dirs,
# so nothing under /var/cache or the live system is touched.
work  = os.path.join(outdir, "work")
cache = os.path.join(outdir, "sources")
os.makedirs(cache, exist_ok=True)
os.makedirs(work, exist_ok=True)
_orig_fetch = build.fetch
build.fetch = lambda recipe, cache=cache, say=print, verify=True: \
    _orig_fetch(recipe, cache=cache, say=say, verify=verify)

ok, failed = [], []
for i, n in enumerate(order, 1):
    rp = os.path.join(recdir, n, "recipe")
    print(f">> [{i}/{len(order)}] building {n}")
    try:
        build.build(rp, outdir=outdir, workroot=work, keep=False)
        ok.append(n)
    except Exception as e:
        failed.append((n, f"{type(e).__name__}: {e}"))
        print(f"   FAILED: {type(e).__name__}: {e}")

print(f"\n>> built {len(ok)} / {len(order)}; failed {len(failed)}")
for n, why in failed:
    print(f"   FAIL  {n}: {why}")
sys.exit(1 if failed else 0)
PY
