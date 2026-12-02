#!/usr/bin/env python3
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
"""Tests for minerva export. No framework, no dependencies, no root.

Each test builds a small fake root and db in a temp directory, exports from
it, and reads the archive back. The hardlink tests are here because a 146-name
hardlink group in /usr/libexec/git-core is what made git look like a 3 GiB
package; getting that wrong inflates an archive twenty-fold.

    python3 tests/test_export.py
"""

import os
import shutil
import sys
import tarfile
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

from minerva import db, export, pkg  # noqa: E402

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
    """A fake installed system: a root tree plus a minerva db describing it."""

    def __init__(self):
        self.tmp = tempfile.mkdtemp(prefix="minerva-export-test-")
        self.root = os.path.join(self.tmp, "root")
        self.out = os.path.join(self.tmp, "out")
        os.makedirs(os.path.join(self.root, "var/lib/minerva/db"))
        os.makedirs(self.out)
        self.database = db.Database(self.root)

    def write(self, relpath, content, mode=0o644):
        full = os.path.join(self.root, relpath.lstrip("/"))
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w") as fh:
            fh.write(content)
        os.chmod(full, mode)
        return full

    def link(self, src, relpath):
        full = os.path.join(self.root, relpath.lstrip("/"))
        os.makedirs(os.path.dirname(full), exist_ok=True)
        os.link(src, full)
        return full

    def symlink(self, target, relpath):
        full = os.path.join(self.root, relpath.lstrip("/"))
        os.makedirs(os.path.dirname(full), exist_ok=True)
        os.symlink(target, full)
        return full

    def record(self, name, version="1.0", release="1", paths=()):
        """Write a db record. `paths` are installed paths, hashed from the root."""
        base = os.path.join(self.root, "var/lib/minerva/db", name)
        os.makedirs(base, exist_ok=True)
        with open(os.path.join(base, "meta"), "w") as fh:
            fh.write(f"name={name}\nversion={version}\nrelease={release}\n")
        lines = []
        for p in paths:
            full = os.path.join(self.root, p.lstrip("/"))
            if os.path.islink(full):
                lines.append(f"{pkg.KIND_LINK}\t{os.readlink(full)}\t{p}")
            elif os.path.isdir(full):
                lines.append(f"{pkg.KIND_DIR}\t-\t{p}")
            else:
                lines.append(f"{pkg.KIND_FILE}\t{pkg.hash_file(full)}\t{p}")
        with open(os.path.join(base, "files"), "w") as fh:
            fh.write("\n".join(lines) + "\n")

    def record_raw(self, name, lines, version="1.0", release="1"):
        """Write a db record verbatim, so it can disagree with the disk.

        record() derives each kind from what is on disk, which is exactly what
        cannot be used to test drift between the record and the disk.
        """
        base = os.path.join(self.root, "var/lib/minerva/db", name)
        os.makedirs(base, exist_ok=True)
        with open(os.path.join(base, "meta"), "w") as fh:
            fh.write(f"name={name}\nversion={version}\nrelease={release}\n")
        with open(os.path.join(base, "files"), "w") as fh:
            fh.write("\n".join(lines) + "\n")

    def fifo(self, relpath):
        """A fifo stands in for a device node: both are non-regular files with
        no content, and mknod for a character device needs root."""
        full = os.path.join(self.root, relpath.lstrip("/"))
        os.makedirs(os.path.dirname(full), exist_ok=True)
        os.mkfifo(full)
        return full

    def corrupt(self, relpath, content="tampered"):
        with open(os.path.join(self.root, relpath.lstrip("/")), "w") as fh:
            fh.write(content)

    def members(self, archive):
        with tarfile.open(archive) as tar:
            return {m.name: m for m in tar.getmembers()}

    def close(self):
        shutil.rmtree(self.tmp, ignore_errors=True)


def new(paths_builder):
    f = Fixture()
    paths_builder(f)
    return f


# ------------------------------------------------------------ a plain export --
print("exporting a simple package")
f = Fixture()
f.write("/usr/bin/hello", "#!/bin/sh\necho hello\n", 0o755)
f.write("/usr/share/hello/data.txt", "some data\n")
f.symlink("hello", "/usr/bin/hi")
f.record("hello", "2.1", "3",
         ["/usr", "/usr/bin", "/usr/bin/hello", "/usr/bin/hi",
          "/usr/share", "/usr/share/hello", "/usr/share/hello/data.txt"])

