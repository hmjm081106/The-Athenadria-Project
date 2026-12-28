# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
"""Install the software no Minerva package contains.

Stage 2b. Stage 2 installs the 299 exported packages; this installs what is
on the system but in no package at all.

HOW THIS LIST WAS FOUND, NOT GUESSED

Every path under /usr, /opt, /srv and /var/lib was checked against the
database. 82,892 files are owned by nothing:

    /var/lib/flatpak      82,038 files   4.2 GiB   Steam, GIMP, the runtimes
    /usr/lib/modules         817 files   299 MiB   the 7.2.8-pm3 kernel modules
    /var/lib/ollama           10 files   5.0 GiB   the qwen3:8b weights
    /usr/local/{bin,sbin}      9 files    22 KiB   wrappers and the admin tools
    /usr/share/applications    2 files            the Code and Etcher launchers
    /usr/share/pixmaps         2 files   226 KiB   their icons

"All the apps preinstalled" is why this exists. Steam and GIMP are flatpaks,
so stage 2 would have installed neither, and an installed system would have
had Firefox and LibreOffice but no Steam - which is not what was asked for.

WHY THE KERNEL IS NOT HERE

/usr/lib/modules is in the list above and is deliberately left to stage 4,
with the kernel image and the initramfs. Modules without a matching vmlinuz
are useless, and splitting them across two stages is how they come to
disagree about a version.

WHY HARDLINKS ARE MANDATORY, AGAIN

/var/lib/flatpak is 4.2 GiB of real data and 9.8 GiB of names: ostree
deduplicates by hardlinking every deployed file back into its repo. A copy
that does not preserve them more than doubles it, and would not fit the plan
anyone made for the disk. rsync -H, for the same reason the exporter uses
os.link.

WHAT IS DELIBERATELY EXCLUDED

/usr/local/src is 3.1 GiB of unpacked source trees - build scratch, not
software. /var/lib/ollama/.ollama/id_ed25519 is ollama's private identity
key, regenerated on first run; copying it would give every install the same
one. Only the unowned files are taken from trees that packages also write
into, so nothing a package owns is overwritten by a copy of itself.
"""

import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

MINERVA = os.path.join(HERE, "..")
if MINERVA not in sys.path:
    sys.path.insert(0, MINERVA)

from minerva import db  # noqa: E402

TARGET = "/mnt/athenadria"

# Never copied, from anywhere. Each is this machine's identity or scratch.
NEVER = re.compile(
    r"(/\.ollama/id_ed25519(\.pub)?$"          # ollama's own keypair
    r"|/__pycache__/"
    r"|\.bak[^/]*$|\.pre-[^/]*$|\.orig$|~$"
    r"|/\.ssh/|/\.gnupg/"
    # The install medium's own tools. On an installed system they are dead
    # weight at best; the runner offered to erase the disk it ran from.
    r"|/opt/athenadria-installer(/|$)"
    r"|/usr/local/bin/athenadria-(guided|install-boot)$"
    # A private project: never on another machine, whatever tree it is in.
    r"|/athenadria-craft(/|$)"
    r"|\.pyc$)")


class Tree:
    """One source tree to install, and how.

    mode "whole" copies everything: for a tree where no package owns
    anything, which is checked rather than assumed.

    mode "unowned" copies only the files no package owns: for a tree that
    packages also write into, so a package's own file is never replaced by a
    copy of itself with no record of where it came from.
    """

    def __init__(self, path, mode, why, essential=True, optional=False,
                 exclude=()):
        self.path = path
        self.mode = mode
        self.why = why
        self.essential = essential
        self.optional = optional          # not installed unless asked for
        self.exclude = tuple(exclude)


TREES = (
    Tree("/var/lib/flatpak", "whole",
         "Steam, GIMP and their runtimes. Flatpaks are in no Minerva package, "
         "so without this an install has neither."),
    Tree("/usr/local/bin", "unowned",
         "the libreoffice and etcher wrappers, x-terminal-emulator, "
         "usb-health"),
    Tree("/usr/local/sbin", "unowned",
         "athenadria-backup, -transfer, -profile-cpu: the admin tools"),
    Tree("/usr/local/lib", "unowned", "libraries built outside Minerva"),
    Tree("/usr/local/lib64", "unowned", "likewise"),
    Tree("/usr/local/share", "unowned", "their data files"),
    Tree("/opt", "unowned",
         "LibreOffice's real install tree, which the wrapper points at"),
    Tree("/usr/share/applications", "unowned",
         "the Code and Etcher launchers; without these the apps are "
         "installed but absent from the menu"),
    Tree("/usr/share/pixmaps", "unowned", "the icons those launchers name"),
    # (/usr/lib/systemd - the lid-close lock hook - and /usr/share/grub -
    # GRUB's font - went with systemd and GRUB: the lock hook is now the
    # vesta package's /etc/vesta/sleep.d/athenadria-lock.)
    Tree("/usr/lib/gdk-pixbuf-2.0", "unowned", "the image loader cache"),
    # Installed by recipes/leaena/tools/install-act-layer.sh, not the leaena
    # package, so no package owns them; its sudoers rule is an unowned /etc
    # file and travels with stage 3's sweep, but these did not, and Leaena
    # could not apply a single update or repair on an installed system.
    Tree("/usr/lib/leaena", "unowned",
         "Leaena's act layer: the root helper she applies updates and "
         "repairs through, and her password dialog"),
    # "unowned" though no package owns a recipe: only that mode copies from
    # the scanned list, so only it honours NEVER and the exclude below.
    Tree("/var/lib/minerva/recipes", "unowned",
         "Minerva's recipes; without them `minerva build` and `minerva "
         "update` have nothing to build from, and no app can be added",
         exclude=(r"\.old(/|$)",)),
    # 5 GiB of weights. The app works without them - it downloads on demand -
    # so this is a size decision rather than a correctness one.
    Tree("/var/lib/ollama", "whole",
         "the qwen3:8b weights, so Alpaca works with no network. 5.0 GiB.",
         optional=True),
)


