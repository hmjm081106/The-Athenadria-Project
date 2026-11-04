#!/usr/bin/env python3
"""Minerva's regression tests.

Every test here is a bug that actually happened. That is the point: when you
change something later and one of these fails, it is telling you that you have
just reintroduced a fault someone already spent an evening finding.

Run it:  python3 /usr/lib/minerva/test_minerva.py
No test framework, no dependencies - it is a script that prints and exits 1 on
failure, so it works on a system where nothing else is installed.
"""

import argparse
import inspect
import os
import re
import subprocess
import sys
import tempfile
import textwrap

# The parent of the package directory: the repo root when run from a
# checkout, /usr/lib when run from the installed copy. Resolving it from
# __file__ makes this file test whichever Minerva it was shipped with.
#
# It used to be a hardcoded sys.path.insert(0, "/usr/lib"), which meant a
# checkout's own regression suite tested the INSTALLED package. Every test
# here is a bug that actually happened, so a suite that cannot see the
# changes being made is worse than no suite: it reports success for code it
# never loaded.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from minerva import build as buildmod          # noqa: E402
from minerva import cli                         # noqa: E402
from minerva import diagnose, pkg, version     # noqa: E402
from minerva.recipe import Recipe, RecipeError, PHASES, _MINERVA_HELPERS  # noqa: E402

PASS, FAIL = [], []


def check(name, condition, detail=""):
    (PASS if condition else FAIL).append(name)
    mark = "ok  " if condition else "FAIL"
    print(f"  {mark}  {name}" + (f"\n          {detail}" if detail and not condition else ""))


def recipe_file(body):
    d = tempfile.mkdtemp()
    p = os.path.join(d, "recipe")
    with open(p, "w") as fh:
        fh.write(textwrap.dedent(body))
    return p


# -- the source cache collision -----------------------------------------------
# Three KhronosGroup repos all tag releases vulkan-sdk-<version>, so their
# archives share a filename. Keyed on the basename they shared one cache entry
# and vulkan-headers was built from SPIRV-Headers' source.
print("\nsource cache")
a = "https://github.com/KhronosGroup/SPIRV-Headers/archive/refs/tags/vulkan-sdk-1.4.363.0.tar.gz"
b = "https://github.com/KhronosGroup/Vulkan-Headers/archive/refs/tags/vulkan-sdk-1.4.363.0.tar.gz"
pa, pb = buildmod._cache_path("/cache", a), buildmod._cache_path("/cache", b)
check("same filename from different URLs gets different cache paths", pa != pb,
      f"both resolved to {pa}")
check("cache path keeps the readable basename",
      pa.endswith("vulkan-sdk-1.4.363.0.tar.gz"))
check("the same URL is stable across calls", pa == buildmod._cache_path("/cache", a))

# -- recipe phases ------------------------------------------------------------
# prepare() was parsed and then never run, for five recipes, for as long as
# they had existed. Nothing complained because the parser only ASKED about a
# fixed list of names.
print("\nrecipe phases")
r = recipe_file("""
    name=demo
    version=1
    release=1
    prepare() { :; }
    build() { :; }
    stage() { :; }
""")
rec = Recipe(r)
check("prepare() is seen by the parser", "prepare" in rec.functions)
check("prepare/build/stage are the phases", set(PHASES) == {"prepare", "build", "stage"})

r2 = recipe_file("""
    name=demo
    version=1
    release=1
    stage() { :; }
    post_install() { :; }
""")
try:
    Recipe(r2)
    check("a phase Minerva cannot run is rejected", False, "post_install() was accepted")
except RecipeError as exc:
    check("a phase Minerva cannot run is rejected", "post_install" in str(exc))

r3 = recipe_file("""
    name=demo
    version=1
    release=1
    build() { :; }
""")
try:
    Recipe(r3)
    check("a recipe with no stage() is rejected", False)
except RecipeError:
    check("a recipe with no stage() is rejected", True)

# -- needs_patch --------------------------------------------------------------
# A patch that silently stops applying is worse than one that fails, because
# the build still succeeds and nobody looks.
print("\npatch staleness")
with tempfile.NamedTemporaryFile("w+", delete=False) as tf:
    plog = tf.name
script = _MINERVA_HELPERS + f"""
export MINERVA_PATCH_LOG={plog}
needs_patch "defect present" 'true'  && echo APPLIED_BRANCH
needs_patch "defect gone"    'false' || echo SKIPPED_BRANCH
"""
proc = subprocess.run(["bash", "-c", script], capture_output=True, text=True)
out = proc.stdout
rows = [ln.split("\t") for ln in open(plog).read().splitlines() if "\t" in ln]
os.unlink(plog)
check("a present defect runs its patch", "APPLIED_BRANCH" in out)
check("a fixed defect skips its patch", "SKIPPED_BRANCH" in out)
check("an applied patch is recorded", ["APPLIED", "defect present"] in rows)
check("a stale patch is recorded", ["STALE", "defect gone"] in rows, str(rows))

