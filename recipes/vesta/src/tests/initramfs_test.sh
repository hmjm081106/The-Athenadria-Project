#!/bin/bash
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
# Test Athenadria's initramfs (vesta-initramfs + vesta-early) in QEMU, the
# way the real disk is laid out: a throwaway disk image with a GPT, its
# second partition locked with LUKS2, inside it an LVM volume group, inside
# that a btrfs root with the subvolume @. The disk is an NVMe drive, whose
# driver is a module, so vesta-dev must load it. The passphrase is a test
# one for this image only.
#
# Boot 1: a wrong passphrase, then the right one; the root's "init" (a
#         stand-in, tests/rootcheck) reports what it finds and powers off.
# Boot 3: the same with init= as the very last word, as on the real
#         machine (the kernel ends /proc/cmdline with a newline).
# Boot 2: no disk at all: vesta-early must say so and give a shell.
#
# Needs root (losetup, cryptsetup, lvm). Writes only under
# /root/vesta-test/early; the real /boot is never touched.
# Usage: tests/initramfs_test.sh [KERNEL]
set -u
here="$(cd "$(dirname "$0")/.." && pwd)"
kernel="${1:-/boot$(sed -n 's/.*BOOT_IMAGE=\([^ ]*\).*/\1/p' /proc/cmdline)}"
kver="$(basename "$kernel" | sed 's/^vmlinuz-//; s/\.efi$//')"
[ "$(id -u)" = 0 ] || { echo "initramfs_test.sh needs root"; exit 1; }
for b in vesta-early vesta-dev rootcheck; do
  [ -x "$here/bin/$b" ] || { echo "no $here/bin/$b (make; make bin/rootcheck)"; exit 1; }
done

dir=/root/vesta-test/early
mkdir -p "$dir"
img="$dir/disk.img"
test_pass="vesta-test-passphrase"    # for this throwaway image only
vg=vestatest
mnt="$dir/mnt"; loop=""

cleanup() {
  mountpoint -q "$mnt" && umount "$mnt"
  vgchange -an -q "$vg" >/dev/null 2>&1 || true
  [ -e /dev/mapper/vesta-test-crypt ] && cryptsetup close vesta-test-crypt
  [ -n "$loop" ] && losetup -d "$loop"
  # (with no udev, nothing else removes LVM's empty /dev/VG folder, and
  # vgcreate refuses to make a group whose folder already exists)
  rmdir "/dev/$vg" 2>/dev/null
  return 0
}
trap 'cleanup; rm -rf "$work"' EXIT
work="$(mktemp -d)"

cleanup; loop=""
echo "making the test disk ($img)"
rm -f "$img"; truncate -s 600M "$img"
printf 'label: gpt\nsize=32M, type=U\ntype=L\n' | sfdisk -q "$img"
loop="$(losetup -fP --show "$img")"
printf '%s' "$test_pass" | cryptsetup luksFormat -q --type luks2 --pbkdf argon2id \
  --pbkdf-memory 65536 --pbkdf-force-iterations 4 --key-file - "${loop}p2"
luks_uuid="$(cryptsetup luksUUID "${loop}p2")"
printf '%s' "$test_pass" | cryptsetup open --key-file - "${loop}p2" vesta-test-crypt
pvcreate -q /dev/mapper/vesta-test-crypt >/dev/null
vgcreate -q "$vg" /dev/mapper/vesta-test-crypt >/dev/null
lvcreate -q -n root -l 100%FREE "$vg" >/dev/null
mkfs.btrfs -q "/dev/$vg/root" >/dev/null
root_uuid="$(blkid -o value -s UUID "/dev/$vg/root")"
mkdir -p "$mnt"; mount "/dev/$vg/root" "$mnt"
btrfs -q subvolume create "$mnt/@" >/dev/null
mkdir -p "$mnt/@/"{sbin,dev,proc,sys,run}
cp "$here/bin/rootcheck" "$mnt/@/sbin/init"; chmod 755 "$mnt/@/sbin/init"
touch "$mnt/@/i-am-the-test-root"
cleanup; loop=""
echo "  LUKS $luks_uuid, root $root_uuid"

echo "making the initramfs"
"$here/vesta-initramfs" -o "$dir/initramfs.img" -k "$kver" | tee "$work/build"

pass=0; fail=0
ok()  { pass=$((pass+1)); }
bad() { fail=$((fail+1)); echo "FAIL  $*"; }
has() { if grep -a -q -E -- "$1" "$work/log"; then ok; else bad "$2"; fi; }
hasnt() { if grep -a -q -E -- "$1" "$work/log"; then bad "$2"; else ok; fi; }

