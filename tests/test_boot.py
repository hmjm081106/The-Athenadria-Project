#!/usr/bin/env python3
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
"""Tests for stage 4: making the target bootable. No root needed.

Every problem this stage can cause is discovered at the same moment - the
first boot of a machine whose disk has already been written - so the checks
matter more here than anywhere else. The verify() tests are each a way to
stop at the firmware or at Victoria.

    python3 tests/test_boot.py
"""

import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))

import athenadria_boot as B  # noqa: E402

PASS = FAIL = 0


def check(label, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok    {label}")
    else:
        FAIL += 1
        print(f"  FAIL  {label}" + (f"\n          {detail}" if detail else ""))


K = "7.2.8-pm3"
LUKS = "e5124944-0440-41df-8f13-5d935d3cb9a4"
ROOT = "15f31f30-46d6-46b3-a160-3f072218d68f"
CMDLINE = (f"rd.luks.uuid={LUKS} rd.lvm.vg=athenadria_usb "
           f"root=UUID={ROOT} rootflags=subvol=@ rw rootwait console=tty0 quiet loglevel=3 "
           f"init=/usr/local/sbin/vesta")


class Fixture:
    """A fake installing system and a fake target."""

    def __init__(self, kernel=K):
        self.tmp = tempfile.mkdtemp(prefix="athenadria-boot-test-")
        self.src = os.path.join(self.tmp, "src")
        self.target = os.path.join(self.tmp, "target")
        self.kernel = kernel
        for d in ("boot/athenadria", f"usr/lib/modules/{kernel}/kernel/drivers/video"):
            os.makedirs(os.path.join(self.src, d), exist_ok=True)
        os.makedirs(os.path.join(self.target, "boot"), exist_ok=True)
        os.makedirs(os.path.join(self.target, "var/lib/minerva/db/x"),
                    exist_ok=True)
        os.makedirs(os.path.join(self.target, "etc/athenadria"), exist_ok=True)
        self.w(f"/boot/athenadria/vmlinuz-{kernel}.efi", "KERNEL" * 100)
        self.w("/usr/local/lib/victoria/victoria.efi", "MZ VICTORIA" * 100)
        self.w("/usr/local/sbin/vesta-initramfs", "#!/bin/sh\n")
        self.w(f"/boot/config-{kernel}", "CONFIG_DM_CRYPT=y\n")
        self.w(f"/boot/System.map-{kernel}", "symbols\n")
        self.w(f"/usr/lib/modules/{kernel}/modules.dep", "deps\n")
        self.w(f"/usr/lib/modules/{kernel}/kernel/drivers/video/nvidia.ko",
               "ELF")
        self.conf(CMDLINE)

    def w(self, rel, text):
        full = os.path.join(self.src, rel.lstrip("/"))
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w") as fh:
            fh.write(text)
        return full

    def conf(self, cmdline, root_uuid=ROOT, luks_uuid=LUKS):
        p = os.path.join(self.target, "etc/athenadria/install.conf")
        with open(p, "w") as fh:
            fh.write(f"# written by stage 3\nluks_uuid={luks_uuid}\n"
                     f"root_uuid={root_uuid}\nesp_uuid=8991-DA60\n"
                     f"vg=athenadria_usb\ncmdline={cmdline}\n")

    def fstab(self, root_uuid=ROOT):
        p = os.path.join(self.target, "etc/fstab")
        with open(p, "w") as fh:
            fh.write(f"UUID={root_uuid}  /  btrfs  subvol=@  0 0\n")

    def image(self, data=b"STARTUP IMAGE" * 100):
        """The startup image vesta-initramfs would have made in the target
        (the run steps are not executed in these tests)."""
        p = self.tpath(f"boot/athenadria/{B.initramfs_name(self.kernel)}")
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as fh:
            fh.write(data)
        return p

    def tpath(self, rel):
        return os.path.join(self.target, rel.lstrip("/"))

    def close(self):
        shutil.rmtree(self.tmp, ignore_errors=True)


# ------------------------------------------------------------- install.conf --
print("stage 4 takes its UUIDs from stage 3, not from blkid again")
f = Fixture()
conf = B.read_install_conf(f.target)
check("the cmdline is read back", conf["cmdline"] == CMDLINE, conf["cmdline"])
check("so is the root UUID", conf["root_uuid"] == ROOT)
check("comments and blank lines are ignored", "#" not in "".join(conf))
f.close()

f = Fixture()
os.unlink(os.path.join(f.target, "etc/athenadria/install.conf"))
try:
    B.read_install_conf(f.target)
    check("a target with no install.conf is refused", False)
except B.BootError as exc:
    check("a target with no install.conf is refused, naming stage 3",
          "stage 3" in str(exc), str(exc))
f.close()

f = Fixture()
f.conf("")
try:
    B.read_install_conf(f.target)
    check("an install.conf with an empty cmdline is refused", False)
except B.BootError as exc:
    check("an install.conf with an empty cmdline is refused",
          "cmdline" in str(exc), str(exc))
f.close()

# ---------------------------------------------------------- victoria.conf --
print("\nVictoria's menu")
cfg = B.victoria_conf(CMDLINE, K)
check("it names the kernel", f"linux \\athenadria\\vmlinuz-{K}.efi" in cfg, cfg)
check("it names the Vesta startup image",
      f"initrd \\athenadria\\initramfs-{K}-vesta.img" in cfg, cfg)
check("it carries the whole cmdline", f"options {CMDLINE}" in cfg)
check("it carries rootflags=subvol=@, without which there is no init",
      "rootflags=subvol=@" in cfg)
check("there is exactly one entry, Athenadria",
      B.conf_entries(cfg) == ["Athenadria"], str(B.conf_entries(cfg)))
check("paths have no /boot prefix and no disk name: Victoria reads its ESP",
      "/boot" not in cfg and "hd0" not in cfg)
check("the timeout is settable", "timeout 9" in B.victoria_conf(CMDLINE, K, 9))
check("nothing of GRUB is left in it",
      "menuentry" not in cfg and "grub" not in cfg.lower())

# -------------------------------------------------------------- the source --
print("\nrefusing a kernel that is not all there")
f = Fixture()
check("a complete kernel is accepted",
      B.check_source(K, f.src) is True)
f.close()

for label, victim in (("the kernel image", f"/boot/athenadria/vmlinuz-{K}.efi"),
                      ("Victoria", "/usr/local/lib/victoria/victoria.efi"),
                      ("vesta-initramfs", "/usr/local/sbin/vesta-initramfs"),
                      ("the config", f"/boot/config-{K}")):
    f = Fixture()
    os.unlink(os.path.join(f.src, victim.lstrip("/")))
    try:
        B.check_source(K, f.src)
        check(f"a missing {label} is refused", False)
    except B.BootError as exc:
        check(f"a missing {label} is refused", "does not exist" in str(exc))
    f.close()

f = Fixture()
open(os.path.join(f.src, f"boot/athenadria/vmlinuz-{K}.efi"), "w").close()
try:
    B.check_source(K, f.src)
    check("an EMPTY kernel is refused, not just a missing one", False)
except B.BootError as exc:
    check("an EMPTY kernel is refused, not just a missing one",
          "is empty" in str(exc), str(exc))
f.close()

f = Fixture()
os.unlink(os.path.join(f.src, f"boot/System.map-{K}"))
check("a kernel with no System.map is still installable (it is optional)",
      B.check_source(K, f.src) is True)
steps, _ = B.plan(f.target, K, f.src)
check("and then the plan simply does not copy one",
      not any("System.map" in (s.path or "") for s in steps))
f.close()

f = Fixture()
shutil.rmtree(os.path.join(f.src, f"usr/lib/modules/{K}"))
try:
    B.check_source(K, f.src)
    check("a missing module tree is refused", False)
except B.BootError as exc:
    check("a missing module tree is refused", "modules" in str(exc))
f.close()

f = Fixture()
os.unlink(os.path.join(f.src, f"usr/lib/modules/{K}/modules.dep"))
try:
    B.check_source(K, f.src)
    check("a module tree with no modules.dep is refused", False)
except B.BootError as exc:
    check("a module tree with no modules.dep is refused",
          "depmod" in str(exc), str(exc))
f.close()

# ----------------------------------------------------------- the microcode --
print("\nthe microcode in the early cpio")

HAVE_CPIO = shutil.which("cpio") is not None


def early_image(paths, tail=b"\x28\xb5\x2f\xfd" + b"compressed" * 64):
    """A real early cpio, built by GNU cpio, with a fake main image after it.

    Built with cpio rather than by hand on purpose: the parser is being
    checked against an independent encoder, not against my own idea of what
    newc looks like. The tail stands in for the compressed main image, whose
    first bytes are what tells the parser to stop.
    """
    d = tempfile.mkdtemp(prefix="athenadria-cpio-")
    try:
        for rel in paths:
            full = os.path.join(d, rel)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "wb") as fh:
                fh.write(b"\xff" * 2048)      # stand-in for a microcode blob
        done = subprocess.run(["cpio", "-o", "-H", "newc", "--quiet"],
                              input="\n".join(paths).encode(),
                              cwd=d, capture_output=True)
        return done.stdout + tail
    finally:
        shutil.rmtree(d, ignore_errors=True)


