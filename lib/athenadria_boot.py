"""Make the target bootable.

Stage 4. Stage 1 made the filesystems, stage 2 installed the packages, 2b the
flatpaks, stage 3 the system identity. None of them put a kernel on the disk
or a bootloader in front of it.

WHAT IS NOT IN ANY PACKAGE

    /boot/athenadria/vmlinuz-7.2.8-pm3.efi    the kernel
    /boot/athenadria/initramfs-<kernel>.img   the initramfs
    /usr/lib/modules/<kernel>                 ~817 files, ~299 MiB
    /boot/grub/*                              GRUB's own tree

The kernel is built by hand, so nothing owns it. The modules are checked
against the database and unowned too, which is why they are here and not in
stage 2b: modules without a matching vmlinuz are useless, and splitting them
across two stages is how they come to disagree about a version.

WHY THE INITRAMFS IS COPIED, NOT REBUILT

/etc/dracut.conf.d/10-athenadria.conf sets hostonly="no", so dracut built a
generic image: it carries every driver rather than this machine's, and takes
the LUKS and LVM identity from the kernel command line. Checked rather than
assumed - `lsinitrd` shows no /etc/crypttab, no /etc/fstab and no reference
to either of this disk's UUIDs inside it.

That matters because the alternative is running dracut inside a chroot on
the target, against a kernel that is not running, which is a long way to
arrive at the same image. It also means one installer works on the laptop
and the desktop: the generic image has the drivers for both.

(A grep of the compressed image for those UUIDs is NOT evidence either way.
The control proved it: "cryptsetup", which lsinitrd shows IS present, does
not appear to grep. The answer came from lsinitrd and from hostonly="no".)

WHY dm-crypt IS NOT IN THE INITRAMFS, AND THAT IS FINE

CONFIG_DM_CRYPT=y, CONFIG_BLK_DEV_DM=y, CONFIG_BTRFS_FS=y. They are built
into the kernel, so there is no module to carry. Reading "dm-crypt: 0
matches" as a missing driver is the mistake of conflating absent with
compiled in.

WHY --removable AND --no-nvram

The installer runs from a USB stick, possibly for a different machine. Left
to itself grub-install writes an EFI boot variable into *this* machine's
firmware, pointing at a disk that may be about to be unplugged. --removable
installs to EFI/BOOT/BOOTX64.EFI, the path every UEFI tries without needing
a variable at all, and --no-nvram leaves the firmware alone.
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
# and GRUB refers to them as /athenadria/... because its root IS the ESP.
ESP_SUBDIR = "athenadria"

GRUB_TARGET = "x86_64-efi"
BOOTLOADER_ID = "Athenadria"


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


# ------------------------------------------------------------- the grub.cfg --

def grub_cfg(cmdline, kernel=KERNEL, timeout=3):
    """The target's /boot/grub/grub.cfg.

    One entry, named Athenadria. The live USB accumulated four - one per
    kernel built - and the point of a fresh install is that it starts with
    exactly the one it was installed with.

    `search --file` rather than a hard-coded (hd0,gpt1): the disk this is
    installed to will not be the same device name on another machine, or
    after a USB stick is moved to a different port.
    """
    return f"""# /boot/grub/grub.cfg - Athenadria
#
# Written by athenadria-install, stage 4. One entry, on purpose: a fresh
# install offers the kernel it was installed with and nothing else. Entries
# accumulate as kernels are built; that is the running system's business, not
# the installer's.
#
# The kernel command line here must match /etc/fstab and /etc/crypttab. All
# three come from the UUIDs stage 3 recorded in /etc/athenadria/install.conf,
# so they cannot drift apart.

set timeout={timeout}
set default=0
set gfxpayload=keep

# Find the partition holding the kernel, by looking for the kernel. The ESP
# is GRUB's root here, so the path has no /boot prefix.
search --no-floppy --file --set=root /{ESP_SUBDIR}/vmlinuz-{kernel}.efi

menuentry "Athenadria" {{
    linux  /{ESP_SUBDIR}/vmlinuz-{kernel}.efi {cmdline}
    initrd /{ESP_SUBDIR}/initramfs-{kernel}.img
}}

menuentry "Reboot into firmware setup" {{
    fwsetup
}}
"""


# ------------------------------------------------------------------- source --

def source_files(kernel=KERNEL, source_root="/"):
    """Where the kernel's four files are on the installing system."""
    boot = os.path.join(source_root, "boot") if source_root != "/" else "/boot"
    return {
        "vmlinuz": os.path.join(boot, ESP_SUBDIR, f"vmlinuz-{kernel}.efi"),
        "initramfs": os.path.join(boot, ESP_SUBDIR, f"initramfs-{kernel}.img"),
        "config": os.path.join(boot, f"config-{kernel}"),
        "sysmap": os.path.join(boot, f"System.map-{kernel}"),
    }


