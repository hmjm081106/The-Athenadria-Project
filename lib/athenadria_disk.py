# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
"""athenadria_disk - plan and build Athenadria's on-disk layout.

WHY THE PLAN IS A PURE FUNCTION

Everything here destroys data. The only way to test that honestly is to
separate deciding from doing: `plan()` takes a device name and some sizes and
returns a list of Steps, touching nothing. Every command that can hurt you is
a string in that list, so the whole sequence can be printed, diffed and unit
tested on a machine with no root and no spare disk. `execute()` is the only
code that runs anything, and it is deliberately boring.

WHY THIS LAYOUT AND NOT A NICER ONE

It is the layout that already boots. Read off the running system:

    GPT
    p1  1GiB   EF00  EFI System        vfat, mounted at /boot
    p2  rest   8309  Linux LUKS        LUKS2 -> usbcrypt
                                        -> PV -> VG athenadria_usb
                                           -> LV swap  2G
                                           -> LV root  rest, btrfs
                                              subvol @      -> /
                                              subvol @home  -> /home

with `compress=zstd:3,noatime` on both btrfs mounts and `luks,discard` in
crypttab. Inventing a better scheme would mean debugging a boot path that has
never worked, instead of reproducing one that has.

THE PARTITION SUFFIX TRAP

/dev/sda partition 1 is /dev/sda1, but /dev/nvme0n1 partition 1 is
/dev/nvme0n1p1, and so are mmcblk and loop devices. Getting this wrong aims
mkfs at the wrong block device. It is a pure string function, so it is tested
directly rather than discovered on someone's disk.
"""

import os
import re
import shlex
import subprocess

# Sizes in MiB where fixed, to keep the arithmetic in integers.
MIB = 1024 * 1024
ESP_MIB = 1024          # 1GiB, as the running system has
ALIGN_SECTORS = 2048    # 1MiB alignment, as the running system has
SECTOR = 512

# GPT partition type GUIDs. Spelled out because the short codes differ
# between sgdisk and sfdisk, and a wrong type makes a partition the firmware
# will not boot from or that LVM will not claim.
TYPE_ESP = "C12A7328-F81F-11D2-BA4B-00A0C93EC93B"
TYPE_LUKS = "CA7D7CCB-63ED-4C53-861C-1742536059CC"

VG_NAME = "athenadria_usb"
LUKS_NAME = "usbcrypt"
LV_SWAP = "swap"
LV_ROOT = "root"
BTRFS_LABEL = "athenadria"
ESP_LABEL = "ATHENADRIA"
SUBVOLS = ("@", "@home")
BTRFS_OPTS = "compress=zstd:3,noatime"

# A disk smaller than this cannot hold the ESP, swap and a usable root.
MIN_DISK_MIB = 16 * 1024


class DiskError(Exception):
    """Raised for anything that should stop an install before it starts."""


class Step:
    """One command, with why it exists and whether it destroys data.

    `secret_stdin` marks a step whose input is a passphrase: the executor
    feeds it without logging it, and __str__ never renders it.
    """

    def __init__(self, what, argv, destroys=False, secret_stdin=False,
                 stdin=None):
        self.what = what
        self.argv = list(argv)
        self.destroys = destroys
        self.secret_stdin = secret_stdin
        self.stdin = stdin

    def __repr__(self):
        return f"Step({self.what!r}, {self.argv!r})"

    def __str__(self):
        cmd = " ".join(shlex.quote(a) for a in self.argv)
        if self.secret_stdin:
            cmd = "printf '%s' <passphrase> | " + cmd
        elif self.stdin is not None:
            cmd = f"<<{len(self.stdin)} bytes>> | " + cmd
        return cmd


# --------------------------------------------------------------- device names --

def partition_path(disk, number):
    """The path of partition `number` on whole-disk `disk`.

    Devices whose name ends in a digit take a 'p' separator; the rest do not.
    That one rule covers sd*, vd*, hd*, nvme*, mmcblk* and loop*.
    """
    if number < 1:
        raise DiskError(f"partition numbers start at 1, got {number}")
    if not disk.startswith("/dev/"):
        raise DiskError(f"not a device path: {disk}")
    base = disk.rstrip("/")
    return f"{base}p{number}" if base[-1].isdigit() else f"{base}{number}"