BOTH = ["kernel/x86/microcode/AuthenticAMD.bin",
        "kernel/x86/microcode/GenuineIntel.bin"]


def with_initramfs(blob, kernel=K):
    """A fixture whose installed startup image is exactly these bytes."""
    f = Fixture(kernel)
    f.image(blob)
    return f


if not HAVE_CPIO:
    print("  SKIP  cpio is not installed, so the encoder control cannot run")
else:
    f = with_initramfs(early_image(BOTH))
    names = B.early_cpio_names(f.image(early_image(BOTH)))
    check("the parser finds both blobs in an archive GNU cpio wrote",
          set(BOTH) <= set(names), str(names))
    check("and stops at the compressed image instead of reading into it",
          not any("compressed" in n for n in names), str(names))
    img = f.tpath(f"boot/athenadria/{B.initramfs_name(K)}")
    check("microcode_vendors names both vendors",
          B.microcode_vendors(img) == ["AuthenticAMD", "GenuineIntel"],
          str(B.microcode_vendors(img)))

    # THE CONTROL. A gate that only ever complains would pass its own test by
    # doing nothing, so the good image has to come back silent.
    check("a GOOD image produces no advisory at all",
          B.advise(f.target, K) == [], str(B.advise(f.target, K)))
    check("and verify() stays silent about microcode too - it is not a "
          "boot stopper",
          not any("microcode" in p for p in B.verify(f.target, K)),
          str(B.verify(f.target, K)))
    f.close()

    f = with_initramfs(early_image(["kernel/x86/microcode/GenuineIntel.bin"]))
    notes = B.advise(f.target, K)
    check("Intel-only: the advisory names the MISSING vendor",
          len(notes) == 1 and "AuthenticAMD" in notes[0], str(notes))
    check("Intel-only: and says what it has",
          "GenuineIntel" in notes[0], str(notes))
    f.close()

    f = with_initramfs(early_image(["kernel/x86/microcode/AuthenticAMD.bin"]))
    notes = B.advise(f.target, K)
    check("AMD-only: the advisory names GenuineIntel as missing",
          len(notes) == 1 and "GenuineIntel" in notes[0], str(notes))
    f.close()

    # An early cpio that carries firmware but no microcode at all. Different
    # finding from "no early archive", and a different cause.
    f = with_initramfs(early_image(["kernel/x86/other.bin"]))
    notes = B.advise(f.target, K)
    check("an early cpio with no microcode is reported as none at all",
          len(notes) == 1 and "no CPU microcode at all" in notes[0],
          str(notes))
    check("and the advisory says how to make it again",
          "ALL_MICROCODE=1 vesta-initramfs" in notes[0], str(notes))
    f.close()

