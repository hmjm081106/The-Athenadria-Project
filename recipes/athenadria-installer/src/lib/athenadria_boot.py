# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
"""Make the target bootable.

Stage 4. Stage 1 made the filesystems, stage 2 installed the packages, 2b the
flatpaks, stage 3 the system identity. None of them put a kernel on the disk
or a bootloader in front of it.

WHAT IS NOT IN ANY PACKAGE

    /boot/athenadria/vmlinuz-<kernel>.efi           the kernel
    /boot/athenadria/initramfs-<kernel>-vesta.img   the startup image
    /boot/athenadria/victoria.conf                  Victoria's menu
    /boot/EFI/BOOT/BOOTX64.EFI                      Victoria itself
    /usr/lib/modules/<kernel>                       ~817 files, ~299 MiB

The kernel is built by hand, so nothing owns it. The modules are checked
against the database and unowned too, which is why they are here and not in
stage 2b: modules without a matching vmlinuz are useless, and splitting them
across two stages is how they come to disagree about a version.

THE BOOT CHAIN IS ATHENADRIA'S OWN (since 2026-11-20)

    firmware -> Victoria -> the Vesta startup image (vesta-early) -> Vesta

GRUB, dracut and systemd are gone from Athenadria. Victoria (the victoria
package) is the bootloader: it starts the kernel through its EFI stub, with
the command line and initrd= from victoria.conf. The startup image is made
by vesta-initramfs (the vesta package).

WHY THE STARTUP IMAGE IS GENERIC

One installer serves the laptop and the desktop, so the image is made with
--no-detect (not from the drivers under THIS machine's root) and carries the
disk drivers either may need - NVMe, SATA, USB storage, Intel VMD, virtio -
and both vendors' CPU microcode (ALL_MICROCODE=1). It takes the LUKS and LVM
identity from the kernel command line, never from this machine's files.

WHY dm-crypt IS NOT IN THE INITRAMFS, AND THAT IS FINE

CONFIG_DM_CRYPT=y, CONFIG_BLK_DEV_DM=y, CONFIG_BTRFS_FS=y. They are built
into the kernel, so there is no module to carry. Reading "dm-crypt: 0
matches" as a missing driver is the mistake of conflating absent with
compiled in.

WHY THE REMOVABLE PATH, AND NO FIRMWARE VARIABLE

The installer runs from a USB stick, possibly for a different machine.
Writing an EFI boot variable would change *this* machine's firmware,
pointing at a disk that may be about to be unplugged. Victoria goes to
EFI/BOOT/BOOTX64.EFI, the path every UEFI tries without needing a variable
at all (and to EFI/athenadria/victoria.efi, where victoria-install keeps it;
`victoria-install --register` on the installed system adds the variable).
"""

import os
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

TARGET = "/mnt/athenadria"

# The RUNNING kernel, not a pinned string. It was pinned to "7.2.8-pm3" and
# the system moved to pm4 and then pm5 without this following, so stage 4
# would have installed a three-generation-old kernel onto a fresh disk - and
# it would have BOOTED, because pm3's image, initramfs and modules are all
# still present, so nothing would have looked wrong. The install would simply
# have been an older system than the one that built it.
#
# uname is the right default for the same reason grub-rotate.py keys off it:
# the running kernel is the only one on the machine that is proven to boot.
# check_source() still has to pass, so a source root that does not contain
# the running kernel fails loudly instead of silently picking another.
KERNEL = os.uname().release

# Where the kernel and initramfs live on the ESP, relative to its root. The
# ESP is mounted at <target>/boot, so these are <target>/boot/athenadria/...
# and Victoria refers to them as \athenadria\... because it reads the ESP.
ESP_SUBDIR = "athenadria"

BOOTLOADER_ID = "Athenadria"          # the one menu entry

# What the installing system provides (the vesta and victoria packages).
VICTORIA_EFI = "usr/local/lib/victoria/victoria.efi"
VESTA_INITRAMFS = "usr/local/sbin/vesta-initramfs"

# The disk drivers a generic startup image carries (each with what it needs;
# one built into the kernel is simply not there to copy).
GENERIC_MODULES = ("nvme ahci sd_mod usb_storage uas vmd virtio_blk "
                   "virtio_scsi virtio_pci sdhci_pci mmc_block i2c_hid_acpi")


def initramfs_name(kernel=KERNEL):
    """The startup image's name on the ESP."""
    return f"initramfs-{kernel}-vesta.img"


