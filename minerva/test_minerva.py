#!/usr/bin/env python3
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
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
from minerva import diagnose, pkg, update, version  # noqa: E402
from minerva import sentinel                    # noqa: E402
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


# -- sentinel: the control-plane reading --------------------------------------
# Sentinel reports the system to itself, and the one promise that makes it worth
# trusting is that it fails honest: an unreadable subsystem becomes an `error`,
# never a crash and never a fabricated "all clear". The `whole()` dict is also a
# contract the GTK face consumes by `--json`, so dropping a domain is a break.
print("\nsentinel")

# storage on a path that does not exist must report an error, not raise.
_store = sentinel.storage("/no/such/path/at/all")
check("storage fails honest on an unreadable path",
      _store["error"] and _store["root_pct"] is None,
      f"got {_store}")

# systemd unaskable (no bus, no binary) -> error set, lists stay empty, no raise.
_orig_sysctl, _orig_vesta = sentinel._systemctl, sentinel._vesta_init
sentinel._systemctl = lambda args: None
sentinel._vesta_init = lambda: False
try:
    _sv = sentinel.services()
finally:
    sentinel._systemctl, sentinel._vesta_init = _orig_sysctl, _orig_vesta
check("services fails honest when systemd cannot be queried",
      _sv["error"] and _sv["failed"] == [] and _sv["user_failed"] == [],
      f"got {_sv}")

# vesta: only THIS boot counts; a failed `once` job and a crash-looping
# `start` service are failures, a single restart (a logout) is not.
_vd = tempfile.mkdtemp()
with open(os.path.join(_vd, "conf"), "w") as f:
    f.write("once sysctl sysctl --system\nstart desktop x\nstart wifi w\n"
            "start dbus d\n")
with open(os.path.join(_vd, "log"), "w") as f:
    f.write("vesta: Vesta 0.3, Athenadria's init, is keeping the hearth\n"
            "vesta: dbus ended (wait status 256); starting it again in 32 s\n"
            "vesta: Vesta 0.3, Athenadria's init, is keeping the hearth\n"
            "vesta: sysctl ended with wait status 256\n"
            "vesta: desktop ended (wait status 256); starting it again in 2 s\n"
            "vesta: wifi ended (wait status 65280); starting it again in 2 s\n"
            "vesta: wifi ended (wait status 65280); starting it again in 16 s\n")
_sv = sentinel._vesta_services(os.path.join(_vd, "conf"), os.path.join(_vd, "log"))
check("vesta: failed once-job and crash loop reported, logout and old boot not",
      _sv["error"] is None and _sv["failed"] == ["sysctl", "wifi"]
      and _sv["restarts"] == {"desktop": 1, "wifi": 2},
      f"got {_sv}")
_sv = sentinel._vesta_services(os.path.join(_vd, "conf"), "/no/such/vesta.log")
check("vesta: unreadable log fails honest",
      _sv["error"] and _sv["failed"] == [], f"got {_sv}")

# A failed update read must not hide a good integrity read. With an empty db
# (fast, hermetic) and outdated() raising, packages() still returns cleanly and
# records the update failure separately.
class _EmptyDB:
    path = tempfile.mkdtemp()
    def names(self):
        return []

_orig_DB, _orig_outdated = sentinel.db.Database, sentinel.update.outdated
sentinel.db.Database = lambda root: _EmptyDB()
sentinel.update.outdated = lambda root: (_ for _ in ()).throw(RuntimeError("no net"))
try:
    _pk = sentinel.packages()
finally:
    sentinel.db.Database, sentinel.update.outdated = _orig_DB, _orig_outdated
check("packages keeps a clean integrity read when the update read fails",
      _pk["error"] is None and _pk.get("updates_error") == "no net"
      and _pk["checked"] == 0,
      f"got {_pk}")

# whole() must carry every domain -- the stable shape the face depends on.
_orig_p, _orig_s, _orig_t = sentinel.packages, sentinel.services, sentinel.storage
sentinel.packages = lambda root="/", quick=False: "P"
sentinel.services = lambda root="/": "S"
sentinel.storage  = lambda root="/": "T"
try:
    _w = sentinel.whole()
