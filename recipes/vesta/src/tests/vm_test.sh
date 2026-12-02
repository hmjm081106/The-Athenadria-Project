#!/bin/bash
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
# Boot THIS machine's own kernel and root file system in QEMU with Vesta as
# process 1, without writing to the real disk: the root volume is opened
# through a throwaway overlay (snapshot=on) and read uncached (cache=none,
# so blocks btrfs wrote since are never read stale). Needs root (it reads
# the raw volume).
#
# It boots twice. The first time, after 50 s, the virtual machine prints
# what is running, and then the test presses its power button: vesta-power
# should switch it off. The second time the test presses the sleep key:
# vesta-power should lock the screen, run the sleep hooks, suspend, and
# carry on when the test wakes it. (Not both in one boot: after a virtual
# machine has slept, QEMU's power button and power-off stop working - even
# the kernel's own power-off fails there - so that boot is ended by QEMU.)
#
# Usage: tests/vm_test.sh VESTA-BINARY CONF [ROOT-DEVICE] [KERNEL]
#        ONLY=power or ONLY=sleep runs just that boot;
#        INITRD=IMAGE boots through that initramfs;
#        LIBUDEV=FILE runs everything on that libudev.so.1, LIBSYSTEMD=FILE
#        on that libsystemd.so.0.
set -u
vesta="$(realpath "${1:?usage: vm_test.sh VESTA-BINARY CONF [ROOT-DEVICE] [KERNEL]}")"
conf="$(realpath "${2:?usage: vm_test.sh VESTA-BINARY CONF [ROOT-DEVICE] [KERNEL]}")"
root="${3:-$(findmnt -n -o SOURCE / | sed 's/\[.*//')}"
kernel="${4:-/boot$(sed -n 's/.*BOOT_IMAGE=\([^ ]*\).*/\1/p' /proc/cmdline)}"
subvol="$(findmnt -n -o OPTIONS / | tr ',' '\n' | sed -n 's/^subvol=\/\{0,1\}//p')"
[ "$(id -u)" = 0 ] || { echo "vm_test.sh needs root (it reads $root)"; exit 1; }

# The test copy lives on the real root (so the virtual machine sees it):
# /root/vesta-test, which nothing else uses.
dir=/root/vesta-test
mkdir -p "$dir/bin"
cp "$vesta" "$dir/bin/vesta"; chmod 755 "$dir/bin/vesta"
ln -sf vesta "$dir/bin/poweroff"
# Vesta's helpers, from beside the binary, and their configuration from
# beside CONF (/usr/local/sbin/vesta-net in CONF becomes the test copy).
for h in vesta-net vesta-time vesta-dev vesta-tmpfiles vesta-power; do
  [ -x "$(dirname "$vesta")/$h" ] && cp "$(dirname "$vesta")/$h" "$dir/bin/$h"
done
for c in net.conf devices.conf sleep.d/athenadria-lock; do
  [ -f "$(dirname "$conf")/$c" ] && cp "$(dirname "$conf")/$c" "$dir/$(basename $c)"
done
# LIBUDEV=FILE: inside the virtual machine (its writes go to the throwaway
# overlay, never the disk) /usr/lib/libudev.so.1 becomes FILE before
# anything starts, so every program uses it. (A copy in /usr/lib, not a
# link to $dir: /root is closed to the programs that don't run as root.)
# LIBSYSTEMD=FILE the same for /usr/lib/libsystemd.so.0.
rm -rf "$dir/lib"; mkdir -p "$dir/lib"
swap=""
if [ -n "${LIBUDEV:-}" ]; then
  cp "$LIBUDEV" "$dir/lib/libudev.so.1"
  swap="cp $dir/lib/libudev.so.1 /usr/lib/libudev.so.1.aegis; ln -sf libudev.so.1.aegis /usr/lib/libudev.so.1; "
fi
if [ -n "${LIBSYSTEMD:-}" ]; then
  cp "$LIBSYSTEMD" "$dir/lib/libsystemd.so.0"
  swap="$swap""cp $dir/lib/libsystemd.so.0 /usr/lib/libsystemd.so.0.aegis; ln -sf libsystemd.so.0.aegis /usr/lib/libsystemd.so.0; "
fi

# A sleep hook that only says it ran, and how.
cp "$(dirname "$0")/libcheck.sh" "$dir/libcheck.sh"
printf '#!/bin/sh\necho "TESTHOOK $1 $2 $SYSTEMD_SLEEP_ACTION"\n' > "$dir/zz-test"; chmod 755 "$dir/zz-test"

