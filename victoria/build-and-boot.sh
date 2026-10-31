#!/bin/bash
# Build Victoria + victoriactl, wrap them in a minimal initramfs, and boot as PID 1 under QEMU.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$HERE/initramfs"
KERNEL="/boot/athenadria/vmlinuz-7.2.8-pm6.efi"
CPIO="$HERE/victoria-initramfs.cpio.gz"
LOG="$HERE/boot.log"

# Copy a dynamic binary's shared libraries into the initramfs loader paths.
# Uses process substitution (not a pipe) so ldd's exit code can't trip pipefail.
stage_libs() {
    local bin="$1" line p
    while read -r line; do
        p=""
        case "$line" in
            *"=> /"*) p="${line#*=> }"; p="${p%% *}" ;;
            */ld-linux*) p="${line%% *}" ;;
        esac
        if [ -n "$p" ] && [ -f "$p" ]; then
            cp -L "$p" "$ROOT/usr/lib/"
            cp -L "$p" "$ROOT/lib64/"
        fi
    done < <(ldd "$bin")
}

echo "== 1. compile victoria + victoriactl (static) =="
gcc -O2 -Wall -Wextra -static -o "$HERE/victoria"    "$HERE/victoria.c"
gcc -O2 -Wall -Wextra -static -o "$HERE/victoriactl" "$HERE/victoriactl.c"
file "$HERE/victoria" "$HERE/victoriactl" | sed 's/,.*//'

echo "== 2. stage initramfs tree =="
rm -rf "$ROOT"
mkdir -p "$ROOT"/{bin,etc/victoria/sv,proc,sys,dev,run,tmp,usr/lib,lib64,lib}

install -m 0755 "$HERE/victoria"    "$ROOT/init"             # kernel runs /init
install -m 0755 "$HERE/victoria"    "$ROOT/bin/victoria"
install -m 0755 "$HERE/victoriactl" "$ROOT/bin/victoriactl"
install -m 0644 "$HERE/rc.proof"    "$ROOT/etc/rc.proof"
install -m 0644 "$HERE"/sv/*.conf   "$ROOT/etc/victoria/sv/"
echo "   services: $(ls -1 "$ROOT/etc/victoria/sv" | tr '\n' ' ')"

echo "== 3. add bash, sleep, and their libraries =="
install -m 0755 /usr/bin/bash  "$ROOT/bin/bash"
install -m 0755 /usr/bin/sleep "$ROOT/bin/sleep"
ln -sf bash "$ROOT/bin/sh"
stage_libs /usr/bin/bash
stage_libs /usr/bin/sleep
cp -L /lib64/ld-linux-x86-64.so.2 "$ROOT/lib64/"
echo "   libraries staged:"; ls -1 "$ROOT/lib64"

echo "== 4. pack initramfs cpio.gz =="
( cd "$ROOT" && find . -print0 | cpio --null --quiet -o -H newc ) | gzip -9 > "$CPIO"
ls -la "$CPIO"

echo "== 5. boot under QEMU (hard 90s cap) =="
: > "$LOG"
set +e
timeout -k 5 90 qemu-system-x86_64 \
    -enable-kvm -cpu host -m 512 \
    -kernel "$KERNEL" \
    -initrd "$CPIO" \
    -append "console=ttyS0 panic=-1 loglevel=4 rdinit=/init" \
    -nographic -no-reboot \
    < /dev/null 2>&1 | tee "$LOG"
rc=$?
set -e
echo
echo "== qemu exit: $rc  (124 = timed out) =="
