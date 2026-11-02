# Writing a Minerva recipe

335 recipes exist in this tree and nothing explained how to write one. This
does.

A recipe is a **shell file**. Metadata is plain variables; the work is done by
shell functions. That is deliberate: building software from source *is*
running shell commands, and a format that pretends otherwise leaks the moment
a package needs something unusual.

---

## The smallest recipe that works

`recipes/dejavu-fonts/recipe`, in full:

```sh
name=dejavu-fonts
version=2.37
release=1
summary="DejaVu fonts"
license="custom"

sources=(https://sourceforge.net/projects/dejavu/files/dejavu/${version}/dejavu-fonts-ttf-${version}.tar.bz2/download)

stage() {
    cd dejavu-fonts-ttf-$version;
    install -d "$STAGE/usr/share/fonts/dejavu";
    install -m644 ttf/*.ttf "$STAGE/usr/share/fonts/dejavu/"
}
```

Fifteen lines. There is no `build()` because fonts are not compiled. There is
no `sha256=()` because this was written before that was enforced — a new
recipe should have one.

---

## What Minerva reads

Only these. Anything else you set is an ordinary shell variable the recipe can
use, but Minerva will not look at it.

**Scalars**

| field | required | what it is |
|---|---|---|
| `name` | yes | the package name; must match the directory |
| `version` | yes | upstream's version |
| `release` | yes | **your** revision of the packaging. Bump on every change. |
| `summary` | no | one line, shown by `minerva info` |
| `homepage` | no | upstream's page |
| `license` | no | free text |
| `watch` | no | how `minerva check` finds new releases |
| `watch_pattern` | no | a regex to pull the version out of what `watch` returns |

**Arrays**

| field | what it is |
|---|---|
| `sources=()` | URLs to fetch, or filenames relative to the recipe directory |
| `sha256=()` | one digest per source, same order. Checked before anything is unpacked. |
| `needs_build=()` | build-time dependencies, for a planner that cannot measure them |
| `needs_run=()` | runtime dependencies ELF measurement cannot see |
| `options=()` | `local`, `nodev`, `staticlibs` — see below |

`release` is the one people forget. Minerva keys an archive on
`name-version-release`, so editing a recipe without bumping `release` produces
a package that claims to be one that already exists.

---

## The three phases

Minerva runs them in this order, and **only** these three. Defining any other
function is rejected, not ignored.

```
fetch → verify digests → unpack → prepare() → build() → stage() → archive → lint
```

- **`prepare()`** — patch the extracted source. Optional. Use `needs_patch`.
- **`build()`** — configure and compile. Optional (fonts, blobs, symlinks).
- **`stage()`** — install into `$STAGE`. **Required.** A stage that produces
  no files is an error.

### `$STAGE` is the whole discipline

`$STAGE` is a scratch directory that becomes the package root. A build never
touches the live system. `make install` becomes:

```sh
make DESTDIR="$STAGE" install
```

and a hand-installed file becomes `"$STAGE/usr/bin/thing"`, never
`/usr/bin/thing`. If a recipe writes outside `$STAGE`, it has modified the
machine it was built on and the package will not contain the result.

---

## `options=()`

Three values, each switching off a lint rule that exists for a reason. All
three are declarations: an accident cannot declare itself, so only the
declaration is believed.

- **`local`** — this package installs under `/usr/local`. Minerva owns `/usr`;
  `/usr/local` is for Athenadria's own software. Without this flag, a file
  under `/usr/local` means the build ignored `--prefix=/usr`, which is how
  `lcms2-dev` once landed entirely in the wrong place after a stray `#`
  commented out its prefix. Used by `athenadria-dos`, `athenadria-qemu`,
  `orrery`, `minerva3d` and friends.

- **`nodev`** — this package ships a shared library on purpose with no headers
  and no `.pc` file. Normally that is a defect: a library nothing can build
  against. It is how `libx264` became unusable here.

- **`staticlibs`** — ships `.a` files deliberately.

---

## Patching upstream, without the patch rotting

Do not use bare `sed`. Use `needs_patch`, which Minerva defines before
sourcing the recipe:

```sh
needs_patch "LABEL describing the DEFECT" 'shell test that is TRUE when broken'
```

True means the defect is present and the patch should run. False means
upstream fixed it — and Minerva then prints `STALE: LABEL` instead of letting
a dead patch sit in the recipe forever. From `recipes/dosbox-staging/recipe`:

```sh
if needs_patch "resources/shaders/meson.build omits the _internal shader dir" \
               '! grep -q "_internal" resources/shaders/meson.build'; then
    sed -i "s|^resource_dirs = \[|resource_dirs = [\n    '_internal',|" \
        resources/shaders/meson.build
fi
```

Write the test so it describes the **damage**, not the fix. `! grep -q
_internal` is true exactly when the file is missing the entry — so the day
upstream adds it, the recipe says so.

---

## The lint gates

A build that compiles can still be refused. Each of these caught a real
failure on this system:

| gate | what it means |
|---|---|
| files under `/usr/etc` | the build ignored `--sysconfdir=/etc`; edits to `/etc` will be silently ignored at runtime. Six packages here did this. |
| files under `/usr/local` without `options=(local)` | the build ignored `--prefix=/usr`; nothing will find the software |
| a `.so` with no headers and no `.pc` | nothing can ever build against it |
| a RUNPATH naming the build tree | the binary runs on the machine that built it and nowhere else |
| `stage()` produced no files | the install step did nothing |