# What the virtual machine shows of itself, 50 s after start-up.
show="echo SELFTEST-BEGIN; bash -c 'cat <(echo DEV-FD-WORKS)'; sh $dir/libcheck.sh; modprobe zram num_devices=0; z=\$(timeout 20 zramctl --find --size 16M 2>&1); echo ZRAM-FIND \$z rc=\$?; [ -b \"\$z\" ] && zramctl --reset \$z; ps -eo user,args; echo SELFTEST-PS-END; for p in Xorg pulseaudio NetworkManager; do grep -m1 -h libudev /proc/\$(pidof -s \$p)/maps | sed \"s|.* |LIBUDEV-OF-\$p |\"; done; for p in Xorg dbus-daemon pulseaudio NetworkManager polkitd; do grep -m1 -h libsystemd /proc/\$(pidof -s \$p)/maps | sed \"s|.* |LIBSYSTEMD-OF-\$p |\"; done; echo SYSTEMD-MAPPED \$(grep -l -e 'libsystemd.so.0.[0-9]' -e 'libudev.so.1.[0-9]' /proc/[0-9]*/maps 2>/dev/null | wc -l); ip -o link; ls /dev/disk/by-uuid /dev/mapper; echo CARD0; cat /run/udev/data/+sound:card0; ls -l /dev/input/ /dev/dri/ /dev/snd/; grep -h 'config/udev: Adding input device' /var/log/Xorg.1.log; cat /var/log/vesta/dev.log /var/log/vesta/tmpfiles.log; su athenadriauser -s /bin/sh -c 'XDG_RUNTIME_DIR=/run/user/1001 pactl list short sinks' | sed 's/^/SINK /'"
# The sleep boot: the hooks in place, then wait (90 s at most) for
# vesta-power to have slept, woken and run the hooks again.
sleepy="mkdir -p /etc/vesta/sleep.d; cp $dir/athenadria-lock $dir/zz-test /etc/vesta/sleep.d/; $dir/bin/vesta-power --list; echo SLEEP-KEY-NOW; i=0; until grep -q 'TESTHOOK post' /var/log/vesta/power.log || [ \$i -ge 180 ]; do sleep 0.5; i=\$((i+1)); done; pgrep -u athenadriauser -x i3lock >/dev/null && echo LOCKED-AFTER-WAKE"

make_conf() {   # make_conf MODE
  { sed -e "s|/usr/local/sbin/vesta-net|$dir/bin/vesta-net $dir/net.conf|" \
        -e "s|/usr/local/sbin/vesta-time|$dir/bin/vesta-time|" \
        -e "s|/usr/local/sbin/vesta-tmpfiles|$dir/bin/vesta-tmpfiles|" \
        -e "s|/usr/local/sbin/vesta-power|$dir/bin/vesta-power|" \
        -e "s|/usr/local/sbin/vesta-dev --settle|$dir/bin/vesta-dev --settle|" \
        -e "s|/usr/local/sbin/vesta-dev\$|$dir/bin/vesta-dev $dir/devices.conf|" "$conf" |
      if [ -n "$swap" ]; then
        # (the files given win over the installed ones: no bind mount)
        sed "/^once libraries /d" | sed "0,/^once /s||once libraries $swap\\nonce |"
      else cat; fi; echo
    if [ "$1" = power ]; then
      echo "start selftest sleep 50; { $show; echo SELFTEST-END; tail -n +1 -f /var/log/vesta/power.log & sleep 60; } > /dev/ttyS0 2>&1; exec $dir/bin/poweroff"
    else
      echo "start selftest sleep 50; { $sleepy; cat /var/log/vesta/power.log; echo SELFTEST-END; } > /dev/ttyS0 2>&1; exec sleep 600"
    fi
  } > "$dir/vesta.conf"
  sync
}

# INITRD=IMAGE: start through that initramfs (vesta-initramfs), which
# must find the root by its UUID, as on the real machine.
initrd=""; rootarg=/dev/vda
if [ -n "${INITRD:-}" ]; then
  initrd="-initrd $(realpath "$INITRD")"
  rootarg="UUID=$(blkid -o value -s UUID "$root")"
fi

work="$(mktemp -d)"; trap 'rm -rf "$work"' EXIT
pass=0; fail=0
ok()  { pass=$((pass+1)); }
bad() { fail=$((fail+1)); echo "FAIL  $*"; }
has() { if grep -a -q -E -- "$1" "$work/log"; then ok; else bad "$2"; fi; }
hasnt() { if grep -a -q -E -- "$1" "$work/log"; then bad "$2"; else ok; fi; }