boot() {   # boot NAME DISK(yes|no) KERNEL-ARGUMENTS
  rm -f "$work/raw" "$work/ser"
  local disk=""
  [ "$2" = yes ] && disk="-drive file=$img,if=none,id=d0,format=raw,snapshot=on -device nvme,serial=vestatest,drive=d0"
  timeout 120 qemu-system-x86_64 -enable-kvm -machine q35 -cpu host -smp 2 -m 1024 \
    -kernel "$kernel" -initrd "$dir/initramfs.img" -append "$3" $disk \
    -display none -chardev socket,id=s0,path="$work/ser",server=on,wait=off,logfile="$work/raw" \
    -serial chardev:s0 -monitor none < /dev/null > "$work/qemu" 2>&1 &
  local qemu=$!
  # Answer the console as a person would.
  python3 - "$work/ser" "$1" "$test_pass" <<'PY'
import socket, sys, time
path, name, good = sys.argv[1], sys.argv[2], sys.argv[3]
for _ in range(100):
    try:
        s = socket.socket(socket.AF_UNIX); s.connect(path); break
    except OSError: time.sleep(0.1)
s.settimeout(1); seen = ""; asked = 0; end = time.time() + 110
while time.time() < end:
    try:
        b = s.recv(4096)
        if not b: break
        seen += b.decode(errors="replace")
    except socket.timeout: pass
    except OSError: break
    if seen.count("Enter passphrase") > asked:
        asked += 1
        time.sleep(0.5)
        s.sendall(b"not-the-passphrase\n" if asked == 1 else good.encode() + b"\n")
    if name == "nodisk" and "starting a shell" in seen and "SHELL-WORKS" not in seen:
        time.sleep(1); s.sendall(b"echo SHELL-WORKS\n"); time.sleep(2); break
PY
  if [ "$1" = nodisk ]; then sleep 1; kill $qemu 2>/dev/null; fi
  wait $qemu; rc=$?
  tr -d '\r' < "$work/raw" | sed 's/\x1b\[[0-9;?]*[A-Za-z]//g' > "$work/log"
  cp "$work/log" "/tmp/vesta-initramfs-test-$1.log"
}

if grep -q "modules:.*nvme" "$work/build"; then ok; else bad "the NVMe driver went into the image (found from the running root)"; fi
if [ -f "$here/bin/libudev.so.1" ]; then
  if grep -q "libudev.so.1: Athenadria's" "$work/build" && grep -q "libsystemd.so.0: Athenadria's" "$work/build"; then ok
  else bad "the image has Athenadria's libudev and libsystemd (for cryptsetup and lvm)"; fi
fi

echo "  boot 1: the locked disk"
boot unlock yes "rd.luks.uuid=$luks_uuid rd.lvm.vg=$vg root=UUID=$root_uuid rootflags=subvol=@ rw console=ttyS0 rd.timeout=30 -- hello world"
if [ $rc -eq 0 ]; then ok; else bad "the machine did not power off at the end (qemu $rc)"; fi
has "vesta-early: Vesta-early [0-9.]+: finding the root" "vesta-early ran as the initramfs's init"
has "nvme nvme0: " "the NVMe driver was loaded (vesta-dev, from a module)"
has "Enter passphrase for" "cryptsetup asked for the passphrase"
has "that was not the passphrase; try again" "a wrong passphrase was refused and asked again"
has "mounted /dev/mapper/$vg-root \\(btrfs\\) as the root" "the root was mounted, by its /dev/mapper name"
has "handing over to /sbin/init" "it handed over"
has "^ROOT-OK pid 1$" "the real init is process 1"
has "^ROOT-IS-TEST-ROOT" "the real init runs on the test root"
has "^ROOT-ARG hello$" "the real init got what came after -- (1)"
has "^ROOT-ARG world$" "the real init got what came after -- (2)"
has "^ROOT-MOUNT /dev/mapper/$vg-root / btrfs rw,.*subvol=/@" "the root is the LVM volume, btrfs, read-write, subvolume @"
has "^ROOT-HAS-UDEV-DATA" "the device database came along in /run"
hasnt "^ROOT-SEES-INITRAMFS" "the initramfs is not visible any more"
hasnt "Kernel panic" "no kernel panic"
hasnt "cannot (run|mount|move|start)" "vesta-early had no trouble"

echo "  boot 3: init= as the last word (the kernel ends its command line with a newline)"
boot initlast yes "rd.luks.uuid=$luks_uuid rd.lvm.vg=$vg root=UUID=$root_uuid rootflags=subvol=@ rw console=ttyS0 rd.timeout=30 init=/sbin/init"
has "^ROOT-OK pid 1$" "init= as the last word still starts the real init"
hasnt "cannot start" "no stray newline in the init path"

echo "  boot 2: no disk"
boot nodisk no "rd.luks.uuid=$luks_uuid rd.lvm.vg=$vg root=UUID=$root_uuid rw console=ttyS0 rd.timeout=3"
has "the locked disk $luks_uuid is not there" "a missing disk is reported"
has "starting a shell" "a shell is offered"
has "^SHELL-WORKS" "the shell works"
hasnt "Kernel panic" "no kernel panic"

echo
echo " $pass checks passed, $fail failed (logs: /tmp/vesta-initramfs-test-*.log)"
[ $fail -eq 0 ] && echo "ALL PASSED"
[ $fail -eq 0 ]
