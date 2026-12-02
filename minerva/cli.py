# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
"""Minerva's command line."""

import argparse
import json
import os
import signal
import sys
import time

from . import adopt as adoptmod
from . import cascade
from . import graph
from . import importer
from . import provenance
from . import sentinel as sentinelmod
from . import build as buildmod
from . import db, deps, export as exportmod, index, pkg, transaction, update
from .recipe import RecipeError
from .transaction import TransactionError

VERSION = "0.1.0"


def _need_root():
    """Stop unless running as root, before anything has been changed."""
    if os.geteuid() != 0:
        sys.exit("minerva: this needs root")


def cmd_build(args):
    """build: fetch, compile and archive a recipe. --install also installs it.

    The install is a separate transaction rather than part of the build, so a
    package that builds but will not install leaves a usable archive behind.
    """
    try:
        out = buildmod.build(args.recipe, outdir=args.outdir, keep=args.keep)
    except RecipeError as exc:
        sys.exit(f"minerva: {exc}")
    if args.install:
        _need_root()
        cmd_install(argparse.Namespace(
            target=[out], root=args.root, force=False, dry_run=False))
    return 0


def _resolve_archive(target, outdir):
    """Accept an archive path, or find the newest build of a name."""
    if os.path.isfile(target):
        return target
    if not os.path.isdir(outdir):
        sys.exit(f"minerva: no such package or archive: {target}")
    matches = sorted(f for f in os.listdir(outdir)
                     if f.startswith(target + "-") and pkg.EXT in f)
    if not matches:
        sys.exit(f"minerva: no built archive for {target} in {outdir}")
    return os.path.join(outdir, matches[-1])


def cmd_install(args):
    """install: add archives to the system, one transaction each.

    One transaction per archive, not one for all of them: a failure then
    leaves the earlier packages installed rather than rolling back work that
    succeeded.
    """
    if not args.dry_run:
        _need_root()
    for target in args.target:
        archive = _resolve_archive(target, buildmod.OUTDIR)
        tx = transaction.Transaction(args.root)
        if args.dry_run:
            try:
                p = tx.plan_install(archive)
            except (TransactionError, ValueError) as exc:
                sys.exit(f"minerva: {exc}")
            if p["action"] == "upgrade":
                print(f"would upgrade {p['name']} {p['from_version']} -> {p['version']}")
            else:
                print(f"would install {p['name']} {p['version']}")
            print(f"  files: +{p['added']} added, {p['replaced']} replaced, "
                  f"{p['removed']} removed")
            if p["conflicts"]:
                print(f"  BLOCKED: {len(p['conflicts'])} file(s) owned by another "
                      f"package (needs --force):")
                for path, owner in sorted(p["conflicts"].items())[:10]:
                    print(f"    {path}  ({owner})")
            if p["setuid_lost"]:
                print(f"  WARNING: would drop setuid/setgid from "
                      f"{len(p['setuid_lost'])} file(s)")
            if p["dependents"]:
                print(f"  {len(p['dependents'])} package(s) link this; an soname "
                      f"change would need them rebuilt (install refuses if so)")
            continue
        try:
            tx.install(archive, force=args.force)
        except (TransactionError, ValueError) as exc:
            sys.exit(f"minerva: {exc}")
    return 0


def cmd_remove(args):
    """remove: take packages off the system, atomically.

    Every name is passed to each removal as `removing`, so a set of packages
    that only depend on each other can be removed together without the guard
    objecting to a dependency that is also going.
    """
    if not args.dry_run:
        _need_root()
    database = db.Database(args.root)
    unmeasured = [n for n in database.names() if not database.deps(n).measured]
    if unmeasured:
        print(f"note: {len(unmeasured)} package(s) have never been measured, so "
              f"anything they need is invisible here (run `minerva measure`)")
    removing = set(args.name)
    for name in args.name:
        tx = transaction.Transaction(args.root)
        if args.dry_run:
            try:
                p = tx.plan_remove(name, keep_config=not args.purge)
            except TransactionError as exc:
                sys.exit(f"minerva: {exc}")
            print(f"would remove {p['name']} {p['version']}")
            extra = (f", {p['kept']} modified config kept" if p['kept'] else "") + \
                    (f", {p['foreign']} left (owned by content elsewhere)" if p['foreign'] else "")
            print(f"  files: {p['remove']} removed{extra}")
            users = {o: s for o, s in p["users"].items() if o not in removing}
            if users:
                print(f"  WOULD BREAK {len(users)} package(s) that link it (needs --force):")
                for o in sorted(users)[:15]:
                    print(f"    {o}")
            else:
                print("  nothing else links it; safe to remove")
            continue
        try:
            tx.remove(name, keep_config=not args.purge, force=args.force,
                      removing=removing)
        except TransactionError as exc:
            sys.exit(f"minerva: {exc}")
    return 0


def cmd_measure(args):
    """measure: read the installed binaries and record what they link.

    Reports two things that are defects in the system rather than in Minerva:
    a package loading a library nothing provides will not start, and a library
    in use that no package owns cannot be protected by any dependency check.
    """
    if not args.dry_run:
        _need_root()
    database = db.Database(args.root)
    names = args.name or database.names()
    for name in names:
        if not database.installed(name):
            sys.exit(f"minerva: {name} is not installed")
    system = index.System(args.root)
    unresolved, unowned = {}, {}
    for name in names:
        m = deps.measure_package(system, name)
        if not args.dry_run:
            database.record_deps(name, m)
        if m.unresolved:
            unresolved[name] = sorted(m.unresolved)
        for soname, path in m.unowned.items():
            unowned.setdefault(path, set()).add(name)
        if args.name:
            print(f"{name}: {m.scanned} ELF object(s), "
                  f"{len(m.depends)} package dependenc"
                  f"{'y' if len(m.depends) == 1 else 'ies'}")
    verb = "would record" if args.dry_run else "recorded"
    print(f"{verb} dependencies for {len(names)} package(s)")

    # Both of these are defects in the system, not in Minerva: a program that
    # will not start, and a library that removing nothing could ever protect.
    if unresolved:
        print(f"\n{len(unresolved)} package(s) load libraries nothing provides:")
        for name, sonames in sorted(unresolved.items()):
            print(f"    {name}: {', '.join(sonames)}")
    if unowned:
        print(f"\n{len(unowned)} librar{'y' if len(unowned) == 1 else 'ies'} "
              f"in use that no package owns:")
        for path, users in sorted(unowned.items()):
            shown = ", ".join(sorted(users)[:4])
            extra = f" +{len(users) - 4}" if len(users) > 4 else ""
            print(f"    {path}  (used by {shown}{extra})")
    return 0


