#!/bin/bash
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
# Compare what vesta-dev works out (--describe: nothing is changed) with
# what udev recorded in /run/udev/data, device by device, for the
# properties and links programs use. Run as root on a machine where udevd
# is running (blkid needs to read the disks). Usage: compare_udev.sh VESTA-DEV
set -u
bin="$(realpath "${1:?usage: compare_udev.sh VESTA-DEV}")"
keys='^(ID_INPUT[A-Z_]*|ID_PATH|ID_PATH_TAG|ID_BUS|ID_SERIAL|ID_VENDOR|ID_MODEL|ID_VENDOR_ID|ID_MODEL_ID|ID_USB_INTERFACE_NUM|ID_USB_INTERFACES|ALSA_CARD_NUMBER|ID_FS_UUID|ID_FS_TYPE|ID_FS_LABEL|ID_PART_ENTRY_UUID|ID_NET_NAME_ONBOARD|ID_NET_NAME_PATH|ID_NET_DRIVER|ID_V4L_CAPABILITIES|DM_NAME|DM_VG_NAME|DM_LV_NAME)='
links='^(disk/by-(uuid|label|partuuid)/|mapper/|input/by-(id|path)/|snd/by-path|dri/by-path|v4l/|[a-z]+/[a-z]+$)'
tags='^TAG (seat|uaccess|master-of-seat|power-switch)$'
same=0; differ=0; checked=0
for f in /run/udev/data/*; do
  id=$(basename "$f")
  case "$id" in
    c*|b*) t=char; [ "${id:0:1}" = b ] && t=block; p=$(realpath "/sys/dev/$t/${id:1}" 2>/dev/null) ;;
    n*) p=""; for d in /sys/class/net/*; do [ "$(cat $d/ifindex)" = "${id:1}" ] && p=$(realpath $d); done ;;
    +*) s=${id#+}; sub=${s%%:*}; name=${s#*:}; p=$(realpath "/sys/bus/$sub/devices/$name" 2>/dev/null || realpath "/sys/class/$sub/$name" 2>/dev/null) ;;
  esac
  [ -n "$p" ] && [ -d "$p" ] || continue
  sub=$(basename "$(readlink "$p/subsystem")")
  case "$sub" in input|sound|drm|video4linux|block|net) ;; *) continue ;; esac
  checked=$((checked+1))
  want=$( { sed -n 's/^E://p' "$f" | grep -E "$keys"; sed -n 's/^S:/LINK /p' "$f" | grep -E "LINK $links" | grep -v 'usbv2\|by-path/.*-part/'; sed -n 's/^G:/TAG /p' "$f" | grep -E "$tags"; } | sort)
  got=$("$bin" --describe "$p" 2>&1 | { sed -n 's/^E://p' | grep -E "$keys"; } ; "$bin" --describe "$p" 2>&1 | sed -n 's/^S:/LINK /p' | grep -E "LINK $links"; "$bin" --describe "$p" 2>&1 | sed -n 's/^G:/TAG /p' | grep -E "$tags")
  got=$(echo "$got" | grep . | sort)
  # names a device already has, and properties udev only adds after a
  # "change" (SOUND_INITIALIZED), are compared elsewhere
  if [ "$want" = "$got" ]; then same=$((same+1)); else
    differ=$((differ+1)); echo "== $id ($p)"; diff <(echo "$want") <(echo "$got") | sed 's/^</  udev     /; s/^>/  vesta-dev/' | grep -v '^---\|^[0-9]'
  fi
done
echo; echo " $checked devices compared: $same the same, $differ different"
