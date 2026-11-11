# Known defects

One place for everything known to be wrong, so nothing is lost between
sessions. A line leaves this file only when the fix is built, installed and
verified - not when it is written.

Status key: **OPEN** / **FIXED** (done and verified) / **DECIDE** (needs a
human choice first).

---

## ash links GNU readline, which conflicts with All Rights Reserved - FIX BUILT 2026-11-11, install pending

Since 2026-11-11 the project's own work is All Rights Reserved (see LICENSE).
ash (`recipes/athenadria-shell`) got its line editing and history from GNU
readline, and readline is GPL-3.0: anyone who passes on a program built with
it must pass that program on under the GPL too.

Fix, built the same day: ash 0.4-3 has its own line editor,
`src/lineedit.c`, and links nothing but the C library (checked with ldd).
It reads the existing `~/.ash_history` unchanged. Verified with
`tests/ash/lineedit_test.py` (15/15, also under ASan/UBSan) and the bash
oracle (82/82). The same tests run against the readline build agree on
all core editing; the four places they differ are improvements: Tab now
escapes spaces in file names, Ctrl-C at the prompt abandons the line, the
prompt starts on a fresh row after output with no trailing newline, and
readline's redraw was what the emulator could not read.

Leaves this file once 0.4-3 is installed and its tests pass on the
installed binary: `sudo bash /home/athenadriauser/build-work/install-ash-0.4.sh`.

---

## The cascade's rebuild list made some upgrades impossible - FIXED 2026-10-24

`cascade.plan()` returned the full TRANSITIVE closure and used it as the
rebuild list, with a comment saying "Transitive on purpose: if A links the
upgraded library and B links A, then B's view of A can change too".

Measured for icu:

    direct dependents (load an icu soname)      9   all buildable
    transitive closure                        283
    unbuildable inside that closure             9   athenadria-base,
                                                    libreoffice, blender,
                                                    fakeroot, go, jdk21,
                                                    jdk25, node, openssh

None of those nine loads an icu soname; each is in the closure only because
something it links links something that links icu. So `cascade icu` could
never run - not because anything was wrong, but because the plan demanded the
impossible. Carving bibletime out of athenadria-base removed base as a DIRECT
icu dependent and was necessary, but not sufficient, because this list is
built by a different rule than `minerva rdeps` reports.

The fix narrows the ACTION and keeps the MEASUREMENT wide:

- `rebuild` is now the direct dependents - the packages that actually load a
  soname the upgraded package provides. Derived two independent ways (the
  dependency graph, and scanning every package's recorded needs) and the two
  agree exactly.
- `affected` - the set checked for unresolved sonames afterwards - stays the
  full transitive closure, so breakage outside the rebuild set still rolls
  the entire transaction back and names the package.
- `--transitive` restores the old behaviour for the case the original comment
  was guarding against, and the failure message names that flag.

The original rationale is real but is now measured rather than assumed:
rebuilding A against a new icu does not change A's own soname, so B, which
links A and not icu, gains nothing from being rebuilt - and if a rebuild ever
does move A's soname, the end-of-run check sees B stranded and unwinds.

Verified: `minerva cascade icu --dry-run` through the real CLI prints
`icu -> 9 dependent(s) to rebuild, 283 checked afterwards`, verify 325/0,
cache audit 325/325 after athenadria-base's re-export.

---

## Two recipes had NEVER been built - FIXED 2026-10-24

Both came from the original Arch adopt (`origin=pacman` in their db meta), so
nothing had ever asked them to work. icu's cascade was the first thing in this
system's life that needed either rebuilt, and both failed instantly.

- **FIXED** `boost` - `build()` used `${_libs}` and **nothing ever defined
  it**. minerva runs every phase under `set -euo pipefail`, so the first real
  invocation died with `recipe: line 14: _libs: unbound variable`. The value
  is measured from the installed set, not chosen: /usr/lib holds exactly ten
  `libboost_*.so` and they match boost's records. Only four are loaded by
  anything (container, filesystem, nowide, program_options, all by cemu), but
  trimming to four would shrink what boost provides as a side effect of an icu
  rebuild.
- **FIXED** `sword` - `sources=(sword.tar.gz)`, a bare local filename with no
  URL, and no such tarball existed anywhere. Given the real upstream source,
  plus two things found while writing it:
    - Every sword dependency is an optional `QUIET`, non-`REQUIRED`
      find_package. `cmake/muxsources.cmake` defines `-D_ICU_` only when
      `ICU_FOUND`, and without that define `SWMgr::isICU` is false - so
      BibleTime calls `qFatal("SWORD library is required to be built against
      ICU!")` the moment it starts, after a build that succeeded, installed
      cleanly and passed verify. The recipe now MEASURES the built library for
      all nine sonames the installed one carried and refuses to package a
      sword that is quieter.
    - minerva's lint caught `/usr/etc/sword.conf` (the lint exists because six
      packages did this and "edits to /etc are silently ignored by bluez, cups
      and others"). Fixed with `-DSYSCONF_INSTALL_DIR=/etc`, which also feeds
      the compiled-in `GLOBCONFPATH`, so setting only one of the two would have
      been worse than leaving it. Checked first: the file held only a default
      `DataPath=/usr/share/sword` stub, nothing user-authored, and
      /etc/sword.conf did not exist.

  Verified: 293 files against the installed 293, and an identical NEEDED set.

A sweep of all 326 recipes for the same class of defect - a lower-case
variable used but never assigned - found only these two as real. The other two
hits were the checker's own fault: `cemu`'s `dest` IS assigned, just after a
semicolon rather than at line start, and `xcb-util-xrm`'s `${includedir}` is
inside single quotes as literal autoconf text.

---

## pacman debris inside athenadria-base

pacman holds nothing and cannot: no `pacman`/`pacman-key`/`pacman-conf`/
`makepkg`/`repo-add` binary, no `libalpm`, no `/var/lib/pacman` database, no
`/var/cache/pacman`, no `/etc/pacman.conf`. Minerva is the only package
manager and the only thing that can own a file. The `origin=pacman` field in
some records is Minerva's note of provenance, not a second manager.

What remains is 130 records still shipped by `athenadria-base`:

    127  translation catalogues (pacman.mo, libalpm.mo, pacman-scripts.mo)
      1  /usr/bin/pacman-db-upgrade - a bash script on PATH; inert, it dies on
         line 33 for a missing /usr/share/makepkg/util/message.sh
      1  /usr/share/bash-completion/completions/pacman-key -> pacman, a symlink
         whose target does not exist: ALREADY DANGLING
      1  /usr/share/makepkg-template, an empty directory

**OPEN, and the user has asked for it to be done.**
`tools/remove-pacman-debris.sh` is written and its refusal gate is
tested: it declines while a build is in flight. Checked already - no other
package owns any of the 129 file/link paths. It backs up both the records and
the files themselves before removing anything, and its re-export also clears
the export athenadria-base has owed since the cascade-order deploy.

vim's `/usr/share/vim/vim92/syntax/pacmanlog.vim` is NOT part of this: it is a
syntax file for reading pacman logs and legitimately belongs to vim.

---

## Deferred by the user, on purpose

- **~~Alpaca does not open.~~ CLOSED 2026-10-24 - it opens.** This entry stood for a day
  saying Alpaca would not open, written without the program ever having been
  run, because running it meant putting a window on the user's live desktop. It was run on
  2026-10-24, from the command line and then through `i3-msg exec alpaca`,
  which is the same path rofi's drun uses. It starts in about 8 seconds and
  draws its "Welcome to Alpaca" screen; a screenshot of the window confirmed
  it, and the user confirmed it independently. Nothing was changed to fix it.

  Two things are worth keeping from it. The first is that the audit was
  RIGHT: it said the failure was not a missing dependency, and it was not a
  missing dependency. The second is why it looked broken - **8 seconds with
  no feedback**. i3 draws nothing while an application starts, and Alpaca's
  `.desktop` sets `StartupNotify=true`, which i3 does not act on. An
  application that takes that long to appear is indistinguishable from one
  that never appears. If other applications get reported as "not opening",
  time them before looking for a defect.

  The lesson is the one already in the register: an unrun program is not a
  broken program, and the cost of running it was one window.

---

## Leaked RUNPATHs - the same bug in three packages

A compiled program can carry a note inside it, the RUNPATH, saying "look for
my libraries here first". Three packages had that note pointing at the
temporary directory they were built in - a directory deleted the moment the
build finished. Harmless today only because the loader falls through to
`/usr/lib` and finds everything anyway; wrong in principle, and dangerous the
day a directory with that name exists again.

`minerva`'s lint catches this (`_leaked_runpaths`, added 2026-10-10 in
b3eb752). It did not exist when two of the three were installed, which is why
they were never caught.