boot() {   # boot MODE: sets rc, took; the console in $work/log
  make_conf "$1"
  rm -f "$work/raw" "$work/mon"
  local start; start=$(date +%s)
  # (QEMU's USB keyboard has no sleep key: the sleep boot uses the PS/2 one)
  local kbd="-usb -device usb-kbd"; [ "$1" = sleep ] && kbd=""
  timeout 240 qemu-system-x86_64 -enable-kvm -machine q35 -global ICH9-LPC.disable_s3=0 -cpu host -smp 2 -m 2048 \
    -kernel "$kernel" \
    $initrd -append "root=$rootarg ${subvol:+rootflags=subvol=$subvol} rw console=ttyS0 init=$dir/bin/vesta -- $dir/vesta.conf" \
    -drive file="$root",format=raw,if=virtio,snapshot=on,cache=none \
    -netdev hubport,id=n0,hubid=0 -device virtio-net-pci,netdev=n0 \
    -audiodev none,id=a0 -device intel-hda -device hda-duplex,audiodev=a0 \
    $kbd \
    -display none -serial file:"$work/raw" -monitor unix:"$work/mon",server,nowait < /dev/null > "$work/qemu" 2>&1 &
  local qemu=$!
  # The power boot: halfway through, plug a USB mouse in (Xorg should hear
  # of it); when the self-test is done, press the power button. The sleep
  # boot: press the sleep key, wake the machine once it is asleep, and end
  # it when the self-test is done.
  python3 - "$work/mon" "$work/raw" "$1" <<'PY' &
import socket, sys, time
mon, raw, mode = sys.argv[1], sys.argv[2], sys.argv[3]
def say(cmd):
    try:
        s = socket.socket(socket.AF_UNIX); s.connect(mon); s.settimeout(2)
        time.sleep(0.3); s.sendall(cmd.encode() + b"\n"); time.sleep(0.7)
        out = s.recv(65536).decode(errors="replace"); s.close(); return out
    except Exception: return ""
def seen(word):
    try: return word in open(raw, errors="replace").read()
    except Exception: return False
def wait_for(word, limit):
    end = time.time() + limit
    while time.time() < end:
        if seen(word): return True
        time.sleep(0.5)
    return False
if mode == "power":
    time.sleep(38)
    say("device_add usb-mouse,id=hotmouse")
    if wait_for("SELFTEST-END", 120):
        time.sleep(8)
        say("system_powerdown")
else:
    if wait_for("SLEEP-KEY-NOW", 150):
        time.sleep(2)
        say("sendkey sleep")
        end = time.time() + 60
        while time.time() < end and "suspended" not in say("info status"):
            time.sleep(1)
        time.sleep(3)
        say("system_wakeup")
    wait_for("SELFTEST-END", 120)
    time.sleep(2)
    say("quit")
PY
  wait $qemu
  rc=$?
  took=$(( $(date +%s) - start ))
  tr -d '\r' < "$work/raw" | sed 's/\x1b\[[0-9;?]*[A-Za-z]//g' > "$work/log"
  cp "$work/log" "/tmp/vesta-vm-test-$1.log"
}

echo "Vesta virtual machine test: $vesta, $conf"
echo "  kernel $kernel, root $root${subvol:+ (subvol $subvol)}"

if [ "${ONLY:-power}" = power ]; then
echo "  boot 1: the system, then the power button"
boot power
if [ $rc -eq 0 ]; then ok; else bad "the virtual machine did not power itself off (qemu $rc after ${took}s)"; fi
has "vesta: Vesta [0-9.]+, Athenadria's init" "Vesta started as process 1"
if [ -n "${LIBSYSTEMD:-}" ]; then
  for p in Xorg dbus-daemon pulseaudio NetworkManager polkitd; do
    has "^LIBSYSTEMD-OF-$p /usr/lib/libsystemd.so.0.aegis" "$p uses Athenadria's libsystemd"
  done
fi
if [ -n "${LIBSYSTEMD:-}" ] && [ -n "${LIBUDEV:-}" ]; then
  has "^SYSTEMD-MAPPED 0$" "no process has systemd's libsystemd or libudev loaded"
fi
if [ -n "${LIBUDEV:-}" ]; then
  has "^LIBUDEV-OF-Xorg /usr/lib/libudev.so.1.aegis" "Xorg uses Athenadria's libudev"
  has "^LIBUDEV-OF-pulseaudio /usr/lib/libudev.so.1.aegis" "PulseAudio uses Athenadria's libudev"
  has "^LIBUDEV-OF-NetworkManager /usr/lib/libudev.so.1.aegis" "NetworkManager uses Athenadria's libudev"
fi
# The installed way (vesta.conf's "libraries" line, a bind mount)
if grep -q "^once libraries .*mount --bind" "$conf" && [ -f /usr/local/lib/vesta/libsystemd.so.0 ] && [ -z "${LIBUDEV:-}${LIBSYSTEMD:-}" ]; then
  has "^OWN-LIB libudev.so.1" "/usr/lib/libudev.so.1 is Athenadria's while Vesta runs"
  has "^OWN-LIB libsystemd.so.0" "/usr/lib/libsystemd.so.0 is Athenadria's while Vesta runs"
  for p in Xorg dbus-daemon pulseaudio NetworkManager polkitd; do
    has "^OWN-LIBSYSTEMD-OF $p" "$p uses Athenadria's libsystemd"
  done
  for p in Xorg pulseaudio NetworkManager; do
    has "^OWN-LIBUDEV-OF $p" "$p uses Athenadria's libudev"
  done
  has "^SYSTEMD-INODES 0$" "no process has systemd's libsystemd or libudev loaded"