def is_whole_disk(disk):
    """True if `disk` names a whole disk rather than one of its partitions.

    Asked of sysfs, not of the name: a name-based guess would call
    /dev/mmcblk0 a partition of /dev/mmcblk and be wrong both ways.
    """
    name = os.path.basename(disk.rstrip("/"))
    sysdir = f"/sys/class/block/{name}"
    if not os.path.isdir(sysdir):
        raise DiskError(f"no such block device: {disk}")
    # A partition has a 'partition' attribute; a whole disk has a 'queue' dir.
    return not os.path.exists(f"{sysdir}/partition")


def disk_size_mib(disk):
    """Size of a block device in MiB, from sysfs."""
    name = os.path.basename(disk.rstrip("/"))
    try:
        with open(f"/sys/class/block/{name}/size") as fh:
            return (int(fh.read().strip()) * SECTOR) // MIB
    except OSError as exc:
        raise DiskError(f"cannot read the size of {disk}: {exc}") from exc


def holders_of(disk):
    """Every mapper/raid device stacked on `disk` or its partitions.

    Used to refuse a disk that something is still using, which is how a
    half-open LUKS mapping or an active VG turns into a corrupted install.
    """
    name = os.path.basename(disk.rstrip("/"))
    found = set()
    root = f"/sys/class/block/{name}"
    if not os.path.isdir(root):
        return found
    candidates = [root]
    candidates += [f"{root}/{d}" for d in os.listdir(root)
                   if d.startswith(name)]
    for base in candidates:
        hdir = f"{base}/holders"
        if os.path.isdir(hdir):
            found.update(os.listdir(hdir))
    return found


# ------------------------------------------------------------------- safety --

def mounted_sources():
    """Every device currently backing a mount, resolved to a real path."""
    out = set()
    try:
        with open("/proc/self/mounts") as fh:
            for line in fh:
                src = line.split()[0]
                if src.startswith("/dev/"):
                    out.add(os.path.realpath(src))
    except OSError:
        pass
    return out


def source_of_mount(mountpoint):
    """The device backing `mountpoint`, from /proc/self/mounts.

    NOT from os.stat().st_dev. btrfs (like every filesystem that uses an
    anonymous bdev) reports a synthetic device number with major 0, which
    matches no entry in /sys/class/block. Resolving / that way returned None
    on this very system, which made the "is this the running disk" guard fail
    open - the worst possible direction for that check.
    """
    want = os.path.normpath(mountpoint)
    found = None
    try:
        with open("/proc/self/mounts") as fh:
            for line in fh:
                parts = line.split()
                if len(parts) > 1 and os.path.normpath(parts[1]) == want:
                    # Later mounts shadow earlier ones at the same point.
                    found = parts[0]
    except OSError:
        return None
    return found


def backing_disks(dev):
    """Every whole disk underneath `dev`, walking the device-mapper stack.

    An LV inside LUKS inside a partition is three levels up from its disk,
    and a VG spanning two PVs has two answers, so this returns a set.
    """
    if not dev or not dev.startswith("/dev/"):
        return set()
    start = os.path.basename(os.path.realpath(dev))
    out, seen, queue = set(), set(), [start]
    while queue:
        name = queue.pop()
        if name in seen:
            continue
        seen.add(name)
        sysdir = f"/sys/class/block/{name}"
        if not os.path.isdir(sysdir):
            continue
        slaves = f"{sysdir}/slaves"
        if os.path.isdir(slaves):
            kids = os.listdir(slaves)
            if kids:
                queue.extend(kids)
                continue
        if os.path.exists(f"{sysdir}/partition"):
            parent = os.path.basename(os.path.dirname(os.path.realpath(sysdir)))
            if parent:
                queue.append(parent)
            continue
        out.add(f"/dev/{name}")
    return out


def disk_of_running_system():
    """The whole disk that currently backs /, or None if undeterminable."""
    src = source_of_mount("/")
    disks = backing_disks(src)
    if len(disks) == 1:
        return next(iter(disks))
    # More than one (a spanned VG) or none: the caller must not get a
    # confident single answer it would then compare against.
    return None


