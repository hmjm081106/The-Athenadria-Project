# How Athenadria was built

A record of where this system came from, assembled 2026-10-24.

**On the sources, and their limits.** This is not a diary kept as the work
happened — it is reconstructed afterwards from four kinds of evidence, and the
difference matters when reading it:

- **Minerva's own database.** Every package records the epoch it was installed
  at, in `/var/lib/minerva/db/<name>/meta`. Those timestamps survived the move
  to new hardware, so they are the hardest dates here.
- **This repository's git history**, which begins 2026-10-10 — the day the code
  was first put under version control, which is *after* the founding work.
- **The recipes**, which carry their own reasoning in comments and are often
  the only surviving account of why something is the way it is.
- **Session notes** kept outside this repository.

So: dates drawn from the database and from git are recorded fact. The
narrative around them, especially before 2026-09-27, is reconstruction. Where
something is uncertain it says so rather than guessing.

---

## The name

**Athenadria** is named for **Athena**.

**Minerva**, the package manager, is Athena's Roman name.

**Leaena**, the release codename and the application menu, is also a Greek name: a Leaena of ancient Athens was,
by tradition, honoured with a tongueless bronze lioness on the Acropolis —
Athena's own citadel — for refusing under torture to name the conspirators
against the tyrants.

Every name in the system is a woman's. The naming is deliberate.

---

## Phase 1 - Linux From Scratch (September 2026)

Athenadria began as **Linux From Scratch 13.1, systemd edition**, built inside
a QEMU virtual machine with the build automated by jhalfs. Not a tutorial
exercise: the stated intent from early on was a real daily-driver distribution,
which is why maintainability and package management were treated as
requirements rather than afterthoughts.

Decisions taken during the build, all of which still hold:

- **systemd**, not SysV
- **i3**, not a full desktop environment
- base toolchain (gcc, glibc, coreutils and the rest) installed untracked, the
  same status Arch gives its own bootstrap toolchain

Two things from this phase are worth keeping because they cost real time:

`root=UUID=<fs-uuid>` would not resolve at boot — `VFS: Cannot open root
device, error -6` — despite the UUID being correct. Worked around with a plain
device path. Separately, EFISTUB-via-NVRAM appeared to fail unreproducibly and
was abandoned for systemd-boot; the real cause turned out to be the *same* bad
UUID embedded in the NVRAM entry's cmdline, and once corrected the raw NVRAM
entry booted first try. There was never a firmware quirk. The lesson that
survived: a mysterious failure in a second mechanism is often the first bug
wearing a different coat.

### 2026-09-12 - the system becomes self-sufficient

Three things landed on one day and together they ended the
chroot-from-the-host workflow:

- **pacman 7.1.0** built from source, with libarchive 3.8.9 and curl 8.22.0
  beneath it. Built without GPGME, so `SigLevel = Never` was mandatory.
- **OpenSSH 10.5p1**, giving Athenadria its own SSH access for the first time.
  Until then the only way in was a chroot from the host, and making Athenadria
  the default boot target would have meant no path back to a shell.
- **fakeroot** and a working `makepkg`/PKGBUILD pipeline, which became the
  way every subsequent package was built.

A debugging dead-end from that day, recorded because it burned hours: repeated
`Permission denied (publickey)` failures were not an OpenSSH problem at all.
The rescue VM had been launched with direct `-kernel`/`-initrd` flags, which
make QEMU reload that same kernel on *every* reset — so each reboot landed
back in a fresh ephemeral rescue image rather than in Athenadria, no matter
what the boot order said.

Then Xorg and i3 were built package by package from upstream tarballs, by hand
— 28 packages in the first run: util-macros through xorgproto, libX11, the X
extension libraries, pixman, freetype, fontconfig, glib, harfbuzz, cairo,
pango.

Gotchas from that stretch that are still true today:

- `libX11` and `xorgproto` both ship `XKBgeom.h`. A genuine long-standing
  upstream duplicate — and the same collision resurfaced on 2026-10-19 when
  xorgproto 2026.1 was packaged properly.
- cairo's meson build quietly vendored its own old glib as a subproject
  because no system glib existed yet. Build glib first.
- pango 1.58 cannot build against any *released* fontconfig — it calls an API
  that exists only in fontconfig's unreleased git. Pinned to 1.56.4.

---

## Phase 2 - Minerva (2026-09-27)

**The day pacman was removed.**

