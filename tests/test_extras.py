#!/usr/bin/env python3
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
"""Tests for stage 2b: the software no package contains. No root needed.

This stage exists because "all the apps preinstalled" was not true without
it: Steam and GIMP are flatpaks, in no Minerva package, so stage 2 installed
neither. The tests that matter most are the two arithmetic ones - a hardlink
counted twice, and a package's own file replaced by a copy of itself.

    python3 tests/test_extras.py
"""

import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))

import athenadria_extras as X  # noqa: E402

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
    def __init__(self):
        self.tmp = tempfile.mkdtemp(prefix="athenadria-extras-test-")

    def write(self, rel, content="x", size=None):
        full = os.path.join(self.tmp, rel.lstrip("/"))
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "wb") as fh:
            fh.write(content.encode() if size is None else b"\0" * size)
        return full

    def hardlink(self, src_rel, rel):
        full = os.path.join(self.tmp, rel.lstrip("/"))
        os.makedirs(os.path.dirname(full), exist_ok=True)
        os.link(os.path.join(self.tmp, src_rel.lstrip("/")), full)
        return full

    def close(self):
        shutil.rmtree(self.tmp, ignore_errors=True)


MB = 1024 * 1024

# ------------------------------------------------- a hardlink counts once --
print("size is measured the way the filesystem charges for it")
f = Fixture()
f.write("/var/lib/flatpak/repo/objects/aaa", size=10 * MB)
for i in range(9):
    f.hardlink("/var/lib/flatpak/repo/objects/aaa",
               f"/var/lib/flatpak/app/Steam/files/bin{i}")
tree = X.Tree("/var/lib/flatpak", "whole", "test")
paths, total, _ = X.scan(tree, set(), source_root=f.tmp)
check("all ten names are installed", len(paths) == 10, str(len(paths)))
check("but only ten MiB is counted, not a hundred",
      9 * MB < total < 11 * MB, f"{total / MB:.1f} MiB")
check("summing st_size per path would have said 100 MiB",
      sum(os.lstat(os.path.join(f.tmp, p.lstrip("/"))).st_size
          for p in paths) == 100 * MB)

# Across two trees, one inode must still be charged once.
seen = set()
t1 = X.Tree("/var/lib/flatpak/repo", "whole", "test")
t2 = X.Tree("/var/lib/flatpak/app", "whole", "test")
_p1, b1, _ = X.scan(t1, set(), source_root=f.tmp, seen_inodes=seen)
_p2, b2, _ = X.scan(t2, set(), source_root=f.tmp, seen_inodes=seen)
check("a hardlink group spanning two trees is charged to one of them",
      9 * MB < b1 + b2 < 11 * MB, f"{(b1 + b2) / MB:.1f} MiB")
f.close()

# ------------------------------------------- unowned mode leaves packages alone --
print("\nonly unowned files are taken from a tree packages write into")
f = Fixture()
f.write("/usr/local/bin/from-a-package", "owned")
f.write("/usr/local/bin/hand-built", "unowned")
f.write("/usr/local/bin/also-hand-built", "unowned")
owned = {"/usr/local/bin/from-a-package"}
tree = X.Tree("/usr/local/bin", "unowned", "test")
paths, _b, _s = X.scan(tree, owned, source_root=f.tmp)
check("a package's own file is not copied over itself",
      "/usr/local/bin/from-a-package" not in paths, str(paths))
check("the hand-built ones are copied",
      sorted(paths) == ["/usr/local/bin/also-hand-built",
                        "/usr/local/bin/hand-built"], str(paths))

tree = X.Tree("/usr/local/bin", "whole", "test")
paths, _b, _s = X.scan(tree, owned, source_root=f.tmp)
check("whole mode takes everything, owned or not", len(paths) == 3, str(paths))
f.close()

print("\na whole tree that turns out to contain a package's file is refused")
owned = {"/var/lib/flatpak/something"}
f = Fixture()
f.write("/var/lib/flatpak/something", "x")
bad = X.check_whole_trees(owned, source_root=f.tmp)
check("the conflict is reported", "/var/lib/flatpak" in bad, str(bad))
check("and it names the offending path",
      "/var/lib/flatpak/something" in bad["/var/lib/flatpak"], str(bad))
check("the real system has no such conflict",
      X.check_whole_trees(X.owned_paths("/")) == {})
f.close()

# --------------------------------------------------------- what never travels --
print("\nmachine identity never travels")
f = Fixture()
f.write("/var/lib/ollama/models/blobs/sha256-aaa", "weights")
f.write("/var/lib/ollama/.ollama/id_ed25519", "PRIVATE KEY")
f.write("/var/lib/ollama/.ollama/id_ed25519.pub", "public")
tree = X.Tree("/var/lib/ollama", "whole", "test")
paths, _b, skipped = X.scan(tree, set(), source_root=f.tmp)
check("the model weights are installed",
      any("blobs" in p for p in paths), str(paths))
check("ollama's private key is NOT",
      not any("id_ed25519" in p and not p.endswith(".pub") for p in paths),
      str(paths))
check("nor its public half, so the pair is regenerated together",
      not any("id_ed25519" in p for p in paths), str(paths))
check("the exclusion is reported, not silent",
      any("id_ed25519" in p for p, _w in skipped), str(skipped))
f.close()