finally:
    sentinel.packages, sentinel.services, sentinel.storage = _orig_p, _orig_s, _orig_t
check("whole() aggregates packages, services and storage",
      _w == {"packages": "P", "services": "S", "storage": "T"},
      f"got {_w}")

# sentinel apply is the one MUTATING command -- diagnosis becoming repair. It
# moves a package to its BLESSED version (the recipe's) through a cascade, and
# never consults upstream. blessed, cascade and verify are mocked so the test
# never touches the real system; what is checked is the gate logic, the OK/FAIL
# outcome the face depends on, and that upstream is never reached for.
_calls = []
class _ApplyDB:
    def __init__(self, root): pass
    def installed(self, n):
        return n != "ghost"

def _no_upstream(*a, **k):
    raise AssertionError("sentinel apply reached for upstream")

_orig = (cli._need_root, cli.db.Database, cli.update.blessed, cli.update.upgrade,
         cli.cascade.run, cli.transaction.verify)
cli._need_root = lambda: None
cli.db.Database = lambda root: _ApplyDB(root)
cli.update.upgrade = _no_upstream
_BEHIND = lambda root, names=None: [(names[0], "1.0-1", "1.0-2")]
try:
    def _ns(name):
        return argparse.Namespace(name=name, root="/", json=True)

    cli.update.blessed = _BEHIND
    cli.cascade.run = lambda name, **k: _calls.append(name)
    cli.transaction.verify = lambda root, name: ([], [], [], [], [])
    rc_ok = cli.cmd_sentinel_apply(_ns("rsync"))
    ok_calls = list(_calls)

    _calls.clear()
    cli.update.blessed = lambda root, names=None: []
    rc_current = cli.cmd_sentinel_apply(_ns("rsync"))
    current_calls = list(_calls)

    cli.update.blessed = _BEHIND
    cli.cascade.run = lambda *a, **k: (_ for _ in ()).throw(
        cli.cascade.CascadeError("upgrade leaves unresolved sonames"))
    rc_upfail = cli.cmd_sentinel_apply(_ns("rsync"))

    cli.cascade.run = lambda *a, **k: None
    cli.transaction.verify = lambda root, name: (["/usr/bin/x"], [], [], [], [])
    rc_badverify = cli.cmd_sentinel_apply(_ns("rsync"))

    _calls.clear()
    cli.cascade.run = lambda name, **k: _calls.append(name)
    rc_ghost = cli.cmd_sentinel_apply(_ns("ghost"))
finally:
    (cli._need_root, cli.db.Database, cli.update.blessed, cli.update.upgrade,
     cli.cascade.run, cli.transaction.verify) = _orig

check("sentinel apply cascades a package behind its recipe and verifies it",
      rc_ok == 0 and ok_calls == ["rsync"])
check("sentinel apply does nothing to a package already at its blessed version",
      rc_current == 0 and current_calls == [])
check("sentinel apply returns 1 when the cascade refuses/rolls back", rc_upfail == 1)
check("sentinel apply returns 1 when verify finds damage after the update",
      rc_badverify == 1)
check("sentinel apply refuses an uninstalled package WITHOUT building",
      rc_ghost == 1 and _calls == [])

# update.blessed is the release model itself: recipe ahead of installed, and
# nothing else. Built against a throwaway root with a real store and db.
with tempfile.TemporaryDirectory() as _broot:
    _store = os.path.join(_broot, update.RECIPES.lstrip("/"))
    def _rec(name, ver, rel):
        os.makedirs(os.path.join(_store, name), exist_ok=True)
        with open(os.path.join(_store, name, "recipe"), "w") as f:
            f.write(f"name={name}\nversion={ver}\nrelease={rel}\n"
                    "build() { :; }\nstage() { :; }\n")
    class _BEntry:
        def __init__(self, v, r): self.version, self.release = v, r
    class _BDB:
        _inst = {"ahead-rel": ("1.0", "1"), "ahead-ver": ("1.0", "3"),
                 "same": ("2.0", "1"), "older-recipe": ("3.0", "2"),
                 "no-recipe": ("1.0", "1"), "empty-recipe": ("1.0", "1")}
        def __init__(self, root): pass
        def get(self, n):
            v = self._inst.get(n)
            return _BEntry(*v) if v else None
    _rec("ahead-rel", "1.0", "2"); _rec("ahead-ver", "1.1", "1")
    _rec("same", "2.0", "1"); _rec("older-recipe", "2.9", "5")
    _rec("not-installed", "9.9", "1")
    os.makedirs(os.path.join(_store, "empty-recipe"))
    open(os.path.join(_store, "empty-recipe", "recipe"), "w").close()   # 0 bytes
    _bdb_orig = update.db.Database
    update.db.Database = _BDB
    try:
        _brows = update.blessed(_broot)
        _blind = []
        update.blessed(_broot, unreadable=_blind)
    finally:
        update.db.Database = _bdb_orig