- **FIXED (recipe) / OPEN (install)** `wxwidgets` 3.3.4 - `--disable-rpath`
  added to the recipe; it now builds and lints clean. Upstream configure sets
  `DYLIB_RPATH_FLAG="-Wl,-rpath,$(wx_top_builddir)/lib"` by default. The
  *installed* 3.3.3 has the same defect frozen at Arch's own builder path,
  `/home/builder/pkgbuilds/wxwidgets/src/wxWidgets-3.3.3/lib`: it came from
  pacman (`origin=pacman` in its db meta) and was never built here, so the
  upgrade repairs it. **Installing it is blocked by cemu** - see below.
- **OPEN** `ruby` 3.4.12 - `--disable-rpath` added to the recipe, not yet
  built. Ruby's configure documents `--enable-rpath` as "embed run path into
  extension libraries. enabled by default", and all 61 extension `.so` files
  pick up the build tree. The installed 3.4.11-2 has it too, pointing at
  `/var/tmp/minerva/ruby-3.4.11-2/ruby-3.4.11`; it was installed 2026-10-08,
  two days before the lint existed.

Both switches also stop the build handing an rpath of `/usr/lib` to
consumers, which costs nothing: `ldconfig -v` reports `/usr/lib: (from
<builtin>:0)`, a default search directory of the dynamic loader.

---

## A failed cascade left a recipe ahead of the system - FIXED 2026-10-24

Two defects previously written off as cosmetic combined to record an upgrade
that never happened.

1. The cascade failure path restores the system but not the recipe, so after
   the wxwidgets cascade failed on 2026-10-23 its recipe said 3.3.4 while
   3.3.3 stayed installed.
2. `update.upgrade()` decided whether there was anything to do by comparing
   the target to the RECIPE's version. `newer("3.3.4", "3.3.4")` is False, so
   it printed "already at or ahead of 3.3.4", returned None and **exited 0**.
3. `update-20261023.sh` trusted that exit status, printed `ok: wxwidgets
   3.3.4` and wrote wxwidgets into its state file - so it would never retry.

`minerva verify` could not catch this and was never wrong: it compares
installed files to the database record, and a package nobody touched verifies
perfectly. What lied was the record of what had been done.

Three fixes, because any one alone leaves the hole open:

- **root cause** `upgrade()` now reads the installed version from the database
  and compares against that, and says so when a recipe has drifted ahead of
  the system.
- **safety net** the update script confirms the installed version actually
  moved before recording a package as done. Checked in both directions on
  live data: it fires on wxwidgets (3.3.3 vs 3.3.4) and passes imagemagick,
  cemu and firefox, including imagemagick's awkward `7.1.2-34-1`.
- **prevention** the script snapshots the recipe before `--build-only` bumps
  it and restores it if the cascade fails, so the drift cannot be created.

Still **OPEN** in minerva itself: `cascade.run()` does not restore a recipe
bumped by its caller, because it never bumped it. The script compensates, but
any other caller of `--build-only` followed by `cascade` has the same hazard.

---

## That upgrade path builds the same package three times

For a soname-changing upgrade, `update-20261023.sh` builds the target
**three** times: once in `minerva upgrade`, which then refuses to install;
once in `minerva upgrade --build-only`, whose artifact is thrown away since it
runs only to bump the recipe so the cascade builds the right version; and once
inside `minerva cascade`. Serially that was roughly 105 minutes of compiling
for one package.

**OPEN.** The `-j` fix takes most of the sting out of it, but the second build
is pure waste. A `minerva upgrade --bump-only` that writes the recipe without
building would remove it.

---

## Builds used one core out of eight

`minerva` set no `MAKEFLAGS`, and 112 of the recipes call a bare `make` while
only 26 pass `-j` themselves. Measured, not assumed: wxwidgets 3.3.4
compiling at load average 1.03 with a single `cc1plus` at 100%.