class BootError(Exception):
    """Raised for anything that should stop stage 4 before it writes."""


class Step:
    """One thing stage 4 does. kind is "copy", "tree", "write" or "run"."""

    def __init__(self, kind, what, path=None, source=None, content=None,
                 argv=None, mode=None):
        self.kind = kind
        self.what = what
        self.path = path
        self.source = source
        self.content = content
        self.argv = list(argv) if argv else None
        self.mode = mode

    def __str__(self):
        if self.kind == "run":
            return "run      " + " ".join(self.argv)
        if self.kind == "write":
            return f"write    {self.path}  {len(self.content or '')} bytes"
        if self.kind == "tree":
            return f"copy -r  {self.source} -> {self.path}"
        return f"copy     {self.source} -> {self.path}"


# ------------------------------------------------------------ install.conf --

def read_install_conf(target=TARGET):
    """What stage 3 wrote. Returns a dict.

    Stage 4 reads the UUIDs rather than measuring them again. Two blkid runs
    on a disk that is being reorganised can disagree, and a bootloader that
    disagrees with /etc/fstab about which filesystem is root produces a
    system that mounts the wrong thing or nothing at all.
    """
    path = os.path.join(target, "etc/athenadria/install.conf")
    if not os.path.exists(path):
        raise BootError(
            f"{path} does not exist; run stage 3 "
            f"(athenadria-system --apply) first - it writes the UUIDs this "
            f"stage must agree with")
    out = {}
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, _, v = line.partition("=")
            out[k.strip()] = v.strip()
    for need in ("cmdline", "root_uuid", "luks_uuid"):
        if not out.get(need):
            raise BootError(f"{path} has no {need}")
    return out


# ------------------------------------------------------- Victoria's menu --

def victoria_conf(cmdline, kernel=KERNEL, timeout=3):
    """The target's \\athenadria\\victoria.conf (the ESP's athenadria/).

    One entry, named Athenadria: a fresh install offers the kernel it was
    installed with and nothing else. Victoria reads the ESP it was started
    from, so the paths need no disk name - the same file works on any
    machine, wherever the disk ends up.
    """
    return f"""# Victoria's menu - Athenadria
#
# Written by athenadria-install, stage 4. One entry, on purpose. The kernel
# command line here must match /etc/fstab and /etc/crypttab: all three come
# from the UUIDs stage 3 recorded in /etc/athenadria/install.conf.
timeout {timeout}
entry {BOOTLOADER_ID}
linux \\{ESP_SUBDIR}\\vmlinuz-{kernel}.efi
initrd \\{ESP_SUBDIR}\\{initramfs_name(kernel)}
options {cmdline}
"""


def conf_entries(conf_text):
    """The entry titles in a victoria.conf, in order."""
    return [line[len("entry "):].strip() for line in conf_text.splitlines()
            if line.startswith("entry ")]


# ------------------------------------------------------------------- source --

def source_files(kernel=KERNEL, source_root="/"):
    """Where stage 4's inputs are on the installing system.

    System.map is not among them: it is optional (copied when there is
    one), and a kernel that boots fine without it must not be refused.
    """
    boot = os.path.join(source_root, "boot") if source_root != "/" else "/boot"
    return {
        "vmlinuz": os.path.join(boot, ESP_SUBDIR, f"vmlinuz-{kernel}.efi"),
        "config": os.path.join(boot, f"config-{kernel}"),
        "victoria": os.path.join(source_root, VICTORIA_EFI),
        "vesta-initramfs": os.path.join(source_root, VESTA_INITRAMFS),
    }


def sysmap_file(kernel=KERNEL, source_root="/"):
    """System.map, if the installing system has it (None if not)."""
    boot = os.path.join(source_root, "boot") if source_root != "/" else "/boot"
    path = os.path.join(boot, f"System.map-{kernel}")
    return path if os.path.exists(path) else None


# x86 takes microcode from an UNCOMPRESSED cpio archive concatenated onto the
# front of the initramfs, at the fixed path kernel/x86/microcode/<vendor>.bin.
# CONFIG_MICROCODE=y and MICROCODE_LATE_LOADING is off, so that early archive
# is the only way an update reaches the CPU: without it the processor runs
# whatever the firmware loaded and there is no second chance after boot.
#
# Read by parsing the newc headers rather than by shelling out to lsinitrd:
# the early archive is plain bytes at a known offset, so this needs no dracut
# on the machine doing the asking and does not decompress 35 MB to answer. It
# also means the check works on an image copied from somewhere else.
#
# A grep of the image would NOT answer this - see the module docstring, where
# "cryptsetup" is present yet does not appear to grep.
EARLY_CPIO_MAGIC = b"070701"
MICROCODE_DIR = "kernel/x86/microcode"