res = export.export("hello", f.out, root=f.root, database=f.database)
check("the export succeeds", res.ok, str(res.problems))
check("no problems were reported", res.problems == [], str(res.problems))
if res.ok:
    check("the archive is named name-version-release",
          os.path.basename(res.archive).startswith("hello-2.1-3.mnv"),
          os.path.basename(res.archive))
    m = f.members(res.archive)
    check("the archive carries a MINERVA metadata blob", "MINERVA" in m)
    check("the archive carries a MANIFEST", "MANIFEST" in m)
    check("the payload is rooted at root/", any(k.startswith("root") for k in m))
    check("the executable is present", "root/usr/bin/hello" in m)
    check("the data file is present", "root/usr/share/hello/data.txt" in m)
    check("the executable keeps its mode",
          m["root/usr/bin/hello"].mode & 0o111 != 0,
          oct(m["root/usr/bin/hello"].mode))
    check("the symlink is stored as a symlink",
          "root/usr/bin/hi" in m and m["root/usr/bin/hi"].issym())
    check("the symlink keeps its target",
          m["root/usr/bin/hi"].linkname == "hello")
f.close()

# --------------------------------------------------------------- hardlinks ---
print("\nhardlinks - the thing that made git look like 3 GiB")
f = Fixture()
body = "x" * 4096
src = f.write("/usr/libexec/tool/main", body, 0o755)
names = ["/usr/libexec/tool/main"]
for i in range(12):
    n = f"/usr/libexec/tool/alias{i}"
    f.link(src, n)
    names.append(n)
f.record("tool", paths=["/usr", "/usr/libexec", "/usr/libexec/tool"] + names)

st = os.stat(src)
check("the fixture really made hardlinks", st.st_nlink == 13, f"nlink={st.st_nlink}")
res = export.export("tool", f.out, root=f.root, database=f.database)
check("the export succeeds", res.ok, str(res.problems))
if res.ok:
    m = f.members(res.archive)
    present = [k for k in m if k.startswith("root/usr/libexec/tool/")]
    check("all 13 names are in the archive", len(present) == 13, str(len(present)))
    hardlinks = [k for k, v in m.items() if v.islnk()]
    check("12 of them are stored as hardlink entries, not copies",
          len(hardlinks) == 12, f"{len(hardlinks)} hardlink entries")
    regulars = [k for k in present if m[k].isreg()]
    check("exactly one carries the payload", len(regulars) == 1, str(regulars))
    payload = sum(m[k].size for k in present)
    check("the archive stores the content once, not 13 times",
          payload == len(body), f"{payload} bytes vs {len(body)} for one copy")
    check("the report counts the preserved links", res.links == 12,
          f"links={res.links}")
    check("the report counts one real inode", res.inodes == 1,
          f"inodes={res.inodes}")
f.close()

# ------------------------------------------------------------- verification --
print("\nverification refuses to ship a package that lies")
f = Fixture()
f.write("/usr/bin/thing", "original\n", 0o755)
f.record("thing", paths=["/usr", "/usr/bin", "/usr/bin/thing"])
f.corrupt("/usr/bin/thing", "modified after install\n")

res = export.export("thing", f.out, root=f.root, database=f.database)
check("a modified file stops the export", not res.ok)
check("the problem names the file",
      any("/usr/bin/thing" == p for p, _ in res.problems), str(res.problems))
check("the problem says the digest does not match",
      any("digest" in why for _, why in res.problems), str(res.problems))
check("nothing was written to the output directory",
      os.listdir(f.out) == [], str(os.listdir(f.out)))

res = export.export("thing", f.out, root=f.root, database=f.database,
                    allow_problems=True)
check("--allow-problems exports it anyway", res.ok, str(res.problems))
check("and still reports the problem", len(res.problems) == 1)

res2 = export.export("thing", f.out, root=f.root, database=f.database,
                     verify=False)
check("--no-verify skips hashing and exports", res2.ok, str(res2.problems))
check("--no-verify reports no problems", res2.problems == [])
f.close()

print("\na missing file is a problem, not a crash")
f = Fixture()
f.write("/usr/bin/gone", "here\n")
f.record("gone", paths=["/usr", "/usr/bin", "/usr/bin/gone"])
os.unlink(os.path.join(f.root, "usr/bin/gone"))
res = export.export("gone", f.out, root=f.root, database=f.database)
check("a missing file stops the export", not res.ok)
check("the problem says it is missing",
      any("missing" in why for _, why in res.problems), str(res.problems))
