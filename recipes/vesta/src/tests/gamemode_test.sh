#!/bin/bash
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
# The real gamemoded on Athenadria's libsystemd (bin/libsystemd.so.0) and
# on systemd's, on a private session bus, as athenadriauser; a game (a
# sleep) is registered, looked at and unregistered with dbus-send, and
# everything said is compared. Its config keeps the CPU governor as it is
# (desired = default = the running one) and changes nothing else: no
# renice, no I/O priority, no screensaver inhibit.
# Usage (as root, on Athenadria): tests/gamemode_test.sh
set -u
here="$(cd "$(dirname "$0")/.." && pwd)"
user=athenadriauser
work="$(mktemp -d)"; chmod 755 "$work"
trap 'pkill -u $user -f "sleep 4242" 2>/dev/null; kill $(cat "$work/bus.pid" 2>/dev/null) 2>/dev/null; rm -rf "$work"' EXIT
mkdir -p "$work/own" "$work/cfg"
cp "$here/bin/libsystemd.so.0" "$work/own/"
gov="$(cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor)"
cat > "$work/cfg/gamemode.ini" <<INI
[general]
desiredgov=$gov
defaultgov=$gov
renice=0
ioprio=off
inhibit_screensaver=0
softrealtime=off
disable_splitlock=0
INI
chown -R $user "$work"
as() { runuser -u $user -- env XDG_CONFIG_HOME="$work/cfg" DBUS_SESSION_BUS_ADDRESS="$addr" "$@"; }

runuser -u $user -- dbus-daemon --session --fork --print-address=3 --print-pid=4 3>"$work/bus.addr" 4>"$work/bus.pid" || exit 1
addr="$(head -1 "$work/bus.addr")"
G=/com/feralinteractive/GameMode
ask() { as dbus-send --session --print-reply --dest=com.feralinteractive.GameMode "$@" 2>&1 |
        sed -E "s/^method return time=[0-9.]+ sender=[^ ]+ -> destination=[^ ]+ serial=[0-9]+ reply_serial=[0-9]+/method return/; s/\\b$game\\b/GAME/g; s/\\b$$\\b/ME/g"; }
names() { grep -o -E '(interface|method|property|signal|node) name="[^"]*"' | sed -E "s/\\b$game\\b/GAME/g" | sort | uniq -c; }

run() {   # run NAME LIBRARY-DIR
  local n="$1" lib="$2"
  as sleep 4242 & sleep 0.3
  game="$(pgrep -u $user -f 'sleep 4242' | head -1)"
  as dbus-monitor --session "type='signal',sender='com.feralinteractive.GameMode'" > "$work/$n.monitor" 2>&1 &
  local mon=$!
  as env LD_LIBRARY_PATH="$lib" gamemoded > "$work/$n.log" 2>&1 &
  local gm=$!
  for i in $(seq 50); do
    as dbus-send --session --print-reply --dest=org.freedesktop.DBus /org/freedesktop/DBus org.freedesktop.DBus.NameHasOwner string:com.feralinteractive.GameMode 2>/dev/null | grep -q 'boolean true' && break
    sleep 0.1
  done
  {
    echo "== QueryStatus before"; ask $G com.feralinteractive.GameMode.QueryStatus int32:$game
    echo "== RegisterGame"; ask $G com.feralinteractive.GameMode.RegisterGame int32:$game
    echo "== QueryStatus after"; ask $G com.feralinteractive.GameMode.QueryStatus int32:$game
    echo "== RegisterGame again"; ask $G com.feralinteractive.GameMode.RegisterGame int32:$game
    echo "== ClientCount"; ask $G org.freedesktop.DBus.Properties.Get string:com.feralinteractive.GameMode string:ClientCount
    echo "== GetAll"; ask $G org.freedesktop.DBus.Properties.GetAll string:com.feralinteractive.GameMode
    echo "== ListGames"; ask $G com.feralinteractive.GameMode.ListGames
    echo "== the game's object"; ask $G/Games/$game org.freedesktop.DBus.Properties.GetAll string:com.feralinteractive.GameMode.Game | grep -v -E 'uint64 [0-9]+'
    echo "== no such game"; ask $G/Games/1 org.freedesktop.DBus.Properties.Get string:com.feralinteractive.GameMode.Game string:ProcessId
    echo "== Introspect GameMode"; ask $G org.freedesktop.DBus.Introspectable.Introspect | names
    echo "== Introspect Games"; ask $G/Games org.freedesktop.DBus.Introspectable.Introspect | names
    echo "== QueryStatusByPID"; ask $G com.feralinteractive.GameMode.QueryStatusByPID int32:$$ int32:$game
    echo "== RefreshConfig"; ask $G com.feralinteractive.GameMode.RefreshConfig
    echo "== wrong arguments"; ask $G com.feralinteractive.GameMode.RegisterGame string:x
    echo "== UnregisterGame"; ask $G com.feralinteractive.GameMode.UnregisterGame int32:$game
    echo "== UnregisterGame again"; ask $G com.feralinteractive.GameMode.UnregisterGame int32:$game
    echo "== ClientCount after"; ask $G org.freedesktop.DBus.Properties.Get string:com.feralinteractive.GameMode string:ClientCount
    echo "== the governor is still"; cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor
  } > "$work/$n.probes"
  # which libsystemd the gamemoded that answered had loaded
  local pid; pid="$(pgrep -u $user -x gamemoded | head -1)"
  echo "  $n: gamemoded $(grep -m1 -o '/[^ ]*libsystemd[^ ]*' /proc/$pid/maps 2>/dev/null || echo '(not running!)')"
  pkill -u $user -x gamemoded
  for i in $(seq 50); do pgrep -u $user -x gamemoded >/dev/null || break; sleep 0.1; done
  wait $gm 2>/dev/null
  pkill -u $user -f 'sleep 4242'
  sleep 0.3; kill $mon 2>/dev/null; wait $mon 2>/dev/null
  sed -E -n '/^signal/,$p' "$work/$n.monitor" | sed -E "s/ time=[0-9.]+//; s/ sender=[^ ]+//; s/ serial=[0-9]+//; s/:1\\.[0-9]+/:1.N/g; s/\\b$game\\b/GAME/g" > "$work/$n.signals"
}

run systemd ""
run own "$work/own"
pass=0; fail=0
for part in probes signals; do
  if diff -u "$work/systemd.$part" "$work/own.$part" > "$work/$part.diff"; then
    pass=$((pass+1)); echo "same: $part ($(wc -l < "$work/own.$part") lines)"
  else
    fail=$((fail+1)); echo "DIFFERENT: $part"; cat "$work/$part.diff"
  fi
done
if grep -q 'libsystemd.so.0' /proc/$$/maps 2>/dev/null; then :; fi
cp "$work"/own.* "$work"/systemd.* /tmp/ 2>/dev/null
echo " $pass same, $fail different (outputs in /tmp/{own,systemd}.{probes,signals,log})"
[ $fail -eq 0 ]