check("blessed lists exactly the installed packages whose recipe is ahead",
      _brows == [("ahead-rel", "1.0-1", "1.0-2"), ("ahead-ver", "1.0-3", "1.1-1")],
      f"got {_brows}")
check("blessed reports an unreadable recipe as NOT CHECKED, never as current",
      _blind == ["empty-recipe"], f"got {_blind}")

# The auto-repair gate. repair_class decides what Sentinel restores on her
# own -- everything that drifted from its record, EXCEPT the two cases where
# the restore itself is the damage. Proven both ways.
_cases = {
    "missing file -> repair":
        (sentinel.repair_class("htop", ["/usr/bin/htop"], []), True),
    "modified file -> repair":
        (sentinel.repair_class("htop", [], ["/usr/bin/htop"]), True),
    "missing + modified -> repair":
        (sentinel.repair_class("htop", ["/usr/share/a"], ["/usr/bin/htop"]), True),
    "recompiled pyc -> repair":
        (sentinel.repair_class("foo", [], ["/usr/lib/x/__pycache__/m.cpython-314.pyc"]), True),
    "missing /etc file -> repair (gone is not a setting)":
        (sentinel.repair_class("tlp", ["/etc/tlp.conf"], []), True),
    "edited /etc file -> LEAVE (the owner's setting)":
        (sentinel.repair_class("tlp", [], ["/etc/tlp.conf"]), False),
    "edited /etc among other damage -> LEAVE":
        (sentinel.repair_class("tlp", ["/usr/bin/tlp"], ["/etc/tlp.conf"]), False),
    "athenadria-base, missing only -> REFUSED":
        (sentinel.repair_class("athenadria-base", ["/usr/bin/x"], []), False),
    "athenadria-base, modified -> REFUSED":
        (sentinel.repair_class("athenadria-base", [], ["/usr/lib/minerva/cli.py"]), False),
    "nothing damaged -> nothing to do":
        (sentinel.repair_class("htop", [], []), False),
}
_bad_cases = [k for k, ((safe, _why), want) in _cases.items() if safe is not want]
check("repair_class: repair all drift, never athenadria-base or an /etc setting",
      not _bad_cases, str(_bad_cases))

# sentinel fix is the self-repair: restore a damaged package from its cached
# archive. Mocked end to end -- verify, the archive lookup, and the reinstall --
# so nothing is touched. What matters: it restores ONLY when damaged AND an
# archive exists, and reports honestly otherwise.
_restored = []
class _FixEntry:
    fullversion = "1.0-1"
class _FixDB:
    def __init__(self, root): pass
    def get(self, n):
        return None if n == "ghost" else _FixEntry()
class _FixTx:
    def __init__(self, root): pass
    def install(self, archive, force=False):
        _restored.append(archive)

_CLEAN = ([], [], [], [], [])
_DAMAGED = (["/usr/bin/x"], [], [], [], [])
_fix_orig = (cli._need_root, cli.db.Database, cli.transaction.verify,
             cli.transaction.Transaction, cli._cached_archive)