f.close()

# ------------------------------------------------------- generated caches ----
print("\ngenerated caches are left out, not shipped stale")
f = Fixture()
f.write("/usr/bin/app", "app\n", 0o755)
f.write("/usr/share/glib-2.0/schemas/gschemas.compiled", "compiled\n")
f.record("app", paths=["/usr", "/usr/bin", "/usr/bin/app",
                       "/usr/share", "/usr/share/glib-2.0",
                       "/usr/share/glib-2.0/schemas",
                       "/usr/share/glib-2.0/schemas/gschemas.compiled"])
# Drift it, exactly as a real install would.
f.corrupt("/usr/share/glib-2.0/schemas/gschemas.compiled", "recompiled\n")
res = export.export("app", f.out, root=f.root, database=f.database)
check("a drifted generated cache does not stop the export", res.ok,
      str(res.problems))
check("it is reported as skipped",
      any("gschemas.compiled" in p for p, _ in res.skipped), str(res.skipped))
check("the reason given is that it is regenerated",
      any("regenerated" in why for _, why in res.skipped))
if res.ok:
    m = f.members(res.archive)
    check("the stale cache is not in the archive",
          "root/usr/share/glib-2.0/schemas/gschemas.compiled" not in m)
    check("the real content still is", "root/usr/bin/app" in m)
check("every regenerated path is absolute",
      all(p.startswith("/") for p in export.REGENERATED))
check("there is a command to rebuild each kind of cache",
      len(export.REGENERATE_WITH) >= 4)
f.close()

# ------------------------------------------------------------------ recipes --
print("\nthe recipe travels with the package")
f = Fixture()
f.write("/usr/bin/r", "r\n")
f.record("r", paths=["/usr", "/usr/bin", "/usr/bin/r"])
rdir = os.path.join(f.tmp, "recipes")
os.makedirs(os.path.join(rdir, "r"))
with open(os.path.join(rdir, "r", "recipe"), "w") as fh:
    fh.write("name=r\nversion=1.0\n")
res = export.export("r", f.out, root=f.root, database=f.database,
                    recipe_dir=rdir)
check("the export succeeds", res.ok, str(res.problems))
if res.ok:
    check("the recipe from the tree is embedded", "RECIPE" in f.members(res.archive))

res = export.export("r", f.out, root=f.root, database=f.database,
                    recipe_dir=os.path.join(f.tmp, "nonexistent"))
check("a missing recipe is not fatal", res.ok, str(res.problems))
entry = f.database.get("r")
check("recipe_text returns empty when there is none",
      export.recipe_text("r", entry, os.path.join(f.tmp, "nope")) == "")
f.close()

# ------------------------------------------------------------------- errors --
print("\nerrors")
f = Fixture()
try:
    export.export("notinstalled", f.out, root=f.root, database=f.database)
    check("exporting an uninstalled package raises", False)
except export.ExportError as exc:
    check("exporting an uninstalled package raises", "not installed" in str(exc))

base = os.path.join(f.root, "var/lib/minerva/db", "noversion")
os.makedirs(base)
open(os.path.join(base, "meta"), "w").write("name=noversion\n")
open(os.path.join(base, "files"), "w").write("")
try:
    export.export("noversion", f.out, root=f.root, database=f.database)
    check("a record with no version raises", False)
except export.ExportError as exc:
    check("a record with no version raises", "version" in str(exc))
f.close()

# -------------------------------------------------------------- export_all --
print("\nexport_all")
f = Fixture()
for n in ("aa", "bb", "cc"):
    f.write(f"/usr/bin/{n}", f"{n}\n")
    f.record(n, paths=["/usr", "/usr/bin", f"/usr/bin/{n}"])
f.corrupt("/usr/bin/bb", "tampered\n")

results = export.export_all(f.out, root=f.root, database=f.database)
check("every installed package is attempted", len(results) == 3,
      str([r.name for r in results]))
check("the good ones succeed",
      sorted(r.name for r in results if r.ok) == ["aa", "cc"],
      str([r.name for r in results if r.ok]))
check("the tampered one is refused",
      [r.name for r in results if not r.ok] == ["bb"])
