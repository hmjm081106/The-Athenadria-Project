#!/usr/bin/env python3
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
"""Tests for minerva verify's classification. No root needed.

verify's whole value is that its complaints mean something. Each category
here exists because reporting it as "modified" was wrong in a specific way:

    missing       the path is gone              a real problem
    changed       content differs               a real problem
    unverifiable  nothing to compare against    we cannot tell
    unreadable    permission wall               we cannot tell
    volatile      a generated cache differs     it differs by design

The last one is the newest and the reason this file exists. athenadria-base
was permanently reported as "2 modified" - gschemas.compiled and
icon-theme.cache - which is true, meaningless, and exactly the noise that
teaches people to ignore a verifier. The exporter had to special-case the
same paths to build an archive at all, which is what made it obvious.

    python3 tests/test_verify.py
"""

import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

from minerva import db, pkg, transaction  # noqa: E402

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
    """A fake root with a package database, built so records can lie."""

    def __init__(self):
        self.tmp = tempfile.mkdtemp(prefix="minerva-verify-test-")
        os.makedirs(os.path.join(self.tmp, "var/lib/minerva/db"))

    def write(self, path, content):
        full = os.path.join(self.tmp, path.lstrip("/"))
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w") as fh:
            fh.write(content)
        return full

    def record(self, name, lines, version="1.0"):
        base = os.path.join(self.tmp, "var/lib/minerva/db", name)
        os.makedirs(base, exist_ok=True)
        with open(os.path.join(base, "meta"), "w") as fh:
            fh.write(f"name={name}\nversion={version}\nrelease=1\n")
        with open(os.path.join(base, "files"), "w") as fh:
            fh.write("\n".join(lines) + "\n")

    def verify(self, name):
        return transaction.verify(self.tmp, name)

    def close(self):
        shutil.rmtree(self.tmp, ignore_errors=True)


CACHE = "/usr/share/glib-2.0/schemas/gschemas.compiled"
ICONS = "/usr/share/icons/hicolor/icon-theme.cache"

# ----------------------------------------------- a generated cache that drifted --
print("a regenerated cache whose digest is stale")
f = Fixture()
f.write(CACHE, "the schemas as they were when this package was installed\n")
f.write(ICONS, "icons as they were\n")
f.write("/usr/bin/real", "a real program\n")
f.record("athenadria-base", [
    f"{pkg.KIND_FILE}\t{pkg.hash_file(os.path.join(f.tmp, 'usr/share/glib-2.0/schemas/gschemas.compiled'))}\t{CACHE}",
    f"{pkg.KIND_FILE}\t{pkg.hash_file(os.path.join(f.tmp, 'usr/share/icons/hicolor/icon-theme.cache'))}\t{ICONS}",
    f"{pkg.KIND_FILE}\t{pkg.hash_file(os.path.join(f.tmp, 'usr/bin/real'))}\t/usr/bin/real",
])
missing, changed, unverifiable, unreadable, volatile = f.verify("athenadria-base")
check("nothing is wrong before anything is rebuilt",
      not (missing or changed or volatile), str((missing, changed, volatile)))

# Now something else installs a schema and an icon, as it must.
f.write(CACHE, "rebuilt after another package shipped a schema\n")
f.write(ICONS, "rebuilt after another package shipped an icon\n")
missing, changed, unverifiable, unreadable, volatile = f.verify("athenadria-base")
check("a rebuilt cache is NOT reported as modified", changed == [], str(changed))
check("it is reported as volatile instead", sorted(volatile) == sorted([CACHE, ICONS]),
      str(volatile))
check("it is not reported as missing", missing == [], str(missing))
check("it is not reported as unverifiable", unverifiable == [], str(unverifiable))
check("the package therefore has no problems",
      not missing and not changed, f"{missing} {changed}")

# A real file next to them must still be checked.
f.write("/usr/bin/real", "tampered\n")
missing, changed, unverifiable, unreadable, volatile = f.verify("athenadria-base")
check("a real file that changed is still reported as modified",
      changed == ["/usr/bin/real"], str(changed))
check("and the caches are still not", sorted(volatile) == sorted([CACHE, ICONS]),
      str(volatile))
f.close()

print("\na volatile path that is missing is still missing")
f = Fixture()
f.write(CACHE, "x\n")
f.record("p", [f"{pkg.KIND_FILE}\t{pkg.hash_file(os.path.join(f.tmp, 'usr/share/glib-2.0/schemas/gschemas.compiled'))}\t{CACHE}"])
os.unlink(os.path.join(f.tmp, "usr/share/glib-2.0/schemas/gschemas.compiled"))
missing, changed, unverifiable, unreadable, volatile = f.verify("p")
check("a deleted cache is reported missing, not excused as volatile",
      missing == [CACHE] and volatile == [], f"{missing} {volatile}")
f.close()

print("\nthe list is the same one the exporter uses")
from minerva import export  # noqa: E402
check("export leaves out exactly the paths verify forgives",
      tuple(export.REGENERATED) == tuple(db.VOLATILE),
      f"{export.REGENERATED}\n          {db.VOLATILE}")
check("there is a rebuild command for the caches",
      len(export.REGENERATE_WITH) >= 4, str(export.REGENERATE_WITH))
check("every volatile path is absolute",
      all(p.startswith("/") for p in db.VOLATILE), str(db.VOLATILE))
check("ld.so.cache is among them, since any library install rewrites it",
      "/etc/ld.so.cache" in db.VOLATILE, str(db.VOLATILE))

# -------------------------------------------- the categories that already existed --
print("\nthe other categories still behave")
f = Fixture()
f.write("/usr/bin/ok", "fine\n")
f.write("/usr/bin/bad", "original\n")
f.write("/usr/bin/nodigest", "never hashed\n")
os.symlink("ok", os.path.join(f.tmp, "usr/bin/alias"))
f.record("mixed", [
    f"{pkg.KIND_FILE}\t{pkg.hash_file(os.path.join(f.tmp, 'usr/bin/ok'))}\t/usr/bin/ok",
    f"{pkg.KIND_FILE}\t{pkg.hash_file(os.path.join(f.tmp, 'usr/bin/bad'))}\t/usr/bin/bad",
    f"{pkg.KIND_FILE}\t\t/usr/bin/nodigest",
    f"{pkg.KIND_FILE}\tdeadbeef\t/usr/bin/alias",
    f"{pkg.KIND_FILE}\tdeadbeef\t/usr/bin/vanished",
])
f.write("/usr/bin/bad", "changed\n")
missing, changed, unverifiable, unreadable, volatile = f.verify("mixed")
check("a changed file is reported changed", changed == ["/usr/bin/bad"], str(changed))
check("a gone file is reported missing", missing == ["/usr/bin/vanished"], str(missing))
check("a record with no digest is unverifiable",
      "/usr/bin/nodigest" in unverifiable, str(unverifiable))
check("a symlink recorded as a file is unverifiable, not changed",
      "/usr/bin/alias" in unverifiable and "/usr/bin/alias" not in changed,
      str(unverifiable))
check("an intact file is in no list at all",
      not any("/usr/bin/ok" in lst for lst in
              (missing, changed, unverifiable, unreadable, volatile)))
check("verify returns five lists", len(f.verify("mixed")) == 5)
f.close()

print("\nerrors")
f = Fixture()
try:
    f.verify("not-installed")
    check("verifying an uninstalled package raises", False)
except transaction.TransactionError as exc:
    check("verifying an uninstalled package raises", "not installed" in str(exc))
f.close()

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