def cmd_deps(args):
    """deps: what a package links against, measured from its binaries.

    Also prints what the recipe *declared* and the measurement did not find.
    Those are real dependencies ELF linkage cannot see - scripts, data files,
    dlopen() - so disagreement is informative and agreement is not.
    """
    database = db.Database(args.root)
    if not database.installed(args.name):
        sys.exit(f"minerva: {args.name} is not installed")
    d = database.deps(args.name)
    if not d.measured:
        sys.exit(f"minerva: {args.name} has not been measured "
                 f"(run `minerva measure {args.name}`)")
    if args.sonames:
        for soname, provider in sorted(d.needs.items()):
            label = {db.UNOWNED: "(unowned)", db.MISSING: "(MISSING)"}.get(provider, provider)
            print(f"{soname:<40} {label}")
        return 0
    for name in d.packages:
        print(name)
    for label, which in (("unowned", db.UNOWNED), ("MISSING", db.MISSING)):
        sonames = d.with_provider(which)
        if sonames:
            print(f"({label}: {', '.join(sonames)})")

    # needs_run comes from the recipe - usually a PKGBUILD's depends=, which
    # on this system were never filled in. Show disagreement, not agreement.
    declared = set(database.get(args.name).meta.get("needs_run", "").split())
    if declared:
        extra = sorted(declared - set(d.packages))
        if extra:
            print(f"declared but not measured: {' '.join(extra)} "
                  f"(scripts, data or dlopen() - ELF linkage cannot see these)")
    return 0


def cmd_rdeps(args):
    """rdeps: which installed packages link against this one."""
    database = db.Database(args.root)
    if not database.installed(args.name):
        sys.exit(f"minerva: {args.name} is not installed")
    users = database.dependents(args.name)
    if not users:
        print(f"nothing installed links against {args.name}")
        return 0
    width = max(len(u) for u in users)
    for other, sonames in sorted(users.items()):
        print(f"{other:<{width}}  {', '.join(sonames)}" if args.sonames else other)
    return 0


def cmd_list(args):
    """list: every installed package, with its version and summary."""
    database = db.Database(args.root)
    entries = database.all()
    if not entries:
        print("no packages installed")
        return 0
    width = max(len(e.name) for e in entries)
    for e in entries:
        summary = e.meta.get("summary", "")
        print(f"{e.name:<{width}}  {e.fullversion:<14}  {summary}")
    return 0


def cmd_info(args):
    """info: one package's metadata, file count and dependency position."""
    database = db.Database(args.root)
    entry = database.get(args.name)
    if entry is None:
        sys.exit(f"minerva: {args.name} is not installed")
    print(f"name        {entry.name}")
    print(f"version     {entry.fullversion}")
    for key in ("summary", "homepage", "license", "needs_run", "needs_build"):
        if entry.meta.get(key):
            print(f"{key:<11} {entry.meta[key]}")
    stamp = entry.meta.get("installed")
    if stamp and stamp.isdigit():
        print(f"installed   {time.strftime('%Y-%m-%d %H:%M', time.localtime(int(stamp)))}")
    print(f"files       {len(entry.files())}")
    d = database.deps(entry.name)
    if d.measured:
        print(f"depends     {' '.join(d.packages) or '(none)'}")
        print(f"needed by   {len(database.dependents(entry.name))} package(s)")
    else:
        print("depends     (not measured)")
    return 0


def cmd_files(args):
    """files: every path a package owns, one per line."""
    database = db.Database(args.root)
    entry = database.get(args.name)
    if entry is None:
        sys.exit(f"minerva: {args.name} is not installed")
    for path in entry.paths():
        print(path)
    return 0


def cmd_export(args):
    """Rebuild binary packages from what is already installed."""
    database = db.Database(args.root)
    names = args.name or None
    if names:
        for n in names:
            if not database.installed(n):
                sys.exit(f"minerva: {n} is not installed")

    results = exportmod.export_all(
        args.outdir, root=args.root, database=database, names=names,
        verify=not args.no_verify, allow_problems=args.allow_problems,
        say=print if not args.quiet else None)

    good = [r for r in results if r.ok]
    bad = [r for r in results if not r.ok]
    skipped = sum(len(r.skipped) for r in results)
    links = sum(r.links for r in results)
    noted = [r for r in results if r.notes]

    print(f"\n{len(good)} exported, {len(bad)} refused, "
          f"{skipped} regenerated file(s) left out, "
          f"{links} hardlink(s) preserved")
    if noted:
        # Real drift, but not a reason to refuse. Printed so it is visible
        # rather than silently absorbed.
        print(f"\n{sum(len(r.notes) for r in noted)} path(s) in "
              f"{len(noted)} package(s) needed judgement:")
        for r in noted:
            for path, why in r.notes:
                print(f"    {r.name}: {path}\n        {why}")
    for r in bad:
        print(f"\n{r.name}: refused")
        for path, why in r.problems[:10]:
            print(f"    {path}: {why}")
        if len(r.problems) > 10:
            print(f"    ... and {len(r.problems) - 10} more")
    if bad:
        print("\nA refused package has files that no longer match the digests "
              "recorded\nfor them. Exporting it would ship a package that lies "
              "about itself.\nFix the files, or pass --allow-problems to export "
              "it as it is.")
    if skipped:
        print("\nThe installer must regenerate the left-out caches in the "
              "target:")
        for argv in exportmod.REGENERATE_WITH:
            print(f"    {' '.join(argv)}")
    return 1 if bad else 0


def cmd_owns(args):
    """owns: which package owns a path, if any.

    Retries through the canonical path, because /lib, /bin and /sbin are
    symlinks into /usr here, so the same file has two spellings and only one
    of them is in the database.
    """
    database = db.Database(args.root)
    for target in args.path:
        path = os.path.abspath(target)
        owner = database.owner(path)
        if owner is None:
            # /lib, /bin and /sbin are symlinks into /usr here, so the same
            # file has two spellings. Try the canonical one before giving up.
            resolved = os.path.join(os.path.realpath(os.path.dirname(path)),
                                    os.path.basename(path))
            if resolved != path:
                owner = database.owner(resolved)
                if owner:
                    path = resolved
        print(f"{path}  {owner}" if owner else f"{path}  (unowned)")
    return 0


