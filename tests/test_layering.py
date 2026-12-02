#!/usr/bin/env python3
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
"""Check mechanically what MAP.md claims: nothing imports anything above it.

MAP.md opens by promising the package can be read top to bottom, because no
module imports one listed later. That promise is load-bearing - it is why a
new module can be understood without reading the whole package - and it is
the kind of claim that quietly stops being true.

    python3 tests/test_layering.py
"""

import ast
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
MINERVA = os.path.join(HERE, "..", "minerva")

# The order MAP.md documents: foundations, then what is built on them, then
# the top. A module may import anything strictly before it and nothing after.
ORDER = [
    "version", "elf", "pkg", "db", "recipe", "diagnose",
    "deps", "index", "graph", "watch", "build", "adopt", "export",
    "transaction",
    "update", "cascade", "cli",
]

# Not part of the layered core: importer is reached only through cli, and the
# rest are not modules of the library.
EXEMPT = {"__init__", "test_minerva", "importer", "rerecord"}

PASS = FAIL = 0


def check(label, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok    {label}")
    else:
        FAIL += 1
        print(f"  FAIL  {label}" + (f"\n          {detail}" if detail else ""))


def intra_imports(path):
    """Every sibling module this file imports, at any nesting depth."""
    tree = ast.parse(open(path, encoding="utf-8").read())
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.level:
            if node.module:
                found.add(node.module.split(".")[0])
            found.update(a.name for a in node.names)
    return found


modules = sorted(f[:-3] for f in os.listdir(MINERVA) if f.endswith(".py"))
present = [m for m in modules if m not in EXEMPT]
rank = {m: i for i, m in enumerate(ORDER)}

print("MAP.md's order covers every module")
check("every non-exempt module appears in the documented order",
      all(m in rank for m in present),
      str([m for m in present if m not in rank]))
check("the documented order lists no module that does not exist",
      all(m in modules for m in ORDER),
      str([m for m in ORDER if m not in modules]))

print("\nnothing imports anything at or above its own level")
for m in present:
    if m not in rank:
        continue
    imports = {i for i in intra_imports(os.path.join(MINERVA, m + ".py"))
               if i in rank}
    offenders = sorted(i for i in imports if rank[i] >= rank[m])
    check(f"{m} imports only below itself", not offenders,
          f"{m} imports {offenders}, which MAP.md places at or after it")

print("\nthe new module sits where MAP.md says")
exp = intra_imports(os.path.join(MINERVA, "export.py"))
check("export imports db", "db" in exp)
check("export imports pkg", "pkg" in exp)
check("export imports nothing else from the package",
      exp & set(rank.keys()) == {"db", "pkg"}, str(sorted(exp)))
check("export sits at the same level as adopt, which needs the same two",
      intra_imports(os.path.join(MINERVA, "adopt.py")) & set(rank) == {"db", "pkg"})

print("\nMAP.md's own numbers")
text = open(os.path.join(MINERVA, "MAP.md"), encoding="utf-8").read()
nfiles = len([f for f in modules])
check(f"MAP.md documents export.py", "export.py" in text)
check(f"MAP.md's file count matches the {nfiles} files present",
      str(nfiles) in text.split("\n")[2], text.split("\n")[2])

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