def modules_dir(kernel=KERNEL, source_root="/"):
    """Where the kernel's modules are. /lib is a symlink to /usr/lib here."""
    base = os.path.join(source_root, "usr/lib/modules") \
        if source_root != "/" else "/usr/lib/modules"
    return os.path.join(base, kernel)


def check_source(kernel=KERNEL, source_root="/"):
    """Refuse to plan an install of a kernel that is not all present.

    A kernel without its initramfs, or with an empty one, produces a machine
    that reaches GRUB and then stops - the worst place to discover a missing
    file, because the disk is already written.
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
                        f"there, or GRUB is installed onto the root "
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
        Step("copy", "the kernel, onto the ESP where the firmware reads it",
             path=os.path.join(esp, ESP_SUBDIR, f"vmlinuz-{kernel}.efi"),
             source=src["vmlinuz"]),
        Step("copy", "the initramfs: generic, so it works on either machine",
             path=os.path.join(esp, ESP_SUBDIR, f"initramfs-{kernel}.img"),
             source=src["initramfs"]),
        Step("copy", "the kernel config, so the target can say what it has",
             path=os.path.join(esp, f"config-{kernel}"),
             source=src["config"]),
        Step("copy", "System.map, for anything that resolves kernel symbols",
             path=os.path.join(esp, f"System.map-{kernel}"),
             source=src["sysmap"]),
        Step("tree", "the modules, including the NVIDIA ones",
             path=os.path.join(target, "usr/lib/modules", kernel),
             source=modules_dir(kernel, source_root)),
        # depmod against the target, not the running system, so modules.dep
        # names paths that exist there.
        Step("run", "rebuild the module dependency index in the target",
             argv=["depmod", "-a", "-b", target, kernel]),
        Step("run", "install GRUB to the ESP, without touching this "
                    "machine's firmware variables",
             argv=["grub-install",
                   f"--target={GRUB_TARGET}",
                   f"--efi-directory={esp}",
                   f"--boot-directory={esp}",
                   f"--bootloader-id={BOOTLOADER_ID}",
                   "--removable",
                   "--no-nvram"]),
        Step("write", "one menu entry, named Athenadria",
             path=os.path.join(esp, "grub", "grub.cfg"),
             content=grub_cfg(conf["cmdline"], kernel, timeout),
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


def verify(target=TARGET, kernel=KERNEL):
    """Check the target can actually boot. Returns a list of problems.

    Run after execute, because every one of these is a way to reach GRUB and
    stop - which is discovered only on the first boot of a machine whose disk
    has already been written.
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
    need(os.path.join(esp, ESP_SUBDIR, f"initramfs-{kernel}.img"),
         "the kernel cannot unlock the root filesystem")
    need(os.path.join(esp, "grub", "grub.cfg"), "GRUB has no menu")
    need(os.path.join(esp, "EFI", "BOOT", "BOOTX64.EFI"),
         "the firmware has nothing to load at the removable path")
    need(os.path.join(target, "usr/lib/modules", kernel, "modules.dep"),
         "the module index is missing, so modprobe finds nothing")

    cfg_path = os.path.join(esp, "grub", "grub.cfg")
    if os.path.exists(cfg_path):
        with open(cfg_path, encoding="utf-8") as fh:
            cfg = fh.read()
        if f"vmlinuz-{kernel}.efi" not in cfg:
            problems.append("grub.cfg does not name the kernel that was "
                            "installed")
        if "rd.luks.uuid=" not in cfg:
            problems.append("grub.cfg has no rd.luks.uuid; the initramfs will "
                            "not know which container to unlock")
        if "rootflags=subvol=@" not in cfg:
            problems.append("grub.cfg has no rootflags=subvol=@; the kernel "
                            "will mount the btrfs top level and find no init")
        entries = re.findall(r"^menuentry\s+\"([^\"]+)\"", cfg, re.M)
        boot_entries = [e for e in entries if "firmware" not in e.lower()]
        if boot_entries != [BOOTLOADER_ID]:
            problems.append(f"grub.cfg should offer exactly one boot entry "
                            f"named {BOOTLOADER_ID}, not {boot_entries}")
        # The cmdline must agree with what stage 3 wrote into fstab.
        fstab = os.path.join(target, "etc/fstab")
        if os.path.exists(fstab):
            with open(fstab, encoding="utf-8") as fh:
                ft = fh.read()
            m = re.search(r"root=UUID=(\S+)", cfg)
            if m and f"UUID={m.group(1)}" not in ft:
                problems.append(
                    f"grub.cfg boots root=UUID={m.group(1)}, which /etc/fstab "
                    f"does not mention; the bootloader and the installed "
                    f"system disagree about which filesystem is root")
    return problems