The decision was the author's, taken *after* being argued out of it. The case
against: the problems that had been found — no dependency metadata, an
untracked base system, config landing in `/usr/etc` — were packaging mistakes
rather than pacman's fault, and writing a new tool would mean maintaining a
package manager *as well as* packaging the software.

They considered that and went ahead anyway. The reason was ownership:
Athenadria should not be built on Arch's tooling.

It was the right call, and this system's history keeps proving it. The
dependency tracking Minerva was given — measuring what each binary actually
loads, rather than trusting what a recipe declares — is the thing that catches
problems nothing else here would see.

What happened that day, from the database: **187 packages** recorded as
installed on 2026-09-27, the bulk of the system adopted into Minerva at once.
All 213 PKGBUILDs were converted to recipes by `minerva import`, so upstream
checking covered the whole system rather than a handful of packages.

pacman's database was archived rather than deleted — it is the only record of
the original digest of every pre-Minerva file.

One scare worth recording: the PKGBUILDs were deleted during a cleanup and
recovered from the `@home` subvolume of a Timeshift snapshot. `/home` is
snapshotted; that is why they still exist.

### Design decisions in Minerva that shaped everything after

- **A plain-text database** — `/var/lib/minerva/db/<name>/{meta,files,recipe}`
  — so it stays readable and repairable when Minerva itself is broken. That
  choice is why file records could be surgically edited by hand on 2026-10-24
  to move BibleTime out of a package that could not be rebuilt.
- **ELF-measured dependencies.** Minerva reads what binaries actually load.
  This is what makes a refusal trustworthy.
- **Refuse rather than force.** Two packages may not own one file; a soname
  another package still loads may not be dropped. `--force` exists and is
  almost always the wrong answer.

---

## Phase 3 - a daily driver (late September 2026)

- **2026-09-27** — Steam working
- **2026-09-28** — Athenadria became the author's daily system. Their words:
  *"it's mine"*. IVPN working the same day, via wireguard-go, with no kernel
  WireGuard
- **2026-09-30** — **1.0**. `BUILD_ID=20260926`, codename `leaena`,
  244 packages, verify clean

From here the history is one of breadth: 10 packages on 2026-09-29, 6 more on
the 30th, then the chains that make a system usable rather than merely
bootable.

---

## Phase 4 - breadth (October 2026)

Dates from the package database and from git:

- **2026-10-01** — Wayland and Stardust XR foundation, 7 packages, mesa rebuilt
  for Wayland
- **2026-10-02** — sway and wlroots, Egyptian-riced, nested only
- **2026-10-04 / 10-07 / 10-08** — 2, 9 and 19 packages. The Alpaca and GTK4
  chain, finished 2026-10-09: Alpaca, WebKit, ollama and both cameras working
- **2026-10-10** — **this repository's first commit**: *"Baseline: Minerva as
  installed, before any polish"*, followed by 24 more the same day, including
  hardware driver detection and a guided installer
- **2026-10-11** — 18 packages; the GObject introspection gap closed
- **2026-10-13** — the GIMP chain, built from source
- **2026-10-14** — polkit and the desktop portals; Flatpak plumbing
- **2026-10-15** — kernel **7.2.8-pm5** (autogroup, THP, BFQ, zstd zswap;
  CPU mitigations deliberately left on), and **the icon**

### The icon, and a lesson about process

The icon conversation is worth recording because of how it went wrong first.
Four flat-vector candidates were drawn — a pyramid scene, a pyramid, an owl, a
sphinx — and the answer was *"No I hate it"*. The mistake was not the motifs:
the author had said "let's talk" and the response was to go straight to
rendering. **Talk first; draw one thing when asked; never a sheet of options.**

What exists now came from their own photograph: a lapis-and-gold profile
medallion, ATHENADRIA knocked out of the silhouette. A medallion rather than a
free-standing head because the photograph is framed too tight for anything
else.

### 2026-10-19 - the cleanup

A deliberate, large clearing-out: backups deleted and remade, the GRUB menu
collapsed from six entries to one, five retired kernels and their module trees
removed. Free space on `/` went from 5.0 GB to 16 GB across the day.

The author reversed their own earlier standing rule to keep the old kernels as
a safety net. That is recorded here because such reversals are easy to mistake
later for a mistake.