def cmd_verify(args):
    """verify: check installed files against their recorded digests.

    Prints the three categories that are NOT damage separately from the two
    that are, because a verifier that reports normal operation as a problem
    is one people stop reading. See transaction.verify.
    """
    database = db.Database(args.root)
    names = args.name or database.names()
    bad = 0
    unverifiable_pkgs = unverifiable_files = 0
    unreadable_pkgs = unreadable_files = 0
    volatile_pkgs = volatile_files = 0
    prov_bad = unattested = 0
    for name in names:
        try:
            missing, changed, unverifiable, unreadable, volatile = \
                transaction.verify(args.root, name)
        except TransactionError as exc:
            sys.exit(f"minerva: {exc}")
        if unverifiable:
            unverifiable_pkgs += 1
            unverifiable_files += len(unverifiable)
        if unreadable:
            unreadable_pkgs += 1
            unreadable_files += len(unreadable)
        if volatile:
            volatile_pkgs += 1
            volatile_files += len(volatile)
        if missing or changed:
            bad += 1
            print(f"{name}: {len(missing)} missing, {len(changed)} modified")
            for p in missing[:5]:
                print(f"    missing  {p}")
            for p in changed[:5]:
                print(f"    modified {p}")
            extra = len(missing) + len(changed) - min(len(missing), 5) - min(len(changed), 5)
            if extra > 0:
                print(f"    … and {extra} more")
        elif args.name:
            bits = []
            if unverifiable:
                bits.append(f"{len(unverifiable)} unverifiable")
            if unreadable:
                bits.append(f"{len(unreadable)} unreadable")
            if volatile:
                bits.append(f"{len(volatile)} regenerated cache(s)")
            note = f" ({', '.join(bits)})" if bits else ""
            print(f"{name}: ok{note}")

        pstatus, pdetail = provenance.verify_installed(
            os.path.join(database.path, name))
        if pstatus == provenance.FAIL:
            prov_bad += 1
            print(f"{name}: provenance FAIL -- {pdetail}")
        elif pstatus == provenance.UNATTESTED:
            unattested += 1
        elif args.name:
            print(f"{name}: provenance ok ({pdetail})")
    if not args.name:
        print(f"{len(names)} package(s) checked, {bad} with problems")
        if unverifiable_files:
            # symlinks, device nodes and fifos have no content to hash, so
            # they are counted here permanently. say so, rather than implying
            # something is missing and sending the reader off to look for it.
            print(f"{unverifiable_files} file(s) in {unverifiable_pkgs} package(s) "
                  f"have no content to hash (symlink, device node or fifo)")
        if volatile_files:
            # Caches rebuilt by whatever installs a schema, an icon or a
            # library. Their recorded digest is stale by design, so calling
            # them modified made verify complain about the system working.
            print(f"{volatile_files} file(s) in {volatile_pkgs} package(s) "
                  f"are caches regenerated by other installs; a stale digest "
                  f"for one is expected")
        if unreadable_files:
            # A permission wall, not damage. Said plainly so the number is
            # actionable: re-run as root and these become real checks.
            print(f"{unreadable_files} file(s) in {unreadable_pkgs} package(s) "
                  f"could not be read; re-run as root to check them")
        if prov_bad:
            print(f"{prov_bad} package(s) FAILED provenance "
                  f"(recipe or attestation altered)")
        if unattested:
            print(f"{unattested} package(s) have no provenance yet "
                  f"(built before provenance; not a fault)")
    return 1 if (bad or prov_bad) else 0


def cmd_adopt(args):
    """adopt: take ownership of packages another package manager installed.

    The integrity report is the point as much as the adoption: it is the
    first time anything compares the whole system against what was installed.
    """
    if not args.dry_run:
        _need_root()
    r = adoptmod.adopt(args.root, args.name or None,
                       check=not args.no_check, dry_run=args.dry_run)

    if r.adopted:
        print(f"{'would adopt' if args.dry_run else 'adopted'} "
              f"{len(r.adopted)} package(s), {r.files} files")
    if r.skipped:
        print(f"{len(r.skipped)} already known to minerva, left alone")
    if r.no_mtree:
        print(f"{len(r.no_mtree)} without digests (file list only): "
              f"{' '.join(r.no_mtree)}")
    if r.partial:
        n = sum(r.partial.values())
        print(f"{n} owned path(s) across {len(r.partial)} package(s) have no "
              f"recorded digest (pacman's mtree and file list disagree)")

    # The reason adoption is worth doing carefully: this is the first time
    # anything has compared the whole system against what was installed.
    if r.altered:
        n = sum(len(v) for v in r.altered.values())
        print(f"\n{n} file(s) in {len(r.altered)} package(s) ALTERED since install:")
        for name in sorted(r.altered)[:args.show]:
            for p in r.altered[name][:5]:
                print(f"    {name}: {p}")
            if len(r.altered[name]) > 5:
                print(f"    {name}: … and {len(r.altered[name]) - 5} more")
    if r.absent:
        n = sum(len(v) for v in r.absent.values())
        print(f"\n{n} file(s) in {len(r.absent)} package(s) MISSING from disk:")
        for name in sorted(r.absent)[:args.show]:
            for p in r.absent[name][:5]:
                print(f"    {name}: {p}")
            if len(r.absent[name]) > 5:
                print(f"    {name}: … and {len(r.absent[name]) - 5} more")
    if not r.altered and not r.absent and not args.no_check:
        print("integrity: every recorded file matches its installed digest")
    return 0


def cmd_import(args):
    """import: convert PKGBUILDs into Minerva recipes.

    Conversion is best-effort by nature, so every guess is reported as a
    warning rather than silently accepted - an imported recipe is a draft to
    read, not a finished one.
    """
    _need_root() if not args.dry_run else None

    src = args.path
    jobs = []
    if os.path.isfile(src):
        jobs = [(os.path.basename(os.path.dirname(src)), src)]
    else:
        for entry in sorted(os.listdir(src)):
            p = os.path.join(src, entry, "PKGBUILD")
            if os.path.isfile(p):
                jobs.append((entry, p))
    if not jobs:
        sys.exit(f"minerva: no PKGBUILDs under {src}")

    outdir = args.outdir
    done, skipped, flagged = 0, [], {}
    for name, path in jobs:
        recipe_path = os.path.join(outdir, name, "recipe")
        if os.path.exists(recipe_path) and not args.force:
            skipped.append((name, "already has a recipe"))
            continue
        try:
            text, warnings = importer.convert(path)
        except importer.ImportError_ as exc:
            skipped.append((name, str(exc).split(": ", 1)[-1]))
            continue
        except Exception as exc:                      # noqa: BLE001
            skipped.append((name, f"{type(exc).__name__}: {exc}"))
            continue
        if warnings:
            flagged[name] = warnings
        if not args.dry_run:
            os.makedirs(os.path.dirname(recipe_path), exist_ok=True)
            with open(recipe_path, "w", encoding="utf-8") as f:
                f.write(text)
        done += 1

    verb = "would convert" if args.dry_run else "converted"
    print(f"{verb} {done} of {len(jobs)} PKGBUILD(s)")
    if flagged:
        need_sum = [n for n, w in flagged.items()
                    if any("sha256" in x for x in w)]
        need_watch = [n for n, w in flagged.items()
                      if any("watch=" in x for x in w)]
        if need_sum:
            print(f"  {len(need_sum)} need a digest computed before they can build")
        if need_watch:
            print(f"  {len(need_watch)} have no watch= and cannot be update-checked")
    if skipped:
        print(f"\n{len(skipped)} not converted:")
        reasons = {}
        for name, why in skipped:
            reasons.setdefault(why, []).append(name)
        for why, names in sorted(reasons.items(), key=lambda kv: -len(kv[1])):
            print(f"  {len(names):>3}  {why}")
            if args.verbose:
                print(f"       {' '.join(sorted(names))}")
    return 0