- **FIXED** 2026-10-24. `MAKEFLAGS=-j$(os.cpu_count())` set in
  `Recipe.run()`, the one place that owns the build environment, and
  deployed. A `-j` on a recipe's own `make` line still wins, so the 26 are
  unaffected.

Proven functionally before deploying, rather than by reading the diff:

    before   MAKEFLAGS seen by build() = [UNSET]   jobs make will run = 0
    after    MAKEFLAGS seen by build() = [-j8]     jobs = 1 -j8 --jobserver-auth=fifo:...

The jobserver is the part that matters: make is running parallel, not merely
holding a string. Deploying cost a re-record of four digests (both modules and
both bytecode files) and a 2.9 GiB re-export of `athenadria-base`, after which
the audit read `324 match the installed system, 0 owing an export`.

---

## icu 79 would break BibleTime - BLOCKER REMOVED 2026-10-24

**Resolved.** `/usr/bin/bibletime` and its 113 companions were carved out of
`athenadria-base` and now belong to a `bibletime` 3.2.0-1 package built from
source. The source build drops the direct icu link entirely - BibleTime does
not use ICU itself, it requires SWORD to have it, checked at runtime, and
libsword does. Measured after the swap:

    athenadria-base needs libicu*   NO - clear
    bibletime needs libicu*         NO - clear
    still on icu .so.78             alpaca-python-deps, boost, harfbuzz,
                                    libical, libpsl, libspelling, libxml2,
                                    sword, webkitgtk   <- all nine have recipes
    verify                          325 package(s) checked, 0 with problems

So icu 78 -> 79 is now an ordinary cascade. `harfbuzz` 15.0.0 and
`imagemagick` were queued behind it; imagemagick has since landed on its own.

The swap was gated rather than trusted: the artifact's 114 paths were
re-derived and compared to base's, both ways, with a refusal if they
differed; every other package was checked for a competing claim on those
paths; only `f` records were removed, never the 6 directory records, because
directories are legitimately co-owned (xorg-server and xorg-xwayland both
record /usr/share/man/man1). One of those gates earned its place by catching
this tool's own bug - MANIFEST, MINERVA and RECIPE are metadata at the
archive root, not installed files, and a filter that stripped a "root" prefix
without requiring it let them through as a false difference.

**Still OPEN, and the reason a patch exists in bibletime's recipe:** Qt6 here
is built without ICU (`icu` appears in Qt6Core's
QT_DISABLED_PRIVATE_FEATURES, and libQt6Core.so.6 links no icu at all).
BibleTime makes that a fatal configure error; the recipe downgrades it to a
warning because satisfying it is impossible today - Qt6 comes from
`athenadria-base`, which owns libQt6Core.so.6 and has no recipe. A `qtbase`
recipe exists at the same 6.8.4 but is not the installed provider, so
building a Qt6 WITH icu is its own large job, the same shape as this one.
It changes no runtime behaviour: Qt's ICU use is internal, so the binary this
replaced already ran against this icu-less Qt6.

---

## The old account of the icu blocker

`icu` 79 drops the `.so.78` sonames that ten installed packages load. Nine of
them have recipes and cascade normally. The tenth is `athenadria-base`, which
has **no recipe at all** and cannot be rebuilt by minerva - so the update
script's guard was right to stop, though its stated reason ("would also
rebuild athenadria-base") is not quite the real one.

Its entire exposure is **one file out of 62,752**: `/usr/bin/bibletime`, found
by scanning every file in the package for the literal soname rather than
trusting the package-level dependency record.

- **DECIDE/OPEN** The user uses BibleTime, so the order is: package
  `bibletime` from source as its own recipe first (it is currently trapped
  inside the 2.9 GiB base blob, which is why it cannot absorb a soname
  change), then upgrade icu and cascade. `harfbuzz` and `imagemagick` are
  queued behind icu and move with it.

This is the same trap as `cemu`/`fmt` below, with one crucial difference:
bibletime is open source and buildable, so it is fixable.

---

## cemu blocks every library upgrade - FIXED 2026-10-24

