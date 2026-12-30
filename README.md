# Athenadria™ source

## Athenadria 2.0 is the final version

**Athenadria is complete and no longer in development.** 2.0 (codename
`leaena`) is its final version: there will be no 2.1 or 3.0, and no new
features. The ISO built from this repository on 2026-12-30 is the release:
download it from [athenadria.org](https://athenadria.org).

### Contact

Athenadria is maintained, not developed: it will not get new features, but
problems in 2.0 are still looked at. To report a bug or ask a question, email
the maintainer at **athenadriadeveloper@gmail.com**. Say what you were doing,
what happened, and what you expected to happen.

The guides ship with it, in `~/Documents/Athenadria` on every install, and
are here in [`rice/home/Documents/Athenadria`](rice/home/Documents/Athenadria):

- *Getting Started with Athenadria*
- *Minerva Commands*: the package manager, every command in plain words
- *How to Write a Minerva Recipe*: making your own package
- *The Aegis Handbook* (`aegis-handbook.pdf`): Athenadria's own language
- *How to Use Athenadria3D*: the 3D desktop
- *IVPN Commands*: the VPN

# READ THE LICENSE

**Before you use, copy or share anything here, read [LICENSE](LICENSE),
[NOTICE](NOTICE) and [TRADEMARK](TRADEMARK).** Not everything is free to use.

**Athenadria™, Minerva™ and Leaena™ and the Athenadria medallion are trademarks of
The Athenadria Project.** The open-source licence covers the code, not these names
or the mark. See [TRADEMARK](TRADEMARK).

![Athenadria3D with Leaena](docs/athenadria3d.jpg)

*Athenadria3D, with Leaena, the Athenadria mascot. Her model and pictures are not
included: you can make your own character and theme.*

Copyright (C) 2026 The Athenadria Project (Hmjm). Originally created by The
Athenadria Project.
Most of the software is free under the GPL-3.0 with an attribution
requirement; some of it (Leaena the character, the artwork, orrery3d) is not.
See `LICENSE` and `NOTICE`. Athenadria™, Minerva™ and Leaena™ are marks of
The Athenadria Project and may not be used without permission - see
`TRADEMARK`.

Athenadria is designed and built by Hmjm.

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
    tests/ash/oracle.py --ash /usr/local/bin/ash
    tests/ash/lineedit_test.py --ash /usr/local/bin/ash

## ash, the Athenadria Shell

`recipes/athenadria-shell/` - Athenadria's own shell and the default login
shell. Installed as `/usr/local/bin/athenadria-shell`, with `ash` beside it.

**0.4 (current):** a real POSIX lexer (`src/lex.c`): single and double quotes,
backslash escapes, line continuation, `#` comments, and every POSIX operator.
Command lists run: `a; b`, `a && b`, `a || b`, `a &`. Pipes, redirections and
`( )` are recognised but refused with a clear "not supported yet" until their
stage lands. Also:

- `ash -c`, `-lc`, `-ic` for ssh, scp, rsync and launchers; commands piped in
  run without prompts
- Ctrl-C abandons the rest of the line; Ctrl-C and Ctrl-\ cannot kill the
  session; background jobs survive Ctrl-C
- `cd -`, with `PWD`/`OLDPWD` kept current; bash's exit codes (126/127)
- its own line editor (`src/lineedit.c`, replacing GNU readline - ash links
  nothing but the C library): cursor and word movement, history with
  Up/Down and Ctrl-R search, Ctrl-K/U/W/Y, Tab file-name completion,
  wrapped long lines, UTF-8; at the prompt Ctrl-C abandons the line and
  Ctrl-\, Ctrl-Z and Ctrl-S are harmless
- history saved line by line to `~/.ash_history`, so a dropped ssh session
  keeps it
- Minerva-native verbs: `why`, `deps`, `rdeps`, `owns`, `inspect`

**The bash oracle.** `tests/ash/oracle.py` runs every case in
`tests/ash/cases.py` under `bash -c` and `ash -c` and compares stdout, exit
status, and whether stderr was written. bash is the reference; a stage is done
when its cases show no difference. Each case is tagged with the roadmap stage
that makes it pass:

| stage | adds |
|---|---|
| 1 | lexer, quoting, lists - **done (82/82)** |
| 2 | variables and expansion (`$x`, `$?`, `${x:-y}`, `~`) |
| 3 | pipelines and redirections |
| 4 | `$( )` and `$(( ))` |
| 5 | `if`, `for`, `while`, `case`, subshells |
| 6 | functions, `.`, built-ins (`test`, `export`, `local`...), script files |
| 7 | globbing and field splitting |
| 8 | here-documents |
| 9 | `set -e`/`-u`/`pipefail`, traps |

bash stays `/bin/sh` until ash passes the oracle through stage 9.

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