# No early archive: the image is plain bytes, which is what an image made
# with no microcode at all looks like to the parser.
f = Fixture()
img = f.image()
check("an image with no early archive reads as zero names, not as an error",
      B.early_cpio_names(img) == [])
check("no microcode vendors either",
      B.microcode_vendors(img) == [])
f.close()

check("a missing file is unknown (None), not an empty answer",
      B.early_cpio_names("/nonexistent/initramfs.img") is None)

f = Fixture()
check("an unreadable target initramfs invents no advisory: verify() is "
      "already the thing that says it is missing",
      B.advise(f.target, K) == [], str(B.advise(f.target, K)))
f.close()

# ---------------------------------------------------------------- the plan --
print("\nthe plan")
f = Fixture()
steps, conf = B.plan(f.target, K, f.src)
kinds = [s.kind for s in steps]
check("it copies five files, one tree, runs two commands and writes one file",
      kinds.count("copy") == 5 and kinds.count("tree") == 1
      and kinds.count("run") == 2 and kinds.count("write") == 1, str(kinds))
runs = [s.argv for s in steps if s.kind == "run"]
check("nothing runs grub-install, dracut or efibootmgr",
      not any(any(w in " ".join(a) for w in ("grub", "dracut", "efibootmgr"))
              for a in runs), str(runs))
vi = [a for a in runs if any(w.endswith("vesta-initramfs") for w in a)][0]
check("the startup image is made by vesta-initramfs",
      any(w.endswith("usr/local/sbin/vesta-initramfs") for w in vi), str(vi))
check("with both CPU vendors' microcode (ALL_MICROCODE=1)",
      "ALL_MICROCODE=1" in vi, str(vi))
