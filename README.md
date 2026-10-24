# Athenadria™ source

Copyright (C) 2026 The Athenadria Project.
Licensed under the GNU General Public License v3.0 or later - see `LICENSE`,
**except `minerva/` and `minerva-entrypoint.py`, which are All Rights
Reserved** - see `minerva/LICENSE`.
Athenadria™, Minerva™ and Leaena™ are marks of The Athenadria Project - see
`TRADEMARK`. The code is free; the name is not. Fork it, build on it, and give
your version its own name.

Working copy of the code that lives in system paths on a running Athenadria
install, put under git so changes are reviewable and reversible. The system is
the deployment target, not the source of truth; edit here, then install.

| Tree here | Installed at |
|---|---|
| `minerva/` | `/usr/lib/minerva/` |
| `minerva-entrypoint.py` | `/usr/bin/minerva` |

Installing needs root, which the live USB session does not have, so changes go
out through a generated script run under `sudo`.

## Tests

    python3 minerva/test_minerva.py

## bin/

| tool | what it does |
|---|---|
| `athenadria-drivers` | Reports CPU/GPU hardware and checks each vendor's driver stack on four layers: kernel config, firmware, mesa, Vulkan. `--cpu`/`--gpu`/`--family` plan for a machine you are not sitting at. |
| `athenadria-install` | Guided installer in the shape of archinstall. Driver detection and the install refusal logic are real; disk stages are marked not-implemented and refuse to run. `--preview` renders every screen without reading input. |

### Why four layers

On a from-source distro "AMD GPU: supported" is four independent claims —
hardware present, kernel module built, firmware on disk, and mesa compiled
with that gallium/Vulkan driver. Two of those are build-time and cannot be
fixed by installing anything, so each is checked and reported separately.

## boot/

`grub.cfg.new` is the single-entry GRUB menu (one `Athenadria`, booting
7.2.8-pm3, plus firmware setup). `install-grub-cfg.sh` installs it under
sudo: it verifies the kernel and initramfs it points at exist, refuses to run
unless 7.2.8-pm3 is the running kernel, backs up the live config with a
timestamp, and prints the one-line undo.

## live/

Autostart for the install medium. `athenadria-install.service` runs
`athenadria-install-boot` on tty1, which runs the installer and reboots **only**
on a clean success — a refusal would otherwise become a reboot loop.

Two independent checks stop this running on an installed system: the unit's
`ConditionPathExists` and the wrapper's own test, both on
`/etc/athenadria/live-installer`. That marker exists only on the install medium
and must never be copied to the target root.

`install-live-autostart.sh` deploys into a staging root by default and refuses
`--root /` without `--i-mean-it`, because arming this on a running machine means
its next boot starts partitioning.

## lib/ and the disk stage

`lib/athenadria_disk.py` plans and builds the on-disk layout. The plan is a
**pure function**: `plan()` returns a list of `Step`s and touches nothing, so
the sequence that destroys data is unit-testable with no root and no spare
disk. `execute()` is the only code that runs anything and defaults to
`dry_run=True`.

The layout is not a new design — it is read off the running system, which is
the only boot path known to work:

    GPT
    p1  1GiB  C12A7328-…  EFI System   vfat ATHENADRIA -> /boot
    p2  rest  CA7D7CCB-…  Linux LUKS   LUKS2 -> usbcrypt -> PV
                                         -> VG athenadria_usb
                                            -> LV swap 2G
                                            -> LV root rest, btrfs "athenadria"
                                               @     -> /       compress=zstd:3,noatime
                                               @home -> /home   compress=zstd:3,noatime

Partitioning uses `sfdisk` and `partx` from util-linux, already in
`athenadria-base`. The obvious choices, `sgdisk` and `partprobe`, are **not
installed**, so depending on them would leave the installer unable to
partition anything.

### Tests

    python3 tests/test_disk.py          # 108 tests, no root, no framework
    sudo python3 tests/loopback-test.py # the real commands, against a sparse file

The loopback test builds the layout for real on a loop device and checks the
result with `blkid`, `cryptsetup luksDump` and `btrfs subvolume list`. It uses
the VG name `athenadria_test`, because a second group called `athenadria_usb`
would collide with the running system's.
