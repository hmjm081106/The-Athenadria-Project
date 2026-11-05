# Minerva: what is where

5,652 lines in 21 files. Nothing imports anything above it in this list, so you
can read it top to bottom and never need a file you have not met yet. The
ordering is checked mechanically by `tests/test_layering.py`, which fails if
a module grows an import this list does not allow.

## The foundations (no dependencies on anything else in Minerva)

| file | lines | what it does |
|---|---|---|
| `version.py` | 95 | Compare two version strings. Is 12.2.0 newer than 11.2.0. |
| `elf.py` | 216 | Read a binary: its soname, its `DT_NEEDED`, its `RUNPATH`. **This is the foundation of everything Minerva claims to know.** |
| `pkg.py` | 259 | The `.mnv.zst` archive format, and file hashing. |
| `db.py` | 302 | The installed-package database in `/var/lib/minerva/db`. One directory per package. Also `VOLATILE`: the paths whose recorded digest is *expected* to go stale. |
| `recipe.py` | 231 | Parse a recipe by asking bash what it defines. |
| `diagnose.py` | 143 | Match a failed build's output against known error shapes. Pure data + regex. |

## Built on those

| file | lines | needs | what it does |
|---|---|---|---|
| `deps.py` | 147 | elf | What one package links against, measured. |
| `index.py` | 200 | db, elf | Which package provides which soname. |
| `graph.py` | 516 | db, elf | `why`, `orphans`, `stale`, `diff`, and graph snapshots. |
| `watch.py` | 302 | version | Ask upstream what the latest release is. |
| `build.py` | 270 | diagnose, elf, pkg | fetch → unpack → prepare() → build() → stage() → archive. |
| `adopt.py` | 358 | db, pkg | Take ownership of files installed by something else. |
| `export.py` | 271 | db, pkg | Rebuild a `.mnv.zst` from what is **already installed**, instead of from source. This is how install media gets a package for all 299 when only 132 were ever cached. |
| `transaction.py` | 501 | db, deps, index, pkg | Install or remove **atomically**, with rollback. |

## The top

| file | lines | needs | what it does |
|---|---|---|---|
| `update.py` | 261 | build, db, pkg, watch, version | Bump a recipe's version, refetch, rebuild, install. |
| `cascade.py` | 188 | build, db, deps, graph, index, transaction | Rebuild a package **and everything that links it**, as one transaction. |
| `sentinel.py` | 155 | db, transaction, update, provenance | The system reading **itself**, through its package manager: integrity, provenance, failed services, disk. `minerva sentinel`. Read-only; the control plane's senses. |
| `cli.py` | 949 | everything | Argument parsing and output. Nothing clever lives here. The subcommands are declared in six topical groups; `build_parser()` assembles them and `main()` is five lines. |

## Where to look when something breaks

| symptom | start here |
|---|---|
| a build fails | `build.py`, then the log in `/var/tmp/minerva/<pkg>-<ver>-<rel>.log` |
| "no longer provides libfoo.so.N" | `index.py` and `transaction.py` — this guard is working as intended |
| a package's deps look wrong | `elf.py` first. Everything downstream inherits its mistakes. |
| an upgrade does not move the version | `update.py`. `cascade.py` rebuilds; it does **not** bump versions. |
| a rollback left bad data | `transaction.py` — `_snapshot_db` and `_remeasure` exist because it did, once. |
| a recipe patch stopped working | run the build and read the `prepare()` lines. A `STALE:` line means upstream fixed it. |
| an exported package is huge | `export.py` - it must hardlink into the stage, not copy. `/usr/libexec/git-core` is 146 names on one inode: copied, git goes from 140 MiB to 3 GiB. |
| an **installed** package is huge, though its archive was small | `pkg.Archive.extract` - the hardlink half. It rewrote `member.name` to strip the `root/` prefix and left `member.linkname` carrying it, so tarfile could not find the target and silently extracted a full copy of it. Both halves have to hold, or the archive stores one inode and the install makes 146. |
| a package installs but nothing can find it | `build.py` lint. Files under /usr/local mean --prefix=/usr was ignored; Minerva owns /usr. One stray `#` mid-line in a recipe commented out the prefix and lcms2-dev's first build landed entirely in /usr/local. |
| a package runs on the machine that built it and nowhere else | `build.py:_leaked_runpaths`. A RUNPATH naming the build tree, which is what you get building against a scratch prefix instead of installed dependencies - the only way to build a new chain without root. `$ORIGIN` and /usr are fine; /tmp, /home and the stage are not. |
| an exported package is refused | a file no longer matches its recorded digest. That is `minerva verify`'s complaint too, and exporting anyway would ship a package that lies about itself. |
| `verify` calls a working system damaged | `db.VOLATILE`. Caches generated from other packages' files - `gschemas.compiled`, the icon caches, `ld.so.cache` - are stale by design the moment anything else is installed. They were reported as **modified**, so `athenadria-base` was permanently "2 modified". They are now their own category. |
| an export refuses something that is not wrong | `export.py` must classify a path the way `transaction.verify` does. A device node, a file since replaced by a symlink, and a record with no digest are all **unverifiable, not modified**. The first 299-package run refused `libfuse` and `athenadria-base` for exactly those, because export had its own weaker rule. |

## Where the long functions are, and which are long on purpose

`elf.py:_parse_data` is the longest at 119 lines and is **meant to be**. It is
a two-pass walk over the dynamic section sharing eight locals — the offsets,
the endianness, the string table's bounds. Splitting it means either eight
parameters or eight attributes on `self`, and either one makes a binary parser
harder to follow, not easier. The two passes are documented in place.

`export.py:_stage_one` is a dispatch over record kinds where every branch is
short and the length is the reasoning beside each one. `transaction.py:remove`
and `cascade.py:run` are ordered sequences whose steps cannot be reordered;
naming each step would add indirection without adding a seam.

## Two rules that keep it honest

**Measured, not declared.** Minerva never trusts a recipe's claim about what a
package needs. It reads the binaries. Every "what depends on what" answer comes
from `elf.py`, which is why they are right even when upstream's metadata is not.

**Refuse rather than guess.** If a recipe defines a phase Minerva does not run,
it is an error, not a shrug. If a source's digest does not match, the build
stops. The failure modes that cost the most time were all cases where Minerva
accepted something and quietly did nothing with it.

## Before you change anything

    python3 minerva/test_minerva.py

24 tests, no framework, no dependencies. Every one is a bug that actually
happened — if one fails, you have reintroduced something that already cost an
evening to find.

It tests **whichever copy it ships with**, resolved from `__file__`. It used
to hardcode `sys.path.insert(0, "/usr/lib")`, so a checkout's own suite tested
the *installed* package and reported success for code it had never loaded.

The wider suites live in `tests/` and cover the installer as well:

    python3 tests/test_export.py      python3 tests/test_layering.py
    python3 tests/test_verify.py      python3 tests/test_packages.py