def cmd_claim(args):
    """claim: record existing files as a package, without installing them.

    For software that was built straight into the system before Minerva
    existed, and so has no archive to install.
    """
    if not args.dry_run:
        _need_root()
    database = db.Database(args.root)
    if database.installed(args.name) and not args.force:
        sys.exit(f"minerva: {args.name} is already known; use --force to re-record")
    records = adoptmod.claim(args.name, args.path, version=args.version,
                             summary=args.summary or "", root=args.root,
                             dry_run=args.dry_run,
                             only_unowned=args.only_unowned)
    files = sum(1 for k, _, _ in records if k != pkg.KIND_DIR)
    verb = "would claim" if args.dry_run else "claimed"
    print(f"{verb} {args.name} {args.version}: {files} files, "
          f"{len(records) - files} directories")
    return 0


def cmd_check(args):
    """check: ask upstream for the latest version of each recipe."""
    # The results go to /var/cache/minerva. Without root, every upstream was
    # queried for minutes and only then did saving fail.
    _need_root()
    print("checking upstreams")
    update.check(args.root, args.name or None)
    rows = update.outdated(args.root)
    print(f"{len(rows)} package(s) have newer upstream releases"
          if rows else "everything is current")
    return 0


def cmd_outdated(args):
    """outdated: installed packages whose upstream has moved on."""
    rows = update.outdated(args.root, args.name or None)
    if not rows:
        print("everything is current")
        return 0
    width = max(len(n) for n, _, _ in rows)
    for name, current, latest in rows:
        print(f"{name:<{width}}  {current}  ->  {latest}")
    return 0


def cmd_diff(args):
    """diff: what changed in the dependency graph since a snapshot."""
    return graph.diff(args.when, root=args.root)


def cmd_why(args):
    """why: who provides a soname, and who loads it."""
    return graph.why(args.soname, root=args.root)


def cmd_orphans(args):
    """orphans: installed packages nothing else needs."""
    return graph.orphans(root=args.root, safe=args.safe)


def cmd_stale(args):
    """stale: installed packages by the age of their newest file."""
    return graph.stale(root=args.root, limit=args.limit)


def cmd_cascade(args):
    """cascade: rebuild a package and everything that links it, atomically."""
    _need_root()
    try:
        return cascade.run(args.name, root=args.root,
                           dry_run=args.dry_run, keep_going=args.keep_going,
                           transitive=args.transitive)
    except (cascade.CascadeError, RecipeError, TransactionError, ValueError, OSError) as exc:
        # run() has already rolled the system back by the time we get here;
        # this only decides how the failure is reported.
        sys.exit(f"minerva: {exc}")


def cmd_upgrade(args):
    """upgrade: bump a recipe's version, refetch, rebuild and install."""
    _need_root()
    names = args.name or [n for n, _, _ in update.outdated(args.root)]
    if not names:
        print("everything is current")
        return 0
    failed = []
    for name in names:
        try:
            update.upgrade(name, args.to, root=args.root, install=not args.build_only)
        except (RecipeError, TransactionError, ValueError, OSError) as exc:
            failed.append(name)
            # RecipeError already names the package; don't say it twice.
            text = str(exc)
            print(text if text.startswith(name) else f"{name}: {text}")
    if failed:
        sys.exit(f"minerva: {len(failed)} upgrade(s) failed: {' '.join(failed)}")
    return 0



def _add_build_commands(sub):
    """Building, installing and removing: the commands that change the system."""
    b = sub.add_parser("build", help="build a package from a recipe")
    b.add_argument("recipe")
    b.add_argument("--outdir", default=buildmod.OUTDIR)
    b.add_argument("--keep", action="store_true", help="keep the build tree")
    b.add_argument("--install", action="store_true", help="install after building")
    b.set_defaults(func=cmd_build)

    i = sub.add_parser("install", help="install a built package")
    i.add_argument("target", nargs="+")
    i.add_argument("--force", action="store_true",
                   help="take over conflicting files, or drop libraries others need")
    i.add_argument("--dry-run", dest="dry_run", action="store_true",
                   help="show what would happen, change nothing")
    i.set_defaults(func=cmd_install)

    r = sub.add_parser("remove", help="remove an installed package")
    r.add_argument("name", nargs="+")
    r.add_argument("--purge", action="store_true", help="also remove modified config")
    r.add_argument("--force", action="store_true",
                   help="remove even if other packages link against it")
    r.add_argument("--dry-run", dest="dry_run", action="store_true",
                   help="show what would happen, change nothing")
    r.set_defaults(func=cmd_remove)

    me = sub.add_parser("measure", help="record what installed packages link against")
    me.add_argument("name", nargs="*")
    me.add_argument("--dry-run", action="store_true", help="report, record nothing")
    me.set_defaults(func=cmd_measure)

    de = sub.add_parser("deps", help="packages this one links against")
    de.add_argument("name")
    de.add_argument("--sonames", action="store_true", help="show each library")
    de.set_defaults(func=cmd_deps)

    rd = sub.add_parser("rdeps", help="packages that link against this one")
    rd.add_argument("name")
    rd.add_argument("--sonames", action="store_true", help="show which libraries")
    rd.set_defaults(func=cmd_rdeps)

    ca = sub.add_parser(
        "cascade",
        help="rebuild a package at its CURRENT recipe version, plus everything that links it, atomically. `upgrade` is what moves a version; cascade then carries a soname change to its dependents.")
    ca.add_argument("name")
    ca.add_argument("--dry-run", action="store_true",
                    help="show the rebuild set and the verification baseline, change nothing")
    ca.add_argument("--keep-going", action="store_true",
                    help="proceed even if some dependents have no recipe to rebuild from")
    ca.add_argument("--transitive", action="store_true",
                    help="rebuild the whole transitive closure, not just the packages that directly load a soname this provides. Almost never wanted: icu's closure is 283 packages against 9 direct, and includes two with no recipe. The closure is verified either way.")
    ca.set_defaults(func=cmd_cascade)

    up = sub.add_parser(
        "update", help="bring the system to its blessed release: every package "
                       "whose recipe is ahead of what is installed (LIFECYCLE.md)")
    up.add_argument("name", nargs="*")
    up.add_argument("--list", action="store_true",
                    help="show what would be updated, change nothing")
    up.set_defaults(func=cmd_update)

    u = sub.add_parser("upgrade", help="maintainer: promote the newest upstream "
                                       "version into a recipe, rebuild and install")
    u.add_argument("name", nargs="*")
    u.add_argument("--to", help="upgrade to a specific version")
    u.add_argument("--build-only", action="store_true", help="build but do not install")
    u.set_defaults(func=cmd_upgrade)


