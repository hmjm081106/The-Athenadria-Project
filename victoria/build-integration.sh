#!/bin/bash
# VM integration test: Victoria as PID 1 bringing up REAL system daemons.
# Stage 1 here = eudev (udevd). dbus + elogind layer on after this works.
# Assembles an initramfs from the staged, NOT-installed builds. No root needed.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$HERE/initramfs-int"
KERNEL="/boot/athenadria/vmlinuz-7.2.8-pm6.efi"
CPIO="$HERE/victoria-int.cpio.gz"
LOG="$HERE/boot-int.log"
EUDEV_STAGE="$(ls -d /var/tmp/minerva/eudev-*/.stage 2>/dev/null | head -1)"

[ -n "$EUDEV_STAGE" ] || { echo "no eudev stage found (rebuild eudev with --keep)"; exit 1; }

# Copy a binary's shared libraries into the initramfs (process substitution so
# ldd's exit code can't trip pipefail).
copy_libs() {
    local bin="$1" line p
    while read -r line; do
        case "$line" in
            *"=> /"*) p="${line#*=> }"; p="${p%% *}" ;;
            */ld-linux*) p="${line%% *}" ;;
            *) p="" ;;
        esac
        [ -n "$p" ] && [ -f "$p" ] && install -D -m0755 "$p" "$ROOT$p"
    done < <(LD_LIBRARY_PATH="${LLP:-}" ldd "$bin" 2>/dev/null || true)
}
# Copy a host binary + its libs.
copy_bin() { install -D -m0755 "$1" "$ROOT$1"; copy_libs "$1"; }

echo "== compile victoria + victoriactl =="
gcc -O2 -static -o "$HERE/victoria"    "$HERE/victoria.c"
gcc -O2 -static -o "$HERE/victoriactl" "$HERE/victoriactl.c"

echo "== stage initramfs =="
rm -rf "$ROOT"
mkdir -p "$ROOT"/{bin,etc/victoria/sv,proc,sys,dev,run,tmp,usr/lib,usr/bin,usr/sbin,lib64}

install -m0755 "$HERE/victoria"    "$ROOT/init"
install -m0755 "$HERE/victoria"    "$ROOT/bin/victoria"
install -m0755 "$HERE/victoriactl" "$ROOT/bin/victoriactl"

echo "   + eudev (whole staged tree: udevd, udevadm, rules, helpers)"
cp -a "$EUDEV_STAGE"/. "$ROOT"/

echo "   + shell + a few tools"
install -m0755 /usr/bin/bash "$ROOT/bin/bash"; ln -sf bash "$ROOT/bin/sh"
copy_libs /usr/bin/bash
for b in /usr/bin/sleep /usr/bin/ls /usr/bin/wc /usr/bin/head /usr/bin/cat /usr/bin/grep /usr/bin/mkdir; do
    copy_bin "$b"
done
# NSS module, dlopened by glibc for getpwnam - dbus looks up the messagebus
# user this way, and it is NOT in any binary's ldd output.
install -D -m0644 /usr/lib/libnss_files.so.2 "$ROOT/usr/lib/libnss_files.so.2" 2>/dev/null || true

echo "   + libraries for udevd / udevadm"
copy_libs "$ROOT/usr/sbin/udevd"
copy_libs "$ROOT/usr/bin/udevadm"
# eudev provides its OWN libudev - make sure the host's systemd libudev (which
# copy_libs may have pulled in) does not win.
cp -a "$EUDEV_STAGE"/usr/lib/libudev.so* "$ROOT/usr/lib/"
cp -L /lib64/ld-linux-x86-64.so.2 "$ROOT/lib64/"

echo "   + dbus: daemon, client, config, machine-id, messagebus account"
install -D -m0755 /usr/bin/dbus-daemon "$ROOT/usr/bin/dbus-daemon"; copy_libs /usr/bin/dbus-daemon
install -D -m0755 /usr/bin/dbus-send   "$ROOT/usr/bin/dbus-send";   copy_libs /usr/bin/dbus-send
cp -a /usr/share/dbus-1 "$ROOT/usr/share/" 2>/dev/null || true
mkdir -p "$ROOT/etc/dbus-1"; cp -a /etc/dbus-1/. "$ROOT/etc/dbus-1/" 2>/dev/null || true
printf '%s\n' "$(head -c16 /dev/urandom | od -An -tx1 | tr -d ' \n')" > "$ROOT/etc/machine-id"
mkdir -p "$ROOT/var/lib/dbus"; cp "$ROOT/etc/machine-id" "$ROOT/var/lib/dbus/machine-id"
# /etc/passwd and /etc/group are DERIVED from this box so the test matches the
# real root Victoria boots. The old two-line list left out every user a dbus
# policy names (polkitd, systemd-*, ...) and every group a udev rule names
# (dialout, cdrom, ...), so dbus logged "Unknown username X" and udevd logged
# "specified group X unknown" on every boot. Instead: scan the dbus policies and
# udev rules ALREADY staged into the initramfs for the accounts they reference,
# then copy those accounts verbatim from the host (getent). Names the host
# itself lacks (pulse, sgx on this AMD box) are skipped, so the test shows
# exactly the residue a real boot would -- no invented accounts, nothing to drift.
echo "   + /etc/passwd + /etc/group (from the host, matching the staged policies)"
{
    # root is pinned -- it needs a shell that exists in the initramfs (/bin/sh).
    echo 'root:x:0:0:root:/root:/bin/sh'
    { echo messagebus
      grep -rhoE 'user="[^"]+"' "$ROOT/usr/share/dbus-1" "$ROOT/etc/dbus-1" 2>/dev/null \
        | sed -E 's/.*user="([^"]+)".*/\1/' || true
    } | sort -u | while read -r u; do
        [ "$u" = root ] && continue
        getent passwd "$u" || true
    done
} > "$ROOT/etc/passwd"
{
    echo 'root:x:0:'
    { printf '%s\n' tty disk messagebus input render video audio kvm
      grep -rhoE 'GROUP="[^"]+"' "$ROOT/usr/lib/udev/rules.d" "$ROOT/etc/udev/rules.d" 2>/dev/null \
        | sed -E 's/.*GROUP="([^"]+)".*/\1/' || true
    } | sort -u | while read -r g; do
        [ "$g" = root ] && continue
        getent group "$g" || true
    done
} > "$ROOT/etc/group"

