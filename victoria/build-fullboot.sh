#!/bin/bash
# Final-stage proof: boot Victoria as a FULL system from a real ext4 DISK
# (not an initramfs), the way real hardware boots. The image is a plain file -
# no partitions, no /dev/sda, nothing on the live system touched. Built with
# mke2fs -d, so no root is needed.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$HERE/initramfs-int"          # the full root the integration already built
IMG="$HERE/victoria-root.ext4"
KERNEL="/boot/athenadria/vmlinuz-7.2.8-pm6.efi"
LOG="$HERE/boot-full.log"

[ -d "$ROOT/usr/libexec" ] || { echo "run build-integration.sh first (need the assembled root)"; exit 1; }

echo "== put Victoria at /sbin/init (where the kernel looks on a disk root) =="
install -D -m0755 "$ROOT/init" "$ROOT/sbin/init"

echo "== build a populated ext4 image (no root, no mount) =="
rm -f "$IMG"
mke2fs -q -t ext4 -d "$ROOT" "$IMG" 400M
ls -la "$IMG"

echo "== boot Victoria from the disk (root=/dev/vda), 90s cap =="
: > "$LOG"
set +e
timeout -k 5 90 qemu-system-x86_64 \
    -enable-kvm -cpu host -m 1024 \
    -kernel "$KERNEL" \
    -drive file="$IMG",if=virtio,format=raw \
    -append "root=/dev/vda rw console=ttyS0 init=/sbin/init panic=-1 loglevel=4" \
    -nographic -no-reboot < /dev/null 2>&1 | tee "$LOG"
echo "== qemu exit: $? =="