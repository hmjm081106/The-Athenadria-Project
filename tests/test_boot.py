#!/usr/bin/env python3
"""Tests for stage 4: making the target bootable. No root needed.

Every problem this stage can cause is discovered at the same moment - the
first boot of a machine whose disk has already been written - so the checks
matter more here than anywhere else. The verify() tests are each a way to
reach GRUB and stop.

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
           f"root=UUID={ROOT} rootflags=subvol=@ rw rootwait console=tty0")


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
        self.w(f"/boot/athenadria/initramfs-{kernel}.img", "INITRAMFS" * 100)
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

# ----------------------------------------------------------------- grub.cfg --
print("\nthe grub.cfg")
cfg = B.grub_cfg(CMDLINE, K)
check("it names the kernel", f"vmlinuz-{K}.efi" in cfg)
check("it names the initramfs", f"initramfs-{K}.img" in cfg)
check("it carries the whole cmdline", CMDLINE in cfg)
check("it carries rootflags=subvol=@, without which there is no init",
      "rootflags=subvol=@" in cfg)
check("there is exactly one Athenadria entry",
      cfg.count('menuentry "Athenadria"') == 1)
check("and no per-kernel entries like the live USB grew",
      "7.2.8-pm2" not in cfg and "Athenadria (" not in cfg)
check("paths have no /boot prefix: the ESP is GRUB's root",
      "/boot/athenadria" not in cfg)
check("it finds its partition by searching for the kernel, not by hd0",
      "search --no-floppy --file" in cfg and "hd0" not in cfg)
check("the search looks for the kernel it actually installs",
      f"--set=root /athenadria/vmlinuz-{K}.efi" in cfg)
check("the firmware setup entry is there",
      "fwsetup" in cfg)
check("the timeout is settable", "set timeout=9" in B.grub_cfg(CMDLINE, K, 9))

# -------------------------------------------------------------- the source --
print("\nrefusing a kernel that is not all there")
f = Fixture()
check("a complete kernel is accepted",
      B.check_source(K, f.src) is True)
f.close()

for label, victim in (("the kernel image", f"/boot/athenadria/vmlinuz-{K}.efi"),
                      ("the initramfs", f"/boot/athenadria/initramfs-{K}.img"),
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
open(os.path.join(f.src, f"boot/athenadria/initramfs-{K}.img"), "w").close()
try:
    B.check_source(K, f.src)
    check("an EMPTY initramfs is refused, not just a missing one", False)
except B.BootError as exc:
    check("an EMPTY initramfs is refused, not just a missing one",
          "is empty" in str(exc), str(exc))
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
    """A fixture whose installed initramfs is exactly these bytes."""
    f = Fixture(kernel)
    for root in (os.path.join(f.src, "boot", B.ESP_SUBDIR),
                 os.path.join(f.target, "boot", B.ESP_SUBDIR)):
        os.makedirs(root, exist_ok=True)
        with open(os.path.join(root, f"initramfs-{kernel}.img"), "wb") as fh:
            fh.write(blob)
    return f


if not HAVE_CPIO:
    print("  SKIP  cpio is not installed, so the encoder control cannot run")
else:
    f = with_initramfs(early_image(BOTH))
    names = B.early_cpio_names(
        B.source_files(K, f.src)["initramfs"])
    check("the parser finds both blobs in an archive GNU cpio wrote",
          set(BOTH) <= set(names), str(names))
    check("and stops at the compressed image instead of reading into it",
          not any("compressed" in n for n in names), str(names))
    check("microcode_vendors names both vendors",
          B.microcode_vendors(K, f.src) == ["AuthenticAMD", "GenuineIntel"],
          str(B.microcode_vendors(K, f.src)))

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
    check("and the advisory says where to look",
          "early_microcode" in notes[0], str(notes))
    f.close()

# No early archive: the fixture's initramfs is plain text, which is what a
# dracut image built with early_microcode off looks like to the parser.
f = Fixture()
check("an image with no early archive reads as zero names, not as an error",
      B.early_cpio_names(B.source_files(K, f.src)["initramfs"]) == [])
check("no microcode vendors either",
      B.microcode_vendors(K, f.src) == [])
f.close()

check("a missing file is unknown (None), not an empty answer",
      B.early_cpio_names("/nonexistent/initramfs.img") is None)

f = Fixture()
os.unlink(os.path.join(f.target, "boot", B.ESP_SUBDIR,
                       f"initramfs-{K}.img")
          if os.path.exists(os.path.join(f.target, "boot", B.ESP_SUBDIR,
                                         f"initramfs-{K}.img"))
          else os.path.join(f.src, f"boot/athenadria/initramfs-{K}.img"))
check("an unreadable target initramfs invents no advisory: verify() is "
      "already the thing that says it is missing",
      B.advise(f.target, K) == [], str(B.advise(f.target, K)))
f.close()

# ---------------------------------------------------------------- the plan --
print("\nthe plan")
f = Fixture()
steps, conf = B.plan(f.target, K, f.src)
kinds = [s.kind for s in steps]
check("it copies four files, one tree, runs two commands and writes one file",
      kinds.count("copy") == 4 and kinds.count("tree") == 1
      and kinds.count("run") == 2 and kinds.count("write") == 1, str(kinds))
runs = [s.argv for s in steps if s.kind == "run"]
gi = [a for a in runs if a[0] == "grub-install"][0]
check("--removable, so the firmware finds it with no boot variable",
      "--removable" in gi, str(gi))
check("--no-nvram, so this machine's firmware is left alone",
      "--no-nvram" in gi, str(gi))
check("the EFI directory is the target's ESP",
      f"--efi-directory={os.path.join(f.target, 'boot')}" in gi, str(gi))
check("the boot directory is the ESP too, so grub.cfg lands beside the EFI",
      f"--boot-directory={os.path.join(f.target, 'boot')}" in gi, str(gi))
check("the bootloader is called Athenadria",
      "--bootloader-id=Athenadria" in gi, str(gi))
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
check("it says what it would do", any("grub-install" in s for s in said))
check("and copies no kernel",
      not os.path.exists(f.tpath(f"boot/athenadria/vmlinuz-{K}.efi")))
f.close()

print("\nexecute, with the two commands left out")
f = Fixture()
steps, _ = B.plan(f.target, K, f.src)
# grub-install needs a real ESP and depmod a real kernel, so this runs the
# file steps and checks them; the commands have their argv tested above.
file_steps = [s for s in steps if s.kind != "run"]
done = B.execute(file_steps, dry_run=False)
check("every file step ran", done == len(file_steps))
check("the kernel is on the ESP",
      os.path.getsize(f.tpath(f"boot/athenadria/vmlinuz-{K}.efi")) > 0)
check("the initramfs is on the ESP",
      os.path.getsize(f.tpath(f"boot/athenadria/initramfs-{K}.img")) > 0)
check("the module tree came over",
      os.path.exists(f.tpath(f"usr/lib/modules/{K}/modules.dep")))
check("the NVIDIA module came with it",
      os.path.exists(f.tpath(
          f"usr/lib/modules/{K}/kernel/drivers/video/nvidia.ko")))
check("grub.cfg was written",
      CMDLINE in open(f.tpath("boot/grub/grub.cfg")).read())
check("running it again is not an error",
      B.execute(file_steps, dry_run=False) == len(file_steps))
f.close()

# ----------------------------------------------------------------- verify --
print("\nverify catches every way to reach GRUB and stop")
f = Fixture()
steps, _ = B.plan(f.target, K, f.src)
B.execute([s for s in steps if s.kind != "run"], dry_run=False)
f.fstab()
os.makedirs(f.tpath("boot/EFI/BOOT"), exist_ok=True)
with open(f.tpath("boot/EFI/BOOT/BOOTX64.EFI"), "w") as fh:
    fh.write("EFI")
check("a complete target reports no problems", B.verify(f.target, K) == [],
      str(B.verify(f.target, K)))

os.unlink(f.tpath(f"boot/athenadria/initramfs-{K}.img"))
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
probs = B.verify(f.target, K)
check("a missing BOOTX64.EFI is caught",
      any("BOOTX64" in p for p in probs), str(probs))
f.close()

f = Fixture()
f.conf("root=UUID=somethingelse rootflags=subvol=@ rd.luks.uuid=x")
steps, _ = B.plan(f.target, K, f.src)
B.execute([s for s in steps if s.kind != "run"], dry_run=False)
f.fstab(root_uuid=ROOT)        # fstab says one thing, the cmdline another
os.makedirs(f.tpath("boot/EFI/BOOT"), exist_ok=True)
open(f.tpath("boot/EFI/BOOT/BOOTX64.EFI"), "w").write("EFI")
probs = B.verify(f.target, K)
check("a bootloader that disagrees with fstab about root is caught",
      any("disagree" in p for p in probs), str(probs))
f.close()

f = Fixture()
f.conf("rd.luks.uuid=x rd.lvm.vg=y root=UUID=" + ROOT + " rw")   # no rootflags
steps, _ = B.plan(f.target, K, f.src)
B.execute([s for s in steps if s.kind != "run"], dry_run=False)
f.fstab()
os.makedirs(f.tpath("boot/EFI/BOOT"), exist_ok=True)
open(f.tpath("boot/EFI/BOOT/BOOTX64.EFI"), "w").write("EFI")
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
os.makedirs(f.tpath("boot/EFI/BOOT"), exist_ok=True)
open(f.tpath("boot/EFI/BOOT/BOOTX64.EFI"), "w").write("EFI")
probs = B.verify(f.target, K)
check("a missing rd.luks.uuid is caught",
      any("rd.luks.uuid" in p for p in probs), str(probs))
f.close()

print("\nverify rejects a menu that grew extra entries")
f = Fixture()
steps, _ = B.plan(f.target, K, f.src)
B.execute([s for s in steps if s.kind != "run"], dry_run=False)
f.fstab()
os.makedirs(f.tpath("boot/EFI/BOOT"), exist_ok=True)
open(f.tpath("boot/EFI/BOOT/BOOTX64.EFI"), "w").write("EFI")
cfgp = f.tpath("boot/grub/grub.cfg")
with open(cfgp, "a") as fh:
    fh.write('\nmenuentry "Athenadria (7.2.8-pm2)" {\n    linux /x\n}\n')
probs = B.verify(f.target, K)
check("a second boot entry is caught",
      any("exactly one boot entry" in p for p in probs), str(probs))
check("the firmware entry is not counted as a boot entry",
      not any("firmware" in p.lower() for p in probs), str(probs))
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
