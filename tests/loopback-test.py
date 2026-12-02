#!/usr/bin/env python3
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
"""End-to-end test of the disk layout, against a loopback file. Needs root.

    sudo python3 tests/loopback-test.py

WHY A LOOPBACK FILE

The plan tests in test_disk.py prove the sequence is right without running
it. They cannot prove that sgdisk, cryptsetup, lvm and mkfs.btrfs actually
accept these arguments on this system, with these versions. This runs the
real commands against a sparse file, checks the result, and tears it all
down. Nothing outside the temp directory is touched.

WHY IT USES DIFFERENT LVM AND LUKS NAMES

The running system's volume group is called athenadria_usb. Creating a second
group with the same name while the first is active gives LVM two groups with
one name, and from then on every lvm command warns and may pick the wrong
one. So the test builds athenadria_test / testcrypt instead. This is the one
place the layout deliberately differs from production, and it is why the VG
and LUKS names are parameters rather than constants in the plan.
"""

import os
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "lib"))
import athenadria_disk as D  # noqa: E402

SIZE_GIB = 24
TEST_VG = "athenadria_test"
TEST_LUKS = "testcrypt"
PASSPHRASE = "loopback-test-passphrase-not-a-real-secret"

PASS = FAIL = 0


def check(label, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok    {label}")
    else:
        FAIL += 1
        print(f"  FAIL  {label}" + (f"\n          {detail}" if detail else ""))


def sh(argv, check_rc=True):
    p = subprocess.run(argv, capture_output=True, text=True)
    if check_rc and p.returncode != 0:
        raise RuntimeError(f"{' '.join(argv)} failed: {p.stderr.strip()}")
    return p.stdout.strip()


def have(tool):
    return subprocess.run(["sh", "-c", f"command -v {tool}"],
                          capture_output=True).returncode == 0


def main():
    if os.geteuid() != 0:
        sys.exit("needs root: sudo python3 tests/loopback-test.py")

    # Derived from the plan, not hardcoded. A hand-written list drifts: this
    # one still demanded sgdisk and partprobe after the plan had stopped using
    # them, so the harness refused to run over tools it no longer needed.
    needed = {s.argv[0] for s in D.plan("/dev/null-placeholder")}
    # Plus what only the harness itself uses, for setup and teardown.
    needed |= {"losetup", "blkid", "vgs", "vgchange", "swapoff"}
    missing = sorted(t for t in needed if not have(t))
    if missing:
        sys.exit(f"missing tools, cannot run: {', '.join(missing)}")

    if sh(["vgs", "--noheadings", "-o", "vg_name"], check_rc=False).find(TEST_VG) >= 0:
        sys.exit(f"a volume group named {TEST_VG} already exists; "
                 f"clean it up before running this")

    tmp = tempfile.mkdtemp(prefix="athenadria-loopback-")
    img = os.path.join(tmp, "disk.img")
    target = os.path.join(tmp, "mnt")
    os.makedirs(target, exist_ok=True)
    loop = None

    try:
        print(f"image:  {img} ({SIZE_GIB} GiB sparse)")
        # Sparse: allocates nothing until written, so this costs ~0 bytes.
        with open(img, "wb") as fh:
            fh.truncate(SIZE_GIB * 1024 * 1024 * 1024)
        # -P so the kernel scans the partition table and creates loopNp1/p2.
        loop = sh(["losetup", "--find", "--partscan", "--show", img])
        print(f"loop:   {loop}\n")

        print("safety checks")
        check("the loop device is seen as a whole disk",
              D.is_whole_disk(loop) is True)
        check(f"it reports about {SIZE_GIB} GiB",
              abs(D.disk_size_mib(loop) - SIZE_GIB * 1024) < 16)
        try:
            D.check_target(loop)
            check("check_target accepts a clean loop device", True)
        except D.DiskError as exc:
            check("check_target accepts a clean loop device", False, str(exc))

        print("\nbuilding the layout for real")
        steps = D.plan(loop, swap_mib=2048, target=target, vg=TEST_VG,
                       luks_name=TEST_LUKS, passphrase=PASSPHRASE)
        D.execute(steps, dry_run=False,
                  say=lambda m: print(f"   {m}" if m.startswith(" ") else m))

        print("\nwhat actually ended up on the disk")
        p1, p2 = D.partition_path(loop, 1), D.partition_path(loop, 2)
        check("partition 1 exists", os.path.exists(p1))
        check("partition 2 exists", os.path.exists(p2))
        check("partition 1 is vfat",
              sh(["blkid", "-s", "TYPE", "-o", "value", p1]) == "vfat")
        check("partition 1 is labelled ATHENADRIA",
              sh(["blkid", "-s", "LABEL", "-o", "value", p1]) == D.ESP_LABEL)
        check("partition 2 is crypto_LUKS",
              sh(["blkid", "-s", "TYPE", "-o", "value", p2]) == "crypto_LUKS")
        dump = sh(["cryptsetup", "luksDump", p2])
        ver = re.search(r"^Version:\s*(\d+)", dump, re.M)
        # Parsed, not substring-matched: an earlier version of this test
        # required "Version:" followed by exactly eight spaces and failed on a
        # container that was correct.
        check("it is LUKS version 2", bool(ver) and ver.group(1) == "2",
              (ver.group(0) if ver else dump.splitlines()[:3]))
        check("the cipher is aes-xts-plain64",
              "aes-xts-plain64" in sh(["cryptsetup", "luksDump", p2]))
        check("the PBKDF is argon2id",
              "argon2id" in sh(["cryptsetup", "luksDump", p2]))

        check("the ESP is 1 GiB",
              abs(D.disk_size_mib(p1) - 1024) < 8,
              f"got {D.disk_size_mib(p1)} MiB")
        check("the ESP starts at sector 2048 (1 MiB aligned)",
              open(f"/sys/class/block/{os.path.basename(p1)}/start").read().strip() == "2048")

        lv_root = f"/dev/{TEST_VG}/{D.LV_ROOT}"
        lv_swap = f"/dev/{TEST_VG}/{D.LV_SWAP}"
        check("the root logical volume exists", os.path.exists(lv_root))
        check("the swap logical volume exists", os.path.exists(lv_swap))
        check("the root filesystem is btrfs",
              sh(["blkid", "-s", "TYPE", "-o", "value", lv_root]) == "btrfs")
        check("the root filesystem is labelled athenadria",
              sh(["blkid", "-s", "LABEL", "-o", "value", lv_root]) == D.BTRFS_LABEL)
        check("the swap volume is swap",
              sh(["blkid", "-s", "TYPE", "-o", "value", lv_swap]) == "swap")

        subs = sh(["btrfs", "subvolume", "list", target])
        check("subvolume @ exists", any(l.endswith(" @") for l in subs.splitlines()),
              subs)
        check("subvolume @home exists",
              any(l.endswith(" @home") for l in subs.splitlines()), subs)

        def mount_opts(mountpoint):
            """The option set of the last mount at `mountpoint`, as a dict."""
            opts = {}
            for line in open("/proc/self/mounts"):
                f = line.split()
                if len(f) > 3 and os.path.normpath(f[1]) == os.path.normpath(mountpoint):
                    opts = {}
                    for o in f[3].split(","):
                        k, _, v = o.partition("=")
                        opts[k] = v
            return opts

        # Compared as a parsed option, not as a substring. "subvol=/@," needed
        # a trailing comma that is not there when subvol is the last option,
        # and a bare "subvol=/@" substring would also match "subvol=/@home".
        root_opts = mount_opts(target)
        home_opts = mount_opts(f"{target}/home")
        check("the target root is mounted from subvol=/@",
              root_opts.get("subvol") == "/@", str(root_opts))
        check("/home is mounted from subvol=/@home",
              home_opts.get("subvol") == "/@home", str(home_opts))
        check("/ and /home are different subvolumes of one filesystem",
              root_opts.get("subvol") != home_opts.get("subvol")
              and root_opts.get("subvolid") != home_opts.get("subvolid"))
        check("the root mount really carries compress=zstd:3",
              root_opts.get("compress") == "zstd:3", str(root_opts))
        check("the root mount really carries noatime", "noatime" in root_opts)
        def fstype_at(mountpoint):
            """The filesystem type mounted at `mountpoint`, or None."""
            found = None
            for line in open("/proc/self/mounts"):
                f = line.split()
                if len(f) > 2 and os.path.normpath(f[1]) == os.path.normpath(mountpoint):
                    found = f[2]
            return found

        check("the ESP is mounted at the target's /boot",
              fstype_at(f"{target}/boot") == "vfat",
              str(fstype_at(f"{target}/boot")))


        print("\ngenerated configs against the real UUIDs")
        esp, luks, root = D.uuid_of(p1), D.uuid_of(p2), D.uuid_of(lv_root)
        swap = D.uuid_of(lv_swap)
        check("all four UUIDs are distinct",
              len({esp, luks, root, swap}) == 4)
        ft = D.fstab(root, esp, swap)
        check("fstab names the real root UUID", root in ft)
        check("fstab names the real ESP UUID", esp in ft)
        check("fstab names the real swap UUID", swap in ft)
        ct = D.crypttab(luks, TEST_LUKS)
        check("crypttab names the real LUKS UUID", luks in ct)
        check("crypttab names the mapping this test actually created",
              TEST_LUKS in ct)
        check("crypttab does NOT name the root UUID (a classic mix-up)",
              root not in ct)
        cl = D.kernel_cmdline(luks, root, vg=TEST_VG)
        check("the cmdline opens the LUKS UUID", f"rd.luks.uuid={luks}" in cl)
        check("the cmdline roots on the btrfs UUID", f"root=UUID={root}" in cl)
        check("the cmdline names the volume group this test created",
              f"rd.lvm.vg={TEST_VG}" in cl)
        print(f"\n{ft}\n{ct}\n{cl}\n")

    except Exception as exc:  # noqa: BLE001
        FAIL_DETAIL = f"{type(exc).__name__}: {exc}"
        print(f"\n  FAIL  the build itself raised\n          {FAIL_DETAIL}")
        globals()["FAIL"] = FAIL + 1

    finally:
        print("teardown")
        for argv in (
            ["swapoff", f"/dev/{TEST_VG}/{D.LV_SWAP}"],
            ["umount", "-R", target],
            ["vgchange", "-an", TEST_VG],
            ["cryptsetup", "close", TEST_LUKS],
        ):
            rc = subprocess.run(argv, capture_output=True).returncode
            print(f"   {'ok  ' if rc == 0 else 'skip'} {' '.join(argv)}")
        if loop:
            subprocess.run(["losetup", "-d", loop], capture_output=True)
            print(f"   ok   losetup -d {loop}")
        subprocess.run(["rm", "-rf", tmp], capture_output=True)
        print(f"   ok   rm -rf {tmp}")
        left = sh(["vgs", "--noheadings", "-o", "vg_name"], check_rc=False)
        print(f"   volume groups now: {' '.join(left.split()) or '(none)'}")

    print(f"\n{PASS} passed, {FAIL} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
