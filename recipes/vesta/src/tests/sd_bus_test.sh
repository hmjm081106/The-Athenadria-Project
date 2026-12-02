#!/bin/bash
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
# sd-bus: tests/sd_bus_test.c as a server and a client, with dbus-send and
# dbus-monitor looking on, on a private session bus - once on systemd's
# libsystemd, once on Athenadria's (bin/libsystemd.so.0); then what each
# said is compared. Nothing outside the private bus is touched.
# Usage: tests/sd_bus_test.sh   (on Athenadria; needs cc, dbus-daemon)
set -u
here="$(cd "$(dirname "$0")/.." && pwd)"
work="$(mktemp -d)"
trap 'kill $(cat "$work/bus.pid" 2>/dev/null) 2>/dev/null; rm -rf "$work"' EXIT
cc -O2 -pthread -o "$work/sd_bus_test" "$here/tests/sd_bus_test.c" -lsystemd || exit 1
mkdir "$work/own"; cp "$here/bin/libsystemd.so.0" "$work/own/"

dbus-daemon --session --fork --print-address=3 --print-pid=4 3>"$work/bus.addr" 4>"$work/bus.pid" || exit 1
export DBUS_SESSION_BUS_ADDRESS="$(head -1 "$work/bus.addr")"

ask() { dbus-send --session --print-reply --dest=org.athenadria.Test "$@" 2>&1 | sed -E 's/^method return time=[0-9.]+ sender=[^ ]+ -> destination=[^ ]+ serial=[0-9]+ reply_serial=[0-9]+/method return/; s/^Error /error /'; }
names() { grep -o -E '(interface|method|property|signal|node|arg) name="[^"]*"|type="[^"]*"|direction="[^"]*"' | sort | uniq -c; }

run() {   # run NAME LIBRARY-DIR: everything that was said, into $work/NAME.*
  local n="$1" lib="$2"
  dbus-monitor --session "type='signal',sender='org.athenadria.Test'" "type='signal',path_namespace='/org/athenadria'" > "$work/$n.monitor" 2>&1 &
  local mon=$!
  LD_LIBRARY_PATH="$lib" NOTIFY_SOCKET= "$work/sd_bus_test" server > "$work/$n.server" 2>&1 &
  local srv=$!
  for i in $(seq 50); do
    dbus-send --session --print-reply --dest=org.freedesktop.DBus /org/freedesktop/DBus org.freedesktop.DBus.NameHasOwner string:org.athenadria.Test 2>/dev/null | grep -q 'boolean true' && break
    sleep 0.1
  done
  {
    echo "== Ticks (from another thread, while the server waits)"; ask /org/athenadria/Test org.athenadria.Test.Ticks; sleep 0.8
    echo "== Ping"; ask /org/athenadria/Test org.freedesktop.DBus.Peer.Ping
    echo "== Get Count"; ask /org/athenadria/Test org.freedesktop.DBus.Properties.Get string:org.athenadria.Test string:Count
    echo "== Get Name (from memory)"; ask /org/athenadria/Test org.freedesktop.DBus.Properties.Get string:org.athenadria.Test string:Name
    echo "== Get missing"; ask /org/athenadria/Test org.freedesktop.DBus.Properties.Get string:org.athenadria.Test string:Missing
    echo "== GetAll"; ask /org/athenadria/Test org.freedesktop.DBus.Properties.GetAll string:org.athenadria.Test
    echo "== Item 1 Id"; ask /org/athenadria/Test/Items/1 org.freedesktop.DBus.Properties.Get string:org.athenadria.Item string:Id
    echo "== Item 2 Id (its getter fails)"; ask /org/athenadria/Test/Items/2 org.freedesktop.DBus.Properties.Get string:org.athenadria.Item string:Id
    echo "== Item 9 (not found)"; ask /org/athenadria/Test/Items/9 org.freedesktop.DBus.Properties.Get string:org.athenadria.Item string:Id
    echo "== Add by dbus-send"; ask /org/athenadria/Test org.athenadria.Test.Add int32:5 int32:6
    echo "== Introspect /org/athenadria/Test (names)"; ask /org/athenadria/Test org.freedesktop.DBus.Introspectable.Introspect | names
    echo "== Introspect Items (names)"; ask /org/athenadria/Test/Items org.freedesktop.DBus.Introspectable.Introspect | names
    echo "== Introspect Items/1 (names)"; ask /org/athenadria/Test/Items/1 org.freedesktop.DBus.Introspectable.Introspect | names
  } > "$work/$n.probes"
  LD_LIBRARY_PATH="$lib" "$work/sd_bus_test" client > "$work/$n.client" 2>&1
  wait $srv
  sleep 0.3; kill $mon 2>/dev/null; wait $mon 2>/dev/null
  # the signals, without times, serials and unique names
  sed -E -n '/^signal/,$p' "$work/$n.monitor" | sed -E 's/ time=[0-9.]+//; s/ sender=[^ ]+//; s/ serial=[0-9]+//; s/:1\.[0-9]+/:1.N/g' > "$work/$n.signals"
}

run systemd ""
run own "$work/own"

pass=0; fail=0
for part in server probes client signals; do
  if diff -u "$work/systemd.$part" "$work/own.$part" > "$work/$part.diff"; then
    pass=$((pass+1)); echo "same: $part ($(wc -l < "$work/own.$part") lines)"
  else
    fail=$((fail+1)); echo "DIFFERENT: $part"; cat "$work/$part.diff"
  fi
done
cp "$work"/own.* "$work"/systemd.* /tmp/ 2>/dev/null
echo " $pass same, $fail different (outputs in /tmp/{own,systemd}.*)"
[ $fail -eq 0 ]