def early_cpio_names(path, limit=64 * 1024 * 1024):
    """The names in the uncompressed cpio prepended to an initramfs.

    Returns a list, empty if there is no early archive. None means the
    question could not be answered - the file is unreadable or is not an
    initramfs - which is deliberately different from "no microcode", because
    only one of those two is a finding.
    """
    try:
        with open(path, "rb") as fh:
            blob = fh.read(limit)
    except OSError:
        return None
    if not blob.startswith(EARLY_CPIO_MAGIC):
        # No early archive. That is an answer, not a failure to answer: a
        # dracut image with early_microcode off starts with its compression
        # magic instead.
        return []
    names, at = [], 0
    while at + 110 <= len(blob):
        if blob[at:at + 6] != EARLY_CPIO_MAGIC:
            break           # the compressed main image starts here
        try:
            size = int(blob[at + 54:at + 62], 16)
            namesize = int(blob[at + 94:at + 102], 16)
        except ValueError:
            return None     # a header that is not hex is a corrupt image
        name = blob[at + 110:at + 110 + namesize].split(b"\0")[0]
        name = name.decode("utf-8", "replace")
        if name == "TRAILER!!!":
            at += 110 + namesize
            at += -at % 4
            continue        # archives are concatenated; another may follow
        names.append(name)
        at += 110 + namesize
        at += -at % 4       # the header+name is padded before the data
        at += size
        at += -at % 4       # and so is the data
    return names


def microcode_vendors(image):
    """Which CPU vendors' microcode the startup image at `image` carries.

    Returns a sorted list of vendor ids ("AuthenticAMD", "GenuineIntel"), or
    None if the image could not be read. The image is generic - made with
    ALL_MICROCODE=1 - and one installer serves both machines, so BOTH
    vendors belong in it regardless of which CPU built it.
    """
    names = early_cpio_names(image)
    if names is None:
        return None
    found = set()
    for name in names:
        head, _, tail = name.rpartition("/")
        if head == MICROCODE_DIR and tail.endswith(".bin"):
            found.add(tail[:-len(".bin")])
    return sorted(found)


def modules_dir(kernel=KERNEL, source_root="/"):
    """Where the kernel's modules are. /lib is a symlink to /usr/lib here."""
    base = os.path.join(source_root, "usr/lib/modules") \
        if source_root != "/" else "/usr/lib/modules"
    return os.path.join(base, kernel)


def check_source(kernel=KERNEL, source_root="/"):
    """Refuse to plan an install of a kernel that is not all present.

    A kernel without its files, or with an empty one, or no Victoria or
    vesta-initramfs to boot it with, produces a machine that stops at the
    firmware - the worst place to discover a missing file, because the disk
    is already written.
    """
    missing = []
    for label, path in source_files(kernel, source_root).items():
        if not os.path.exists(path):
            missing.append(f"{label}: {path} does not exist")
        elif os.path.getsize(path) == 0:
            missing.append(f"{label}: {path} is empty")
    mods = modules_dir(kernel, source_root)
    if not os.path.isdir(mods):
        missing.append(f"modules: {mods} does not exist")
    elif not os.path.exists(os.path.join(mods, "modules.dep")):
        missing.append(f"modules: {mods} has no modules.dep; run depmod")
    if missing:
        raise BootError(f"kernel {kernel} is not installable:\n    "
                        + "\n    ".join(missing))
    return True


def check_target(target=TARGET):
    """Refuse a target that the earlier stages have not finished with."""
    if not os.path.isdir(target):
        raise BootError(f"{target} does not exist; run the disk stage first")
    if not os.path.ismount(target):
        raise BootError(f"{target} is not a mount point")
    esp = os.path.join(target, "boot")
    if not os.path.ismount(esp):
        raise BootError(f"{esp} is not a mount point; the ESP must be mounted "
                        f"there, or Victoria is installed onto the root "
                        f"filesystem where the firmware cannot read it")
    dbdir = os.path.join(target, "var/lib/minerva/db")
    if not os.path.isdir(dbdir) or not os.listdir(dbdir):
        raise BootError(f"{target} has no installed packages; run stage 2 first")
    return True


