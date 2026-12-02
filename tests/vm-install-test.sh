#!/bin/bash
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
# A whole Athenadria install into a disk image, then that image booted in a
# virtual machine with UEFI firmware - the way a new machine would start:
# firmware -> Victoria -> the Vesta startup image (passphrase) -> Vesta ->
# the desktop. Nothing of this machine is written: the image is a sparse
# file under /root/vesta-test/install, with its own VG and LUKS names.
#
#   tests/vm-install-test.sh install   stages 1-5 into the image (long:
#                                      every package and the flatpaks)
#   tests/vm-install-test.sh boot      boot it; screenshots in that folder
#   tests/vm-install-test.sh clean     remove the image
# Needs root. The passphrase is a test one, for this image only.
set -euo pipefail
here="$(cd "$(dirname "$0")/.." && pwd)"
W=/root/vesta-test/install
IMG=$W/disk.img
VG=athvmtest
LUKS=athvmtestcrypt
T=/mnt/athvmtest
PASS=athenadriatest                 # letters only: typed by QEMU sendkey
mkdir -p "$W"

close_all() {
  for m in $(findmnt -rn -o TARGET | grep "^$T" | sort -r); do umount "$m" 2>/dev/null || umount -l "$m"; done
  swapoff "/dev/$VG/swap" 2>/dev/null || true
  vgchange -an -q "$VG" >/dev/null 2>&1 || true
  [ -e "/dev/mapper/$LUKS" ] && cryptsetup close "$LUKS"
  for l in $(losetup -j "$IMG" | cut -d: -f1); do losetup -d "$l"; done
  rmdir "/dev/$VG" 2>/dev/null || true
  return 0
}

case "${1:-}" in
install)
  close_all
  rm -f "$IMG"; truncate -s 64G "$IMG"
  loop="$(losetup -fP --show "$IMG")"
  trap close_all EXIT
  mkdir -p "$T"
  echo "== stage 1: disk ($loop)"
  python3 - "$here/lib" "$loop" "$T" "$VG" "$LUKS" "$PASS" <<"PY"
import sys
sys.path.insert(0, sys.argv[1])
import athenadria_disk as D
disk, target, vg, luks, phrase = sys.argv[2:7]
D.check_target(disk, allow_running_disk=False)
steps = D.plan(disk, target=target, vg=vg, luks_name=luks, passphrase=phrase)
D.execute(steps, dry_run=False)
PY
  echo "== stage 2: packages"; python3 "$here/bin/athenadria-packages" --apply --target "$T" | tail -5
  echo "== stage 3: apps";     python3 "$here/bin/athenadria-extras" --apply --target "$T" | tail -5
  echo "== stage 4: system";   python3 "$here/bin/athenadria-system" --apply --target "$T" --disk "$loop" --vg "$VG" --luks-name "$LUKS" | tail -5
  echo "== stage 5: boot";     python3 "$here/bin/athenadria-boot" --apply --target "$T" | tail -5
  echo "== verify";            python3 "$here/bin/athenadria-boot" --verify --target "$T" | tail -6
  echo "== what boots";        cat "$T/boot/athenadria/victoria.conf"; ls -la "$T/boot/EFI/BOOT" "$T/boot/athenadria"
  echo "== no systemd, no GRUB in the target"
  ls "$T/usr/bin/systemctl" "$T/usr/lib/systemd/systemd" "$T/usr/sbin/grub-install" "$T/boot/grub" 2>&1 | sed "s/^/   /" || true
  readlink "$T/usr/sbin/init" "$T/usr/lib/libsystemd.so.0"
  echo "INSTALL DONE"
  ;;
boot)
  close_all
  code=/usr/share/qemu/edk2-x86_64-code.fd; vars=/usr/share/qemu/edk2-i386-vars.fd
  cp "$vars" "$W/vars.fd"; rm -f "$W"/*.ppm "$W"/*.png "$W/mon"
  qemu-system-x86_64 -enable-kvm -machine q35 -cpu host -smp 4 -m 4096 -no-reboot \
    -drive if=pflash,format=raw,readonly=on,file=$code \
    -drive if=pflash,format=raw,file="$W/vars.fd" \
    -drive file="$IMG",if=none,id=d0,format=raw,snapshot=on -device nvme,serial=athvmtest,drive=d0 \
    -vga std -display none -nic none -monitor unix:"$W/mon",server,nowait \
    > "$W/qemu.log" 2>&1 &
  q=$!
  python3 - "$W" "$PASS" <<"PY"
import socket, sys, time, subprocess
w, phrase = sys.argv[1], sys.argv[2]
def say(cmd):
    for _ in range(50):
        try:
            s = socket.socket(socket.AF_UNIX); s.connect(w + "/mon"); break
        except OSError: time.sleep(0.2)
    s.settimeout(3); time.sleep(0.2); s.sendall(cmd.encode() + b"\n"); time.sleep(0.6)
    try: s.recv(65536)
    except Exception: pass
    s.close()
def shot(name):
    say(f"screendump {w}/{name}.ppm")
    time.sleep(1)
    subprocess.run(["convert", f"{w}/{name}.ppm", f"{w}/{name}.png"])
time.sleep(4);  shot("1-victoria")
time.sleep(26); shot("2-passphrase")
for c in phrase:
    say(f"sendkey {c}"); time.sleep(0.15)
say("sendkey ret")
time.sleep(25); shot("3-starting")
time.sleep(50); shot("4-desktop")
say("quit")
PY
  wait $q || true
  ls "$W"/*.png
  ;;
clean) close_all; rm -f "$IMG" "$W/vars.fd" "$W"/*.ppm ;;
*) echo "usage: vm-install-test.sh install|boot|clean"; exit 2 ;;
esac