# -- failure diagnosis --------------------------------------------------------
# Verbatim lines from six real failures.
print("\nbuild failure diagnosis")
REAL = {
    "wrong source tree":
        'CMake Error: The source directory "/var/tmp/minerva/x/Vulkan-Headers-vulkan-sdk-1.4.363.0" does not exist.',
    "meson: undefined variable":
        'src/hardware/meson.build:91:8: ERROR: Unknown variable name "libriffcpp".',
    "undefined macro or symbol":
        "guide.cpp:31:28: error: 'DOSBOX_VERSION_SHORT' was not declared in this scope",
    "meson: index out of range":
        "meson.build:429:62: ERROR: Index 1 out of bounds of array of size 1.",
    "missing header":
        "../src/midi/private/fluidsynth.h:13:10: fatal error: fluidsynth.h: No such file or directory",
    "soname still in use":
        "failed: fmt 12.2.0-1 no longer provides libfmt.so.11, which 1 package(s) still load:",
}
for expected, line in REAL.items():
    hits = diagnose.diagnose(line)
    check(f"recognises: {expected}", hits and hits[0][0] == expected,
          f"got {hits[0][0] if hits else 'nothing'}")
check("clean output produces no false diagnosis",
      diagnose.diagnose("[42/99] Compiling C++ object foo.cpp.o") == [])

# -- version comparison -------------------------------------------------------
print("\nversion comparison")
check("12.2.0 is newer than 11.2.0", version.newer("12.2.0", "11.2.0"))
check("1.4.363.0 is newer than 1.4.357.0", version.newer("1.4.363.0", "1.4.357.0"))
check("equal versions are not newer", not version.newer("1.0", "1.0"))
check("2.56.0 is newer than 2.55.0", version.newer("2.56.0", "2.55.0"))


# -- backing up through a symlinked directory ---------------------------------
# /usr/lib64 is a symlink to /usr/lib here, so a package can carry both
# spellings of one file. Taking the path literally recreated /usr/lib64 as a
# symlink inside the rollback tree and then failed to mkdir under it - killing
# an install with a FileExistsError traceback.
print("\nrollback paths")
import os as _os
from minerva.transaction import Transaction   # noqa: E402

_root = tempfile.mkdtemp()
_os.makedirs(_os.path.join(_root, "usr", "lib", "cmake"))
_os.symlink("lib", _os.path.join(_root, "usr", "lib64"))
_os.makedirs(_os.path.join(_root, "var", "lib", "minerva", "db"), exist_ok=True)

try:
    _t = Transaction(root=_root)
    a = _t._backup_for("/usr/lib64/cmake/x.cmake")
    b = _t._backup_for("/usr/lib/cmake/x.cmake")
    check("both spellings of a symlinked dir map to one backup slot", a == b,
          f"{a}\n          != {b}")
    check("the backup path contains no lib64 component", "lib64" not in a, a)
except Exception as exc:                                     # noqa: BLE001
    check("both spellings of a symlinked dir map to one backup slot", False, repr(exc))
    check("the backup path contains no lib64 component", False, repr(exc))

# -- the /usr/local lint ------------------------------------------------------
# Six of Athenadria's own recipes install into /usr/local on purpose - orrery,
# orrery3d, julian, rice, holidays and minerva3d - and the lint added on
# 2026-10-14 to catch a build that ignored --prefix=/usr blocked all six,
# because an accident and a deliberate choice look identical on disk. The fix
# is options=(local): only a declaration is believed.
#
# Loosening a check is the easy way to break a safety net while believing you
# fixed it, so these run the real _lint over staged trees built on purpose.
# The cases came from the self-test that gated the live patch; they lived only
# in ~/build-work, so nothing in the repo kept the escape narrow until now.
print("\nthe /usr/local lint")


class _FakeRecipe:
    """Only what _lint reads: a name and the options array."""

    def __init__(self, options=()):
        self.name = "testpkg"
        self.arrays = {"options": list(options)}


def _lint_verdict(options, paths):
    """-> the problem string _lint raises, or None when it passes."""
    root = tempfile.mkdtemp()
    for rel in paths:
        full = os.path.join(root, rel)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w") as fh:
            fh.write("x")
    try:
        buildmod._lint(_FakeRecipe(options), root, lambda _m: None)
        return None
    except buildmod.RecipeError as exc:
        return str(exc)


_LINT_CASES = [
    # label, options, staged paths, must_fail, must_mention
    ("the accident is caught: /usr/local, nothing declared",
     (), ["usr/local/bin/tool"], True, "/usr/local"),
    ("nodev does not excuse it",
     ("nodev",), ["usr/local/bin/tool"], True, "/usr/local"),
    ("the message says how to declare it",
     (), ["usr/local/bin/tool"], True, "options=(local)"),
    ("options=(local) is honoured",
     ("local",), ["usr/local/bin/tool",
                  "usr/share/applications/t.desktop"], False, None),
    ("and for many files too",
     ("local",), [f"usr/local/share/t/f{i}" for i in range(20)], False, None),
    ("the escape is narrow: /usr/etc is still refused",
     ("local",), ["usr/local/bin/tool", "usr/etc/t.conf"], True, "/usr/etc"),
    ("a library with no headers is still refused",
     ("local",), ["usr/local/bin/tool", "usr/lib/libt.so.1"], True,
     "no headers"),
    ("/usr/etc alone is still caught",
     (), ["usr/etc/t.conf"], True, "/usr/etc"),
    ("a clean /usr tree still passes",
     (), ["usr/bin/tool", "usr/include/t.h"], False, None),
]