check("only the good archives exist",
      sorted(x.split("-")[0] for x in os.listdir(f.out)) == ["aa", "cc"],
      str(os.listdir(f.out)))

results = export.export_all(f.out, root=f.root, database=f.database,
                            names=["aa"])
check("a name list limits what is exported",
      len(results) == 1 and results[0].name == "aa")
results = export.export_all(f.out, root=f.root, database=f.database,
                            names=["nope"])
check("an unknown name is reported, not raised",
      len(results) == 1 and not results[0].ok)
f.close()

# ------------------------------------- what the first full export turned up --
# All three of these refused a package on the first 299-package run, and none
# of them is a corrupt file. transaction.verify already classified each one as
# unverifiable rather than modified; export now agrees with it.
print("\nrecords that disagree with the disk")

# libfuse records /dev/fuse: a character device, with no digest, that devtmpfs
# provides on any running system.
f = Fixture()
f.write("/usr/lib/libfuse3.so.3", "ELF\n")
f.fifo("/dev/fuse")
f.record_raw("libfuse", [
    f"{pkg.KIND_DIR}\t-\t/usr",
    f"{pkg.KIND_DIR}\t-\t/usr/lib",
    f"{pkg.KIND_FILE}\t\t/dev/fuse",
    f"{pkg.KIND_FILE}\t{pkg.hash_file(os.path.join(f.root, 'usr/lib/libfuse3.so.3'))}\t/usr/lib/libfuse3.so.3",
])
r = export.export("libfuse", f.out, root=f.root, database=f.database)
check("a package holding a device node still exports", r.ok, str(r.problems))
check("the device node is not treated as a corrupt file", not r.problems,
      str(r.problems))
check("leaving it out is reported as a note",
      any("/dev/fuse" == path for path, _ in r.notes), str(r.notes))
check("the note says why",
     any("not a regular file" in why for _, why in r.notes), str(r.notes))
check("the archive does not contain it",
      "root/dev/fuse" not in f.members(r.archive), str(list(f.members(r.archive))))
check("the real file is still there",
      "root/usr/lib/libfuse3.so.3" in f.members(r.archive))
f.close()

# athenadria-base records /usr/local/bin/ivpn as a regular file. Installing
# ivpn later replaced it with a symlink to a different program, so hashing it
# followed the link and read as a modification.
f = Fixture()
real = f.write("/usr/bin/ivpn", "the real ivpn binary\n", 0o755)
was = f.write("/usr/local/bin/ivpn", "the original file\n", 0o755)
digest = pkg.hash_file(was)
os.unlink(was)
f.symlink("/usr/bin/ivpn", "/usr/local/bin/ivpn")
f.record_raw("athenadria-base", [
    f"{pkg.KIND_DIR}\t-\t/usr",
    f"{pkg.KIND_DIR}\t-\t/usr/local",
    f"{pkg.KIND_DIR}\t-\t/usr/local/bin",
    f"{pkg.KIND_FILE}\t{digest}\t/usr/local/bin/ivpn",
])
r = export.export("athenadria-base", f.out, root=f.root, database=f.database)
check("a file replaced by a symlink does not refuse the package", r.ok,
      str(r.problems))
check("it is not called a digest mismatch",
      not any("digest" in why for _, why in r.problems), str(r.problems))
check("the drift is reported as a note",
      any("symlink" in why for _, why in r.notes), str(r.notes))
m = f.members(r.archive)
check("the archive carries a symlink, not a file",
      "root/usr/local/bin/ivpn" in m
      and m["root/usr/local/bin/ivpn"].issym(), str(list(m)))
check("the symlink points where the installed one points",
      m["root/usr/local/bin/ivpn"].linkname == "/usr/bin/ivpn",
      m["root/usr/local/bin/ivpn"].linkname)
f.close()

# A record adopted from a source that kept no digests has nothing to compare
# against. That is not a mismatch, and the content still belongs in the package.
f = Fixture()
f.write("/usr/bin/adopted", "content nobody hashed\n", 0o755)
f.record_raw("claimed", [
    f"{pkg.KIND_DIR}\t-\t/usr",
    f"{pkg.KIND_DIR}\t-\t/usr/bin",
    f"{pkg.KIND_FILE}\t\t/usr/bin/adopted",
])
r = export.export("claimed", f.out, root=f.root, database=f.database)
check("a file with no recorded digest still exports", r.ok, str(r.problems))
check("exporting it unverified is reported",
      any("unverified" in why for _, why in r.notes), str(r.notes))