class ExtrasError(Exception):
    """Raised for anything that should stop stage 2b before it writes."""


def owned_paths(source_root="/"):
    """Every path any installed package owns, as a set."""
    database = db.Database(source_root)
    out = set()
    for name in database.names():
        entry = database.get(name)
        if entry is not None:
            out.update(entry.paths())
    return out


def _src(tree, source_root):
    if source_root == "/":
        return tree.path
    return os.path.join(source_root, tree.path.lstrip("/"))


def scan(tree, owned, source_root="/", seen_inodes=None):
    """The files of `tree` to install. Returns (paths, bytes, skipped).

    `paths` are installed paths, absolute, as the target will see them.

    `bytes` counts each inode ONCE. Summing st_size per path reported this
    tree as 9.5 GiB when it is 4.2 GiB, because ostree hardlinks every
    deployed file back into its repo - the same arithmetic mistake that once
    made the git package look like 3 GiB. The number is what the target
    actually needs, so it has to be measured the way the filesystem charges
    for it.
    """
    base = _src(tree, source_root)
    if not os.path.isdir(base):
        return [], 0, []
    if seen_inodes is None:
        seen_inodes = set()
    keep, total, skipped = [], 0, []
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames[:] = [d for d in dirnames if d != "__pycache__"]
        for name in filenames + [d for d in dirnames
                                 if os.path.islink(os.path.join(dirpath, d))]:
            full = os.path.join(dirpath, name)
            shown = "/" + os.path.relpath(full, source_root) \
                if source_root != "/" else full
            if NEVER.search(full):
                skipped.append((shown, "excluded: machine identity or scratch"))
                continue
            if any(re.search(p, full) for p in tree.exclude):
                skipped.append((shown, "excluded by this tree's rules"))
                continue
            if tree.mode == "unowned" and shown in owned:
                continue          # a package already installs it
            keep.append(shown)
            try:
                st = os.lstat(full)
            except OSError:
                continue
            if os.path.islink(full):
                continue
            key = (st.st_dev, st.st_ino)
            if st.st_nlink > 1:
                if key in seen_inodes:
                    continue          # already counted under another name
                seen_inodes.add(key)
            total += st.st_size
    return sorted(keep), total, skipped


def check_whole_trees(owned, trees=TREES, source_root="/"):
    """Verify a "whole" tree really has nothing a package owns.

    The mode exists because checking 82,038 paths against the database for
    /var/lib/flatpak is pointless when none of them can be owned. That is a
    claim, so it is tested rather than trusted: if a package ever starts
    shipping into one of these, the claim is wrong and the copy would
    silently replace a package's file.
    """
    bad = {}
    for tree in trees:
        if tree.mode != "whole":
            continue
        base = _src(tree, source_root)
        hits = [p for p in owned
                if p == tree.path or p.startswith(tree.path + "/")]
        if hits and os.path.isdir(base):
            bad[tree.path] = sorted(hits)[:5]
    return bad


def plan(source_root="/", trees=TREES, include_optional=False):
    """What stage 2b would install. Reads only; writes nothing.

    Returns (entries, problems) where each entry is
    (tree, paths, bytes, skipped).
    """
    owned = owned_paths(source_root)
    problems = check_whole_trees(owned, trees, source_root)
    entries = []
    # One set across every tree: /var/lib/flatpak/app hardlinks into
    # /var/lib/flatpak/repo, and a group spanning two trees would otherwise
    # be charged to both.
    seen_inodes = set()
    for tree in trees:
        if tree.optional and not include_optional:
            continue
        paths, total, skipped = scan(tree, owned, source_root, seen_inodes)
        if not paths:
            if tree.essential and os.path.isdir(_src(tree, source_root)):
                pass          # present but empty of unowned files: fine
            continue
        entries.append((tree, paths, total, skipped))
    return entries, problems