check("generic: not from the drivers under this machine's root",
      "--no-detect" in vi, str(vi))
check("for the kernel being installed", vi[vi.index("-k") + 1] == K, str(vi))
check("onto the target's ESP, as initramfs-K-vesta.img",
      vi[vi.index("-o") + 1] == os.path.join(f.target, "boot", "athenadria",
                                             f"initramfs-{K}-vesta.img"), str(vi))
mods = vi[vi.index("-m") + 1].split()
check("carrying NVMe, SATA, USB storage and Intel VMD (laptops) drivers",
      all(m in mods for m in ("nvme", "ahci", "usb_storage", "vmd")), str(mods))
copies = {s.path: s.source for s in steps if s.kind == "copy"}
removable = os.path.join(f.target, "boot", "EFI", "BOOT", "BOOTX64.EFI")
check("Victoria goes to EFI/BOOT/BOOTX64.EFI, found with no boot variable",
      copies.get(removable, "").endswith("usr/local/lib/victoria/victoria.efi"),
      str(copies))
check("and to EFI/athenadria/victoria.efi, where victoria-install keeps it",
      os.path.join(f.target, "boot", "EFI", "athenadria", "victoria.efi") in copies)
dm = [a for a in runs if a[0] == "depmod"][0]
check("depmod runs against the target, not the running system",
      "-b" in dm and f.target in dm, str(dm))
check("depmod is told which kernel", K in dm, str(dm))
check("the kernel goes to the ESP under /boot/athenadria",
      any(s.kind == "copy" and s.path.endswith(f"boot/athenadria/vmlinuz-{K}.efi")
          for s in steps), str([s.path for s in steps if s.kind == "copy"]))
check("the modules go to /usr/lib/modules in the target",
      any(s.kind == "tree" and s.path.endswith(f"usr/lib/modules/{K}")
          for s in steps))
f.close()

# -------------------------------------------------------------- execution --
print("\nexecute defaults to doing nothing")
f = Fixture()
steps, _ = B.plan(f.target, K, f.src)
said = []
done = B.execute(steps, dry_run=True, say=said.append)
check("a dry run runs nothing", done == 0)
check("it says what it would do", any("vesta-initramfs" in s for s in said))
check("and copies no kernel",
      not os.path.exists(f.tpath(f"boot/athenadria/vmlinuz-{K}.efi")))
f.close()

print("\nexecute, with the two commands left out")
f = Fixture()
steps, _ = B.plan(f.target, K, f.src)
# vesta-initramfs and depmod need a real kernel, so this runs the file
# steps and checks them; the commands have their argv tested above.
file_steps = [s for s in steps if s.kind != "run"]
done = B.execute(file_steps, dry_run=False)
check("every file step ran", done == len(file_steps))
check("the kernel is on the ESP",
      os.path.getsize(f.tpath(f"boot/athenadria/vmlinuz-{K}.efi")) > 0)
check("Victoria is at the removable path, byte for byte",
      open(f.tpath("boot/EFI/BOOT/BOOTX64.EFI")).read() == "MZ VICTORIA" * 100)
check("the module tree came over",
      os.path.exists(f.tpath(f"usr/lib/modules/{K}/modules.dep")))
check("the NVIDIA module came with it",
      os.path.exists(f.tpath(
          f"usr/lib/modules/{K}/kernel/drivers/video/nvidia.ko")))
check("victoria.conf was written, with the cmdline",
      CMDLINE in open(f.tpath("boot/athenadria/victoria.conf")).read())
check("running it again is not an error",
      B.execute(file_steps, dry_run=False) == len(file_steps))
f.close()

# ----------------------------------------------------------------- verify --
print("\nverify catches every way to stop at the firmware or at Victoria")
f = Fixture()
steps, _ = B.plan(f.target, K, f.src)
B.execute([s for s in steps if s.kind != "run"], dry_run=False)
f.fstab()
f.image()
check("a complete target reports no problems", B.verify(f.target, K) == [],
      str(B.verify(f.target, K)))

os.unlink(f.tpath(f"boot/athenadria/{B.initramfs_name(K)}"))
probs = B.verify(f.target, K)
check("a missing initramfs is caught",
      any("initramfs" in p for p in probs), str(probs))
check("and it says what goes wrong",
      any("unlock" in p for p in probs), str(probs))
f.close()

f = Fixture()
steps, _ = B.plan(f.target, K, f.src)
B.execute([s for s in steps if s.kind != "run"], dry_run=False)
f.fstab()
f.image()
os.unlink(f.tpath("boot/EFI/BOOT/BOOTX64.EFI"))
probs = B.verify(f.target, K)
check("a missing BOOTX64.EFI is caught",
      any("BOOTX64" in p for p in probs), str(probs))