def disks_of_running_system():
    """Every whole disk backing /, /home or /boot. Possibly empty."""
    out = set()
    for mp in ("/", "/home", "/boot"):
        out |= backing_disks(source_of_mount(mp))
    return out


def vg_name_in_use(vg):
    """True if a volume group called `vg` is already active on this machine.

    An active group gets a /dev/<vg>/ directory of LV symlinks, named exactly
    as typed - no device-mapper dash mangling to undo, and no root needed, so
    --plan can answer this too.

    Asked before an install because vgcreate on a name that is already active
    either refuses outright or leaves two groups answering to one name, and
    by the time it is reached the target disk has been wiped. loopback-test.py
    sidesteps this by building athenadria_test; an install run from the USB
    needs the same freedom, which is why --vg exists.
    """
    if not vg:
        return False
    return os.path.isdir(f"/dev/{vg}")


def check_target(disk, allow_running_disk=False):
    """Everything that must be true before a disk may be destroyed.

    Raises DiskError with a reason. This is the function that stands between
    a typo and someone's data, so it refuses on anything it cannot confirm
    rather than assuming the happy case.
    """
    if not disk or not disk.startswith("/dev/"):
        raise DiskError(f"target must be a /dev path, got {disk!r}")
    if not is_whole_disk(disk):
        raise DiskError(
            f"{disk} is a partition, not a whole disk. Give the disk itself.")

    size = disk_size_mib(disk)
    if size < MIN_DISK_MIB:
        raise DiskError(
            f"{disk} is {size} MiB; at least {MIN_DISK_MIB} MiB is needed "
            f"for a 1GiB ESP, 2GiB swap and a usable root.")

    real = os.path.realpath(disk)

    # Any mounted filesystem whose stack bottoms out on this disk. Comparing
    # device-name prefixes is not enough: / here is an LV called
    # /dev/mapper/athenadria_usb-root, whose name shares nothing with /dev/sda.
    for src in mounted_sources():
        if real in {os.path.realpath(d) for d in backing_disks(src)}:
            raise DiskError(
                f"{src} is mounted and sits on {disk}; unmount it first.")

    if not allow_running_disk:
        running = disks_of_running_system()
        if real in {os.path.realpath(d) for d in running}:
            raise DiskError(
                f"{disk} is a disk this system is running from. Refusing.")

    held = holders_of(disk)
    if held:
        raise DiskError(
            f"{disk} is still in use by: {', '.join(sorted(held))}. "
            f"Close the LUKS mapping or deactivate the volume group first.")
    return True


# --------------------------------------------------------------------- plan --