---

## The workflow

**Minerva builds from the recipe STORE, not from this repository.** A recipe
fixed here and not copied there does nothing at all — that is how the
xorgproto header fix failed twice in a row.

```sh
# 1. write it
mkdir -p recipes/thing && $EDITOR recipes/thing/recipe

# 2. copy it to the store, which is what minerva reads
sudo rm -rf /var/lib/minerva/recipes/thing
sudo cp -a recipes/thing /var/lib/minerva/recipes/thing

# 3. build - a PATH, not a name
sudo minerva build /var/lib/minerva/recipes/thing/recipe

# 4. install the archive it produced
sudo minerva install /var/cache/minerva/packages/thing-1.0-1.mnv.zst

# 5. check
minerva info thing
minerva files thing
minerva verify
```

The build log is at `/var/tmp/minerva/<name>-<version>-<release>.log` and is
the first place to look when something fails.

---

## Traps that have actually cost time here

- **`minerva build` takes a path, not a name.** `minerva build thing` will not
  work.
- **The store, not the repo.** See above. It has bitten more than once.
- **Bump `release`.** Otherwise the archive collides with the existing one.
- **A digest mismatch is a refusal, not a warning.** Sources are verified
  before anything is unpacked.
- **`$STAGE` or nothing.** A recipe that writes to `/usr` directly has
  modified the build machine and produced an empty package.
- **A symlink carries no `DT_NEEDED`.** ELF measurement cannot see that a
  package of symlinks depends on anything. `recipes/unzip/recipe` checks its
  target exists in `stage()` for exactly this reason — a failed build beats an
  installed dangling symlink.
- **Directories can be shared between packages; files cannot.** Minerva
  refuses a file another package owns. Check first with `minerva owns /path`.

---

## What Minerva cannot package

It builds software from source for this system. It is not a general installer.

A Windows application is the clear case: there is nothing to compile for
Linux, so a "package" of one would really be a package of Wine plus a prefix
plus a downloaded binary — three things that belong to three different
systems, none of which Minerva's ELF-based dependency tracking can reason
about. Wine itself is a perfectly good thing to package. What runs *inside*
it is not.

---

## A worked example

`recipes/unzip/recipe` is the simplest real one written recently: no sources,
no compiler, a `stage()` that checks a precondition and makes two symlinks,
and a long comment explaining why the package exists at all. Read it
alongside `recipes/dejavu-fonts/recipe` (install files) and
`recipes/dosbox-staging/recipe` (fetch, patch six upstream defects, meson
build, DESTDIR install). Between them they cover most of what a recipe ever
has to do.

---

## Reproducibility: the stage-0 seed, and rebuilding everything above it

The goal is that a clean clone of this repository, plus a small pinned seed,
can rebuild Athenadria's package set from verified sources and prove the result
matches. That splits into two tiers.

### Stage 0 — the seed (not yet buildable from this repo)

Eleven installed packages have **no recipe here**, so they cannot be rebuilt
from the tree. They are the reproducibility boundary — the "stage 0" seed that
everything else is built on top of:

| package | why it is a seed, not a recipe |
|---|---|
| `athenadria-base` | the original LFS root, ~62k files in one archive; never had a recipe. Being carved down package by package (`curl`, `bibletime` already out). |
| `blender`, `libreoffice` | very large GUI apps adopted as built binaries |
| `go`, `node`, `jdk21`, `jdk25` | language toolchains adopted as binaries |
| `openssh` | adopted binary — a core daemon, so the best near-term candidate to promote to a real recipe |
| `linux-firmware`, `fakeroot`, `nvidia-src` | adopted binaries (`nvidia-src` is inert on the AMD box) |

Their exact archives are pinned in `STAGE0.sha256sums` (sha256 of each
`.mnv.zst` as installed). Verify a seed cache against it with:

```sh
cd /var/cache/minerva/packages && sha256sum -c /path/to/STAGE0.sha256sums
```

**These artifacts belong off-box**, not in git (they total ~4.3 GB). Keep a
copy somewhere durable; the checksums here are what make a given copy
trustworthy as the seed.

### Everything else — rebuilt from recipes, in order, from pinned sources

The other ~335 packages each have a recipe here, and (once Phase 1 of the
digest work lands) a pinned `sha256` for every remote source, so a rebuild
fetches exactly the bytes the system was built from. `tools/rebuild-all.sh`
drives it: it asks Minerva's cascade planner for the dependency order and
builds each recipe into a fresh cache, from the committed recipes only.

```sh
tools/rebuild-all.sh            # plan + build every non-seed recipe, in order
tools/rebuild-all.sh --plan     # just print the build order and stop
```

The reproducibility procedure, end to end:

```
1. clone this repo
2. install the stage-0 seed, verified against STAGE0.sha256sums
3. tools/rebuild-all.sh
4. minerva verify   # the result should match the running system
```

### Honest status

Tier 2 (rebuild-above-seed) is the achievable part and what the current work
targets. Tier 1 — making `athenadria-base` itself reproducible rather than a
seed — is the long carve: split base into real recipes, and/or script the LFS
bootstrap that produces it. Until then, "reproducible" means *reproducible
above a pinned, checksummed seed*, which is stated plainly here rather than
overclaimed.
