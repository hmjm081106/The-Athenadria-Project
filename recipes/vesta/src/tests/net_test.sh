#!/bin/bash
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
# vesta-net against a real DHCP server (dnsmasq), without root and without
# touching this machine's network: everything happens inside a private
# network namespace, on a pair of virtual cables (v0, the server's end;
# v1, vesta-net's). Usage: tests/net_test.sh VESTA-NET-BINARY
set -u
bin="$(realpath "${1:?usage: net_test.sh VESTA-NET-BINARY}")"
command -v dnsmasq >/dev/null || { echo "no dnsmasq here: skipping"; exit 0; }
w="$(mktemp -d)"; trap 'rm -rf "$w"' EXIT
cat > "$w/net.conf" <<CONF
# test
dhcp v1 metric 600
resolv $w/resolv.conf
leases $w/leases
CONF
mkdir -p "$w/leases"
cat > "$w/inside.sh" <<'IN'
set -u
w="$1"; bin="$2"
mount -t sysfs none /sys || exit 3
ip link set lo up
# The server lives in a namespace of its own, at the other end of the cable.
unshare -n sleep 600 & spid=$!; sleep 0.3
S() { nsenter -t $spid -n "$@"; }
ip link add v0 type veth peer name v1
ip link set v0 netns $spid
S ip link set lo up; S ip link set v0 up; S ip addr add 10.9.0.1/24 dev v0
S dnsmasq --no-daemon --conf-file=/dev/null --user=root --group=root --port=0 \
  --interface=v0 --bind-interfaces --dhcp-range=10.9.0.50,10.9.0.99,255.255.255.0,2m \
  --dhcp-option=3,10.9.0.1 --dhcp-option=6,10.9.0.1,1.1.1.1 --domain=athena.test \
  --dhcp-leasefile="$w/dnsmasq.leases" --pid-file= > "$w/dnsmasq.log" 2>&1 &
dns=$!
"$bin" "$w/net.conf" > "$w/net.log" 2>&1 &
net=$!
has_addr() { ip -4 -o addr show dev v1 | grep -q "inet 10\.9\.0"; }
for i in $(seq 1 40); do has_addr && break; sleep 0.5; done; sleep 0.5
{ echo "== first"; ip -4 -o addr show dev v1; ip -4 route show dev v1; cat "$w/resolv.conf"; } > "$w/first" 2>&1
S ip link set v0 down
for i in $(seq 1 20); do has_addr || break; sleep 0.5; done
{ echo "== cable out"; ip -4 -o addr show dev v1; } > "$w/out" 2>&1
S ip link set v0 up
for i in $(seq 1 40); do has_addr && break; sleep 0.5; done; sleep 0.5
{ echo "== cable back"; ip -4 -o addr show dev v1; ip -4 route show dev v1; } > "$w/back" 2>&1
acks=$(grep -c DHCPACK "$w/dnsmasq.log")
# dnsmasq gives 2-minute leases: renewing starts at 60 s.
for i in $(seq 1 150); do [ "$(grep -c DHCPACK "$w/dnsmasq.log")" -gt "$acks" ] && break; sleep 0.5; done; sleep 0.5
{ echo "== after renewing"; ip -4 -o addr show dev v1; ip -4 route show dev v1; } > "$w/renew" 2>&1
echo "$acks" > "$w/acks_before"
kill $spid 2>/dev/null
kill $net $dns 2>/dev/null; wait 2>/dev/null
IN
unshare -rnm --propagation private bash "$w/inside.sh" "$w" "$bin"
grep -E "DHCP[A-Z]+\(" "$w/dnsmasq.log" | head -4; cat "$w/net.log" "$w/first" "$w/out" "$w/back" "$w/renew"
echo "-- lease file: $(cat "$w/leases/v1" 2>/dev/null)"
pass=0; fail=0
ok() { pass=$((pass+1)); }; bad() { fail=$((fail+1)); echo "FAIL  $*"; }
chk() { if grep -q -E -- "$2" "$w/$1"; then ok; else bad "$3"; fi; }
nchk() { if grep -q -E -- "$2" "$w/$1"; then bad "$3"; else ok; fi; }
chk first "inet 10\.9\.0\.(5[0-9]|[6-9][0-9])/24" "an address from the server"
chk first "default via 10\.9\.0\.1 .*metric 600" "the default route, metric 600"
chk first "10\.9\.0\.0/24 .*metric 600" "the network's own route, metric 600"
chk first "^nameserver 10\.9\.0\.1$" "first name server written"
chk first "^nameserver 1\.1\.1\.1$" "second name server written"
chk first "^search athena\.test$" "search domain written"
nchk out "inet 10\.9\.0" "address let go when the cable was out"
chk back "inet 10\.9\.0\.(5[0-9]|[6-9][0-9])/24" "address back when the cable was"
chk back "default via 10\.9\.0\.1" "route back"
chk renew "inet 10\.9\.0\.(5[0-9]|[6-9][0-9])/24" "still there after renewing"
chk net.log "let 10\.9\.0\.[0-9]+ go \(no link\)" "said it let the address go"
if [ "$(grep -c 'DHCPACK' "$w/dnsmasq.log")" -gt "$(cat "$w/acks_before")" ]; then ok; else bad "the lease was renewed"; fi
chk renew "default via 10\.9\.0\.1" "route still there after renewing"
if grep -q "DHCPREQUEST.*10\.9\.0" "$w/dnsmasq.log" && [ -n "$(cat "$w/leases/v1" 2>/dev/null)" ]; then ok; else bad "lease remembered"; fi
echo; echo " $pass checks passed, $fail failed"; [ $fail -eq 0 ] && echo "ALL PASSED"; [ $fail -eq 0 ]