for _label, _options, _paths, _must_fail, _mention in _LINT_CASES:
    _got = _lint_verdict(_options, _paths)
    _ok = (_got is not None) == _must_fail
    if _ok and _must_fail and _mention and _mention not in _got:
        _ok = False
    check(_label, _ok, f"got: {_got}")


# -- archive creation ---------------------------------------------------------
# An archive used to be written straight to its final name, so for as long as
# a build ran the cache held a file named like a finished package whose
# contents were a truncated tarball. The installer's repository index reads
# the cache by suffix; it saw a corrupt archive and reported the package as
# unsuppliable, which is also enough to make --apply refuse the install.
print("\narchive creation is atomic")

_d = tempfile.mkdtemp()
_stage = os.path.join(_d, "stage")
_cache = os.path.join(_d, "cache")
os.makedirs(os.path.join(_stage, "usr/bin"))
with open(os.path.join(_stage, "usr/bin/thing"), "w") as fh:
    fh.write("x" * 4096)


def _visible():
    """What a reader scanning the cache by archive suffix would pick up."""
    if not os.path.isdir(_cache):
        return []
    return sorted(n for n in os.listdir(_cache)
                  if n.endswith((".zst", ".xz", ".gz")))


_real_add = pkg._add_blob
_midway = []


def _watching_add(tar, name, data):
    # Called with the archive open and incomplete.
    if name == "MANIFEST":
        _midway.append(_visible())
    return _real_add(tar, name, data)


pkg._add_blob = _watching_add
try:
    _out = pkg.create(_stage, {"name": "thing", "version": "1.0",
                               "release": "1"}, "", _cache)
finally:
    pkg._add_blob = _real_add

check("nothing archive-named exists while the archive is being written",
      _midway == [[]], str(_midway))
check("the finished archive is in the cache",
      _visible() == ["thing-1.0-1.mnv.zst"], str(_visible()))
check("it reads back as the package it claims to be",
      pkg.Archive(_out).meta.get("name") == "thing")
check("its mode does not depend on the umask the build ran under",
      os.stat(_out).st_mode & 0o777 == 0o644,
      oct(os.stat(_out).st_mode & 0o777))


def _exploding_add(tar, name, data):
    # KeyboardInterrupt on purpose: it is a BaseException, so only a finally
    # clause cleans up after it, and a hard interrupt mid-build is exactly
    # the case that used to leave a truncated archive under the real name.
    if name == "MANIFEST":
        raise KeyboardInterrupt("pulled the plug")
    return _real_add(tar, name, data)


pkg._add_blob = _exploding_add
try:
    pkg.create(_stage, {"name": "half", "version": "2.0", "release": "1"},
               "", _cache)
    check("an interrupted build does not return quietly", False)
except KeyboardInterrupt:
    check("an interrupted build does not return quietly", True)
finally:
    pkg._add_blob = _real_add

check("an interrupted build leaves nothing archive-named behind",
      _visible() == ["thing-1.0-1.mnv.zst"], str(_visible()))
check("and leaves no part file either",
      not [n for n in os.listdir(_cache) if ".part-" in n],
      str(sorted(os.listdir(_cache))))
check("the archive written before it is untouched",
      pkg.Archive(_out).meta.get("version") == "1.0")


# -- build --install hands cmd_install a complete Namespace -------------------
# `minerva build --install` reuses the install path by synthesising a Namespace
# for cmd_install by hand. When install grew a --dry-run flag, cmd_install began
# reading args.dry_run, but that hand-built Namespace was not updated to match -
# so `build --install` died with: 'Namespace' object has no attribute 'dry_run'.
# This guards the whole class: whatever args cmd_install reads, build must pass.
_captured = {}
_orig_build, _orig_install, _orig_need_root = (
    cli.buildmod.build, cli.cmd_install, cli._need_root)
cli.buildmod.build = lambda *a, **k: "built.mnv.zst"   # don't really build
cli._need_root = lambda: None                          # don't really check root
cli.cmd_install = lambda args: _captured.update(vars(args))
try:
    cli.cmd_build(argparse.Namespace(
        recipe="recipe", outdir=None, keep=False, install=True, root=None))
finally:
    cli.buildmod.build, cli.cmd_install, cli._need_root = (
        _orig_build, _orig_install, _orig_need_root)

_reads = set(re.findall(r"\bargs\.([a-z_]+)", inspect.getsource(_orig_install)))
check("build --install passes cmd_install every arg it reads",
      _reads <= set(_captured),
      f"cmd_install reads {sorted(_reads)}, build passed {sorted(_captured)}")


# -- summary ------------------------------------------------------------------
print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
if FAIL:
    for name in FAIL:
        print(f"  FAILED: {name}")
    sys.exit(1)