def _add_graph_commands(sub):
    """Questions about the dependency graph. All read-only except measure,
    which records what it measured."""
    wy = sub.add_parser(
        "why", help="what actually loads this soname, and from which file")
    wy.add_argument("soname", help="e.g. libfmt.so.11")
    wy.set_defaults(func=cmd_why)

    orp = sub.add_parser(
        "orphans", help="library packages nothing links against")
    orp.add_argument("--safe", action="store_true",
                     help="walk real files too, including ones no package owns, "
                          "before calling anything removable")
    orp.set_defaults(func=cmd_orphans)

    st = sub.add_parser(
        "stale", help="packages by how long since they were last built")
    st.add_argument("--limit", type=int, default=25,
                    help="how many to show (default 25)")
    st.set_defaults(func=cmd_stale)

    df = sub.add_parser(
        "diff", help="what actually changed in the linkage graph since a snapshot")
    df.add_argument("when", nargs="?",
                    help="snapshot date, e.g. 20260929 (default: the most recent)")
    df.set_defaults(func=cmd_diff)


def cmd_sentinel_health(args):
    """sentinel health: one read across packages, services and storage.

    Read-only. `--json` prints the raw reading -- the stable contract the GTK
    face consumes; without it, a short human summary for a terminal. Exits 1
    when the reading finds a problem (damage, a failed unit, a full disk) so
    it is usable from a script, 0 when the system is well.
    """
    data = sentinelmod.whole(args.root, quick=getattr(args, "quick", False))
    if args.json:
        print(json.dumps(data))
    pk, sv, store = data["packages"], data["services"], data["storage"]
    trouble = bool(pk["problems"] or pk["bad"] or pk["prov_fail"]
                   or sv["failed"] or sv["user_failed"]
                   or (store["root_pct"] is not None and store["root_pct"] >= 95))
    if args.json:
        return 1 if trouble else 0

    # Packages
    if pk["error"]:
        print(f"packages : {pk['error']}")
    elif not pk.get("integrity_checked", True):
        line = "packages : integrity not checked (quick)"
        if pk["updates"]:
            line += f"; {len(pk['updates'])} update(s) available"
        elif not pk.get("updates_error"):
            line += "; up to date"
        print(line)
    else:
        line = f"packages : {pk['checked']} checked, {pk['problems']} with problems"
        if pk["prov_fail"]:
            line += f", {len(pk['prov_fail'])} provenance FAIL"
        if pk["updates"]:
            line += f"; {len(pk['updates'])} update(s) available"
        elif not pk.get("updates_error"):
            line += "; up to date"
        print(line)
        for b in pk["bad"][:5]:
            if "error" in b:
                print(f"           {b['name']}: {b['error']}")
            else:
                print(f"           {b['name']}: {b['missing']} missing, "
                      f"{b['modified']} modified")
    # Services
    if sv["error"]:
        print(f"services : {sv['error']}")
    elif sv["failed"] or sv["user_failed"]:
        print(f"services : {len(sv['failed'])} failed, "
              f"{len(sv['user_failed'])} user failed")
        for u in (sv["failed"] + sv["user_failed"])[:5]:
            print(f"           {u}")
    else:
        print("services : all units healthy")
    # Storage
    if store["error"]:
        print(f"storage  : {store['error']}")
    elif store["root_pct"] is not None:
        print(f"storage  : root {store['root_pct']}% full, "
              f"{store['root_free_gib']} GiB free")

    return 1 if trouble else 0


def cmd_sentinel_deps(args):
    """sentinel deps: what a package links against, measured."""
    d = sentinelmod.deps(args.name, args.root)
    if args.json:
        print(json.dumps(d))
        return 1 if (d["error"] or d["missing"]) else 0
    if d["error"]:
        print(f"{args.name}: {d['error']}"); return 1
    if not d["installed"]:
        print(f"{args.name} is not installed"); return 1
    if not d["measured"]:
        print(f"{args.name} has not been measured"); return 1
    print(f"{args.name} links against {len(d['packages'])} package(s): "
          f"{', '.join(d['packages']) or '(none)'}")
    if d["unowned"]:
        print(f"  unowned: {', '.join(d['unowned'])}")
    if d["missing"]:
        print(f"  MISSING: {', '.join(d['missing'])}")
    return 1 if d["missing"] else 0


def cmd_sentinel_impact(args):
    """sentinel impact: which installed packages link against this one."""
    d = sentinelmod.impact(args.name, args.root)
    if args.json:
        print(json.dumps(d))
        return 1 if d["error"] else 0
    if d["error"]:
        print(f"{args.name}: {d['error']}"); return 1
    if not d["installed"]:
        print(f"{args.name} is not installed"); return 1
    dep = d["dependents"]
    print(f"{len(dep)} package(s) link against {args.name}"
          + (f": {', '.join(dep)}" if dep else " -- it stands alone"))
    return 0


def cmd_sentinel_integrity(args):
    """sentinel integrity: check one package's files against their digests."""
    d = sentinelmod.integrity(args.name, args.root)
    if args.json:
        print(json.dumps(d))
        return 1 if (d["error"] or d["missing"] or d["modified"]) else 0
    if d["error"]:
        print(f"{args.name}: {d['error']}"); return 1
    if not d["installed"]:
        print(f"{args.name} is not installed"); return 1
    if d["missing"] or d["modified"]:
        print(f"{args.name}: {d['missing']} missing, {d['modified']} modified")
        return 1
    print(f"{args.name}: intact")
    return 0


def cmd_sentinel_owns(args):
    """sentinel owns: which package owns a path."""
    d = sentinelmod.owns(args.path, args.root)
    if args.json:
        print(json.dumps(d))
        return 1 if d["error"] else 0
    if d["error"]:
        print(f"{args.path}: {d['error']}"); return 1
    print(f"{d['path']}  {d['owner'] or '(unowned)'}")
    return 0


def cmd_sentinel_why(args):
    """sentinel why: who provides a soname, and who loads it."""
    d = sentinelmod.why(args.soname, args.root)
    if args.json:
        print(json.dumps(d))
        return 1 if (d["error"] or d["unresolved"]) else 0
    if d["error"]:
        print(f"{args.soname}: {d['error']}"); return 1
    print(f"{args.soname}")
    print(f"  provided by  {', '.join(d['providers']) or 'nothing installed'}")
    print(f"  loaded by    {len(d['loaders'])} package(s)"
          + (f": {', '.join(d['loaders'])}" if d["loaders"] else ""))
    if d["unresolved"]:
        print("  UNRESOLVED -- something needs it that nothing provides")
    return 1 if d["unresolved"] else 0