**Resolved.** `cemu` 2.6-5 is built from upstream source; `minerva verify` is
324/0 and the binary reports its real version (2.6) for the first time. The
account below is kept because it explains what the recipe's patches are for.

Porting Cemu 2.6 (Feb 2025) to wxWidgets 3.3 took 14 fixes in 8 files, all
genuine defects, now carried as four guarded patches in the recipe. Each gate
was tested in BOTH directions - APPLIED against a fresh download, STALE
against an already-fixed tree - so a patch cannot rot in place after upstream
fixes it.

Two things only the fresh-tree test caught: the rewrite count was 9, not the
10 claimed (the figure came from adding a regex's 7 hits to 3 compiler errors,
but only 2 of those 3 were that defect), and the progress line had the count
hardcoded as text rather than read from the variable.

The old account:

`cemu`'s recipe did not build Cemu. The patched source tree it was once
built from is gone, so release 3 onwards **repacks the already-installed
binary verbatim** (`cp -a /opt/cemu/Cemu_release`). Rebuilding therefore
reproduces a binary with the *old* `NEEDED` entries, and any cascade that
tries to move a library it links can never converge.

This has now bitten twice:

- `fmt` 11 -> 12, on 2026-10-20.
- `wxwidgets` 3.3.3 -> 3.3.4, on 2026-10-23. Fourteen sonames move
  `.so.3 -> .so.4`; cemu is the only dependent; the cascade built both,
  checked the result, found cemu still demanding five `.so.3` names, and
  rolled the whole set back. Verify stayed 324/0.

**It is not two isolated cases.** That binary links **46 libraries**, all of
them system packages (boost 1.92, glslang 16, libzip 5, harfbuzz, openssl,
SDL2, pugixml, hidapi, libusb, speexdsp, gtk3, ...). Every future soname bump
in any of them hits the same wall. Shipping a compatibility package per
soname would mean doing it 46 more times.

- **DONE** The permanent fix was to build Cemu from upstream source as a
  real recipe. Upstream's latest release *is* v2.6 (2025-02-06), the version
  installed, so this is not a version chase - it produces a binary that links
  the libraries this system actually has. All 46 runtime dependencies are
  already installed, which is strong evidence the source build will work: the
  current binary was linked against them here.
- The cheaper alternative is a libs-only compat package built from wxwidgets
  3.3.3 staging only the `.so.3` files (plus `options=(nodev)`, since it
  would ship shared libraries with no headers), and the same for
  `libfmt.so.11`. No file collides, because the versioned filenames differ.
  It unblocks immediately and must then be repeated as other libraries move.
- **OPEN** `cemu`'s recipe has no `watch=`, so minerva cannot even check it
  for updates (`upstream.json` records `error: no watch= in recipe`).

---

## fmt's recipe disagrees with what is installed

A consequence of the cascade-rollback defect below, and live right now:

    /var/lib/minerva/recipes/fmt/recipe    version 12.2.0  release 1
    /var/lib/minerva/db/fmt/meta           version 11.2.0  release 1

So `minerva outdated` saw fmt as current when the system had 11.2.0.

**FIXED** 2026-10-24 - the store recipe was restored from the repo's
committed copy (11.2.0, and no `sha256` line, which is how it was written).
`minerva outdated` now reports `fmt 11.2.0 -> 12.2.0` again.

---

## Packages loading libraries nothing provides

Reported by every `minerva measure`. Six packages, each a real dangling
reference, none yet investigated one by one:

- `athenadria-base`: `libOpenImageIO.so.3.1`, `libOpenImageIO_Util.so.3.1`,
  `libcrypto.so.1.1`, `libcrypto.so.3`, `libgdk-x11-2.0.so.0`,
  `libgtk-x11-2.0.so.0`, `liboslcomp.so.1.15`, `liboslexec.so.1.15`,
  `libtbb.so.12`
- `blender`: `libamdhip64.so.7`, `libtinfo.so.6`, `libze_loader.so.1`
- `libreoffice`: eleven KF5/Qt5 libraries plus `libjawt.so`
- `libsoup`, `webkitgtk`: `/usr/lib/libsqlite3.so`
- `visual-studio-code`: `libcrypto.so.3`, `libwebkit2gtk-4.1.so.0`

