# Athenadria source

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