def cmd_sentinel_stale(args):
    """sentinel stale: installed packages by age of their newest file."""
    d = sentinelmod.stale(args.limit, args.root)
    if args.json:
        print(json.dumps(d))
        return 1 if d["error"] else 0
    if d["error"]:
        print(d["error"]); return 1
    for p in d["packages"]:
        print(f"  {p['days']:5d}d  {p['name']:<28} {p['version']}")
    return 0


def cmd_sentinel_orphans(args):
    """sentinel orphans: library packages nothing links against."""
    d = sentinelmod.orphans(args.root)
    if args.json:
        print(json.dumps(d))
        return 1 if d["error"] else 0
    if d["error"]:
        print(d["error"]); return 1
    print(f"{len(d['candidates'])} candidate(s): "
          f"{', '.join(d['candidates']) or '(none)'}")
    print(f"  ({len(d['tools'])} tools and {len(d['plugins'])} runtime-loaded "
          "packages excluded -- not orphans)")
    print("Candidates, not a verdict: a dlopen() or script leaves no linkage.")
    return 0


def cmd_sentinel_explain(args):
    """sentinel explain: an engineered answer about Athenadria/Minerva."""
    query = " ".join(args.text)
    answer = sentinelmod.explain(query)
    if args.json:
        print(json.dumps({"query": query, "answer": answer}))
        return 0 if answer else 1
    print(answer or "I do not yet understand.")
    return 0 if answer else 1


def cmd_sentinel_installed(args):
    """sentinel installed: every installed package name."""
    d = sentinelmod.installed(args.root)
    if args.json:
        print(json.dumps(d))
        return 1 if d["error"] else 0
    if d["error"]:
        print(d["error"]); return 1
    print(f"{len(d['names'])} package(s) installed")
    return 0


def cmd_sentinel_timeline(args):
    """sentinel timeline: recently installed or upgraded packages."""
    d = sentinelmod.timeline(args.limit, args.root)
    if args.json:
        print(json.dumps(d))
        return 1 if d["error"] else 0
    if d["error"]:
        print(d["error"]); return 1
    now = time.time()
    for c in d["changes"]:
        days = int((now - c["epoch"]) / 86400)
        print(f"  {days:5d}d  {c['name']:<28} {c['version']}")
    return 0


def cmd_sentinel_preview(args):
    """sentinel preview: what an upgrade of a package would involve."""
    d = sentinelmod.upgrade_preview(args.name, args.root)
    if args.json:
        print(json.dumps(d))
        return 1 if d["error"] else 0
    if d["error"]:
        print(f"{args.name}: {d['error']}"); return 1
    if not d["installed"]:
        print(f"{args.name} is not installed"); return 1
    if not d["available"]:
        print(f"{args.name} is current; nothing to upgrade"); return 0
    a = d["available"]
    print(f"{args.name}: {a['current']} -> {a['latest']}; "
          f"{len(d['dependents'])} package(s) link against it")
    return 0


def cmd_sentinel_apply(args):
    """sentinel apply: move a package to its BLESSED version (gated -- root).

    The blessed version is the one its recipe names: vetted and committed by
    the maintainer (LIFECYCLE.md). Never upstream -- promoting a new upstream
    release is a deliberate recipe bump, not something the system does to
    itself. The move is a cascade: the package and what links it are rebuilt
    in one transaction that rolls back whole if any binary is left unable to
    resolve. Needs root; the PASSWORD gate lives in the act layer that invokes
    this. Emits a `RESULT OK/FAIL <detail>` line the face parses, or --json.
    """
    _need_root()
    name = args.name
    out = {"name": name, "ok": False, "stage": None, "detail": ""}
    if not db.Database(args.root).installed(name):
        out["stage"], out["detail"] = "check", "not installed"
        return _apply_report(args, out)
    rows = update.blessed(args.root, [name])
    if not rows:
        out["ok"], out["stage"] = True, "check"
        out["detail"] = "already at its blessed version"
        return _apply_report(args, out)
    _, current, target = rows[0]
    quiet = getattr(args, "json", False)
    try:
        cascade.run(name, root=args.root,
                    say=(lambda m: None) if quiet else print)
    except (cascade.CascadeError, RecipeError, TransactionError,
            ValueError, OSError) as exc:
        # cascade has already rolled the system back to `current`.
        det = str(exc) or "update failed"
        out["stage"], out["detail"] = "update", det.splitlines()[-1][:200]
        return _apply_report(args, out)
    try:
        missing, changed, *_ = transaction.verify(args.root, name)
    except TransactionError as exc:
        out["stage"], out["detail"] = "verify", (str(exc) or "verify failed")[:200]
        return _apply_report(args, out)
    if missing or changed:
        out["stage"] = "verify"
        out["detail"] = (f"{len(missing)} missing, {len(changed)} modified "
                         "after update")
        return _apply_report(args, out)
    out["ok"] = True
    out["detail"] = f"updated {current} to its blessed {target}, verified"
    return _apply_report(args, out)


def cmd_sentinel_blessed(args):
    """sentinel blessed: the vetted updates "update" would apply (read-only)."""
    d = sentinelmod.blessed(args.root)
    if args.json:
        print(json.dumps(d))
        return 1 if d["error"] else 0
    if d["error"]:
        print(f"blessed: {d['error']}"); return 1
    for u in d["updates"]:
        print(f"{u['name']}  {u['current']}  ->  {u['blessed']}")
    _say_unreadable(d["unreadable"])
    if not d["updates"] and not d["unreadable"]:
        print("Athenadria is current and stable: every package is at its "
              "blessed version")
    return 0


def _say_unreadable(names):
    """Name the packages that could not be checked; never imply they were."""
    if names:
        print(f"NOT CHECKED: {len(names)} recipe(s) could not be read: "
              f"{', '.join(names)} -- restore them from the repo")


def cmd_update(args):
    """update: bring the system to its blessed release (LIFECYCLE.md).

    Applies every package whose recipe is ahead of what is installed, each as
    an atomic cascade. This is Athenadria's system update; it never reaches
    for upstream. `upgrade` is the maintainer's tool for promoting upstream
    into a recipe; this is what everyone else runs.
    """
    unreadable = []
    rows = update.blessed(args.root, args.name or None, unreadable=unreadable)
    _say_unreadable(unreadable)
    if not rows:
        if not unreadable:
            print("Athenadria is current and stable: every package is at its "
                  "blessed version")
        return 0
    for name, current, target in rows:
        print(f"{name}  {current}  ->  {target}")
    if args.list:
        return 0
    _need_root()
    failed = []
    for name, current, target in rows:
        try:
            cascade.run(name, root=args.root)
        except (cascade.CascadeError, RecipeError, TransactionError,
                ValueError, OSError) as exc:
            failed.append(name)
            print(f"{name}: {exc} (rolled back to {current})")
    if failed:
        sys.exit(f"minerva: {len(failed)} update(s) failed: {' '.join(failed)}")
    print(f"{len(rows)} package(s) at their blessed version")
    return 0