f.close()

f = Fixture()
f.conf("root=UUID=somethingelse rootflags=subvol=@ rd.luks.uuid=x")
steps, _ = B.plan(f.target, K, f.src)
B.execute([s for s in steps if s.kind != "run"], dry_run=False)
f.fstab(root_uuid=ROOT)        # fstab says one thing, the cmdline another
f.image()
probs = B.verify(f.target, K)
check("a bootloader that disagrees with fstab about root is caught",
      any("disagree" in p for p in probs), str(probs))
f.close()

f = Fixture()
f.conf("rd.luks.uuid=x rd.lvm.vg=y root=UUID=" + ROOT + " rw")   # no rootflags
steps, _ = B.plan(f.target, K, f.src)
B.execute([s for s in steps if s.kind != "run"], dry_run=False)
f.fstab()
f.image()
probs = B.verify(f.target, K)
check("a missing rootflags=subvol=@ is caught",
      any("rootflags" in p for p in probs), str(probs))
check("and it says the kernel would find no init",
      any("no init" in p for p in probs), str(probs))
f.close()

f = Fixture()
f.conf("root=UUID=" + ROOT + " rootflags=subvol=@ rw")           # no rd.luks
steps, _ = B.plan(f.target, K, f.src)
B.execute([s for s in steps if s.kind != "run"], dry_run=False)
f.fstab()
f.image()
probs = B.verify(f.target, K)
check("a missing rd.luks.uuid is caught",
      any("rd.luks.uuid" in p for p in probs), str(probs))
f.close()

print("\nverify rejects a menu that grew extra entries")
f = Fixture()
steps, _ = B.plan(f.target, K, f.src)
B.execute([s for s in steps if s.kind != "run"], dry_run=False)
f.fstab()
f.image()
cfgp = f.tpath("boot/athenadria/victoria.conf")
with open(cfgp, "a") as fh:
    fh.write("entry Athenadria (7.2.8-pm2)\nlinux \\athenadria\\x.efi\n")
probs = B.verify(f.target, K)
check("a second entry is caught",
      any("exactly one entry" in p for p in probs), str(probs))
f.close()

# ----------------------------------------------------------------- target --
print("\nrefusing a target the earlier stages have not finished")
f = Fixture()
try:
    B.check_target(os.path.join(f.tmp, "nope"))
    check("a nonexistent target is refused", False)
except B.BootError as exc:
    check("a nonexistent target is refused", "does not exist" in str(exc))
try:
    B.check_target(f.target)
    check("a target that is not a mount point is refused", False)
except B.BootError as exc:
    check("a target that is not a mount point is refused",
          "mount point" in str(exc), str(exc))
f.close()

print("\nthe real system's kernel is installable")
try:
    B.check_source(B.KERNEL, "/")
    check(f"{B.KERNEL} has its image, initramfs, config, map and modules",
          True)
except B.BootError as exc:
    check(f"{B.KERNEL} is installable", False, str(exc))

# The default used to be the literal string "7.2.8-pm3" while the system ran
# pm5. Stage 4 would have installed a three-generation-old kernel onto a fresh
# disk and it would have booted, because pm3's files are all still here - so
# nothing would have looked wrong, and the install would just have been an
# older system than the one that made it. The default is uname now, for the
# same reason grub-rotate.py keys off uname: the running kernel is the only
# one proven to boot.
check("the default kernel is the RUNNING kernel, not a pinned string",
      B.KERNEL == os.uname().release, f"{B.KERNEL} vs {os.uname().release}")
# Not just "the value looks right now": the module must DERIVE it, or the
# next kernel bump silently re-creates the bug.
_bootsrc = open(os.path.join(HERE, "..", "lib", "athenadria_boot.py"),
                encoding="utf-8").read()
check("the module derives the kernel rather than pinning a string",
      "KERNEL = os.uname().release" in _bootsrc,
      "KERNEL is assigned something other than os.uname().release")
try:
    B.check_source("9.9.9-nope", "/")
    check("a kernel with no files is refused", False)
except B.BootError as exc:
    check("a kernel with no files is refused", "not installable" in str(exc))
    check("and the refusal names what is missing",
          "does not exist" in str(exc), str(exc))
check("the NVIDIA modules are in the tree that gets copied",
      os.path.exists(os.path.join(B.modules_dir(B.KERNEL),
                                  "kernel/drivers/video/nvidia.ko")))

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