# --------------------------------------------------------------- the plan --

def plan(target=TARGET, kernel=KERNEL, source_root="/", conf=None,
         timeout=3):
    """Every step stage 4 would take. Reads only; writes nothing."""
    check_source(kernel, source_root)
    conf = conf if conf is not None else read_install_conf(target)
    src = source_files(kernel, source_root)
    esp = os.path.join(target, "boot")
    steps = [
        Step("copy", "the kernel, onto the ESP where Victoria reads it",
             path=os.path.join(esp, ESP_SUBDIR, f"vmlinuz-{kernel}.efi"),
             source=src["vmlinuz"]),
        Step("copy", "the kernel config, so the target can say what it has",
             path=os.path.join(esp, f"config-{kernel}"),
             source=src["config"]),
    ]
    sysmap = sysmap_file(kernel, source_root)
    if sysmap:
        steps.append(
            Step("copy", "System.map, for anything that resolves kernel symbols",
                 path=os.path.join(esp, f"System.map-{kernel}"), source=sysmap))
    steps += [
        Step("tree", "the modules, including the NVIDIA ones",
             path=os.path.join(target, "usr/lib/modules", kernel),
             source=modules_dir(kernel, source_root)),
        # depmod against the target, not the running system, so modules.dep
        # names paths that exist there.
        Step("run", "rebuild the module dependency index in the target",
             argv=["depmod", "-a", "-b", target, kernel]),
        Step("run", "make the startup image: generic (any disk, both CPU "
                    "vendors' microcode), so it works on either machine",
             argv=["env", "ALL_MICROCODE=1", src["vesta-initramfs"],
                   "-o", os.path.join(esp, ESP_SUBDIR, initramfs_name(kernel)),
                   "-k", kernel, "--no-detect", "-m", GENERIC_MODULES]),
        Step("copy", "Victoria, at the path every UEFI firmware tries "
                     "(no firmware variable on this machine is touched)",
             path=os.path.join(esp, "EFI", "BOOT", "BOOTX64.EFI"),
             source=src["victoria"]),
        Step("copy", "Victoria, where victoria-install keeps it",
             path=os.path.join(esp, "EFI", "athenadria", "victoria.efi"),
             source=src["victoria"]),
        Step("write", "Victoria's menu: one entry, named Athenadria",
             path=os.path.join(esp, ESP_SUBDIR, "victoria.conf"),
             content=victoria_conf(conf["cmdline"], kernel, timeout),
             mode=0o644),
    ]
    return steps, conf


def execute(steps, dry_run=True, say=None):
    """Carry out the plan. Returns how many steps ran.

    dry_run defaults to True, like every other stage's executor.
    """
    say = say or (lambda *_a: None)
    done = 0
    for i, step in enumerate(steps, 1):
        say(f"  [{i}/{len(steps)}] {step.what}")
        say(f"      {step}")
        if dry_run:
            continue
        if step.kind == "copy":
            os.makedirs(os.path.dirname(step.path), exist_ok=True)
            shutil.copy2(step.source, step.path)
        elif step.kind == "tree":
            if os.path.exists(step.path):
                shutil.rmtree(step.path)
            os.makedirs(os.path.dirname(step.path), exist_ok=True)
            # symlinks=True: /usr/lib/modules/<k>/build points at the source
            # tree and must stay a link, not become a copy of it.
            shutil.copytree(step.source, step.path, symlinks=True)
        elif step.kind == "write":
            os.makedirs(os.path.dirname(step.path), exist_ok=True)
            if os.path.lexists(step.path):
                os.unlink(step.path)
            with open(step.path, "w", encoding="utf-8") as fh:
                fh.write(step.content)
            if step.mode is not None:
                os.chmod(step.path, step.mode)
        elif step.kind == "run":
            p = subprocess.run(step.argv, capture_output=True, text=True)
            if p.returncode != 0:
                raise BootError(
                    f"{' '.join(step.argv)} failed (rc={p.returncode}):\n"
                    f"    {p.stderr.strip()[:400]}")
        else:
            raise BootError(f"unknown step kind: {step.kind}")
        done += 1
    return done


