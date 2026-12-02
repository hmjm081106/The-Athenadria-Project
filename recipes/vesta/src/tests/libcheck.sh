#!/bin/sh
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
# Inside the virtual machine: do programs get Athenadria's libudev and
# libsystemd (bind-mounted over systemd's by vesta.conf's "libraries")?
own=/usr/local/lib/vesta
for l in libudev.so.1 libsystemd.so.0; do
  if cmp -s /usr/lib/$l $own/$l; then echo "OWN-LIB $l"; fi
done
# Every library file any process has mapped under those names, by inode:
# ours are fine, any other one is systemd's.
ours="$(stat -L -c %i $own/libudev.so.1 $own/libsystemd.so.0 | paste -sd'|')"
n=$(grep -h -e 'libsystemd\.so\.0' -e 'libudev\.so\.1' /proc/[0-9]*/maps 2>/dev/null |
    awk '{print $5}' | sort -u | grep -v -x -E "$ours" | wc -l)
echo "SYSTEMD-INODES $n"
for p in Xorg dbus-daemon pulseaudio NetworkManager polkitd; do
  i=$(grep -h -m1 -e 'libsystemd\.so\.0' /proc/$(pidof -s $p)/maps 2>/dev/null | awk '{print $5}')
  echo "$i" | grep -q -x -E "$ours" && echo "OWN-LIBSYSTEMD-OF $p"
done
for p in Xorg pulseaudio NetworkManager; do
  i=$(grep -h -m1 -e 'libudev\.so\.1' /proc/$(pidof -s $p)/maps 2>/dev/null | awk '{print $5}')
  echo "$i" | grep -q -x -E "$ours" && echo "OWN-LIBUDEV-OF $p"
done
