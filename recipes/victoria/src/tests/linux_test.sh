#!/bin/bash
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
# Victoria starting Linux, the way Athenadria boots: UEFI firmware (OVMF)
# runs Victoria from an EFI partition; Victoria starts the Linux kernel
# (its EFI stub) with a command line and initrd=, the startup image
# (vesta-early) asks for the passphrase of a locked test disk, opens it,
# and hands over to a stand-in init that reports what it found.
# Needs what tests/initramfs_test.sh (vesta-aegis) leaves behind in
# /root/vesta-test/early: disk.img (LUKS2 + LVM vestatest + btrfs @,
# passphrase vesta-test-passphrase) and initramfs.img. Writes nothing to
# them (the disk is opened snapshot=on). Needs root.
# Usage: tests/linux_test.sh VICTORIA.EFI [KERNEL]
set -u
efi="$(realpath "${1:?usage: linux_test.sh VICTORIA.EFI [KERNEL]}")"
kernel="${2:-/boot$(sed -n 's/.*BOOT_IMAGE=\([^ ]*\).*/\1/p' /proc/cmdline)}"
dir=/root/vesta-test/early
[ -f "$dir/disk.img" ] && [ -f "$dir/initramfs.img" ] || { echo "run vesta-aegis tests/initramfs_test.sh first"; exit 1; }
code=; vars=
for d in /usr/share/qemu /usr/share/edk2/ovmf /usr/share/OVMF; do
    [ -f "$d/edk2-x86_64-code.fd" ] && code="$d/edk2-x86_64-code.fd" && vars="$d/edk2-i386-vars.fd"
done
[ -n "$code" ] || { echo "no UEFI firmware for QEMU"; exit 1; }
work="$(mktemp -d)"; loop=""
trap '[ -n "$loop" ] && losetup -d "$loop"; rm -rf "$work"' EXIT

# the test disk's UUIDs (read only)
loop="$(losetup -fPr --show "$dir/disk.img")"
luks="$(cryptsetup luksUUID "${loop}p2")"
losetup -d "$loop"; loop=""
root="$(grep -ao 'root=UUID=[0-9a-f-]*' /tmp/vesta-initramfs-test-unlock.log | head -1 | cut -d= -f3)"
[ -n "$root" ] || { echo "cannot tell the test root's UUID (run initramfs_test.sh again)"; exit 1; }

mkdir -p "$work/esp/EFI/BOOT" "$work/esp/athenadria"
cp "$efi" "$work/esp/EFI/BOOT/BOOTX64.EFI"
cp "$kernel" "$work/esp/athenadria/vmlinuz.efi"
cp "$dir/initramfs.img" "$work/esp/athenadria/initramfs.img"
printf 'timeout 1\nentry Athenadria (Linux)\nlinux \\athenadria\\vmlinuz.efi\ninitrd \\athenadria\\initramfs.img\noptions rd.luks.uuid=%s rd.lvm.vg=vestatest root=UUID=%s rootflags=subvol=@ rw console=ttyS0 rd.timeout=30 -- hello world\n' "$luks" "$root" > "$work/esp/athenadria/victoria.conf"
cp "$vars" "$work/vars.fd"

timeout 150 qemu-system-x86_64 -enable-kvm -machine q35 -cpu host -smp 2 -m 1024 -no-reboot \
  -drive if=pflash,format=raw,readonly=on,file="$code" \
  -drive if=pflash,format=raw,file="$work/vars.fd" \
  -drive format=raw,file=fat:rw:"$work/esp" \
  -drive file="$dir/disk.img",if=none,id=d0,format=raw,snapshot=on -device nvme,serial=vestatest,drive=d0 \
  -display none -net none -chardev socket,id=s0,path="$work/ser",server=on,wait=off,logfile="$work/raw" \
  -serial chardev:s0 -monitor none < /dev/null > "$work/qemu" 2>&1 &
qemu=$!
python3 - "$work/ser" <<'PY'
import socket, sys, time
for _ in range(100):
    try:
        s = socket.socket(socket.AF_UNIX); s.connect(sys.argv[1]); break
    except OSError: time.sleep(0.1)
s.settimeout(1); seen = ""; asked = 0; end = time.time() + 140
while time.time() < end:
    try:
        b = s.recv(4096)
        if not b: break
        seen += b.decode(errors="replace")
    except socket.timeout: pass
    except OSError: break
    if seen.count("Enter passphrase") > asked:
        asked += 1; time.sleep(0.5); s.sendall(b"vesta-test-passphrase\n")
    if "ROOT-MOUNT" in seen and "ROOT-COULD-NOT" not in seen: time.sleep(3)
PY
wait $qemu; rc=$?
tr -d '\r' < "$work/raw" | sed 's/\x1b\[[0-9;?]*[A-Za-z]//g' > "$work/log"; cp "$work/log" /tmp/victoria-linux-test.log
pass=0; fail=0
has() { if grep -a -q -E -- "$1" "$work/log"; then pass=$((pass+1)); else fail=$((fail+1)); echo "FAIL  $2"; fi; }
has "Victoria - the Athenadria bootloader" "Victoria started (UEFI)"
has "> Athenadria \(Linux\)" "the Linux entry is in the menu"
has "Victoria: starting Athenadria \(Linux\)" "Victoria starts it"
has "INITRD=0x" "the kernel started through UEFI (its EFI stub), and loaded the startup image itself"
has "Command line:.*rd.luks.uuid=$luks" "the kernel got its command line"
has "Run /init as init process" "the kernel found the startup image (initrd= from the EFI partition)"
has "Enter passphrase for" "the startup image asked for the passphrase"
has "^ROOT-OK pid 1$" "the real init is process 1"
has "^ROOT-ARG hello$" "it got what came after --"
has "^ROOT-MOUNT /dev/mapper/vestatest-root / btrfs rw" "the root is the unlocked LVM volume"
if [ $rc -eq 0 ]; then pass=$((pass+1)); else fail=$((fail+1)); echo "FAIL  the machine did not power off at the end (qemu $rc)"; fi
echo; echo " $pass checks passed, $fail failed (log: /tmp/victoria-linux-test.log)"
[ $fail -eq 0 ] && echo "ALL PASSED"
[ $fail -eq 0 ]