check("its content is in the archive",
      "root/usr/bin/adopted" in f.members(r.archive))
got = {path: d for _k, d, path in pkg.Archive(r.archive).records}
check("the archive records a real digest for it, measured from the stage",
      len(got.get("/usr/bin/adopted", "")) == 64,
      str(got.get("/usr/bin/adopted")))
f.close()

# And a genuine mismatch must still refuse, or none of the above is safe.
f = Fixture()
f.write("/usr/bin/real", "original\n", 0o755)
f.record("real", paths=["/usr", "/usr/bin", "/usr/bin/real"])
f.corrupt("/usr/bin/real", "changed\n")
r = export.export("real", f.out, root=f.root, database=f.database)
check("a regular file whose content changed is still refused", not r.ok)
check("and it is still called a digest mismatch",
      any("digest" in why for _, why in r.problems), str(r.problems))
f.close()

# A dangling symlink is installed, not missing.
f = Fixture()
f.symlink("/nowhere", "/usr/bin/dangling")
f.record_raw("dangle", [
    f"{pkg.KIND_DIR}\t-\t/usr",
    f"{pkg.KIND_DIR}\t-\t/usr/bin",
    f"{pkg.KIND_LINK}\t/nowhere\t/usr/bin/dangling",
])
r = export.export("dangle", f.out, root=f.root, database=f.database)
check("a dangling symlink is exported, not reported missing", r.ok,
      str(r.problems))
f.close()

# A path that really is gone is still a problem.
f = Fixture()
f.write("/usr/bin/gone", "x\n")
f.record("gone", paths=["/usr", "/usr/bin", "/usr/bin/gone"])
os.unlink(os.path.join(f.root, "usr/bin/gone"))
r = export.export("gone", f.out, root=f.root, database=f.database)
check("a deleted file is still refused", not r.ok)
check("and it is still called missing",
      any("missing" in why for _, why in r.problems), str(r.problems))
f.close()

# ------------------------------------------- where the staging tree is built --
# _stage_one hardlinks each file into the stage and only copies when the link
# fails, which it always does across filesystems. The staging tree went to
# tempfile's default, /tmp - a tmpfs on Athenadria - so exporting
# athenadria-base copied 7.3 GiB of installed files into RAM to produce a
# 2.8 GiB archive, and nothing said why it was slow.
print("\nthe staging tree is built beside the source, not in /tmp")

f = Fixture()
os.makedirs(os.path.join(f.root, "var/tmp"))
check("a root with var/tmp on the same filesystem is used for staging",
      export._stage_parent(f.root) == os.path.join(f.root, "var/tmp"),
      str(export._stage_parent(f.root)))
f.close()

f = Fixture()
check("a root with no var/tmp falls back to tempfile's choice",
      export._stage_parent(f.root) is None, str(export._stage_parent(f.root)))
f.close()

check("a root that does not exist falls back too",
      export._stage_parent("/nonexistent-root") is None)

# The point of all of it: the staged file is the SAME INODE as the installed
# one, not a copy of it.
f = Fixture()
os.makedirs(os.path.join(f.root, "var/tmp"))
src = f.write("/usr/bin/tool", "y" * 8192, 0o755)
f.record("tool", "1.0", "1", ["/usr", "/usr/bin", "/usr/bin/tool"])

seen = {}
_real_create = export.pkg.create


def _spying_create(stage, meta, recipe_text, outdir):
    staged = os.path.join(stage, "usr/bin/tool")
    seen["stage"] = stage
    seen["ino"] = os.stat(staged).st_ino
    return _real_create(stage, meta, recipe_text, outdir)


export.pkg.create = _spying_create
try:
    res = export.export("tool", f.out, root=f.root, database=f.database)
finally:
    export.pkg.create = _real_create

check("the export still succeeds", res.ok, str(res.problems))
check("the stage was built under the root's var/tmp",
      seen.get("stage", "").startswith(os.path.join(f.root, "var/tmp")),
      seen.get("stage", ""))
check("the staged file is the same inode as the installed file - a link, "
      "not a copy",
      seen.get("ino") == os.stat(src).st_ino,
      f"staged {seen.get('ino')} vs installed {os.stat(src).st_ino}")
f.close()


print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