print("\nscratch and editor leftovers never travel")
f = Fixture()
f.write("/usr/share/applications/code.desktop", "real")
f.write("/usr/share/applications/pcmanfm.desktop.bak-intltool", "old")
f.write("/usr/share/applications/x.desktop.pre-fix", "older")
f.write("/usr/share/applications/y.desktop.orig", "oldest")
f.write("/usr/share/applications/__pycache__/z.pyc", "junk")
tree = X.Tree("/usr/share/applications", "unowned", "test")
paths, _b, _s = X.scan(tree, set(), source_root=f.tmp)
check("the real launcher is installed",
      paths == ["/usr/share/applications/code.desktop"], str(paths))
f.close()

print("\nan ssh or gnupg directory is refused even inside an allowed tree")
f = Fixture()
f.write("/var/lib/flatpak/app/thing/files/.ssh/id_rsa", "key")
f.write("/var/lib/flatpak/app/thing/files/real", "fine")
tree = X.Tree("/var/lib/flatpak", "whole", "test")
paths, _b, _s = X.scan(tree, set(), source_root=f.tmp)
check("the ssh key is excluded", not any(".ssh" in p for p in paths),
      str(paths))
check("the real file is kept", any(p.endswith("/real") for p in paths),
      str(paths))
f.close()

print("\nthe recipe store goes, without the private project or old copies")
f = Fixture()
f.write("/var/lib/minerva/recipes/which/recipe", "name=which")
f.write("/var/lib/minerva/recipes/athenadria-craft/recipe", "private")
f.write("/var/lib/minerva/recipes/leaena.old/recipe", "old")
tree = [t for t in X.TREES if t.path == "/var/lib/minerva/recipes"][0]
paths, _b, _s = X.scan(tree, set(), source_root=f.tmp)
check("an ordinary recipe is installed",
      paths == ["/var/lib/minerva/recipes/which/recipe"], str(paths))
check("the store is copied from the list, so the excludes hold",
      tree.mode == "unowned")
f.close()

f = Fixture()
f.write("/opt/athenadria-craft/bin/game", "private")
tree = X.Tree("/opt", "unowned", "test")
paths, _b, _s = X.scan(tree, set(), source_root=f.tmp)
check("athenadria-craft is refused from any tree", paths == [], str(paths))
f.close()

print("\nLeaena's act layer travels")
check("/usr/lib/leaena is installed by stage 3",
      any(t.path == "/usr/lib/leaena" and not t.optional for t in X.TREES))

# ------------------------------------------------------------------- rsync --
print("\nthe rsync command preserves what must be preserved")
tree = X.Tree("/var/lib/flatpak", "whole", "test")
argv = X.rsync_argv(tree, [], "/mnt/athenadria")
check("-H is present, or 4.2 GiB becomes 9.8",
      any("H" in a for a in argv if a.startswith("-")), str(argv))
check("-A and -X carry ACLs and xattrs",
      any("A" in a and "X" in a for a in argv if a.startswith("-")), str(argv))
check("--numeric-ids, since the target's passwd may not exist yet",
      "--numeric-ids" in argv, str(argv))
check("the source is the tree, with a trailing slash",
      argv[-2] == "/var/lib/flatpak/", str(argv))
check("the destination is the same path inside the target",
      argv[-1] == "/mnt/athenadria/var/lib/flatpak/", str(argv))

tree = X.Tree("/usr/local/bin", "unowned", "test")
argv = X.rsync_argv(tree, ["/usr/local/bin/x"], "/mnt/athenadria",
                    list_file="/tmp/list")
check("unowned mode drives rsync from a file list",
      "--files-from=/tmp/list" in argv, str(argv))
check("and uses --relative so the paths land where they came from",
      "--relative" in argv, str(argv))

print("\nthe optional tree is opt-in")
names = [t.path for t in X.TREES if t.optional]
check("/var/lib/ollama is the optional one", names == ["/var/lib/ollama"],
      str(names))
check("flatpak is not optional - it is the whole point",
      not [t for t in X.TREES if t.path == "/var/lib/flatpak"][0].optional)
check("every tree says why it is there",
      all(t.why for t in X.TREES), str([t.path for t in X.TREES if not t.why]))
check("every tree is whole or unowned, nothing else",
      all(t.mode in ("whole", "unowned") for t in X.TREES))

print("\ninstall defaults to doing nothing")
f = Fixture()
f.write("/usr/local/bin/thing", "x")
tree = X.Tree("/usr/local/bin", "unowned", "test")
paths, b, sk = X.scan(tree, set(), source_root=f.tmp)
said = []
out = X.install([(tree, paths, b, sk)], target=f.tmp, dry_run=True,
                say=said.append)
check("a dry run runs no rsync", out == [(tree, None)], str(out))
check("it says what it would run", any("would run" in s for s in said))
check("the post-install commands are chrooted into the target",
      all(c[:2] == ["chroot", "/mnt/x"]
          for c in X.post_install_commands("/mnt/x")),
      str(X.post_install_commands("/mnt/x")))
check("flatpak repair is among them",
      any("repair" in c for c in X.post_install_commands("/mnt/x")))
f.close()

print("\nrefusing a target stage 2 has not filled")
f = Fixture()
try:
    X.check_target(os.path.join(f.tmp, "nope"))
    check("a nonexistent target is refused", False)
except X.ExtrasError as exc:
    check("a nonexistent target is refused", "does not exist" in str(exc))
try:
    X.check_target(f.tmp)
    check("a target that is not a mount point is refused", False)
except X.ExtrasError as exc:
    check("a target that is not a mount point is refused",
          "mount point" in str(exc), str(exc))
f.close()

print("\na missing source tree is not an error")
tree = X.Tree("/does/not/exist", "whole", "test")
check("scanning an absent tree returns nothing",
      X.scan(tree, set()) == ([], 0, []))

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
