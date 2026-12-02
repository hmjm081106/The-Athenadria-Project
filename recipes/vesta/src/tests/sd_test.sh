#!/bin/bash
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
# Run sd_test (built against libsystemd) with systemd's libsystemd and with
# LIB (Athenadria's), the way a service manager starts a program: once
# plain, once with two sockets handed over (LISTEN_PID/LISTEN_FDS) and a
# notify socket to tell. The "same" lines must match; the notify messages
# received must match. Usage: tests/sd_test.sh SD_TEST LIBDIR
set -u
t="$(realpath "$1")"; lib="$(realpath "$2")"; work="$(mktemp -d)"; trap 'rm -rf "$work"' EXIT
run() {   # run NAME [LD_LIBRARY_PATH]
  python3 - "$work/notify" > "$work/$1.notify" <<'PY' &
import socket, sys
s = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM); s.bind(sys.argv[1]); s.settimeout(5)
try: print("received [%s]" % s.recv(4096).decode().replace("\n", "|"))
except Exception: print("received nothing")
PY
  sleep 0.5
  { env ${2:+LD_LIBRARY_PATH=$2} "$t"
    env ${2:+LD_LIBRARY_PATH=$2} NOTIFY_SOCKET="$work/notify" sh -c 'LISTEN_PID=$$ LISTEN_FDS=2 exec "$0" 3</dev/null 4</dev/null' "$t"
  } > "$work/$1.out" 2>&1
  wait; rm -f "$work/notify"
}
run systemd
run aegis "$lib"
if diff <(grep "^same" "$work/systemd.out") <(grep "^same" "$work/aegis.out") && diff "$work/systemd.notify" "$work/aegis.notify"; then
  echo "SAME: $(grep -c '^same' "$work/aegis.out") answers identical, $(cat "$work/aegis.notify")"
else
  echo "DIFFERENT"
fi
grep "^vesta" "$work/aegis.out" | sort -u