**OPEN.** Each needs the same treatment icu's just got: find which *file*
carries the reference, then decide whether the package is broken, or the
reference is dead weight in a binary nobody runs. The `libsqlite3.so` two are
already understood - sqlite ships with no SONAME (see below).

---

## IVPN was a .deb repack carrying three more blobs - FIXED JD 2461339

`ivpn` 3.15.15-2 unpacked the upstream .deb and vendored prebuilt
dnscrypt-proxy, obfs4proxy and v2ray inside /opt/ivpn. Release 4 compiles the
daemon and CLI from ivpn/desktop-app; the three helpers are their own
from-source packages; all four carry sha256 digests. Installed, daemon
restarted onto it, `minerva verify` clean (336 / 0).

- **OPEN** `/usr/sbin/ivpn-service` is a second, stale copy of the daemon
  owned by `athenadria-base`. Nothing runs it - the unit starts
  `/usr/bin/ivpn-service`, owned by `ivpn` - but it is a dead binary on PATH
  until base is carved again. Same for the `/usr/local/bin/ivpn` symlink.
- **OPEN** Split tunnel (`ivpn exclude`) has not been tried against Firefox,
  which now starts through firejail.

---

## The app menu and its icons

- **FIXED JD 2461339** Htop, QEMU and WiiUDownloader showed stock icons.
  `athenadria-rice` 1.0-4 adds their recoloured icons to both themes and
  teaches `make_rice_icons.py` where WiiUDownloader's art is; its hand-made
  .desktop now names the icon instead of an absolute SVG path. Installed,
  verify 336/0, all 35 menu entries screenshotted in rice colours, day and
  night.
- **OPEN, not understood** rofi does not use icons from
  `~/.local/share/icons/hicolor` for htop and qemu, although the files exist,
  the directory has a valid index.theme and an up-to-date cache. The switcher
  copies recoloured icons there for exactly this purpose, so whatever else
  relies on that path may be silently stock too. Worked around by putting
  icons in the system themes; the cause is unknown.
- **OPEN** btop, Audacity and Timeshift are recoloured but nearly invisible on the night
  tiles: their art is dark, the ramp maps dark to deep lapis, and the tile is
  deep lapis. A contrast floor in `make_rice_icons.py` would fix every such
  icon at once.
- **OPEN** `athenadria-appcheck` fails `qemu.desktop` for having no Exec line.
  That file is qemu's own `NoDisplay=true` icon stub and is meant to have
  none; appcheck should skip NoDisplay entries.
- **OPEN** WiiUDownloader's menu entry is a hand-made copy in
  `~/.local/share/applications`, because the user flatpak export directory is
  not on this session's XDG_DATA_DIRS. Fixing XDG_DATA_DIRS would retire it.

---

## athenadria-base packaging defects

Carried forward from earlier sessions, each verified then.

- **OPEN** sqlite ships with **no SONAME**, which is why `libsoup` and
  `webkitgtk` appear to load an unprovided `/usr/lib/libsqlite3.so`.
- **OPEN** Codec libraries ship with no headers and no `.pc` files: vorbis,
  FLAC, theora, lame, mpg123, lcms2, dav1d, v4l2. Fix is dev-files-only
  companion packages. **Never `--force`.**
- **OPEN** `curl` is not an installed package: `/usr/bin/curl` and
  `/usr/lib/libcurl.so` belong to `athenadria-base`, so it is excluded from
  every update run. Same fix: a dev-files-only package.

---

## More than half the recipes do not verify what they download

`build.fetch()` only checks a digest when the recipe carries one:

    sums = recipe.sha256 if verify else []
    want = sums[i] if i < len(sums) else None
    ...
    if want:
        got = pkg.hash_file(dest)

With no `sha256=` line there is no `want`, so the download is accepted
**unverified and silently** - no warning, no refusal. Counted, not estimated:

    recipes: 326   with sha256: 142   without: 184

Recounted JD 2461339: the STORE has 338 recipes, 153 with sha256 (the repo
copy shows 138, because of the drift below). The figure above was most
likely a store count as well; how it was taken was not recorded.

A recipe gains its digest the first time `minerva upgrade` bumps it, because
`bump()` records what arrived. Recipes that have never been upgraded therefore
have never had one. The consequence is that a build fetches a tarball over the
network and trusts whatever comes back - a corrupted or substituted mirror
would be compiled and installed without complaint.