def plan(disk, swap_mib=2048, esp_mib=ESP_MIB, vg=VG_NAME,
         luks_name=LUKS_NAME, target="/mnt/athenadria", passphrase=None):
    """The full ordered sequence that turns a blank disk into the layout.

    Pure: builds strings, reads nothing, runs nothing. `passphrase` is only
    threaded into the steps that need it and is never rendered by Step.__str__.
    """
    if swap_mib < 0:
        raise DiskError("swap cannot be negative")
    p1 = partition_path(disk, 1)
    p2 = partition_path(disk, 2)
    luks_dev = f"/dev/mapper/{luks_name}"
    lv_root = f"/dev/{vg}/{LV_ROOT}"
    lv_swap = f"/dev/{vg}/{LV_SWAP}"
    steps = []

    def add(what, argv, destroys=False, **kw):
        steps.append(Step(what, argv, destroys=destroys, **kw))

    # -- 1. wipe any existing signatures ------------------------------------
    add("erase filesystem and partition-table signatures",
        ["wipefs", "--all", disk], destroys=True)

    # -- 2. partition -------------------------------------------------------
    # sfdisk and partx, from util-linux, which athenadria-base already ships.
    # The obvious tools for this are sgdisk and partprobe, and neither is
    # installed; depending on them would mean the installer could not
    # partition the disk it was booted from. sfdisk takes the whole table as
    # one declarative script, which also means one atomic write instead of
    # two sequential ones.
    #
    # p2 gives no start and no size on purpose: sfdisk puts it at the next
    # aligned free sector and extends it to the end of the disk, so neither
    # the alignment nor the remaining-size arithmetic is mine to get wrong.
    esp_sectors = (esp_mib * MIB) // SECTOR
    table = (
        "label: gpt\n"
        "unit: sectors\n"
        "\n"
        f'start={ALIGN_SECTORS}, size={esp_sectors}, type={TYPE_ESP}, '
        f'name="EFI System"\n'
        f'type={TYPE_LUKS}, name="Linux LUKS"\n'
    )
    add("write the GPT: 1 EFI System, 2 Linux LUKS",
        ["sfdisk", "--wipe", "always", "--wipe-partitions", "always", disk],
        destroys=True, stdin=table)
    # The kernel does not see the new table until it is told, and the device
    # manager (vesta-dev) does not make the device nodes and names until it
    # settles. Skipping either makes the next step fail on a device that
    # "does not exist".
    add("tell the kernel the partition table changed",
        ["partx", "--update", disk])
    add("wait for the device manager to make the partition nodes",
        ["/usr/local/sbin/vesta-dev", "--settle", "30"])

    # -- 3. the ESP ---------------------------------------------------------
    add("make the FAT32 EFI System filesystem",
        ["mkfs.vfat", "-F", "32", "-n", ESP_LABEL, p1], destroys=True)

    # -- 4. LUKS2 -----------------------------------------------------------
    # Explicit cipher and PBKDF rather than defaults, so an install made by a
    # future cryptsetup still produces a volume this system can open.
    add("format the LUKS2 container",
        ["cryptsetup", "luksFormat", "--type", "luks2",
         "--cipher", "aes-xts-plain64", "--key-size", "512",
         "--pbkdf", "argon2id", "--hash", "sha512",
         "--batch-mode", "--key-file", "-", p2],
        destroys=True, secret_stdin=True, stdin=passphrase)
    add("open the LUKS container",
        ["cryptsetup", "open", "--allow-discards", "--key-file", "-",
         p2, luks_name],
        secret_stdin=True, stdin=passphrase)

    # -- 5. LVM -------------------------------------------------------------
    add("make the LUKS mapping a physical volume",
        ["pvcreate", "--yes", luks_dev], destroys=True)
    add(f"create the volume group {vg}",
        ["vgcreate", vg, luks_dev], destroys=True)
    if swap_mib:
        add(f"create the {swap_mib} MiB swap volume",
            ["lvcreate", "--yes", "-L", f"{swap_mib}M", "-n", LV_SWAP, vg])
    add("create the root volume over the rest",
        ["lvcreate", "--yes", "-l", "100%FREE", "-n", LV_ROOT, vg])

    # -- 6. filesystems -----------------------------------------------------
    if swap_mib:
        add("make the swap signature",
            ["mkswap", "-L", "athenadria-swap", lv_swap], destroys=True)
    add("make the btrfs root filesystem",
        ["mkfs.btrfs", "--force", "--label", BTRFS_LABEL, lv_root],
        destroys=True)

    # -- 7. subvolumes ------------------------------------------------------
    # Created on the top-level volume, then mounted by name. Timeshift in
    # btrfs mode snapshots @ and @home as whole subvolumes, which is why they
    # exist as subvolumes rather than plain directories.
    add("mount the top-level volume to create subvolumes",
        ["mount", "-o", BTRFS_OPTS, lv_root, target])
    for sub in SUBVOLS:
        add(f"create subvolume {sub}",
            ["btrfs", "subvolume", "create", f"{target}/{sub}"])
    add("unmount the top-level volume", ["umount", target])

    # -- 8. mount the real tree --------------------------------------------
    add("mount @ as the target root",
        ["mount", "-o", f"subvol=@,{BTRFS_OPTS}", lv_root, target])
    add("make the mount points", ["mkdir", "-p", f"{target}/home",
                                  f"{target}/boot"])
    add("mount @home",
        ["mount", "-o", f"subvol=@home,{BTRFS_OPTS}", lv_root,
         f"{target}/home"])
    add("mount the ESP at /boot", ["mount", p1, f"{target}/boot"])
    if swap_mib:
        add("activate swap so the installer can use it",
            ["swapon", lv_swap])

    return steps


# -------------------------------------------------------- generated configs --

def uuid_of(dev, run=None):
    """The filesystem UUID of a device, via blkid."""
    run = run or _run_capture
    out = run(["blkid", "-s", "UUID", "-o", "value", dev])
    uuid = out.strip()
    if not uuid:
        raise DiskError(f"blkid returned no UUID for {dev}")
    return uuid


