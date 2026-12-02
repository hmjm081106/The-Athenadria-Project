#!/usr/bin/env python3
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
"""Tests for tools/add-file-records.py. No root needed.

The tool edits a package's ownership baseline, which is the most dangerous
file on the system to get wrong: everything `minerva verify` reports, and
everything `minerva export` ships, comes from it. So every refusal it makes
is tested here, not just the success path - a tool that writes when it should
refuse is worse than one that does nothing.

    python3 tests/test_addrecords.py
"""

import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "..", "tools", "add-file-records.py")

spec = importlib.util.spec_from_file_location("addrecords", TOOL)
A = importlib.util.module_from_spec(spec)
spec.loader.exec_module(A)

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
    """A manifest with a few records, and files on disk to point at."""

    def __init__(self):
        self.tmp = tempfile.mkdtemp(prefix="addrecords-test-")
        self.manifest = os.path.join(self.tmp, "files")
        self.existing = self.file("already-claimed", "old content\n")
        with open(self.manifest, "w") as fh:
            fh.write("d\t-\t/usr\n")
            fh.write(f"f\t{'a' * 64}\t{self.existing}\n")
            fh.write("l\tlibc.so.6\t/usr/lib/libc.so\n")
        os.chmod(self.manifest, 0o640)
        self.before = open(self.manifest).read()

    def file(self, name, content="x" * 100):
        p = os.path.join(self.tmp, name)
        with open(p, "w") as fh:
            fh.write(content)
        return p

    def run(self, *paths):
        """-> (exit code, stdout+stderr)."""
        r = subprocess.run([sys.executable, "-I", TOOL, self.manifest, *paths],
                           capture_output=True, text=True)
        return r.returncode, r.stdout + r.stderr

    def records(self):
        out = {}
        for line in open(self.manifest):
            parts = line.rstrip("\n").split("\t", 2)
            if len(parts) == 3:
                out[parts[2]] = (parts[0], parts[1])
        return out

    def close(self):
        shutil.rmtree(self.tmp, ignore_errors=True)


print("adding a record")
f = Fixture()
new = f.file("minerva-export.py", "def export(): pass\n")
code, out = f.run(new)
check("it succeeds", code == 0, out)
recs = f.records()
check("the path is now claimed, as a file record",
      recs.get(new, ("", ""))[0] == "f", str(recs.get(new)))
check("with the real digest of the file on disk",
      recs.get(new, ("", ""))[1] == A.sha256(new), str(recs.get(new)))
check("exactly once", sum(1 for line in open(f.manifest) if new in line) == 1)
check("the records that were already there are untouched",
      open(f.manifest).read().startswith(f.before), "the prefix changed")
check("the manifest keeps its mode",
      oct(os.stat(f.manifest).st_mode & 0o777) == "0o640",
      oct(os.stat(f.manifest).st_mode & 0o777))
f.close()

print("\nevery refusal, because a tool that writes when it should refuse is "
      "the dangerous kind")
cases = []

f = Fixture()
code, out = f.run(f.existing)
cases.append(("a path already in the manifest is refused", code, out, f,
              "already in the manifest"))

f2 = Fixture()
code2, out2 = f2.run(os.path.join(f2.tmp, "no-such-file"))
cases.append(("a path that does not exist is refused", code2, out2, f2,
              "not a regular file"))

f3 = Fixture()
link = os.path.join(f3.tmp, "a-link")
os.symlink(f3.existing, link)
code3, out3 = f3.run(link)
cases.append(("a symlink is refused - it needs a link record", code3, out3, f3,
              "symlink"))

f4 = Fixture()
code4, out4 = f4.run(f4.tmp)
cases.append(("a directory is refused", code4, out4, f4, "directory"))

f5 = Fixture()
code5, out5 = f5.run("usr/lib/minerva/export.py")
cases.append(("a relative path is refused", code5, out5, f5, "absolute"))

f6 = Fixture()
twice = f6.file("twice.py")
code6, out6 = f6.run(twice, twice)
cases.append(("the same path named twice is refused", code6, out6, f6,
              "named twice"))

for label, code, out, fx, phrase in cases:
    check(label, code != 0 and phrase in out, f"code={code} out={out!r}")
    check(f"  ... and the manifest was not written at all",
          open(fx.manifest).read() == fx.before, "the manifest changed")
    fx.close()

print("\nall or nothing")
f = Fixture()
good = f.file("good.py")
code, out = f.run(good, f.existing)       # one fine, one already claimed
check("one bad path means no path is added", code != 0, out)
check("not even the good one", open(f.manifest).read() == f.before,
      "the manifest changed")
check("and it says nothing was changed", "nothing was changed" in out, out)
f.close()

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