cli._need_root = lambda: None
cli.db.Database = lambda root: _FixDB(root)
cli.transaction.Transaction = lambda root: _FixTx(root)
try:
    def _fns(name):
        return argparse.Namespace(name=name, root="/", json=False)

    _restored.clear(); _seq = [_CLEAN]
    cli.transaction.verify = lambda root, name: _seq.pop(0)
    cli._cached_archive = lambda n, v: "/cache/x.mnv.zst"
    _clean_ok = (cli.cmd_sentinel_fix(_fns("rsync")) == 0 and _restored == [])

    _restored.clear(); _seq = [_DAMAGED, _CLEAN]
    cli.transaction.verify = lambda root, name: _seq.pop(0)
    _fixed = (cli.cmd_sentinel_fix(_fns("rsync")) == 0 and len(_restored) == 1)

    _restored.clear(); _seq = [_DAMAGED]
    cli.transaction.verify = lambda root, name: _seq.pop(0)
    cli._cached_archive = lambda n, v: None
    _noarch = (cli.cmd_sentinel_fix(_fns("rsync")) == 1 and _restored == [])

    _restored.clear(); _seq = [_DAMAGED, _DAMAGED]
    cli.transaction.verify = lambda root, name: _seq.pop(0)
    cli._cached_archive = lambda n, v: "/cache/x.mnv.zst"
    _still = (cli.cmd_sentinel_fix(_fns("rsync")) == 1 and len(_restored) == 1)

    _restored.clear()
    _ghost = (cli.cmd_sentinel_fix(_fns("ghost")) == 1 and _restored == [])
finally:
    (cli._need_root, cli.db.Database, cli.transaction.verify,
     cli.transaction.Transaction, cli._cached_archive) = _fix_orig

check("sentinel fix does nothing when the package is already intact", _clean_ok)
check("sentinel fix restores from cache and confirms the repair", _fixed)
check("sentinel fix refuses honestly when no archive is cached", _noarch)
check("sentinel fix reports FAIL when damage remains after restore", _still)
check("sentinel fix refuses an uninstalled package", _ghost)

# sentinel autofix is the one action the act layer runs WITHOUT a password, so
# it must enforce repair_class itself, as root, whatever the caller believed.
_af_orig = (cli._need_root, cli.db.Database, cli.transaction.verify,
            cli.transaction.Transaction, cli._cached_archive)
cli._need_root = lambda: None
cli.db.Database = lambda root: _FixDB(root)
cli.transaction.Transaction = lambda root: _FixTx(root)
cli._cached_archive = lambda n, v: "/cache/x.mnv.zst"
try:
    def _afns(name):
        return argparse.Namespace(name=name, root="/", json=True)

    _restored.clear(); _seq = [_DAMAGED, _CLEAN]
    cli.transaction.verify = lambda root, name: _seq.pop(0)
    _af_missing = (cli.cmd_sentinel_autofix(_afns("htop")) == 0
                   and len(_restored) == 1)

    _restored.clear(); _seq = [([], ["/usr/bin/htop"], [], [], []), _CLEAN]
    cli.transaction.verify = lambda root, name: _seq.pop(0)
    _af_modified = (cli.cmd_sentinel_autofix(_afns("htop")) == 0
                    and len(_restored) == 1)

    _restored.clear(); _seq = [([], ["/etc/tlp.conf"], [], [], [])]
    cli.transaction.verify = lambda root, name: _seq.pop(0)
    _af_etc = (cli.cmd_sentinel_autofix(_afns("tlp")) == 1 and _restored == [])

    _restored.clear(); _seq = [_DAMAGED]
    cli.transaction.verify = lambda root, name: _seq.pop(0)
    _af_base = (cli.cmd_sentinel_autofix(_afns("athenadria-base")) == 1
                and _restored == [])

    # fix (the owner's, password-gated) still restores a modified file
    _restored.clear(); _seq = [([], ["/usr/bin/htop"], [], [], []), _CLEAN]
    cli.transaction.verify = lambda root, name: _seq.pop(0)
    _fix_modified = (cli.cmd_sentinel_fix(_afns("htop")) == 0
                     and len(_restored) == 1)
finally:
    (cli._need_root, cli.db.Database, cli.transaction.verify,
     cli.transaction.Transaction, cli._cached_archive) = _af_orig

check("sentinel autofix restores missing-file damage unattended", _af_missing)
check("sentinel autofix restores a modified file unattended", _af_modified)
check("sentinel autofix LEAVES an edited /etc setting", _af_etc)
check("sentinel autofix REFUSES athenadria-base, even for missing files",
      _af_base)
check("sentinel fix (owner-authorized) still restores a modified file",
      _fix_modified)