- **OPEN** Two halves to a fix: make minerva say something when a recipe has
  sources and no digest (a loud warning at least; a refusal is the stronger
  position), and record digests for the 184. Only 14 source tarballs are still
  in `/var/cache/minerva/sources`, so most would have to be re-fetched to be
  pinned - which is worth doing deliberately rather than quietly.

---

## minerva's own defects

- **OPEN** A failed cascade restores the system and the database but leaves
  the **build artifact** it produced in `/var/cache/minerva/packages`. The
  cache then describes a system that was rolled back. This is how
  `cemu-2.6-4.mnv.zst` came to exist on 2026-10-20, and it is how
  `xorg-server-21.1.25-1.mnv.zst` sat in the cache tonight holding the
  pre-fix file list.
- **OPEN** The non-cascade failure path logs "recipe restored to its previous
  version"; the **cascade** path restores the system but **not the recipe**.
  After the failed fmt cascade, fmt is installed at 11.2.0 while its store
  recipe says 12.2.0.

---

## Deferred packages, each needing a human

- **OPEN, now unblocked** `fmt` 12 - cemu was the only thing linking fmt and
  it now builds from source, so the cascade can converge. Not yet attempted.
- **DECIDE** `visual-studio-code` - source is a `latest` redirect on purpose;
  Microsoft's real URL embeds a commit hash and timestamp not derivable from
  `${version}`. Needs `version=` and `sha256` by hand, every time.
- **DECIDE** `ollama` - 15 sources, so minerva refuses to auto-bump, correctly:
  `_llamacpp=b11232` must match the new ollama's `LLAMA_CPP_VERSION` and
  nothing checks that for you. Separately, the installed build is CUDA and
  **this box has no NVIDIA card at all**, so its GPU backend is dead weight
  here.

---

## Repo / store drift

- **OPEN** `minerva` reads recipes from `/var/lib/minerva/recipes` and bumps
  versions there in place as it upgrades, so the **store leads and the repo
  lags** - 39 recipes differ as counted on JD 2461339, none of them changed
  that day except `athenadria-rice`, whose newer copy is the repo's and
  waits on an install (store mesa 26.2.5 vs repo 26.2.4,
  nettle 4.0 vs 3.10.2, xorgproto 2026.1 vs 2025.1, and more). The repo needs
  catching up **from** the store, then committing.
- **Do NOT run `tools/sync-recipe-store.sh`** to fix this: it copies
  repo -> store and would revert every one of those bumps.

---

## Hardware / kernel

- **OPEN** The `7.2.8-pm5` kernel is built - and `7.2.8-pm6` still is -
  `CONFIG_CPU_FREQ_DEFAULT_GOV_USERSPACE=y`, and the `userspace` governor only
  moves when something tells it to. On this box nothing did, so every core sat
  at 3.2-3.8 GHz at idle. `athenadria-cpu-governor.service` is a complete
  runtime workaround; the source fix is
  `CONFIG_CPU_FREQ_DEFAULT_GOV_SCHEDUTIL=y` next time a kernel is built for
  any other reason.
- **OPEN** The pm6 install never put `System.map-7.2.8-pm6` in /boot (only
  pm5's is there). `athenadria_boot` refuses a kernel with no System.map, so
  **an install made from this machine today would fail at the kernel step**.
  `tests/test_boot.py` reports it: "7.2.8-pm6 is installable - sysmap does not
  exist". The file is in the kernel build tree; copying it to /boot fixes it.
  Found JD 2461339; it fails identically on the commit before that day's work.
- **OPEN** `tests/test_boot.py` "the NVIDIA modules are in the tree that gets
  copied" fails on the AMD desktop, which has no NVIDIA modules by design. The
  test assumes NVIDIA hardware; it should check for the modules only where
  the hardware is NVIDIA.
- **OPEN** `athenadria-profile-cpu` reads
  `/sys/firmware/acpi/platform_profile`, which exists on the Legion and not on
  this AMD desktop, so the service runs every boot and silently does nothing
  here. Harmless now that the governor service exists, but it is a no-op
  pretending to be a mechanism.