echo "   + elogind (from the staged build): daemon, loginctl, lib, login1 dbus policy"
ELOGIND_STAGE="$(ls -d /var/tmp/minerva/elogind-*/.stage 2>/dev/null | head -1)"
if [ -n "$ELOGIND_STAGE" ]; then
    cp -a "$ELOGIND_STAGE"/. "$ROOT"/
    # elogind's binaries reach libelogind / libelogind-shared via RUNPATH into
    # the stage; point ldd at the stage libs so it traverses to their REAL deps
    # (libacl, libcap, liblz4, libmount...) instead of stopping at "not found".
    LLP="$ELOGIND_STAGE/usr/lib:$ELOGIND_STAGE/usr/lib/elogind"
    copy_libs "$ROOT/usr/libexec/elogind"
    copy_libs "$ROOT/usr/bin/loginctl"
    LLP=""
    cp -a "$ELOGIND_STAGE"/usr/lib/libelogind.so* "$ROOT/usr/lib/" 2>/dev/null || true
    cp -a "$ELOGIND_STAGE"/usr/lib/elogind     "$ROOT/usr/lib/" 2>/dev/null || true
fi

echo "   + Victoria service defs (needs-ordered) + the proof"
printf 'command=/usr/sbin/udevd\nrespawn=yes\n' > "$ROOT/etc/victoria/sv/udevd.conf"
printf 'command=mkdir -p /run/dbus && exec /usr/bin/dbus-daemon --system --nofork --address=unix:path=/run/dbus/system_bus_socket\nrespawn=yes\n' > "$ROOT/etc/victoria/sv/dbus.conf"
printf "command=sh -c 'while [ ! -S /run/dbus/system_bus_socket ]; do sleep 0.2; done; export DBUS_SYSTEM_BUS_ADDRESS=unix:path=/run/dbus/system_bus_socket; exec /usr/libexec/elogind'\nneeds=dbus\nrespawn=yes\n" > "$ROOT/etc/victoria/sv/elogind.conf"
cat > "$ROOT/etc/rc.proof" <<'PROOF'
export DBUS_SYSTEM_BUS_ADDRESS=unix:path=/run/dbus/system_bus_socket
echo
echo "[proof] PID 1 is: $(</proc/1/comm)"
echo "[proof] services Victoria is supervising:"
victoriactl status
echo
echo "[proof] eudev: coldplug ..."
udevadm trigger --type=devices --action=add
udevadm settle --timeout=8
echo "[proof] udev managed $(udevadm info --export-db | grep -c '^P:') devices"
echo
echo "[proof] dbus: waiting for the system bus socket ..."
for i in 1 2 3 4 5 6; do [ -S /run/dbus/system_bus_socket ] && { echo "  bus socket up"; break; }; sleep 1; done
dbus-send --system --print-reply --dest=org.freedesktop.DBus /org/freedesktop/DBus org.freedesktop.DBus.ListNames >/dev/null 2>&1 && echo "  bus answers method calls: yes"
echo
echo "[proof] elogind: waiting for it to register login1 on the bus ..."
for i in 1 2 3 4 5 6 7 8 9 10; do
    dbus-send --system --print-reply --dest=org.freedesktop.DBus /org/freedesktop/DBus org.freedesktop.DBus.ListNames 2>/dev/null | grep -q 'org.freedesktop.login1' && { echo "  org.freedesktop.login1 is registered by elogind"; break; }
    sleep 1
done
echo "[proof] loginctl talking to elogind:"
loginctl list-seats 2>&1 | head -4
echo "[proof] DONE - Victoria: udev + dbus + elogind, needs-ordered, all under PID 1."
PROOF

echo "== pack =="
( cd "$ROOT" && find . -print0 | cpio --null --quiet -o -H newc ) | gzip -9 > "$CPIO"
ls -la "$CPIO"

echo "== boot (90s cap) =="
: > "$LOG"
set +e
timeout -k 5 90 qemu-system-x86_64 \
    -enable-kvm -cpu host -m 1024 \
    -kernel "$KERNEL" -initrd "$CPIO" \
    -append "console=ttyS0 panic=-1 loglevel=4 rdinit=/init" \
    -nographic -no-reboot < /dev/null 2>&1 | tee "$LOG"
echo "== qemu exit: $? =="