fi
if [ -n "$initrd" ]; then
  has "vesta-early: handing over to $dir/bin/vesta" "the initramfs (vesta-early) found the root and handed over"
  hasnt "vesta: cannot mount" "Vesta took the initramfs's mounts as they were"
fi
has "vesta: the system is up" "every line of the configuration was done"
has "^DEV-FD-WORKS" "/dev/fd works (bash's <(...))"
has "^ZRAM-FIND /dev/zram[0-9]+ rc=0" "zramctl made a zram device and saw it set up (sd-device monitor, sd-event)"
has "vesta: started (udevd|dev)$" "the device manager started"
has "^ *message\+? +dbus-daemon --system" "dbus runs, as messagebus"
has "vesta-test/bin/vesta-net" "vesta-net runs (in place of networkd and resolved)"
has "vesta-test/bin/vesta-time" "vesta-time runs (in place of timesyncd)"
has "vesta-test/bin/vesta-power" "vesta-power runs (in place of logind)"
hasnt "systemd-(networkd|resolved|timesyncd|journald|logind)" "none of systemd's network, clock, log or login programs run"
has "^root +sshd" "sshd runs"
has "Xorg :1" "the desktop's Xorg runs"
has "^athenad\+? +i3$" "i3 runs, as athenadriauser"
has "vesta-power: watching /dev/input/event[0-9]+ \\(Power Button\\): power" "vesta-power watches the power button"
has "vesta-power: power key: poweroff" "the power button asked for the power to go off"
has "vesta: the system is going down for power off" "poweroff reached process 1"
hasnt "cannot make / read-only" "/ made read-only before the power went"
has "vesta: goodbye" "Vesta finished shutting down"
hasnt "Kernel panic" "no kernel panic"
hasnt "^root +[^ ]*(systemd-tmpfiles|udevadm)" "no systemd helper is run"
has "vesta: running tmpfiles" "tmpfiles ran"
hasnt "vesta: (tmpfiles|devices|settle) ended with" "tmpfiles, the static nodes and the device settling all succeeded"
if grep -q "vesta-dev" "$work/log"; then
  hasnt "^root +/usr/lib/systemd/systemd-udevd" "systemd-udevd is not running"
  has "vesta-test/bin/vesta-dev" "vesta-dev runs (in place of udevd)"
  has "vesta-dev: devices set up in" "the devices settled"
  has ": enp0s[0-9]+:" "the network card got its udev-style name (enp0sN)"
  has "^E:SOUND_INITIALIZED=1" "the sound card is marked ready for PipeWire"
  has "root +audio .* controlC0" "sound nodes belong to the audio group"
  has "root +input .* event[0-9]" "input nodes belong to the input group"
  has "root +video .* card[0-9]" "graphics nodes belong to the video group"
  has "^athenad\\+? +pulseaudio" "PulseAudio runs"
  has "^SINK.*alsa_output\\.pci-0000_00_" "PulseAudio found the sound card (through the udev database)"
  has "Adding input device QEMU QEMU USB Keyboard" "Xorg found the USB keyboard through the udev database"
  has "Adding input device QEMU QEMU USB Mouse" "Xorg heard the hot-plugged USB mouse (udev's monitor message)"
fi
fi

if [ "${ONLY:-sleep}" = sleep ]; then
echo "  boot 2: the sleep key, suspend and waking"
boot sleep
has "sleep hook: /etc/vesta/sleep.d/athenadria-lock" "the Vesta lock hook hides systemd's"
has "vesta-power: sleep key: suspend" "the sleep key asked to suspend"
has "TESTHOOK pre suspend suspend" "the sleep hooks ran before suspending"
has "athenadria-lock: locked after" "the screen was locked before suspending"
has "PM: suspend entry" "the kernel suspended"
has "vesta-power: awake again" "the machine woke up and vesta-power carried on"
has "TESTHOOK post suspend suspend" "the sleep hooks ran after waking"
has "athenadria-lock: resumed with the screen still locked" "the lock hook saw the screen still locked"
has "^LOCKED-AFTER-WAKE" "the screen was still locked after waking"
hasnt "vesta-power: (cannot|the kernel would not)" "vesta-power had no trouble"
fi

echo
echo " $pass checks passed, $fail failed (logs: /tmp/vesta-vm-test-*.log)"
[ $fail -eq 0 ] && echo "ALL PASSED"
[ $fail -eq 0 ]
