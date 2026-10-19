#!/usr/bin/env python3
"""Tests for stage 2: the package set into the target root. No root needed.

Two of these exist because the first run of the real plan was wrong in a way
nothing complained about:

  - `db.Deps.packages` is a property. Calling it as a method raised
    TypeError, a blanket `except Exception` turned that into "no
    dependencies", and the install order came out alphabetical with
    athenadria-base - which provides libc - at position 78 of 299.
  - the repository holds a NEWER archive than the installed version for two
    packages. Selecting the newest would install software this system has
    never booted.

    python3 tests/test_packages.py
"""

import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
sys.path.insert(0, os.path.join(HERE, ".."))

import athenadria_packages as P  # noqa: E402
from minerva import db, pkg  # noqa: E402

PASS = FAIL = 0


def check(label, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok    {label}")
    else:
        FAIL += 1
        print(f"  FAIL  {label}" + (f"\n          {detail}" if detail else ""))


class Fixture:
    """A fake source database plus a repository of real archives built from it."""

    def __init__(self):
        self.tmp = tempfile.mkdtemp(prefix="athenadria-pkg-test-")
        self.root = os.path.join(self.tmp, "src")
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(os.path.join(self.root, "var/lib/minerva/db"))
        os.makedirs(self.repo)
        self.database = db.Database(self.root)

    def installed(self, name, version="1.0", release="1", needs=None,
                  files=None):
        """Record `name` as installed, with measured deps.

        `files` adds (kind, digest, path) records beyond the /usr directory
        one, which is what the cache audit compares against an archive.
        """
        base = os.path.join(self.root, "var/lib/minerva/db", name)
        os.makedirs(base, exist_ok=True)
        with open(os.path.join(base, "meta"), "w") as fh:
            fh.write(f"name={name}\nversion={version}\nrelease={release}\n")
        with open(os.path.join(base, "files"), "w") as fh:
            fh.write(f"{pkg.KIND_DIR}\t-\t/usr\n")
            for kind, digest, path in (files or ()):
                fh.write(f"{kind}\t{digest}\t{path}\n")
        with open(os.path.join(base, "deps"), "w") as fh:
            for soname, provider in (needs or {}).items():
                fh.write(f"needs\t{soname}\t{provider}\n")

    def archive(self, name, version="1.0", release="1"):
        """Build a real archive for (name, version, release) in the repository."""
        stage = os.path.join(self.tmp, "stage", f"{name}-{version}-{release}")
        os.makedirs(os.path.join(stage, "usr/bin"), exist_ok=True)
        with open(os.path.join(stage, "usr/bin", name), "w") as fh:
            fh.write(f"{name} {version}-{release}\n")
        return pkg.create(stage, {"name": name, "version": version,
                                  "release": release}, "", self.repo)

    def close(self):
        shutil.rmtree(self.tmp, ignore_errors=True)


# ------------------------------------------------- selection is exact, not newest --
print("selecting an archive for each installed package")
f = Fixture()
f.installed("fmt", "11.2.0", "1")
f.installed("xorgproto", "2025.1", "1")
f.installed("mesa", "26.2.4", "1")
f.archive("fmt", "11.2.0", "1")
f.archive("fmt", "12.2.0", "1")          # newer, never installed
f.archive("xorgproto", "2025.1", "1")
f.archive("xorgproto", "2026.1", "1")    # newer, never installed
f.archive("mesa", "26.2.3", "1")
f.archive("mesa", "26.2.3", "2")
f.archive("mesa", "26.2.4", "1")

repo = P.index_repository(f.repo)
chosen, missing = P.select(f.database, repo)
got = {a.name: a.fullversion for a in chosen}
check("one archive is chosen per installed package", len(chosen) == 3, str(got))
check("nothing is reported missing", not missing, str(missing))
check("a NEWER archive is not preferred over the installed version",
      got.get("fmt") == "11.2.0-1", str(got))
check("and not for the second one either",
      got.get("xorgproto") == "2025.1-1", str(got))
check("among older archives the installed version still wins",
      got.get("mesa") == "26.2.4-1", str(got))
check("the repository index saw every archive",
      sum(len(v) for v in repo.values()) == 7,
      str({k: len(v) for k, v in repo.items()}))
f.close()

print("\nan installed package with no archive")
f = Fixture()
f.installed("present", "1.0", "1")
f.installed("absent", "2.0", "1")
f.installed("wrongversion", "3.0", "1")
f.archive("present", "1.0", "1")
f.archive("wrongversion", "3.0", "2")    # same version, different release
chosen, missing = P.select(f.database, P.index_repository(f.repo))
check("the one with an archive is chosen",
      [a.name for a in chosen] == ["present"], str([a.name for a in chosen]))
check("the missing one is reported", ("absent", "2.0-1") in missing, str(missing))
check("a release mismatch counts as missing, not close enough",
      ("wrongversion", "3.0-1") in missing, str(missing))
f.close()

print("\nexcluding a package")
f = Fixture()
f.installed("keep")
f.installed("drop")
f.archive("keep")
f.archive("drop")
chosen, _ = P.select(f.database, P.index_repository(f.repo), exclude=("drop",))
check("an excluded package is not selected",
      [a.name for a in chosen] == ["keep"], str([a.name for a in chosen]))
f.close()

# ------------------------------------------------------------------ ordering --
print("\ninstall order follows the measured dependencies")
deps = {"app": {"libmid"}, "libmid": {"libbase"}, "libbase": set()}
order = P.install_order(deps, lambda n: deps[n], first=())
check("a package follows what it links against",
      order.index("libbase") < order.index("libmid") < order.index("app"),
      str(order))
check("every package appears exactly once",
      sorted(order) == ["app", "libbase", "libmid"], str(order))

deps = {"a": {"b"}, "b": {"a"}, "c": {"a"}}
order = P.install_order(deps, lambda n: deps[n], first=())
check("a cycle still yields every package once",
      sorted(order) == ["a", "b", "c"], str(order))
order2 = P.install_order(deps, lambda n: deps[n], first=())
check("and the same order every time", order == order2, f"{order} {order2}")

deps = {"x": {"nothere"}, "y": set()}
order = P.install_order(deps, lambda n: deps[n], first=())
check("a dependency outside the set is ignored, not installed",
      sorted(order) == ["x", "y"], str(order))

deps = {"self": {"self"}}
order = P.install_order(deps, lambda n: deps[n], first=())
check("a package depending on itself does not hang", order == ["self"],
      str(order))

print("\nthe pinned bootstrap package")
# base provides libc to app, and consumes a library from app: the real shape.
deps = {"base": {"app"}, "app": {"base"}, "other": {"base"}}
order = P.install_order(deps, lambda n: deps[n], first=("base",))
check("the pinned package is installed first", order[0] == "base", str(order))
check("the others still all appear",
      sorted(order) == ["app", "base", "other"], str(order))
order = P.install_order(deps, lambda n: deps[n], first=("notinstalled",))
check("pinning a package that is not in the set is harmless",
      sorted(order) == ["app", "base", "other"], str(order))

print("\ncycles are reported, not hidden")
deps = {"a": {"b"}, "b": {"a"}, "c": {"d"}, "d": {"c"}, "lone": set()}
cycles = P.find_cycles(deps, lambda n: deps[n])
check("both cycles are found", len(cycles) == 2, str(cycles))
check("each cycle names its members",
      sorted(tuple(g) for g in cycles) == [("a", "b"), ("c", "d")], str(cycles))
check("a package in no cycle is not reported",
      not any("lone" in g for g in cycles), str(cycles))

deps = {"a": {"b"}, "b": {"c"}, "c": set()}
check("a plain chain has no cycles",
      P.find_cycles(deps, lambda n: deps[n]) == [], str(P.find_cycles(deps, lambda n: deps[n])))

deep = {f"n{i}": {f"n{i + 1}"} for i in range(3000)}
deep["n3000"] = set()
check("a 3000-deep chain does not blow the stack",
      P.find_cycles(deep, lambda n: deep[n]) == [])
order = P.install_order(deep, lambda n: deep[n], first=())
check("and it still orders correctly",
      order.index("n3000") < order.index("n0"))

# ------------------------------------------- the bug a blanket except hid --
print("\nthe real database answers the way the plan assumes")
real = db.Database("/")
names = list(real.names())
if names:
    d = real.deps(names[0])
    check("Deps.packages is a property, not a method",
          isinstance(d.packages, list),
          f"got {type(d.packages)}; calling it as a method is the bug that "
          f"made the install order alphabetical")
    check("the plan's deps_of returns package names",
          all(isinstance(x, str) for x in d.packages), str(d.packages[:3]))
    check("a package with no deps file gives an empty, unmeasured Deps",
          real.deps("no-such-package-anywhere").packages == []
          and real.deps("no-such-package-anywhere").measured is False)
else:
    check("the real database has packages to ask about", False)

# ------------------------------------------------------------- the target --
print("\nrefusing a target that is not ready")
f = Fixture()
try:
    P.check_target(os.path.join(f.tmp, "nope"))
    check("a nonexistent target is refused", False)
except P.PackageError as exc:
    check("a nonexistent target is refused", "does not exist" in str(exc))
plain = os.path.join(f.tmp, "plain")
os.makedirs(plain)
try:
    P.check_target(plain)
    check("a directory that is not a mount point is refused", False)
except P.PackageError as exc:
    check("a directory that is not a mount point is refused",
          "not a mount point" in str(exc))
f.close()

print("\nno repository at all")
try:
    P.index_repository("/nonexistent-repository-path")
    check("a missing repository is refused", False)
except P.PackageError as exc:
    check("a missing repository is refused", "no package repository" in str(exc))

print("\na file in the repository that is not a package")
f = Fixture()
f.archive("good")
with open(os.path.join(f.repo, "notes.txt"), "w") as fh:
    fh.write("not an archive\n")
with open(os.path.join(f.repo, "broken.mnv.zst"), "wb") as fh:
    fh.write(b"this is not a tarball")
repo = P.index_repository(f.repo)
check("a junk file does not stop the index", "good" in repo, str(list(repo)))
check("and it is not indexed as a package", len(repo) == 1, str(list(repo)))
f.close()

# ------------------------------------------------- the cache audit, by content --
# It used to compare timestamps: artifact older than the install that produced
# it. That flagged every freshly built package, because build writes the
# artifact and then records the install - and it never once saw the real case,
# a file edited in place with its digest re-recorded, which leaves the
# artifact's timestamp untouched and its contents wrong.
print("\nthe cache audit compares content, not timestamps")
f = Fixture()
a = f.archive("match", "1.0", "1")
recs = [(k, d, p) for k, d, p in P.pkg.Archive(a).records
        if k == P.pkg.KIND_FILE]
f.installed("match", "1.0", "1", files=recs)
status = {n: s for n, _, s, _ in P.audit_cache(source_root=f.root,
                                               repo_dir=f.repo)}
check("an archive holding what is installed is ok",
      status.get("match") == "ok", str(status))

# the real 2026-10-19 case: edited in place, digest re-recorded
f.installed("match", "1.0", "1",
            files=[(P.pkg.KIND_FILE, "0" * 64, recs[0][2])])
found = {n: (s, d) for n, _, s, d in P.audit_cache(source_root=f.root,
                                                   repo_dir=f.repo)}
check("a file edited in place after export is reported as owed",
      found.get("match", ("", []))[0] == "owed", str(found))
check("and the offending path is named",
      recs[0][2] in " ".join(found.get("match", ("", []))[1]), str(found))
f.close()

print("\nwhat the audit must NOT call debt")
f = Fixture()
a = f.archive("cases", "1.0", "1")
realrec = [(k, d, p) for k, d, p in P.pkg.Archive(a).records
           if k == P.pkg.KIND_FILE][0]
f.installed("cases", "1.0", "1", files=[
    realrec,
    # a cache the installer regenerates in the target: export leaves it out
    (P.pkg.KIND_FILE, "1" * 64, "/usr/share/glib-2.0/schemas/gschemas.compiled"),
    # a character device: no content to hash, nothing recorded
    (P.pkg.KIND_FILE, "", "/dev/fuse"),
])
status = {n: s for n, _, s, _ in P.audit_cache(source_root=f.root,
                                               repo_dir=f.repo)}
check("a regenerated cache is not debt", status.get("cases") == "ok",
      str(P.audit_cache(source_root=f.root, repo_dir=f.repo)))
check("the volatile list it uses is minerva's own, not a copy",
      "/usr/share/glib-2.0/schemas/gschemas.compiled" in P.db.VOLATILE)
f.close()

# The ivpn case: recorded as a regular file, and installing ivpn later
# replaced it with a symlink to /usr/bin/ivpn. Export ships what is installed,
# so the archive carries a link where the db recorded a file. That is drift
# that was already reasoned about, not debt, and it is the reason 320 of 321
# live packages come back ok instead of 319.
print("\na path the archive carries as a symlink is not debt")
f = Fixture()
stage = os.path.join(f.tmp, "linkstage")
os.makedirs(os.path.join(stage, "usr/local/bin"))
os.symlink("/usr/bin/tool", os.path.join(stage, "usr/local/bin/tool"))
pkg.create(stage, {"name": "linked", "version": "1.0", "release": "1"},
           "", f.repo)
f.installed("linked", "1.0", "1",
            files=[(pkg.KIND_FILE, "2" * 64, "/usr/local/bin/tool")])
audit = P.audit_cache(source_root=f.root, repo_dir=f.repo)
status = {n: st for n, _, st, _ in audit}
check("a file now installed as a symlink is not reported as owed",
      status.get("linked") == "ok", str(audit))
f.close()


print("\nan archive that is absent or unreadable is told apart")
f = Fixture()
f.installed("gone", "3.0", "1")
f.installed("broken", "4.0", "1")
with open(os.path.join(f.repo, "broken-4.0-1.mnv.zst"), "wb") as fh:
    fh.write(b"not a tarball")
status = {n: s for n, _, s, _ in P.audit_cache(source_root=f.root,
                                               repo_dir=f.repo)}
check("a package with no archive is 'absent', not 'owed'",
      status.get("gone") == "absent", str(status))
check("a corrupt archive is 'unreadable', not 'owed'",
      status.get("broken") == "unreadable", str(status))
f.close()


# ------------------------------------------- the two reads cannot disagree --
print("\nthe database is read before the repository is listed")
f = Fixture()
f.installed("steady", "1.0", "1")
f.installed("orrery", "1.0", "1")
f.archive("steady", "1.0", "1")
f.archive("orrery", "1.0", "1")

# Reproduce 2026-10-18. `finish-athenadria.sh` and a build script ran at the
# same time, and the plan reported two packages as missing AT THEIR NEW
# VERSIONS, advising `minerva export`, while both archives sat in the
# repository correct and readable. --apply refuses an incomplete set, so this
# does not merely print something wrong, it blocks an install.
#
# The wrapper installs a package at the moment index_repository returns -
# after the listing, whichever order plan() uses. So the only thing that
# decides the outcome is whether plan() has already read the database by
# then: reading it first makes the stale half the database, and a stale
# database can only ever name a version whose archive is still present.
real_index = P.index_repository
raced = []


def racing_index(repo_dir, skipped=None):
    # `skipped` is accepted and ignored so this reproduction runs against the
    # unfixed index_repository too, which does not take it.
    index = real_index(repo_dir)
    if not raced:
        raced.append(True)
        f.installed("orrery", "1.0", "2")   # the new install record
        f.archive("orrery", "1.0", "2")     # its archive, after the listing
    return index


P.index_repository = racing_index
try:
    ordered, missing, unmeasured, cycles = P.plan(
        repo_dir=f.repo, source_root=f.root)
finally:
    P.index_repository = real_index

got = {a.name: a.fullversion for a in ordered}
check("a package installed mid-plan is not reported missing",
      not missing, str(missing))
check("it is planned at the version the database held when it was read",
      got.get("orrery") == "1.0-1", str(got))
check("the package that did not move is unaffected",
      got.get("steady") == "1.0-1", str(got))
check("the race really did happen during the plan", raced == [True], str(raced))
f.close()


print("\nan unreadable archive says so instead of vanishing")
f = Fixture()
f.installed("good", "1.0", "1")
f.installed("corrupt", "2.0", "1")
f.archive("good", "1.0", "1")
with open(os.path.join(f.repo, "corrupt-2.0-1.mnv.zst"), "wb") as fh:
    fh.write(b"not a tarball at all")
with open(os.path.join(f.repo, "notes.txt"), "w") as fh:
    fh.write("ignore me\n")
skipped = []
ordered, missing, unmeasured, cycles = P.plan(
    repo_dir=f.repo, source_root=f.root, skipped=skipped)
check("the unreadable file is reported, not swallowed",
      [n for n, _ in skipped] == ["corrupt-2.0-1.mnv.zst"], str(skipped))
check("the reason names the exception that was raised",
      bool(skipped) and ":" in skipped[0][1], str(skipped))
check("a file that is not archive-named is not reported as a failure",
      not any(n == "notes.txt" for n, _ in skipped), str(skipped))
check("the package it belongs to is still counted missing",
      ("corrupt", "2.0-1") in missing, str(missing))
check("the readable archive is still planned",
      [a.name for a in ordered] == ["good"], str([a.name for a in ordered]))
f.close()


# ------------------------------------------------------------- dry run --
print("\ninstall_all defaults to doing nothing")
f = Fixture()
f.installed("one")
a = f.archive("one")
archives = [P.Archive(a, "one", "1.0", "1")]
said = []
done = P.install_all(archives, target=f.tmp, say=said.append)
check("the default is a dry run", done == [], str(done))
check("a dry run says what it would do",
      any("would install one" in s for s in said), str(said))
check("a dry run writes no database",
      not os.path.exists(os.path.join(f.tmp, "var/lib/minerva/db")))
check("total_bytes measures the real archives",
      P.total_bytes(archives) == os.path.getsize(a))
f.close()

print("\nthe cache commands run inside the target")
cmds = P.regenerate_commands("/mnt/elsewhere")
check("every command is chrooted into the target",
      all(c[:2] == ["chroot", "/mnt/elsewhere"] for c in cmds), str(cmds))
check("there is one command per cache export leaves out",
      len(cmds) == 4, str(cmds))
check("ldconfig is among them",
      any("ldconfig" in c for c in cmds), str(cmds))

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