def _apply_report(args, out):
    """Print the apply outcome: a RESULT line for the face, or --json."""
    if getattr(args, "json", False):
        print(json.dumps(out))
    else:
        print(f"RESULT {'OK' if out['ok'] else 'FAIL'} {out['detail']}")
    return 0 if out["ok"] else 1


def _cached_archive(name, fullversion):
    """The cached archive for an EXACT installed version, or None.

    Lives in `buildmod.OUTDIR` (/var/cache/minerva/packages), named
    <name>-<fullversion>.mnv[.zst]. Matched by prefix so the compression
    suffix does not matter, and pinned to the installed version so fix can
    never restore a package to the wrong one.
    """
    base = f"{name}-{fullversion}{pkg.EXT}"
    outdir = buildmod.OUTDIR
    if not os.path.isdir(outdir):
        return None
    cands = sorted(f for f in os.listdir(outdir) if f.startswith(base))
    return os.path.join(outdir, cands[-1]) if cands else None


def cmd_sentinel_fix(args):
    """sentinel fix: restore a damaged package from its cached archive (gated).

    The literal self-repair. `verify` says a package's files no longer match
    what Minerva recorded -- changed, missing, corrupted, or tampered. `fix`
    reinstalls that EXACT version from its cached archive, which overwrites the
    bad files with the recorded-correct ones (atomically, with rollback), then
    verifies the result. Needs root. It does NOT rebuild: if the archive is not
    cached it says so rather than guessing. `RESULT OK/FAIL`, or --json (which
    also carries the before/after damage counts).
    """
    return _restore(args, auto=False)


def cmd_sentinel_autofix(args):
    """sentinel autofix: `fix`, but only when the repair is PROVABLY safe.

    The one action the act layer may run without a password, so the safety
    rule is enforced HERE, as root, and never trusted from the caller:
    `sentinel.repair_class` must call the damage safe (only missing files or
    recompiled bytecode, and never athenadria-base). Anything else is refused
    with the reason, and Sentinel asks the owner instead.
    """
    return _restore(args, auto=True)


def _restore(args, auto):
    """Shared body of fix/autofix: verify, (gate), restore, re-verify."""
    _need_root()
    name = args.name
    out = {"name": name, "ok": False, "stage": None, "detail": "",
           "before": None, "after": None}
    entry = db.Database(args.root).get(name)
    if entry is None:
        out["stage"], out["detail"] = "check", "not installed"
        return _apply_report(args, out)

    try:
        missing, changed, *_ = transaction.verify(args.root, name)
    except TransactionError as exc:
        out["stage"], out["detail"] = "verify", (str(exc) or "verify failed")[:200]
        return _apply_report(args, out)
    out["before"] = {"missing": len(missing), "modified": len(changed)}
    if not missing and not changed:
        out["ok"], out["stage"] = True, "check"
        out["detail"] = "already intact; nothing to fix"
        return _apply_report(args, out)
    if auto:
        safe, why = sentinelmod.repair_class(name, missing, changed)
        if not safe:
            out["stage"], out["detail"] = "refused", f"not safe unattended: {why}"
            return _apply_report(args, out)

    archive = _cached_archive(name, entry.fullversion)
    if archive is None:
        out["stage"] = "restore"
        out["detail"] = (f"no cached archive for {name} {entry.fullversion} to "
                         "restore from (it would need a rebuild)")
        return _apply_report(args, out)

    try:
        transaction.Transaction(args.root).install(archive, force=False)
    except (TransactionError, ValueError, OSError) as exc:
        det = str(exc) or "restore failed"
        out["stage"], out["detail"] = "restore", det.splitlines()[-1][:200]
        return _apply_report(args, out)

    try:
        missing2, changed2, *_ = transaction.verify(args.root, name)
    except TransactionError as exc:
        out["stage"], out["detail"] = "verify", (str(exc) or "verify failed")[:200]
        return _apply_report(args, out)
    out["after"] = {"missing": len(missing2), "modified": len(changed2)}
    if missing2 or changed2:
        out["stage"] = "verify"
        out["detail"] = (f"still {len(missing2)} missing, {len(changed2)} "
                         "modified after restore")
        return _apply_report(args, out)

    out["ok"], out["stage"] = True, "done"
    out["detail"] = (f"restored from cache; repaired {out['before']['missing']} "
                     f"missing and {out['before']['modified']} modified file(s)")
    return _apply_report(args, out)


