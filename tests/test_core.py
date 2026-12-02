#!/usr/bin/env python3
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
"""Tests for Minerva's core: elf, db, pkg, index, deps, graph, version.

Written before refactoring those modules, so the refactor has something to
be checked against. minerva/test_minerva.py covers build, recipe, diagnose
and rollback paths - every test there is a bug that actually happened. This
covers what nothing covered at all.

elf.py in particular had NO tests, and MAP.md calls it "the foundation of
everything Minerva claims to know": every dependency answer in the system
inherits its mistakes. It is tested here against real binaries on this
machine, because a hand-built fake ELF would only prove the parser agrees
with whatever the test author believed the format to be.

    python3 tests/test_core.py
"""

import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

from minerva.recipe import RecipeError  # noqa: E402
from minerva import build, db, deps, elf, graph, index, pkg, version  # noqa: E402

PASS = FAIL = 0


def check(label, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok    {label}")
    else:
        FAIL += 1
        print(f"  FAIL  {label}" + (f"\n          {detail}" if detail else ""))


def have(path):
    return os.path.exists(path)


# ============================================================== elf.py =====
# Against real binaries, with readelf as the control where it exists: if the
# parser and readelf disagree about libc's soname, one of them is wrong and
# it is worth knowing which before trusting 299 dependency measurements.
print("elf: reading real binaries on this system")

LIBC = None
for cand in ("/usr/lib/libc.so.6", "/lib/libc.so.6",
             "/usr/lib/x86_64-linux-gnu/libc.so.6"):
    if have(cand):
        LIBC = cand
        break

if LIBC:
    o = elf.read(LIBC)
    check("libc parses", o is not None)
    check("libc declares a soname", o.soname == "libc.so.6", str(o.soname))
    check("and therefore reads as a library", o.is_lib is True)
    check("its ABI is recorded", bool(o.abi), str(o.abi))
    # The control: ask readelf the same question.
    rc = subprocess.run(["sh", "-c", "command -v readelf"],
                        capture_output=True).returncode
    if rc == 0:
        out = subprocess.run(["readelf", "-d", LIBC], capture_output=True,
                             text=True).stdout
        import re
        m = re.search(r"SONAME\).*\[([^\]]+)\]", out)
        check("readelf agrees about the soname",
              m and m.group(1) == o.soname,
              f"readelf said {m.group(1) if m else None}, elf.py said {o.soname}")
        needed = set(re.findall(r"NEEDED\).*\[([^\]]+)\]", out))
        check("readelf agrees about DT_NEEDED",
              needed == set(o.needed),
              f"readelf {sorted(needed)} vs elf.py {sorted(o.needed)}")
    else:
        check("readelf is available as a control", False,
              "cannot cross-check; the parser is unverified against a second "
              "implementation")
else:
    check("libc.so.6 was found to test against", False)

GIT = "/usr/bin/git"
if have(GIT):
    o = elf.read(GIT)
    check("an executable parses", o is not None)
    check("an executable declares no soname", not o.soname, str(o.soname))
    # is_lib is ET_DYN, and a PIE executable is ET_DYN too - so this is True
    # for git. That is why deps.measure_files checks the soname as well.
    check("is_lib is True even for a PIE executable, which is why callers "
          "also check the soname", o.is_lib is True and not o.soname)
    check("it needs libc", any("libc.so" in n for n in o.needed),
          str(o.needed))

print("\nelf: things that are not ELF")
tmp = tempfile.mkdtemp(prefix="minerva-core-test-")
txt = os.path.join(tmp, "script.sh")
with open(txt, "w") as fh:
    fh.write("#!/bin/sh\necho hello\n")
check("a shell script is not ELF", elf.is_elf(txt) is False)
check("and read() returns None rather than raising", elf.read(txt) is None)

empty = os.path.join(tmp, "empty")
open(empty, "w").close()
check("an empty file is not ELF", elf.is_elf(empty) is False)
check("read() on it returns None", elf.read(empty) is None)

if LIBC:
    trunc = os.path.join(tmp, "truncated.so")
    with open(LIBC, "rb") as src, open(trunc, "wb") as dst:
        dst.write(src.read(64))          # a valid header, nothing after it
    check("a truncated ELF is still recognised by its magic",
          elf.is_elf(trunc) is True)
    # It must not raise: one damaged file cannot be allowed to stop a sweep
    # over every binary on the system.
    try:
        elf.read(trunc)
        check("reading a truncated ELF does not raise", True)
    except Exception as exc:                        # noqa: BLE001
        check("reading a truncated ELF does not raise", False,
              f"{type(exc).__name__}: {exc}")

check("a directory is not ELF", elf.is_elf(tmp) is False)
check("a missing path is not ELF", elf.is_elf(os.path.join(tmp, "nope")) is False)
check("read() of a missing path returns None",
      elf.read(os.path.join(tmp, "nope")) is None)
shutil.rmtree(tmp, ignore_errors=True)

# =============================================================== db.py =====
print("\ndb: records survive a round trip")
tmp = tempfile.mkdtemp(prefix="minerva-core-test-")
database = db.Database(tmp)
database.ensure()
records = [
    (pkg.KIND_DIR, "-", "/usr"),
    (pkg.KIND_DIR, "-", "/usr/bin"),
    (pkg.KIND_FILE, "a" * 64, "/usr/bin/thing"),
    (pkg.KIND_LINK, "thing", "/usr/bin/thing-alias"),
]
database.record("thing", {"name": "thing", "version": "1.2", "release": "3",
                          "summary": "a thing"}, records, "# the recipe\n")
e = database.get("thing")
check("the record reads back", e is not None)
check("the version does", e.version == "1.2")
check("the release does", e.release == "3")
check("fullversion joins them", e.fullversion == "1.2-3")
check("every path is kept", sorted(e.paths()) ==
      ["/usr", "/usr/bin", "/usr/bin/thing", "/usr/bin/thing-alias"],
      str(e.paths()))
check("files() is regular files only",
      e.files() == [("a" * 64, "/usr/bin/thing")], str(e.files()))
check("links() is the symlink, with its target",
      e.links() == [("thing", "/usr/bin/thing-alias")], str(e.links()))
check("directories() is the directories",
      sorted(e.directories()) == ["/usr", "/usr/bin"], str(e.directories()))
check("the recipe travels with it", e.recipe == "# the recipe\n")
check("installed() agrees", database.installed("thing") is True)
check("names() lists it", database.names() == ["thing"])
check("owner() finds the file's package",
      database.owner("/usr/bin/thing") == "thing")
check("owner() of an unowned path is None",
      database.owner("/usr/bin/elsewhere") is None)
check("owner() finds a symlink's package too",
      database.owner("/usr/bin/thing-alias") == "thing")

check("conflicts() reports a path another package owns",
      database.conflicts(["/usr/bin/thing"]) == {"/usr/bin/thing": "thing"},
      str(database.conflicts(["/usr/bin/thing"])))
check("conflicts() ignores the package being reinstalled",
      database.conflicts(["/usr/bin/thing"], ignoring="thing") == {},
      str(database.conflicts(["/usr/bin/thing"], ignoring="thing")))
check("conflicts() says nothing about an unowned path",
      database.conflicts(["/usr/bin/new"]) == {})

print("\ndb: a rewritten record replaces the old one entirely")
database.record("thing", {"name": "thing", "version": "2.0"},
                [(pkg.KIND_FILE, "b" * 64, "/usr/bin/only-this")])
e = database.get("thing")
check("the new paths are there", e.paths() == ["/usr/bin/only-this"],
      str(e.paths()))
check("the old ones are gone", "/usr/bin/thing" not in e.paths())
check("owner() forgets the old path",
      database.owner("/usr/bin/thing") is None)

print("\ndb: unmeasured is not the same as needing nothing")
d = database.deps("thing")
check("a package with no deps file is unmeasured", d.measured is False)
check("and reports no packages", d.packages == [])
check("get() of an absent package is None", database.get("nope") is None)
check("installed() of an absent package is False",
      database.installed("nope") is False)
check("forget() removes the record", (database.forget("thing"),
                                      database.get("thing") is None)[1])
check("names() is empty again", database.names() == [])
check("an unreadable database reports nothing installed, not an error",
      db.Database(os.path.join(tmp, "nowhere")).names() == [])
shutil.rmtree(tmp, ignore_errors=True)

# ============================================================== pkg.py =====
print("\npkg: an archive round-trips")
tmp = tempfile.mkdtemp(prefix="minerva-core-test-")
stage = os.path.join(tmp, "stage")
out = os.path.join(tmp, "out")
os.makedirs(os.path.join(stage, "usr/bin"))
os.makedirs(os.path.join(stage, "usr/share/thing"))
with open(os.path.join(stage, "usr/bin/prog"), "w") as fh:
    fh.write("#!/bin/sh\necho prog\n")
os.chmod(os.path.join(stage, "usr/bin/prog"), 0o755)
with open(os.path.join(stage, "usr/share/thing/data"), "w") as fh:
    fh.write("data\n")
os.symlink("prog", os.path.join(stage, "usr/bin/prog-alias"))
# A hardlink group, because getting this wrong is what made git look 3 GiB.
os.link(os.path.join(stage, "usr/bin/prog"),
        os.path.join(stage, "usr/bin/prog-hardlink"))

archive = pkg.create(stage, {"name": "prog", "version": "1.0", "release": "2"},
                     "# recipe text\n", out)
check("create() returns a path that exists", os.path.exists(archive))
check("named name-version-release", os.path.basename(archive).startswith(
    "prog-1.0-2"), os.path.basename(archive))

a = pkg.Archive(archive)
check("the metadata reads back", a.name == "prog" and a.fullversion == "1.0-2",
      f"{a.name} {a.fullversion}")
check("the format marker is set", a.meta.get("format") == pkg.FORMAT)
check("the recipe is embedded", a.recipe == "# recipe text\n")
paths = set(a.paths())
check("the files are listed",
      {"/usr/bin/prog", "/usr/share/thing/data"} <= paths, str(sorted(paths)))
check("the symlink is listed", "/usr/bin/prog-alias" in paths)
check("the hardlink is listed as its own path",
      "/usr/bin/prog-hardlink" in paths)
kinds = {p: k for k, _d, p in a.records}
check("the symlink is recorded as a link",
      kinds["/usr/bin/prog-alias"] == pkg.KIND_LINK)
check("the hardlink is recorded as a file, not a link",
      kinds["/usr/bin/prog-hardlink"] == pkg.KIND_FILE)
check("directories are recorded",
      kinds.get("/usr/bin") == pkg.KIND_DIR, str(kinds.get("/usr/bin")))
check("the file count in the metadata excludes directories",
      int(a.meta["files"]) == sum(1 for k, _d, _p in a.records
                                  if k != pkg.KIND_DIR))
modes = a.modes()
check("modes() reports the executable bit",
      modes.get("/usr/bin/prog", 0) & 0o111, oct(modes.get("/usr/bin/prog", 0)))

print("\npkg: extraction puts it back")
dest = os.path.join(tmp, "root")
os.makedirs(dest)
written = a.extract(dest)
check("extract() reports what it wrote", len(written) >= 3, str(len(written)))
check("the program is there", os.path.exists(os.path.join(dest, "usr/bin/prog")))
check("the symlink is a symlink",
      os.path.islink(os.path.join(dest, "usr/bin/prog-alias")))
check("the symlink points where it did",
      os.readlink(os.path.join(dest, "usr/bin/prog-alias")) == "prog")
check("the executable bit survived",
      os.stat(os.path.join(dest, "usr/bin/prog")).st_mode & 0o111)
# This failed when written. extract() rewrote member.name to strip the
# "root/" prefix but left member.linkname carrying it, so tarfile could not
# find the target and silently extracted a FULL COPY. An archive that
# correctly stored git's 146 names on one inode installed as 3 GiB.
check("a hardlink installs as one inode, not as a copy",
      os.stat(os.path.join(dest, "usr/bin/prog")).st_ino ==
      os.stat(os.path.join(dest, "usr/bin/prog-hardlink")).st_ino)
check("and the link count says so",
      os.stat(os.path.join(dest, "usr/bin/prog")).st_nlink == 2,
      str(os.stat(os.path.join(dest, "usr/bin/prog")).st_nlink))
for kind, digest, path in a.records:
    if kind != pkg.KIND_FILE:
        continue
    live = os.path.join(dest, path.lstrip("/"))
    if pkg.hash_file(live) != digest:
        check(f"{path} extracted with its recorded digest", False)
        break
else:
    check("every extracted file matches its recorded digest", True)

print("\npkg: the install filter owns files to root and keeps setuid")
# polkit was the first setuid package Minerva ever shipped, and it installed
# as "-rwsr-xr-x athenadriauser" - setuid to uid 1001, which the agent helper
# refuses to run as ("needs to be setuid root"). Archives record the build
# user in every entry and tarfile honours that by name when it extracts as
# root, so this filter has to override it. Tested at the filter rather than
# by extracting, because a real chown needs root and these tests do not.
import tarfile as _tfilter
_suid = _tfilter.TarInfo("root/usr/bin/suidprog")
_suid.mode = 0o4755
_suid.uid, _suid.gid = 1001, 1001
_suid.uname = _suid.gname = "athenadriauser"
_filtered = pkg._install_filter(_suid, "/tmp")
check("the filter hands tarfile uid/gid 0",
      (_filtered.uid, _filtered.gid) == (0, 0),
      f"{_filtered.uid}:{_filtered.gid}")
# tarfile's chown() resolves uname/gname first and only falls back to the
# numbers, so leaving the builder's name behind would undo the line above.
check("and the names root/root, which chown() prefers",
      (_filtered.uname, _filtered.gname) == ("root", "root"),
      f"{_filtered.uname}:{_filtered.gname}")
check("the setuid bit still survives the filter",
      _filtered.mode == 0o4755, oct(_filtered.mode))
# The point of calling tar_filter inside it: path escapes stay handled.
# Note which is which - tar_filter STRIPS a leading slash (it is data_filter
# that raises on one) and only refuses a path that climbs out.
_abs = _tfilter.TarInfo("/etc/shadow")
_abs.mode = 0o644
check("an absolute path is made relative to the destination",
      pkg._install_filter(_abs, "/tmp/dest").name == "etc/shadow",
      pkg._install_filter(_abs, "/tmp/dest").name)
_escape = _tfilter.TarInfo("root/../../etc/shadow")
_escape.mode = 0o644
try:
    pkg._install_filter(_escape, "/tmp/dest")
    check("a path that escapes the destination is refused", False)
except _tfilter.OutsideDestinationError:
    check("a path that escapes the destination is refused", True)

print("\npkg: a file that is not a package")
bad = os.path.join(tmp, "notapackage.tar")
import tarfile as _tf
with _tf.open(bad, "w") as t:
    t.add(txt if os.path.exists(txt) else archive, arcname="x")
try:
    pkg.Archive(bad)
    check("a tarball that is not a Minerva package is refused", False)
except ValueError as exc:
    check("a tarball that is not a Minerva package is refused",
          "not a" in str(exc), str(exc))
check("hash_file is stable",
      pkg.hash_file(archive) == pkg.hash_file(archive))
shutil.rmtree(tmp, ignore_errors=True)

# ============================================================ index.py =====
print("\nindex: the loader's search path")
tmp = tempfile.mkdtemp(prefix="minerva-core-test-")
os.makedirs(os.path.join(tmp, "etc"))
os.makedirs(os.path.join(tmp, "usr/lib"))
os.makedirs(os.path.join(tmp, "opt/lib"))
os.makedirs(os.path.join(tmp, "etc/ld.so.conf.d"))
with open(os.path.join(tmp, "etc/ld.so.conf"), "w") as fh:
    fh.write("/opt/lib\ninclude /etc/ld.so.conf.d/*.conf\n")
with open(os.path.join(tmp, "etc/ld.so.conf.d/extra.conf"), "w") as fh:
    fh.write("/usr/local/lib\n")
os.makedirs(os.path.join(tmp, "usr/local/lib"))
sysidx = index.System(tmp)
dirs = sysidx.library_dirs()
check("the conf's own directory is in the path", "/opt/lib" in dirs, str(dirs))
check("an included directory is too", "/usr/local/lib" in dirs, str(dirs))
check("the default /usr/lib is there", "/usr/lib" in dirs, str(dirs))
check("the path has no duplicates", len(dirs) == len(set(dirs)), str(dirs))

print("\nindex: an include that points at itself does not hang")
with open(os.path.join(tmp, "etc/ld.so.conf"), "w") as fh:
    fh.write("include /etc/ld.so.conf\n/opt/lib\n")
sysidx = index.System(tmp)
try:
    dirs = sysidx.library_dirs()
    check("a self-including ld.so.conf terminates", True)
    check("and still yields the directories it lists",
          "/opt/lib" in dirs, str(dirs))
except RecursionError:
    check("a self-including ld.so.conf terminates", False, "RecursionError")
shutil.rmtree(tmp, ignore_errors=True)

print("\nindex: against the real system")
real = index.System("/")
rdirs = real.library_dirs()
check("the real search path is non-empty", len(rdirs) > 0)
check("it includes /usr/lib", "/usr/lib" in rdirs, str(rdirs[:6]))
if LIBC:
    abis = real.native_abis()
    check("the system reports at least one native ABI", bool(abis), str(abis))
    o = elf.read(LIBC)
    prov = real.provider("libc.so.6", o.abi)
    check("libc.so.6 resolves to a package", bool(prov), str(prov))

# ============================================================= deps.py =====
print("\ndeps: $ORIGIN in a RUNPATH")
# Not normalised on purpose: normpath would resolve ".." textually, but the
# kernel resolves a symlink in the path first and can land elsewhere.
check("$ORIGIN becomes the object's own directory",
      deps._expand_runpath("$ORIGIN/../lib", "/usr/lib/rustlib/bin")
      == "/usr/lib/rustlib/bin/../lib",
      deps._expand_runpath("$ORIGIN/../lib", "/usr/lib/rustlib/bin"))
check("and the result is left unnormalised, as the loader would read it",
      ".." in deps._expand_runpath("$ORIGIN/../lib", "/a/b"))
check("${ORIGIN} in braces works too",
      deps._expand_runpath("${ORIGIN}/sub", "/a/b") == "/a/b/sub",
      deps._expand_runpath("${ORIGIN}/sub", "/a/b"))
check("a plain path is unchanged",
      deps._expand_runpath("/usr/lib", "/anywhere") == "/usr/lib")

print("\ndeps: measuring a real package")
m = deps.measure_package(real, "git")
check("something was scanned", m.scanned > 0, str(m.scanned))
check("git depends on something", len(m.depends) > 0, str(m.depends))
check("the measurement converts to plain data", isinstance(m.as_dict(), dict))
check("as_dict carries what the database stores",
      {"depends", "needs_sonames", "unresolved", "unowned", "provided"}
      & set(m.as_dict()) or {"depends"} <= set(m.as_dict()),
      str(sorted(m.as_dict())))

# ============================================================ graph.py =====
print("\ngraph: why, against the real system")
out = []
graph.why("libc.so.6", root="/", say=out.append)
text = "\n".join(out)
check("why names a provider", "provided by" in text, text[:200])
check("why names the loaders", "loaded by" in text, text[:200])
out = []
graph.why("libnothing-at-all.so.99", root="/", say=out.append)
check("an unknown soname is answered, not an error",
      "nothing installed" in "\n".join(out), "\n".join(out)[:200])

# ========================================================== version.py =====
print("\nversion: ordering")
cases = [
    ("1.0", "1.1", -1), ("1.1", "1.0", 1), ("1.0", "1.0", 0),
    ("1.10", "1.9", 1),            # numeric, not lexical
    ("12.2.0", "11.2.0", 1),
    ("1.0", "1.0.1", -1),
    ("2026.1", "2025.1", 1),
    ("1.0a", "1.0", 1),
    ("4.4.4", "4.4.10", -1),
    ("0.17.0", "0.9.0", 1),
]
bad = []
for a, b, want in cases:
    got = version.compare(a, b)
    got = (got > 0) - (got < 0)
    if got != want:
        bad.append(f"{a} vs {b}: wanted {want}, got {got}")
check(f"all {len(cases)} version comparisons are right", not bad, "; ".join(bad))
check("newer() agrees with compare()",
      version.newer("1.10", "1.9") is True
      and version.newer("1.9", "1.10") is False)
check("an equal version is not newer", version.newer("1.0", "1.0") is False)

# ====================================================== transaction.py =====
# Nothing covered install, remove or either guard. The setuid guard in
# particular protects against a failure that is invisible after the fact: the
# install succeeds, and sudo simply stops being able to become root.
print("\ntransaction: install, guards, rollback and remove")
from minerva import transaction  # noqa: E402

tmp = tempfile.mkdtemp(prefix="minerva-core-test-")
stage = os.path.join(tmp, "stage")
out = os.path.join(tmp, "out")
root = os.path.join(tmp, "root")
os.makedirs(os.path.join(stage, "usr/bin"))
os.makedirs(out)
os.makedirs(os.path.join(root, "var/lib/minerva/db"))


def restage(content, mode):
    with open(os.path.join(stage, "usr/bin/prog"), "w") as fh:
        fh.write(content)
    os.chmod(os.path.join(stage, "usr/bin/prog"), mode)


import stat as _stat  # noqa: E402

restage("v1\n", 0o4755)                       # setuid
a1 = pkg.create(stage, {"name": "p", "version": "1", "release": "1"}, "", out)
tx = transaction.Transaction(root, verbose=False)
tx.install(a1)
tx.commit()
live = os.path.join(root, "usr/bin/prog")
check("an install puts the file in place", os.path.exists(live))
check("and keeps its setuid bit",
      bool(os.stat(live).st_mode & _stat.S_ISUID))
check("the database records it", db.Database(root).get("p") is not None)

restage("v2\n", 0o755)                        # setuid dropped
a2 = pkg.create(stage, {"name": "p", "version": "2", "release": "1"}, "", out)
try:
    tx = transaction.Transaction(root, verbose=False)
    tx.install(a2)
    tx.commit()
    check("an upgrade that would drop setuid is refused", False)
except transaction.TransactionError as exc:
    check("an upgrade that would drop setuid is refused",
          "setuid" in str(exc), str(exc).splitlines()[0])
check("and the refusal left the old version in place",
      open(live).read().strip() == "v1")
check("still setuid after the refusal",
      bool(os.stat(live).st_mode & _stat.S_ISUID))
check("the database still describes the old version",
      db.Database(root).get("p").version == "1")

tx = transaction.Transaction(root, verbose=False)
tx.install(a2, force=True)
tx.commit()
check("--force upgrades anyway", open(live).read().strip() == "v2")
check("and the database follows", db.Database(root).get("p").version == "2")

a3 = pkg.create(stage, {"name": "other", "version": "1", "release": "1"}, "", out)
try:
    tx = transaction.Transaction(root, verbose=False)
    tx.install(a3)
    tx.commit()
    check("a package claiming another's file is refused", False)
except transaction.TransactionError as exc:
    check("a package claiming another's file is refused",
          "already owned" in str(exc), str(exc).splitlines()[0])
check("and it was not recorded", db.Database(root).get("other") is None)

missing, changed, unver, unread, volatile = transaction.verify(root, "p")
check("verify finds nothing wrong with a fresh install",
      not (missing or changed), f"{missing} {changed}")
with open(live, "w") as fh:
    fh.write("tampered\n")
missing, changed, _u, _r, _v = transaction.verify(root, "p")
check("verify notices a tampered file", changed == ["/usr/bin/prog"],
      str(changed))
os.unlink(live)
missing, changed, _u, _r, _v = transaction.verify(root, "p")
check("verify notices a deleted file", missing == ["/usr/bin/prog"],
      str(missing))

restage("v2\n", 0o755)
tx = transaction.Transaction(root, verbose=False)
tx.install(a2, force=True)
tx.commit()
tx = transaction.Transaction(root, verbose=False)
tx.remove("p")
tx.commit()
check("remove deletes the file", not os.path.exists(live))
check("and forgets the record", db.Database(root).get("p") is None)
try:
    transaction.verify(root, "p")
    check("verifying a removed package raises", False)
except transaction.TransactionError as exc:
    check("verifying a removed package raises", "not installed" in str(exc))
shutil.rmtree(tmp, ignore_errors=True)

# ============================================================== cli.py =====
# Written before main() was split into per-group helpers, so the split has
# something to be checked against. Nothing here runs a command: it checks
# that every subcommand still parses and still dispatches to the handler it
# is supposed to, which is exactly what rearranging the parser can break.
print("\ncli: every subcommand parses and dispatches")
from minerva import cli  # noqa: E402

EXPECTED = {
    "build": cli.cmd_build, "install": cli.cmd_install,
    "remove": cli.cmd_remove, "measure": cli.cmd_measure,
    "deps": cli.cmd_deps, "rdeps": cli.cmd_rdeps,
    "cascade": cli.cmd_cascade, "why": cli.cmd_why,
    "orphans": cli.cmd_orphans, "stale": cli.cmd_stale,
    "diff": cli.cmd_diff, "list": cli.cmd_list, "info": cli.cmd_info,
    "files": cli.cmd_files, "export": cli.cmd_export, "owns": cli.cmd_owns,
    "verify": cli.cmd_verify, "adopt": cli.cmd_adopt,
    "import": cli.cmd_import, "claim": cli.cmd_claim,
    "check": cli.cmd_check, "outdated": cli.cmd_outdated,
    "upgrade": cli.cmd_upgrade,
}
# One minimal valid invocation per subcommand.
ARGS = {
    "build": ["recipe"], "install": ["pkg"], "remove": ["pkg"],
    "measure": [], "deps": ["pkg"], "rdeps": ["pkg"], "cascade": ["pkg"],
    "why": ["libc.so.6"], "orphans": [], "stale": [], "diff": [],
    "list": [], "info": ["pkg"], "files": ["pkg"], "export": [],
    "owns": ["/usr/bin/git"], "verify": [], "adopt": [], "import": ["path"],
    "claim": ["name", "/usr/bin/git"], "check": [], "outdated": [],
    "upgrade": [],
}

wrong = []
for name, func in sorted(EXPECTED.items()):
    argv = [name] + ARGS[name]
    try:
        args = cli.parse_args(argv)
    except SystemExit as exc:
        wrong.append(f"{name}: argparse rejected {argv} (exit {exc.code})")
        continue
    if getattr(args, "func", None) is not func:
        wrong.append(f"{name}: dispatches to "
                     f"{getattr(getattr(args, 'func', None), '__name__', None)}")
check(f"all {len(EXPECTED)} subcommands parse and dispatch correctly",
      not wrong, "; ".join(wrong[:6]))

check("every cmd_* handler is reachable from a subcommand",
      sorted(EXPECTED.values(), key=lambda f: f.__name__) ==
      sorted((getattr(cli, n) for n in dir(cli)
              if n.startswith("cmd_") and callable(getattr(cli, n))),
             key=lambda f: f.__name__),
      str(sorted(n for n in dir(cli) if n.startswith("cmd_"))))

check("--root defaults to /", cli.parse_args(["list"]).root == "/")
check("--root is accepted before the subcommand",
      cli.parse_args(["--root", "/mnt/x", "list"]).root == "/mnt/x")

for argv, why in ((["nosuchcommand"], "an unknown subcommand"),
                  ([], "no subcommand at all"),
                  (["info"], "a subcommand missing its required argument")):
    try:
        cli.parse_args(argv)
        check(f"{why} is rejected", False)
    except SystemExit as exc:
        check(f"{why} is rejected", exc.code != 0, str(exc.code))

print("\nbuild lint: a RUNPATH into the build tree")

# Built, not faked: the point is what the linker really records, and a
# hand-written ELF would only prove the test's own assumptions.
_cc = shutil.which("gcc")
if not _cc:
    check("gcc present to build the lint fixtures", False, "no gcc")
else:
    _d = tempfile.mkdtemp(prefix="minerva-lint-")
    try:
        _lib = os.path.join(_d, "usr", "lib")
        os.makedirs(_lib)
        _src = os.path.join(_d, "f.c")
        with open(_src, "w") as fh:
            fh.write("int f(void){return 1;}\n")
        for _name, _extra in (("bad",  ["-Wl,-rpath,/tmp/scratch-prefix/lib"]),
                              ("good", ["-Wl,-rpath,/usr/lib/athenadria"]),
                              ("none", [])):
            subprocess.run([_cc, "-shared", "-fPIC", "-o",
                            os.path.join(_lib, f"lib{_name}.so"), _src] + _extra,
                           check=True, capture_output=True)
        _leaks = build._leaked_runpaths(_d)
        check("a RUNPATH into a scratch prefix is caught",
              _leaks == {"/usr/lib/libbad.so"}, repr(_leaks))
        check("a RUNPATH under /usr is not a leak",
              "/usr/lib/libgood.so" not in _leaks)
        check("a file with no RUNPATH is not a leak",
              "/usr/lib/libnone.so" not in _leaks)
    finally:
        shutil.rmtree(_d, ignore_errors=True)

check("a tree with no ELF files at all yields no leaks",
      build._leaked_runpaths(tempfile.mkdtemp(prefix="minerva-empty-")) == set())


print("\nbuild lint: a prefix that was ignored")


class _FakeRecipe:
    name = "fake"
    arrays = {"options": []}


def _lint_refuses(rel):
    """True if _lint rejects a stage containing one file at `rel`."""
    d = tempfile.mkdtemp(prefix="minerva-prefix-")
    try:
        full = os.path.join(d, rel)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w") as fh:
            fh.write("x")
        try:
            build._lint(_FakeRecipe(), d, say=lambda *a: None)
            return False
        except RecipeError:
            return True
    finally:
        shutil.rmtree(d, ignore_errors=True)


check("a stage installing into /usr/local is refused",
      _lint_refuses("usr/local/include/x.h"))
check("a stage installing into /usr is accepted",
      not _lint_refuses("usr/include/x.h"))
check("a stage installing into /usr/etc is refused",
      _lint_refuses("usr/etc/x.conf"))


print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
