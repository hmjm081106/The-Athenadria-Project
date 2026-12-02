#!/usr/bin/env python3
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
"""Tests for athenadria_disk. No framework, no dependencies, no root.

Every test here is about something that would be expensive to learn on a real
disk: a partition path aimed at the wrong device, a plan that formats before
it partitions, a passphrase in a log, a safety check that lets the running
system's own disk through.

    python3 tests/test_disk.py
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "lib"))
import athenadria_disk as D  # noqa: E402

PASS = FAIL = 0


def check(label, cond):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok    {label}")
    else:
        FAIL += 1
        print(f"  FAIL  {label}")


def raises(label, exc, fn, *a, **kw):
    try:
        fn(*a, **kw)
    except exc:
        check(label, True)
    except Exception as other:  # noqa: BLE001
        check(f"{label} (raised {type(other).__name__} instead)", False)
    else:
        check(f"{label} (raised nothing)", False)


# ---------------------------------------------------------- partition paths --
print("partition_path - the suffix trap")
check("sda1 has no p",            D.partition_path("/dev/sda", 1) == "/dev/sda1")
check("sdb2 has no p",            D.partition_path("/dev/sdb", 2) == "/dev/sdb2")
check("vda1 has no p",            D.partition_path("/dev/vda", 1) == "/dev/vda1")
check("nvme0n1 takes p1",         D.partition_path("/dev/nvme0n1", 1) == "/dev/nvme0n1p1")
check("nvme0n1 takes p2",         D.partition_path("/dev/nvme0n1", 2) == "/dev/nvme0n1p2")
check("nvme11n2 takes p2",        D.partition_path("/dev/nvme11n2", 2) == "/dev/nvme11n2p2")
check("mmcblk0 takes p1",         D.partition_path("/dev/mmcblk0", 1) == "/dev/mmcblk0p1")
check("loop0 takes p1",           D.partition_path("/dev/loop0", 1) == "/dev/loop0p1")
check("a trailing slash is ignored",
      D.partition_path("/dev/sda/", 1) == "/dev/sda1")
raises("partition 0 is refused", D.DiskError, D.partition_path, "/dev/sda", 0)
raises("a negative partition is refused", D.DiskError, D.partition_path, "/dev/sda", -1)
raises("a non-/dev path is refused", D.DiskError, D.partition_path, "sda", 1)

# ------------------------------------------------------------------- plan ---
print("\nplan - order and destructiveness")
steps = D.plan("/dev/sdz", passphrase="x")
joined = [s.argv for s in steps]
flat = [" ".join(a) for a in joined]


def index_of(fragment):
    for i, line in enumerate(flat):
        if fragment in line:
            return i
    return -1


check("the plan is not empty", len(steps) > 0)
check("every step has a description", all(s.what for s in steps))
check("wipefs comes before sfdisk",
      index_of("wipefs") < index_of("sfdisk"))
check("partx --update comes after sfdisk",
      index_of("sfdisk") < index_of("partx --update"))
check("vesta-dev settles after partx",
      index_of("partx --update") < index_of("vesta-dev --settle"))
check("the installer depends on no tool outside athenadria-base",
      not any(a[0] in ("sgdisk", "partprobe", "parted", "gdisk")
              for a in joined))
check("mkfs.vfat comes after the devices settle",
      index_of("vesta-dev --settle") < index_of("mkfs.vfat"))

print("\nplan - the GPT script handed to sfdisk")
sfd = [s for s in steps if s.argv[0] == "sfdisk"]
check("exactly one sfdisk step", len(sfd) == 1)
tbl = sfd[0].stdin or ""
check("the table declares a GPT label", "label: gpt" in tbl)
check("the table works in sectors", "unit: sectors" in tbl)
check("partition 1 starts at sector 2048", f"start={D.ALIGN_SECTORS}," in tbl)
check("partition 1 is sized for a 1 GiB ESP", "size=2097152," in tbl)
check("partition 1 carries the EFI System type GUID", D.TYPE_ESP in tbl)
check("partition 2 carries the Linux LUKS type GUID", D.TYPE_LUKS in tbl)
check("partition 2 declares no start, so sfdisk aligns it",
      "\ntype=" + D.TYPE_LUKS in tbl)
check("partition 2 declares no size, so it fills the disk",
      tbl.rstrip().endswith('name="Linux LUKS"'))
check("the table names both partitions",
      'name="EFI System"' in tbl and 'name="Linux LUKS"' in tbl)
check("sfdisk is told to wipe old signatures",
      "--wipe" in sfd[0].argv and "always" in sfd[0].argv)
check("a 512 MiB ESP sizes to 1048576 sectors",
      "size=1048576," in (
          [x for x in D.plan("/dev/sdz", esp_mib=512) if x.argv[0] == "sfdisk"][0].stdin))
check("the rendered sfdisk step shows it has stdin",
      "bytes" in str(sfd[0]))
check("luksFormat comes before cryptsetup open",
      index_of("luksFormat") < index_of("cryptsetup open"))
check("pvcreate comes after the container is opened",
      index_of("cryptsetup open") < index_of("pvcreate"))
check("vgcreate comes after pvcreate",
      index_of("pvcreate") < index_of("vgcreate"))
check("lvcreate comes after vgcreate",
      index_of("vgcreate") < index_of("lvcreate"))
check("mkfs.btrfs comes after the root LV exists",
      index_of("-n root") < index_of("mkfs.btrfs"))
check("subvolumes are created after mkfs.btrfs",
      index_of("mkfs.btrfs") < index_of("subvolume create"))
check("the top level is unmounted before @ is mounted",
      index_of("umount") < index_of("subvol=@,"))
check("@home is mounted after @",
      index_of("subvol=@,") < index_of("subvol=@home"))
# Match the ESP *mount* specifically: "/mnt/athenadria/boot" also appears in
# the earlier mkdir step, which made an index_of() on it find the wrong line.
check("the ESP is mounted after @home",
      index_of("subvol=@home") < index_of("mount /dev/sdz1"))
check("the mount points are made before @home is mounted",
      index_of("mkdir -p") < index_of("subvol=@home"))

print("\nplan - which steps admit they destroy data")
destroyers = [s.what for s in steps if s.destroys]
check("wipefs is marked destructive",
      any("signature" in w for w in destroyers))
check("mkfs.vfat is marked destructive",
      any("EFI System filesystem" in w for w in destroyers))
check("luksFormat is marked destructive",
      any("LUKS2 container" in w for w in destroyers))
check("mkfs.btrfs is marked destructive",
      any("btrfs root filesystem" in w for w in destroyers))
check("mount steps are not marked destructive",
      not any(s.destroys for s in steps
              if s.argv and s.argv[0] in ("mount", "umount", "swapon")))
check("partprobe is not marked destructive",
      not any(s.destroys for s in steps if s.argv[0] == "partprobe"))

print("\nplan - targets the right devices")
check("the ESP is partition 1", any("/dev/sdz1" in f for f in flat))
check("LUKS is on partition 2", any("/dev/sdz2" in f for f in flat))
check("nothing formats the whole disk",
      not any(a[0].startswith("mkfs") and "/dev/sdz" in a and
              "/dev/sdz1" not in a for a in joined))
nvme = [" ".join(s.argv) for s in D.plan("/dev/nvme0n1", passphrase="x")]
check("an nvme plan uses p-suffixed partitions",
      any("/dev/nvme0n1p1" in f for f in nvme) and
      any("/dev/nvme0n1p2" in f for f in nvme))
check("an nvme plan never writes /dev/nvme0n11",
      not any("/dev/nvme0n11" in f for f in nvme))

print("\nplan - swap is optional")
noswap = D.plan("/dev/sdz", swap_mib=0, passphrase="x")
check("no swap means no mkswap",
      not any("mkswap" in " ".join(s.argv) for s in noswap))
check("no swap means no swapon",
      not any("swapon" in " ".join(s.argv) for s in noswap))
check("no swap still creates root at 100%FREE",
      any("100%FREE" in " ".join(s.argv) for s in noswap))
check("swap of 4096 asks for 4096M",
      any("4096M" in " ".join(s.argv)
          for s in D.plan("/dev/sdz", swap_mib=4096, passphrase="x")))
raises("negative swap is refused", D.DiskError, D.plan, "/dev/sdz", -1)

# --------------------------------------------------------------- passphrase --
print("\npassphrase handling")
secret = "correct horse battery staple"
psteps = D.plan("/dev/sdz", passphrase=secret)
secret_steps = [s for s in psteps if s.secret_stdin]
check("exactly two steps take the passphrase", len(secret_steps) == 2)
check("both are the cryptsetup steps",
      all("cryptsetup" in s.argv[0] for s in secret_steps))
check("the passphrase never appears in any rendered step",
      not any(secret in str(s) for s in psteps))
check("the passphrase never appears in any argv",
      not any(secret in " ".join(s.argv) for s in psteps))
check("rendered secret steps show a placeholder",
      all("<passphrase>" in str(s) for s in secret_steps))
check("luksFormat reads the key from stdin",
      any(s.argv[:2] == ["cryptsetup", "luksFormat"] and
          "--key-file" in s.argv and "-" in s.argv for s in psteps))
check("a plan with no passphrase still builds",
      len(D.plan("/dev/sdz")) == len(psteps))
check("a plan with no passphrase carries no stdin",
      all(s.stdin is None for s in D.plan("/dev/sdz") if s.secret_stdin))

# ------------------------------------------------------------------ configs --
print("\ngenerated configs")
ft = D.fstab("ROOTUUID", "ESPUUID", "SWAPUUID")
check("fstab mounts / from subvol=@", "subvol=@," in ft)
check("fstab mounts /home from subvol=@home", "subvol=@home," in ft)
check("fstab uses the root UUID twice", ft.count("UUID=ROOTUUID") == 2)
check("fstab carries compress=zstd:3", "compress=zstd:3" in ft)
check("fstab carries noatime", "noatime" in ft)
check("fstab mounts the ESP at /boot", "UUID=ESPUUID" in ft and "/boot" in ft)
check("fstab includes swap when given", "UUID=SWAPUUID" in ft and "swap" in ft)
check("fstab omits swap when not given",
      "swap   sw" not in D.fstab("R", "E"))
check("fstab ends with a newline", ft.endswith("\n"))
check("fstab has no tabs (columns are spaces, as the original)",
      "\t" not in ft)

ct = D.crypttab("LUKSUUID")
check("crypttab names the mapping usbcrypt", "usbcrypt" in ct)
check("crypttab refers to the LUKS UUID", "UUID=LUKSUUID" in ct)
check("crypttab passes luks,discard", "luks,discard" in ct)
check("crypttab uses no keyfile", "none" in ct)
check("crypttab honours a custom name", "rootcrypt" in D.crypttab("U", "rootcrypt"))

cl = D.kernel_cmdline("LUKSUUID", "ROOTUUID")
check("cmdline tells the initramfs which LUKS volume",
      "rd.luks.uuid=LUKSUUID" in cl)
check("cmdline names the volume group", "rd.lvm.vg=athenadria_usb" in cl)
check("cmdline sets root by UUID", "root=UUID=ROOTUUID" in cl)
check("cmdline carries rootflags=subvol=@", "rootflags=subvol=@" in cl)
check("cmdline mounts rw", " rw " in cl)
check("cmdline waits for the root device", "rootwait" in cl)
check("cmdline honours a custom volume group",
      "rd.lvm.vg=other_vg" in D.kernel_cmdline("L", "R", vg="other_vg"))
check("cmdline defaults to the production volume group",
      f"rd.lvm.vg={D.VG_NAME}" in D.kernel_cmdline("L", "R"))
check("a plan for a custom vg names it in every lvm step",
      all("custom_vg" in " ".join(s.argv)
          for s in D.plan("/dev/sdz", vg="custom_vg")
          if s.argv[0] in ("vgcreate", "lvcreate")))
check("a plan for a custom luks name opens that name",
      any("mycrypt" in s.argv for s in D.plan("/dev/sdz", luks_name="mycrypt")
          if s.argv[0] == "cryptsetup"))

# ---------------------------------------------------------------- executor --
print("\nexecute")
ran = []
plan_two = D.plan("/dev/sdz", passphrase="x")
n = D.execute(plan_two, dry_run=True, say=lambda *_a: None,
              run=lambda s: ran.append(s))
check("a dry run runs nothing", ran == [] and n == 0)

ran.clear()
n = D.execute(plan_two, dry_run=False, say=lambda *_a: None,
              run=lambda s: ran.append(s))
check("a wet run runs every step", n == len(plan_two) == len(ran))
check("steps run in plan order",
      [s.what for s in ran] == [s.what for s in plan_two])

printed = []
D.execute(plan_two, dry_run=True, say=lambda m: printed.append(m))
out = "\n".join(printed)
check("the dry run marks destructive steps with !!", "!!" in out)
check("the dry run prints every step", out.count("[") >= len(plan_two))
check("the dry run never prints the passphrase", "x' |" not in out)

raises("a wet run with no passphrase is refused", D.DiskError,
       D.execute, D.plan("/dev/sdz"), dry_run=False,
       say=lambda *_a: None, run=lambda s: None)

# -------------------------------------------------------------- real sysfs --
print("\nsafety checks against this machine's real devices")
check("/ resolves to a real device via /proc/self/mounts",
      (D.source_of_mount("/") or "").startswith("/dev/"))
check("stat() cannot resolve / here, which is why mounts is used",
      os.major(os.stat("/").st_dev) == 0)
running = D.disk_of_running_system()
check("the running system's disk is identifiable", bool(running))
if running:
    print(f"        (it is {running})")
    raises("the running system's own disk is refused",
           D.DiskError, D.check_target, running)
    check("backing_disks walks LV -> LUKS -> partition -> disk",
          running in D.backing_disks(D.source_of_mount("/")))
check("every disk behind / /home /boot is found",
      len(D.disks_of_running_system()) >= 1)

if os.path.exists("/dev/sda1"):
    raises("a partition is refused as a target",
           D.DiskError, D.check_target, "/dev/sda1")
raises("a device that does not exist is refused",
       D.DiskError, D.check_target, "/dev/doesnotexist")
raises("an empty target is refused", D.DiskError, D.check_target, "")
raises("a non-/dev target is refused", D.DiskError, D.check_target, "sda")

if os.path.exists("/sys/class/block/sda"):
    check("sda is seen as a whole disk", D.is_whole_disk("/dev/sda") is True)
if os.path.exists("/sys/class/block/sda1"):
    check("sda1 is seen as a partition", D.is_whole_disk("/dev/sda1") is False)
    check("sda's size reads as a positive number of MiB",
          D.disk_size_mib("/dev/sda") > 0)
    check("sda has holders (it is in use)", len(D.holders_of("/dev/sda")) > 0)

# This one is about the machine, not the code, and it is here because the
# alternative was finding out from a user mid-install: the plan once called
# sgdisk and partprobe, which Athenadria does not ship at all.
print("\nevery tool the plan calls is actually installed")
import shutil  # noqa: E402

for tool in sorted({st.argv[0] for st in D.plan("/dev/sdz")}):
    check(f"{tool} is on PATH", shutil.which(tool) is not None)

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
