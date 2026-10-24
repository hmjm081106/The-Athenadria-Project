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

## Where it stands

    kernel            7.2.8-pm5
    packages          325, verify clean
    recipes           327
    applications      42 launchers, all starting
    package manager   Minerva only - no pacman, no libalpm, no database but its own

Every figure above was checked against the running system when this file was
written, not quoted from notes. The one historical number that no longer
matches is deliberate: `athenadria-base` held 62,752 file records when
BibleTime was carved out of it, and holds 62,510 now - that difference is
BibleTime's 114 and pacman's 128, removed the same day.

Built from source, by one person, in about six weeks.

The things that made it survivable were not the clever parts. They were
Minerva refusing to install anything that would break a soname, a plain-text
database that could be repaired by hand, recipes that explain themselves, and
the habit of distrusting a failing check before distrusting the system.