def advise(target=TARGET, kernel=KERNEL):
    """Things worth saying about the target that do not stop it booting.

    Separate from verify() on purpose. verify() means "this target will not
    boot", and the installer exits non-zero on it. An initramfs with
    no microcode boots perfectly well - it just leaves the CPU on whatever
    revision the firmware loaded - so it belongs here. Folding the two
    together would either downgrade a real boot failure to a note or fail an
    install over a performance and errata matter.
    """
    notes = []
    installed = os.path.join(target, "boot", ESP_SUBDIR,
                             initramfs_name(kernel))
    names = early_cpio_names(installed)
    if names is None:
        return notes            # unreadable: verify() already says so
    got = {n.rpartition("/")[2][:-len(".bin")] for n in names
           if n.rpartition("/")[0] == MICROCODE_DIR and n.endswith(".bin")}
    if not got:
        notes.append("the installed initramfs carries no CPU microcode at "
                     "all. CONFIG_MICROCODE_LATE_LOADING is off, so the early "
                     "cpio is the only route: every CPU will run the revision "
                     "its firmware loaded. Make it again with "
                     "ALL_MICROCODE=1 vesta-initramfs.")
    else:
        # The image is generic - ALL_MICROCODE=1 - and one copy serves the
        # Intel laptop and the AMD desktop, so a vendor missing from it is a
        # gap on the OTHER machine, which is exactly the one not around to
        # notice.
        for vendor in ("AuthenticAMD", "GenuineIntel"):
            if vendor not in got:
                notes.append(
                    f"the installed initramfs has microcode for "
                    f"{', '.join(sorted(got))} but not {vendor}, so a "
                    f"{vendor} machine installed from it runs firmware "
                    f"microcode. The image is generic and serves both "
                    f"vendors; both belong in it.")
    return notes


def verify(target=TARGET, kernel=KERNEL):
    """Check the target can actually boot. Returns a list of problems.

    Run after execute, because every one of these is a way to stop at the
    firmware or at Victoria - which is discovered only on the first boot of
    a machine whose disk has already been written.
    """
    esp = os.path.join(target, "boot")
    problems = []

    def need(path, why):
        if not os.path.exists(path):
            problems.append(f"{path} is missing: {why}")
        elif os.path.isfile(path) and os.path.getsize(path) == 0:
            problems.append(f"{path} is empty: {why}")

    need(os.path.join(esp, ESP_SUBDIR, f"vmlinuz-{kernel}.efi"),
         "nothing to boot")
    need(os.path.join(esp, ESP_SUBDIR, initramfs_name(kernel)),
         "the kernel cannot unlock the root filesystem")
    need(os.path.join(esp, ESP_SUBDIR, "victoria.conf"), "Victoria has no menu")
    need(os.path.join(esp, "EFI", "BOOT", "BOOTX64.EFI"),
         "the firmware has nothing to load at the removable path")
    need(os.path.join(target, "usr/lib/modules", kernel, "modules.dep"),
         "the module index is missing, so modprobe finds nothing")

    cfg_path = os.path.join(esp, ESP_SUBDIR, "victoria.conf")
    if os.path.exists(cfg_path):
        with open(cfg_path, encoding="utf-8") as fh:
            cfg = fh.read()
        if f"vmlinuz-{kernel}.efi" not in cfg:
            problems.append("victoria.conf does not name the kernel that was "
                            "installed")
        if initramfs_name(kernel) not in cfg:
            problems.append("victoria.conf does not name the startup image "
                            "that was made")
        if "rd.luks.uuid=" not in cfg:
            problems.append("victoria.conf has no rd.luks.uuid; the startup "
                            "image will not know which container to unlock")
        if "rootflags=subvol=@" not in cfg:
            problems.append("victoria.conf has no rootflags=subvol=@; the "
                            "kernel will mount the btrfs top level and find "
                            "no init")
        entries = conf_entries(cfg)
        if entries != [BOOTLOADER_ID]:
            problems.append(f"victoria.conf should offer exactly one entry "
                            f"named {BOOTLOADER_ID}, not {entries}")
        # The cmdline must agree with what stage 3 wrote into fstab.
        fstab = os.path.join(target, "etc/fstab")
        if os.path.exists(fstab):
            with open(fstab, encoding="utf-8") as fh:
                ft = fh.read()
            m = re.search(r"root=UUID=(\S+)", cfg)
            if m and f"UUID={m.group(1)}" not in ft:
                problems.append(
                    f"victoria.conf boots root=UUID={m.group(1)}, which "
                    f"/etc/fstab does not mention; the bootloader and the "
                    f"installed system disagree about which filesystem is root")
    return problems