def _add_sentinel_commands(sub):
    """Sentinel: the system reading and tending to itself.

    `minerva sentinel` is the control-plane front door -- the package manager
    as the organ that watches the whole machine, not just packages. These are
    read-only; acting on what they find is a separate, authorized step.
    """
    sen = sub.add_parser("sentinel",
                         help="the system's own health, across every subsystem")
    sensub = sen.add_subparsers(dest="sentinel_command", required=True)

    h = sensub.add_parser(
        "health", help="one reading: packages, services and storage")
    h.add_argument("--json", action="store_true",
                   help="machine-readable output (the face's stable contract)")
    h.add_argument("--quick", action="store_true",
                   help="skip the ~26s integrity scan; services, storage and "
                        "updates only (for frequent background checks)")
    h.set_defaults(func=cmd_sentinel_health)

    # The package domain in depth -- measured reads about one package/path/soname.
    de = sensub.add_parser("deps", help="what a package links against, measured")
    de.add_argument("name")
    de.add_argument("--json", action="store_true")
    de.set_defaults(func=cmd_sentinel_deps)

    im = sensub.add_parser("impact", help="what links against this package")
    im.add_argument("name")
    im.add_argument("--json", action="store_true")
    im.set_defaults(func=cmd_sentinel_impact)

    ig = sensub.add_parser("integrity", help="is this package intact? (read-only)")
    ig.add_argument("name")
    ig.add_argument("--json", action="store_true")
    ig.set_defaults(func=cmd_sentinel_integrity)

    ow = sensub.add_parser("owns", help="which package owns a path")
    ow.add_argument("path")
    ow.add_argument("--json", action="store_true")
    ow.set_defaults(func=cmd_sentinel_owns)

    wy = sensub.add_parser("why", help="who provides a soname, and who loads it")
    wy.add_argument("soname", help="e.g. libpng16.so.16")
    wy.add_argument("--json", action="store_true")
    wy.set_defaults(func=cmd_sentinel_why)

    st = sensub.add_parser("stale", help="packages by age of their newest file")
    st.add_argument("--limit", type=int, default=10)
    st.add_argument("--json", action="store_true")
    st.set_defaults(func=cmd_sentinel_stale)

    orp = sensub.add_parser("orphans", help="library packages nothing links against")
    orp.add_argument("--json", action="store_true")
    orp.set_defaults(func=cmd_sentinel_orphans)

    ex = sensub.add_parser("explain", help="an engineered answer about the system")
    ex.add_argument("text", nargs="+", help="the question, in plain words")
    ex.add_argument("--json", action="store_true")
    ex.set_defaults(func=cmd_sentinel_explain)

    inst = sensub.add_parser("installed", help="every installed package name")
    inst.add_argument("--json", action="store_true")
    inst.set_defaults(func=cmd_sentinel_installed)

    tl = sensub.add_parser("timeline", help="recently installed/upgraded packages")
    tl.add_argument("--limit", type=int, default=12)
    tl.add_argument("--json", action="store_true")
    tl.set_defaults(func=cmd_sentinel_timeline)

    pv = sensub.add_parser("preview", help="what an upgrade of a package involves")
    pv.add_argument("name")
    pv.add_argument("--json", action="store_true")
    pv.set_defaults(func=cmd_sentinel_preview)

    # The one mutating command: diagnosis becoming repair. Gated by needing
    # root; the password prompt lives in the act layer that invokes it.
    bl = sensub.add_parser(
        "blessed", help="the vetted updates `update` would apply (read-only)")
    bl.add_argument("--json", action="store_true")
    bl.set_defaults(func=cmd_sentinel_blessed)

    ap = sensub.add_parser(
        "apply", help="move a package to its blessed version and verify (needs root)")
    ap.add_argument("name")
    ap.add_argument("--json", action="store_true")
    ap.set_defaults(func=cmd_sentinel_apply)

    fx = sensub.add_parser(
        "fix", help="restore a damaged package from its cached archive (needs root)")
    fx.add_argument("name")
    fx.add_argument("--json", action="store_true")
    fx.set_defaults(func=cmd_sentinel_fix)

    af = sensub.add_parser(
        "autofix", help="fix, only if the damage is provably safe to repair "
                        "unattended (needs root)")
    af.add_argument("name")
    af.add_argument("--json", action="store_true")
    af.set_defaults(func=cmd_sentinel_autofix)


def _add_inspect_commands(sub):
    """Looking at what is installed, and checking it is still what was
    installed."""
    sub.add_parser("list", help="list installed packages").set_defaults(func=cmd_list)

    n = sub.add_parser("info", help="show package details")
    n.add_argument("name")
    n.set_defaults(func=cmd_info)

    f = sub.add_parser("files", help="list a package's files")
    f.add_argument("name")
    f.set_defaults(func=cmd_files)

    ex = sub.add_parser(
        "export",
        help="rebuild binary packages from the installed system")
    ex.add_argument("name", nargs="*",
                    help="packages to export; default is every installed one")
    ex.add_argument("--outdir", default="/var/cache/minerva/packages",
                    help="where to write the archives")
    ex.add_argument("--no-verify", action="store_true",
                    help="do not hash each file against its recorded digest")
    ex.add_argument("--allow-problems", action="store_true",
                    help="export even when files do not match their digests")
    ex.add_argument("--quiet", action="store_true",
                    help="only print the summary")
    ex.set_defaults(func=cmd_export)

    o = sub.add_parser("owns", help="which package owns a path")
    o.add_argument("path", nargs="+")
    o.set_defaults(func=cmd_owns)

    v = sub.add_parser("verify", help="check installed files against their digests")
    v.add_argument("name", nargs="*")
    v.set_defaults(func=cmd_verify)


def _add_adopt_commands(sub):
    """Bringing software Minerva did not install under its management."""
    a = sub.add_parser("adopt", help="import packages another manager installed")
    a.add_argument("name", nargs="*")
    a.add_argument("--dry-run", action="store_true", help="report, change nothing")
    a.add_argument("--no-check", action="store_true", help="skip the digest audit")
    a.add_argument("--show", type=int, default=10, help="packages to detail")
    a.set_defaults(func=cmd_adopt)

    im = sub.add_parser("import", help="convert PKGBUILDs into recipes")
    im.add_argument("path")
    im.add_argument("--outdir", default=update.RECIPES)
    im.add_argument("--force", action="store_true", help="overwrite existing recipes")
    im.add_argument("--dry-run", action="store_true")
    im.add_argument("--verbose", action="store_true", help="name the skipped packages")
    im.set_defaults(func=cmd_import)

    cl = sub.add_parser("claim", help="record existing files as a package")
    cl.add_argument("name")
    cl.add_argument("path", nargs="+")
    cl.add_argument("--version", default="0")
    cl.add_argument("--summary", default="")
    cl.add_argument("--force", action="store_true", help="re-record if known")
    cl.add_argument("--only-unowned", action="store_true",
                    help="skip paths another package already owns")
    cl.add_argument("--dry-run", action="store_true")
    cl.set_defaults(func=cmd_claim)


def _add_upstream_commands(sub):
    """Asking upstreams what they have released, and acting on the answer."""
    c = sub.add_parser("check", help="ask upstreams what they have released")
    c.add_argument("name", nargs="*")
    c.set_defaults(func=cmd_check)

    d = sub.add_parser("outdated", help="show packages with newer upstream releases")
    d.add_argument("name", nargs="*")
    d.set_defaults(func=cmd_outdated)


def build_parser():
    """The full argument parser, with every subcommand registered.

    Separate from main() so a test can ask what the command line accepts
    without running anything, and so the subcommands are declared in six
    topical groups instead of one long run. Adding a command then has an
    obvious home, and reading one group does not mean reading all of them.
    """
    p = argparse.ArgumentParser(
        prog="minerva", description="Minerva - Athenadria's package manager")
    p.add_argument("--version", action="version", version=f"minerva {VERSION}")
    p.add_argument("--root", default="/", help="operate on an alternate root")
    sub = p.add_subparsers(dest="command", required=True)
    for register in (_add_build_commands, _add_graph_commands,
                     _add_sentinel_commands, _add_inspect_commands,
                     _add_adopt_commands, _add_upstream_commands):
        register(sub)
    return p


def parse_args(argv=None):
    """Parse `argv` (or sys.argv) into a Namespace carrying `func`."""
    return build_parser().parse_args(argv)


def _install_signal_handlers():
    """Turn SIGHUP and SIGTERM into SystemExit.

    A closed terminal or a kill would otherwise end the process without
    unwinding, skipping every cleanup and rollback path a transaction
    depends on.
    """
    for sig in (signal.SIGHUP, signal.SIGTERM):
        signal.signal(sig, lambda signum, _frame: sys.exit(128 + signum))


def main(argv=None):
    """Parse the command line and dispatch. Returns the process exit code."""
    args = parse_args(argv)
    _install_signal_handlers()
    return args.func(args)