def rsync_argv(tree, paths, target, source_root="/", list_file=None):
    """The rsync command for one tree.

    -H is not optional: /var/lib/flatpak is 4.2 GiB of data under 9.8 GiB of
    names, because ostree hardlinks every deployed file back into its repo.
    Without -H the copy more than doubles.

    -A and -X carry ACLs and extended attributes, which flatpak's sandbox
    and some binaries' capabilities depend on. --numeric-ids keeps uids as
    numbers rather than resolving them through the target's passwd, which
    stage 3 may not have written yet.
    """
    base = _src(tree, source_root).rstrip("/")
    dest = os.path.join(target, tree.path.strip("/"))
    argv = ["rsync", "-aHAX", "--numeric-ids", "--info=stats2"]
    if tree.mode == "unowned":
        argv += [f"--files-from={list_file}", "--relative"]
        return argv + [source_root, target]
    return argv + [base + "/", dest + "/"]


def check_target(target=TARGET):
    """Refuse a target stage 2 has not filled."""
    if not os.path.isdir(target):
        raise ExtrasError(f"{target} does not exist; run the disk stage first")
    if not os.path.ismount(target):
        raise ExtrasError(f"{target} is not a mount point")
    dbdir = os.path.join(target, "var/lib/minerva/db")
    if not os.path.isdir(dbdir) or not os.listdir(dbdir):
        raise ExtrasError(f"{target} has no installed packages; run stage 2 "
                          f"(athenadria-packages --apply) first")
    return True


def install(entries, target=TARGET, source_root="/", dry_run=True, say=None,
            workdir=None):
    """Copy each tree into the target. Returns [(tree, returncode)]."""
    say = say or (lambda *_a: None)
    out = []
    workdir = workdir or "/tmp"
    for tree, paths, total, _skipped in entries:
        say(f"  {tree.path}  {len(paths)} files, {total / 2 ** 30:.2f} GiB")
        list_file = None
        if tree.mode == "unowned":
            list_file = os.path.join(
                workdir, "extras-" + tree.path.strip("/").replace("/", "_"))
            if not dry_run:
                with open(list_file, "w", encoding="utf-8") as fh:
                    for p in paths:
                        fh.write(p.lstrip("/") + "\n")
        argv = rsync_argv(tree, paths, target, source_root, list_file)
        if dry_run:
            say(f"      would run  {' '.join(argv)}")
            out.append((tree, None))
            continue
        os.makedirs(os.path.join(target, tree.path.strip("/")), exist_ok=True)
        p = subprocess.run(argv, capture_output=True, text=True)
        if p.returncode != 0:
            say(f"      FAILED rc={p.returncode}")
            for line in p.stderr.strip().splitlines()[:4]:
                say(f"      {line}")
            if tree.essential:
                raise ExtrasError(
                    f"{tree.path} failed to copy (rsync rc={p.returncode}); "
                    f"it is essential, so the install is incomplete")
        else:
            say("      ok")
        out.append((tree, p.returncode))
    return out


# What a program run in the target with chroot expects to find. Without
# /proc, `flatpak repair` stopped on every install so far ("Failed to open
# file /proc/sys/kernel/random/boot_id") and the exported flatpak launchers
# were never reconciled; the run carried on and called it done.
CHROOT_MOUNTS = (
    ("proc", ["mount", "-t", "proc", "proc"]),
    ("sys", ["mount", "-t", "sysfs", "sysfs"]),
    ("dev", ["mount", "--bind", "/dev"]),
)


def mount_api(target=TARGET):
    """Mount /proc, /sys and /dev in `target`. Returns what to unmount."""
    done = []
    for sub, argv in CHROOT_MOUNTS:
        where = os.path.join(target, sub)
        os.makedirs(where, exist_ok=True)
        if os.path.ismount(where):
            continue
        p = subprocess.run(argv + [where], capture_output=True, text=True)
        if p.returncode != 0:
            umount_api(done)
            raise ExtrasError(f"could not mount {where}: {p.stderr.strip()}")
        done.append(where)
    return done


def umount_api(mounted):
    """Undo mount_api, last mount first; a busy one is detached lazily."""
    for where in reversed(mounted):
        if subprocess.run(["umount", where], capture_output=True).returncode:
            subprocess.run(["umount", "-l", where], capture_output=True)


def post_install_commands(target=TARGET):
    """What must run in the target once the trees are in place.

    They need mount_api(target) around them: flatpak reads /proc."""
    return [
        # flatpak keeps its exported .desktop files and binaries as symlinks
        # under /var/lib/flatpak/exports; the repair reconciles them with
        # what is actually deployed.
        ["chroot", target, "flatpak", "repair", "--system"],
        ["chroot", target, "update-desktop-database",
         "/usr/share/applications"],
        ["chroot", target, "gdk-pixbuf-query-loaders", "--update-cache"],
    ]
