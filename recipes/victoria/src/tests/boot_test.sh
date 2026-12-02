#!/bin/bash
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
# Boot Victoria under QEMU with UEFI firmware (OVMF/edk2) and check that it
# reads its configuration, shows its menu, loads Athenadakernel and starts
# it (the kernel reaches its shell, on the serial line); that a missing
# kernel is reported; and that with no configuration it offers its two
# built-in entries.
# Usage: tests/boot_test.sh VICTORIA.EFI KERNEL.BIN
set -u
efi="$(realpath "${1:?usage: boot_test.sh VICTORIA.EFI KERNEL.BIN}")"
kernel="$(realpath "${2:?usage: boot_test.sh VICTORIA.EFI KERNEL.BIN}")"
code=; vars=
for d in /usr/share/qemu /usr/share/edk2/ovmf /usr/share/OVMF; do
    [ -f "$d/edk2-x86_64-code.fd" ] && code="$d/edk2-x86_64-code.fd" && vars="$d/edk2-i386-vars.fd"
    [ -z "$code" ] && [ -f "$d/OVMF_CODE.fd" ] && code="$d/OVMF_CODE.fd" && vars="$d/OVMF_VARS.fd"
done
if [ -z "$code" ] || ! command -v qemu-system-x86_64 >/dev/null; then
    echo "QEMU or UEFI firmware not found: skipping"; exit 0
fi
work="$(mktemp -d)"; trap 'rm -rf "$work"' EXIT
pass=0; fail=0
ok()  { pass=$((pass+1)); }
bad() { fail=$((fail+1)); echo "FAIL  $*"; }
has() { if grep -a -q -- "$2" "$work/$1.log"; then ok; else bad "$1: $3"; fi; }

# make_esp NAME CONFIG-TEXT ("" = no configuration file)
make_esp() {
    mkdir -p "$work/$1/esp/EFI/BOOT" "$work/$1/esp/athenadria"
    cp "$efi" "$work/$1/esp/EFI/BOOT/BOOTX64.EFI"
    cp "$kernel" "$work/$1/esp/athenadria/kernel.bin"
    [ -n "$2" ] && printf "$2" > "$work/$1/esp/athenadria/victoria.conf"
}
# boot NAME SECONDS
boot() {
    cp "$vars" "$work/$1/vars.fd"
    timeout "$2" qemu-system-x86_64 -machine q35 -m 1024 -nographic -no-reboot \
      -drive if=pflash,format=raw,readonly=on,file="$code" \
      -drive if=pflash,format=raw,file="$work/$1/vars.fd" \
      -drive format=raw,file=fat:rw:"$work/$1/esp" -net none < /dev/null 2>&1 \
      | tr -d '\r' | sed 's/\x1b\[[0-9;?]*[A-Za-z]//g' | tr -s ' ' > "$work/$1.log"
}

echo "Victoria boot test: $efi"
make_esp normal 'timeout 1\nentry Athenadria (serial)\nkernel \\athenadria\\kernel.bin\noptions serial\nentry Second\n'
make_esp missing 'timeout 0\nentry Broken\nkernel \\athenadria\\nothere.bin\n'
make_esp noconf ''
boot normal 30 & boot missing 15 & boot noconf 15; wait

has normal "Victoria - the Athenadria bootloader" "title shown"
has normal "> Athenadria (serial)" "first entry from the configuration, chosen"
has normal " Second" "second entry from the configuration"
has normal "Starting in 1 s" "timeout from the configuration"
has normal "Victoria: starting Athenadria (serial)" "starts the chosen entry"
has normal "Framebuffer console" "kernel got the screen"
has normal "PMM: " "kernel got the memory map"
has normal "ash#" "kernel reached its shell (it got the command line: serial)"
has missing "Victoria: cannot read .athenadria.nothere.bin" "missing kernel reported"
has noconf "> Athenadria " "built-in first entry"
has noconf "Athenadria (rescue: the kernel shell)" "built-in rescue entry"
has noconf "Starting in 3 s" "built-in 3 s timeout"

echo
echo " $pass checks passed, $fail failed"
[ $fail -eq 0 ] && echo "ALL PASSED"
[ $fail -eq 0 ]
