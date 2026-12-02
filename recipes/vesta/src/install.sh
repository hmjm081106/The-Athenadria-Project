#!/bin/bash
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
# Install Vesta and its helpers on Athenadria, from this build tree.
#
# What it changes (everything it replaces is saved first, and it writes
# an undo script beside the saved copies):
#   /usr/local/sbin      vesta, vesta-dev, vesta-net, vesta-time,
#                        vesta-tmpfiles, vesta-power, vesta-initramfs
#   /usr/local/lib/vesta vesta-early, libudev.so.1, libsystemd.so.0
#                        (/usr/lib/libudev.so.1 and libsystemd.so.0 point
#                        at them: every program uses Athenadria's)
#   /etc/vesta           vesta.conf, net.conf, time.conf, devices.conf,
#                        power.conf, sleep.d/athenadria-lock
#   the dbus helper      /usr/libexec/dbus-daemon-launch-helper gets the
#                        owner D-Bus asks for (root:messagebus, 4750), so
#                        the system bus can start services without systemd
#   the power menu       Suspend, Reboot and Shut down work under both
#                        inits; sudoers lets the wheel group run Vesta's
#                        commands as it already runs systemctl's
#
# What it does NOT touch: /boot, the ESP, GRUB, systemd itself, and
# /usr/lib's libraries on disk. A normal boot is still systemd's; Vesta
# runs only on a boot with init=/usr/local/sbin/vesta.
#
# Usage (as root, on Athenadria): ./install.sh
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
[ "$(id -u)" = 0 ] || { echo "install.sh: run it as root"; exit 1; }
for b in vesta vesta-dev vesta-net vesta-time vesta-tmpfiles vesta-power vesta-early libudev.so.1 libsystemd.so.0; do
  [ -f "$here/bin/$b" ] || { echo "install.sh: no bin/$b (build first)"; exit 1; }
done

stamp="$(date +%s)"
save="/root/vesta-install-backup-$stamp"
mkdir -p "$save"
undo="$save/undo.sh"
printf '#!/bin/bash\n# Puts back what install.sh replaced on %s (epoch seconds).\nset -e\n' "$stamp" > "$undo"
chmod 700 "$undo"

# keep PATH: save what is there now, and teach undo to put it back
keep() {
  local f="$1"
  if [ -e "$f" ] || [ -L "$f" ]; then
    mkdir -p "$save$(dirname "$f")"
    cp -a "$f" "$save$f"
    echo "cp -a '$save$f' '$f'" >> "$undo"
  else
    echo "rm -f '$f'" >> "$undo"
  fi
}
# put SOURCE DEST MODE: a new file beside, then renamed over (a program
# that is running keeps its old copy; no "text file busy")
put() {
  keep "$2"
  install -D -m "$3" "$1" "$2.vesta-new"
  mv -f "$2.vesta-new" "$2"
}

echo "programs"
for b in vesta vesta-dev vesta-net vesta-time vesta-tmpfiles vesta-power; do
  put "$here/bin/$b" "/usr/local/sbin/$b" 755
done
put "$here/vesta-initramfs" /usr/local/sbin/vesta-initramfs 755
put "$here/bin/vesta-early" /usr/local/lib/vesta/vesta-early 755
mkdir -p /usr/local/lib/vesta/bin
for c in poweroff reboot halt; do
  [ -L "/usr/local/lib/vesta/bin/$c" ] || { keep "/usr/local/lib/vesta/bin/$c"; ln -sf ../../../sbin/vesta "/usr/local/lib/vesta/bin/$c"; }
done

echo "libraries"
put "$here/bin/libudev.so.1" /usr/local/lib/vesta/libudev.so.1 755
put "$here/bin/libsystemd.so.0" /usr/local/lib/vesta/libsystemd.so.0 755
# (/usr/lib/libudev.so.1 and /usr/lib/libsystemd.so.0 point at these)
for l in libudev.so.1 libsystemd.so.0; do
  if [ "$(readlink /usr/lib/$l)" != "/usr/local/lib/vesta/$l" ]; then
    keep "/usr/lib/$l"
    ln -sfn "/usr/local/lib/vesta/$l" "/usr/lib/$l.vesta-new"
    mv -T "/usr/lib/$l.vesta-new" "/usr/lib/$l"
  fi
done

echo "configuration"
for c in vesta.conf net.conf time.conf devices.conf power.conf; do
  put "$here/$c" "/etc/vesta/$c" 644
done
put "$here/sleep.d/athenadria-lock" /etc/vesta/sleep.d/athenadria-lock 755

echo "the dbus helper"
helper=/usr/libexec/dbus-daemon-launch-helper
if [ -f "$helper" ]; then
  echo "chown $(stat -c %u:%g "$helper") '$helper'; chmod $(stat -c %a "$helper") '$helper'" >> "$undo"
  chown root:messagebus "$helper"
  chmod 4750 "$helper"
fi

echo "sudoers"
sud=/etc/sudoers.d/wheel
if ! grep -q '/usr/local/lib/vesta/bin/poweroff' "$sud"; then
  keep "$sud"
  tmp="$(mktemp)"
  sed 's|^\(Cmnd_Alias ATHENADRIA_POWER = \)|\1/usr/local/lib/vesta/bin/poweroff, \\\n                              /usr/local/lib/vesta/bin/reboot, \\\n                              /usr/local/sbin/vesta-power suspend, \\\n                              |' "$sud" > "$tmp"
  if visudo -c -q -f "$tmp"; then
    install -m 440 -o root -g root "$tmp" "$sud"; rm -f "$tmp"
  else
    rm -f "$tmp"; echo "install.sh: the new sudoers would not parse; left it as it was" >&2; exit 1
  fi
fi

echo "the power menu"
menu=/home/athenadriauser/.config/polybar/scripts/powermenu.sh
if [ -f "$menu" ] && grep -q 'sudo -n systemctl' "$menu"; then
  keep "$menu"
  python3 - "$menu" <<'PY'
import sys
p = sys.argv[1]; s = open(p).read()
helper = '''# Suspend, reboot, power off: through whichever init is running (Vesta's own
# commands under Vesta, systemctl under systemd).
power() {
    if [ "$(cat /proc/1/comm 2>/dev/null)" = vesta ]; then
        case "$1" in
            suspend) sudo -n /usr/local/sbin/vesta-power suspend ;;
            *)       sudo -n "/usr/local/lib/vesta/bin/$1" ;;
        esac
    else
        sudo -n systemctl "$1"
    fi
}

# Build the top-level menu'''
s = s.replace("# Build the top-level menu", helper, 1)
for w in ("suspend", "reboot", "poweroff"):
    s = s.replace("sudo -n systemctl " + w, "power " + w)
open(p, "w").write(s)
PY
  chown athenadriauser:athenadriauser "$menu"
fi

echo
echo "installed. What was there before, and undo.sh to put it back: $save"
echo "To start under Vesta once: at the GRUB menu press e, add"
echo "    init=/usr/local/sbin/vesta"
echo "to the end of the line that starts with 'linux', then press Ctrl-x."