def fstab(root_uuid, esp_uuid, swap_uuid=None):
    """The /etc/fstab for the layout, in the running system's own shape."""
    lines = [
        "# /etc/fstab - Athenadria (LUKS2 + LVM + btrfs)",
        "#",
        "# Written by athenadria-install. / and /home are the btrfs subvolumes",
        "# @ and @home on one filesystem, so Timeshift can snapshot each as a",
        "# whole subvolume. UUIDs throughout: this disk will not have the same",
        "# device name on another machine.",
        "",
        f"UUID={root_uuid}  /      btrfs  subvol=@,{BTRFS_OPTS}      0 0",
        f"UUID={root_uuid}  /home  btrfs  subvol=@home,{BTRFS_OPTS}  0 0",
    ]
    if swap_uuid:
        lines.append(f"UUID={swap_uuid}  none   swap   sw  0 0")
    lines += [
        f"UUID={esp_uuid}  /boot  vfat   defaults,noatime  0 2",
        "",
        "proc            /proc          proc     nosuid,noexec,nodev  0 0",
        "sysfs           /sys           sysfs    nosuid,noexec,nodev  0 0",
        "devpts          /dev/pts       devpts   gid=5,mode=620       0 0",
        "tmpfs           /run           tmpfs    defaults             0 0",
        "devtmpfs        /dev           devtmpfs mode=0755,nosuid     0 0",
        "tmpfs           /dev/shm       tmpfs    nosuid,nodev         0 0",
        "cgroup2         /sys/fs/cgroup cgroup2  nosuid,noexec,nodev  0 0",
        "",
    ]
    return "\n".join(lines)


def crypttab(luks_uuid, name=LUKS_NAME):
    """The /etc/crypttab entry for the root container."""
    return (
        "# <name>   <device>                                     "
        "<keyfile> <options>\n"
        f"{name}    UUID={luks_uuid}   none      luks,discard\n"
    )


def kernel_cmdline(luks_uuid, root_uuid, vg=VG_NAME):
    """The kernel command line the bootloader entry needs.

    rd.luks.uuid and rd.lvm.vg are what the initramfs uses to find and open
    the container before root exists; rootflags carries the subvolume, without
    which the kernel mounts the top level and finds no /sbin/init.
    quiet loglevel=3: only real errors reach the screen, so the disk
    password prompt is not buried under driver messages.
    init= names Vesta by its own path: started as /sbin/init (the initramfs's
    default) process 1 is called "init", and poweroff, reboot and the power
    key all refuse to signal a process 1 not called "vesta".
    """
    return (f"rd.luks.uuid={luks_uuid} rd.lvm.vg={vg} "
            f"root=UUID={root_uuid} rootflags=subvol=@ rw rootwait "
            f"console=tty0 quiet loglevel=3 init=/usr/local/sbin/vesta")


# ----------------------------------------------------------------- executor --

def _run_capture(argv):
    return subprocess.run(argv, check=True, capture_output=True,
                          text=True).stdout


def execute(steps, dry_run=True, say=print, run=None):
    """Run a plan. Returns the number of steps actually run.

    dry_run defaults to True on purpose: a caller that forgets to pass it
    prints the plan instead of destroying a disk.
    """
    runner = run or _run_real
    done = 0
    for i, step in enumerate(steps, 1):
        mark = "!!" if step.destroys else "  "
        say(f"{mark} [{i}/{len(steps)}] {step.what}")
        say(f"      {step}")
        if dry_run:
            continue
        if step.secret_stdin and not step.stdin:
            raise DiskError(
                f"step {i} ({step.what}) needs a passphrase and has none")
        runner(step)
        done += 1
    return done


def _run_real(step):
    data = step.stdin
    proc = subprocess.run(
        step.argv,
        input=data if data is not None else None,
        text=True, capture_output=True)
    if proc.returncode != 0:
        # Never echo stdin: on the LUKS steps it is the passphrase.
        raise DiskError(
            f"{step.what} failed (exit {proc.returncode})\n"
            f"  command: {' '.join(shlex.quote(a) for a in step.argv)}\n"
            f"  stderr:  {proc.stderr.strip()}")