# Every sentinel subcommand stays wired to its handler. Guards against one
# being dropped from the group, or losing its `func`, in a future edit -- the
# --json output of these is the contract the face depends on.
_wired = {
    ("sentinel", "health"):            cli.cmd_sentinel_health,
    ("sentinel", "deps", "x"):         cli.cmd_sentinel_deps,
    ("sentinel", "impact", "x"):       cli.cmd_sentinel_impact,
    ("sentinel", "integrity", "x"):    cli.cmd_sentinel_integrity,
    ("sentinel", "owns", "/x"):        cli.cmd_sentinel_owns,
    ("sentinel", "why", "libx.so"):    cli.cmd_sentinel_why,
    ("sentinel", "stale"):             cli.cmd_sentinel_stale,
    ("sentinel", "orphans"):           cli.cmd_sentinel_orphans,
    ("sentinel", "explain", "hi"):     cli.cmd_sentinel_explain,
    ("sentinel", "installed"):         cli.cmd_sentinel_installed,
    ("sentinel", "timeline"):          cli.cmd_sentinel_timeline,
    ("sentinel", "preview", "x"):      cli.cmd_sentinel_preview,
    ("sentinel", "apply", "x"):        cli.cmd_sentinel_apply,
    ("sentinel", "fix", "x"):          cli.cmd_sentinel_fix,
    ("sentinel", "autofix", "x"):      cli.cmd_sentinel_autofix,
    ("sentinel", "blessed"):           cli.cmd_sentinel_blessed,
    ("update",):                       cli.cmd_update,
    ("update", "--list"):              cli.cmd_update,
}
_wrong = []
for _argv, _fn in _wired.items():
    try:
        if cli.parse_args(list(_argv)).func is not _fn:
            _wrong.append("/".join(_argv) + " wrong handler")
    except SystemExit:
        _wrong.append("/".join(_argv) + " did not parse")
check("every sentinel subcommand parses to its handler", not _wrong, str(_wrong))


# -- the build lock -----------------------------------------------------------
# build() wipes <workroot>/<tag> before it starts, and nothing stopped two
# builds of one tag. JD 2461381: Leaena began a blessed orcaslicer 2.5.3-2
# update while a manual build of the same tag was compiling, and the second
# build deleted the first one's tree mid-compile.
print("\nbuild lock")
_wr = tempfile.mkdtemp()
_holder = subprocess.Popen(
    [sys.executable, "-c",
     "import sys; sys.path.insert(0, sys.argv[1]);"
     "from minerva import build as b; b._lock_tag(sys.argv[2], 'demo-1.0-1');"
     "print('held', flush=True); sys.stdin.read()",
     os.path.dirname(os.path.dirname(os.path.abspath(__file__))), _wr],
    stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
_held = _holder.stdout.readline().strip() == "held"
check("a build process can take the lock", _held)

os.makedirs(os.path.join(_wr, "demo-1.0-1"), exist_ok=True)
_marker = os.path.join(_wr, "demo-1.0-1", "half-built.o")
open(_marker, "w").close()
_demo = recipe_file("""\
    name=demo
    version=1.0
    release=1
    summary="lock test"
    stage() { install -d "$STAGE/usr/share/demo"; }
""")
try:
    buildmod.build(_demo, outdir=_wr, workroot=_wr, say=lambda _m: None)
    _refused, _msg = False, ""
except RecipeError as exc:
    _refused, _msg = True, str(exc)
check("a second build of the same tag is refused", _refused)
check("the refusal names the build holding it",
      f"pid {_holder.pid}" in _msg, _msg)
check("the refused build left the running build's tree alone",
      os.path.exists(_marker))

try:
    os.close(buildmod._lock_tag(_wr, "demo-1.0-2"))
    _other = True
except RecipeError:
    _other = False
check("a different release of the same package is not blocked", _other)

_holder.stdin.close()
_holder.wait()
try:
    os.close(buildmod._lock_tag(_wr, "demo-1.0-1"))
    _freed = True
except RecipeError:
    _freed = False
check("the lock frees itself when the holder exits", _freed)


# -- summary ------------------------------------------------------------------
print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
if FAIL:
    for name in FAIL:
        print(f"  FAILED: {name}")
    sys.exit(1)