Also that day, and the reason one of this project's habits exists: **two
verification gates written for the cleanup failed a perfectly healthy system.**
One counted btrfs subvolumes without knowing that one Timeshift snapshot is
two of them; the other asserted that a tool printed the words "0 missing",
which it never printed at all. Nothing was wrong with the system. The checkers
were wrong.

That has repeated often enough since to count as a law of this project: **when
a check fails, suspect the check first.** Prove a gate against a known-good
input, not only a known-bad one.

---

## Phase 5 - second hardware (2026-10-22 onwards)

Until this point Athenadria ran from a USB stick. A Ryzen desktop arrived and
the installer — written on 2026-10-10 and never yet run end to end — was run
for real.

- **2026-10-22** — all six installer stages completed on real hardware for the
  first time. 24 packages recorded that day. Three defects the run exposed were
  fixed: a missing FHS skeleton (nothing in the target could execute), a volume
  group name collision, and stage 4 writing the USB's UUIDs into the new
  system's config
- **2026-10-23** — 13 packages. Booted from its own NVMe. The CPU was running
  hot because the custom kernel defaults to the `userspace` frequency governor
  and nothing was driving it — every core sat near 3.8 GHz at idle. WiFi and
  Bluetooth brought up: the WiFi firmware was present all along but the driver
  requested it by a bare filename, and `request_firmware()` does not search
  subdirectories

---

## 2026-10-24 - the longest day

A 16-package update that had been stalled since 2026-10-19 was finished, and
finishing it meant fixing six separate things first. They are recorded in
`KNOWN-DEFECTS.md` in full; the shape of it is what matters here.

**Two packages were rebuilt from upstream source to escape being unbuildable.**
`cemu` and `bibletime` both existed only as binaries inside packages that could
not be rebuilt — cemu as a repack of its own installed payload, bibletime as
one file among the 62,752 that `athenadria-base` then held. Either one blocked any library
upgrade it touched. Porting Cemu to wxWidgets 3.3 took 14 fixes across 8 files;
BibleTime needed upstream's own post-release fix because **v3.2.0 does not
compile with any C++20 compiler** — which is why the installed binary had
always been a git build.

**icu 78 to 79 took five attempts**, each failing on a different thing that was
invisible until the one before it cleared:

1. BibleTime trapped in an unbuildable package
2. the cascade planner demanding 283 rebuilds, nine of them impossible
3. `boost`'s recipe using a variable nothing ever defined
4. the rebuild order being alphabetical, in a dependency graph with real cycles
5. `sword`'s recipe naming a source tarball that had never existed

Items 3 and 5 share a cause worth remembering: **both recipes had never once
been built.** They came from the original pacman-era adopt and had sat there
looking correct for a month. icu's cascade was the first thing in the system's
life that asked either of them to work.

The same day: builds went from using one core to all eight; a silent
false-success bug was found where an upgrade was recorded as done without
happening; the last 130 pacman-era files were removed, leaving no trace of the
package manager Minerva replaced; and `athenadria-appcheck` was written, which
answers a question `minerva verify` cannot — whether the installed
applications can actually start.

**And Athenadria got terms.** 81 commits in, this repository had never said
what it legally was. GPL-3.0 for the system, Minerva reserved, and the name,
the codename and the medallion claimed as marks of The Athenadria Project,
with first public use dated 2026-09-30.

---

## JD 2461339 - the second machine becomes home

The first full day on the AMD desktop (Ryzen 5 PRO 2400GE, Vega 11, no NVIDIA
card), and the day Athenadria got its own voice.

**Morning.** The startup and shutdown sounds, made from the user's own audio,
were packaged as `athenadria-sounds` - and immediately played twice. The
supplied file was the 6-second sound recorded twice over (correlation 0.99998
at exactly 6.000s), so stage() learned to find and cut a digital loop. Even
then the ear heard a repeat: the 6 seconds is itself one ~2.7s phrase played
twice, in similar but not identical takes. Release 3 adds an opt-in, per-sound
"keep the first phrase" cut at the first quiet gap, with a guard so a sound
with no gap is never trimmed to nothing. The user's verdict: perfect.

Also before noon: the Firefox rice gained a coloured address bar and
Athenadria's mark; `hicolor-icon-theme` was packaged after it turned out
Athenadria had never shipped the fallback icon theme at all; the Prism
Launcher got a theme; `openrgb` was removed; and rofi launchers were written
for DOS games and QEMU.

**The Minecraft crash.** `athenadria-base` carried 195 NVIDIA driver files
(642 MiB) because it was built on a machine with an RTX card. On this box,
Prism Launcher's "use discrete GPU" made glvnd load the leftover NVIDIA GLX
library against a server it could not talk to, and Minecraft died with
`BadValue ... X_GLXCreateContext`. A 50-line GLX test settled it: a machine
without those files is strictly safer than one with them. They were pruned,
the installer stopped shipping them to AMD targets, and the test was kept.

**Kernel 7.2.8-pm6.** pm5 had shipped with no gamepad support at all. pm6
builds it in - xpad, joydev, and the PlayStation, Nintendo, Steam, Logitech
and Microsoft HID drivers - and adds hardening: Landlock, Yama, the lockdown
LSM (in "none" mode), FORTIFY_SOURCE, hardened usercopy and module signing.
Its config is kept in `boot/config-7.2.8-pm6`. The same install fixed
Bluetooth at boot and stopped sshd crash-looping.

**firejail.** Built from source as a setuid-root sandbox, with a stage() that
refuses to package it if the setuid bit or the profiles did not survive. It
was installed - and then found to be doing nothing for Firefox: the launcher
`/usr/local/bin/firefox` exec'd the browser directly, so firejail was never
invoked. One line fixed it (`exec firejail --quiet /opt/firefox/firefox`),
after confirming the full firefox profile, seccomp filter and blacklists load
for a browser living in /opt. Because that wrapper belongs to
`athenadria-base`, `verify` then flagged it as modified - correctly - and its
fingerprint was re-recorded through `rerecord.py`, gated on the dry run
touching exactly that one file.

**IVPN, from source.** The `ivpn` recipe had never compiled anything: it
unpacked the upstream .deb, and vendored three more prebuilt binaries inside
it. It now builds the daemon and the CLI from `ivpn/desktop-app` with Go, and
dnscrypt-proxy, obfs4proxy and v2ray each became their own from-source
package, pinned to the versions IVPN's own build scripts use, all with sha256
digests, all static with no RUNPATH. `ivpn` symlinks them into the /opt/ivpn
tree where the daemon looks, the same way it already did for wg/wg-quick.
Together with openvpn and wireguard-go, nothing in the VPN stack is a blob.

What it took, in order:

1. The first install stopped at dnscrypt-proxy's stage(): `install: omitting
   directory`. Its source tree has a FOLDER named dnscrypt-proxy, so
   `go build -o dnscrypt-proxy` put the binary inside it. obfs4proxy has the
   same layout. All three helpers now build into `_out/`.
2. The smoke test before that had compiled every component successfully -
   but into a different output path, so it never exercised the recipe's own
   build() and stage(). The replacement is a harness that sources the real
   recipe into a fake $STAGE from the real tarball. It was proven first on the
   broken recipe, where it reproduced the user's exact error, and only then
   trusted to pass the fixed ones.
3. `ivpn --version` printed upstream's Gregorian build date. Athenadria shows
   none, so release 4 stamps the Julian Day number of the build instead
   (`date:JD 2461339`). The value has a space in it, and go splits -ldflags on
   spaces, so it is passed quoted.
4. Twice, a script of mine reported less than it had done. The firejail script
   piped a diagnostic through `head` under `pipefail`; the IVPN script ran
   `minerva verify` under `set -e`. Both times the work had succeeded and only
   the closing summary was lost. Verify steps no longer run where their exit
   status can end the script.
5. The re-record gate's first draft wrote `1\ ]]`: the only space was the
   escaped one, so bash glued `]]` onto the pattern. Testing the gate against
   the real dry-run output, and against four doctored ones that must be
   refused, caught it before it ever ran as root.

**The app menu** became a grid of icon tiles - five across, a "chocolate
bar" - kept strictly alphabetical by turning off rofi's usage history. Both
the day and night variants were changed, because the day/night switcher
copies them over the live config. The first version cut every LibreOffice
title off at "LibreOffice 26..."; wider tiles and a smaller label font fixed
it. (ImageMagick here has no X11 support, so screenshots of the hidden test
display are taken with `ffmpeg -f x11grab`.)

**Icons.** 32 of the 35 menu apps already had icons recoloured into the rice.
Htop, QEMU and WiiUDownloader did not show them. Htop and QEMU had in fact
been recoloured into `~/.local/share/icons/hicolor`, but rofi never used them
from there - why is still not understood, and is logged as a defect. They
were moved where every other app's icon lives, inside the AthenadriaGold and
AthenadriaLapis themes that `athenadria-rice` ships. WiiUDownloader's menu
entry named its icon by absolute path, which no theme can ever restyle; the
generator now finds the 256px PNG inside its flatpak. The themes' tracked
`icon-theme.cache` was three weeks stale and was regenerated - and a check of
mine that said the new icons were missing from it was itself wrong
(`strings` splits names, so a whole-line match never fired); a control icon
known to be present proved it.

**Documents.** `PACKAGING.md` explains the recipe format for the first time
(338 recipes existed and nothing documented them). In the user's
~/Documents: a step-by-step guide to writing a recipe and adding it to the app
menu, an IVPN command guide, and an updated Minerva command reference.

---

## Where it stands

    kernel            7.2.8-pm6
    packages          336, verify clean
    recipes           338
    applications      49 launchers checked, 48 pass - the one "failure" is
                      QEMU's hidden icon stub, a checker gap, not an app
    package manager   Minerva only - no pacman, no libalpm, no database but its own

Every figure above was checked against the running system when this file was
written, not quoted from notes. `athenadria-base` held 62,752 file records
when BibleTime was carved out of it and 62,510 after that day, the difference
being BibleTime's 114 and pacman's 128. It holds 62,351 now; the NVIDIA
driver files pruned on JD 2461339 were among what left.

Built from source, by one person, in about six weeks.

The things that made it survivable were not the clever parts. They were
Minerva refusing to install anything that would break a soname, a plain-text
database that could be repaired by hand, recipes that explain themselves, and
the habit of distrusting a failing check before distrusting the system.


## 2026-11-11 to 2026-12-02: its own boot, its own licence

- **2026-11-11** The whole project went All Rights Reserved (no licence of any
  kind); ash got its own line editor so it links only libc.
- **2026-11-20** GRUB and systemd were gone: **Victoria** boots **Vesta**.
  `make-iso.aeg` built an install medium that boots from USB and CD in QEMU
  to the installer.
- **2026-11-23 to 2026-11-25** Decision: Athenadria stays a Linux distribution.
  It keeps its own kernel build, Victoria, Vesta, Aegis (the main language),
  the IDE and ash; the filesystem and own-coreutils experiments were deleted.
- **2026-11-27** Athenadria3D: the 3D desktop in an Egyptian temple, as an
  on-demand package beside i3 (version 0.9-4 by 2026-11-29). Leaena began as
  a 3D character, built with scripts.
- **2026-12-01** Licensing was settled: Minerva, minerva3d, Athenadria3D,
  Sentinel, the Leaena assistant code, Aegis, Victoria, Vesta, ash, the
  installer and the rice configs are open under GPL-3.0 with the line
  "Originally created by The Athenadria Project."; Leaena the character (the
  mascot), the artwork, the marks and orrery3d stay the project's own.
- **2026-12-02** The licence was applied (`LICENSE`, `COPYING`, `NOTICE`,
  `TRADEMARK` v4); the defect register was rewritten to what was verified that
  day; the health checks, Athenadria3D and installer scans passed.


## 2026-12-06: 2.0, the Space Age

- **2026-12-06** (JD 2461381) — **2.0**. `BUILD_ID=20261206`, codename still
  `leaena` (no new name), 369 packages, verify clean apart from two deliberate
  local config edits (`/etc/ssh/sshd_config`, `/etc/lvm/lvmlocal.conf`).

The Space Age is what Athenadria is for from here: writing programs to study
the solar system more deeply. Its ground was already laid — orrery3d, with
sidereal periods from mean motion and measured rotation periods (0.1-4) — and
the same day OBS Studio and OrcaSlicer were built from source, with
webkit2gtk beside webkitgtk.


## 2026-12-29: 2.0 is final

- **2026-12-29** — Athenadria is **complete**. 2.0 (codename `leaena`) is its
  final version and development has ended. The release ISO is built clean:
  only Athenadria and the packages Minerva tracks, no flatpak apps, none of
  the build machine's records or leftovers, with the guides in
  `~/Documents/Athenadria`. 2.0 installed on real hardware (a Lenovo laptop
  with an RTX 5060 and MediaTek WiFi 7) with WiFi, sound, Bluetooth, battery,
  NVIDIA and Leaena all working.

Seven months from the first build to the last.
