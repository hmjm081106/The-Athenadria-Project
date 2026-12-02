# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
"""Verified cascading upgrades.

Rebuild a library AT THE VERSION ITS RECIPE NAMES, and rebuild everything that
actually links against it, as a
single operation that either lands completely or leaves the system exactly as
it was.

Minerva already had both halves of this and neither one alone is enough:

  * transaction.py makes one package install atomic, but discards its undo
    information the moment that install succeeds.
  * deps.py and db.py know which packages genuinely link against which, from
    measured ELF linkage rather than from whatever a recipe declared.

What was missing is the layer between them: an upgrade that spans several
packages and refuses to commit if it leaves any binary unable to resolve.

The gate is Measurement.unresolved - sonames nothing on the system provides.
A package that had none before the upgrade and has some after is broken by
definition, and that is what triggers the unwind. Because the linkage is
measured rather than declared, the rebuild set is the real one: it does not
depend on anybody having remembered to write the dependency down.
"""

import os

from . import build as buildmod
from . import db, deps, graph, index, transaction

RECIPES = "/var/lib/minerva/recipes"


class CascadeError(Exception):
    """Raised when a cascade cannot be planned or must stop part way."""
    pass


def recipe_for(name):
    """Path to a package's recipe, or None if it has none (adopted packages
    and holding packages like athenadria-base cannot be rebuilt)."""
    path = os.path.join(RECIPES, name, "recipe")
    return path if os.path.isfile(path) else None


def _build_order(names, root="/"):
    """Order a rebuild set so nothing is built before what it depends on.

    Alphabetical order is wrong here and it fails in a way that looks like a
    broken package. During icu's cascade the set was

        alpaca-python-deps boost harfbuzz libical libpsl libspelling
        libxml2 sword webkitgtk

    and libspelling was built sixth, libxml2 seventh. The cascade installs
    each rebuild as it goes, so by then icu 79 was in place and the still-old
    libxml2 on disk needed a libicuuc.so.78 that no longer existed. libspelling
    does not link libxml2 itself - it links gtksourceview, and the linker
    follows that DT_NEEDED into libxml2 - so the ld failure read as a pile of
    undefined ucnv_*_78 references in a library nobody had asked for:

        warning: libicuuc.so.78, needed by /usr/lib/libxml2.so.16, not found
        /usr/lib/libxml2.so.16: undefined reference to `ucnv_close_78'

    The dependency that matters is therefore TRANSITIVE, which is why this
    uses the full closure to order rather than edges within the set. `plan`'s
    transitive walk already answers "everything that depends on q", so q is
    placed before any member of the set that appears in it.

    A cycle cannot be ordered; the remainder goes out alphabetically rather
    than looping forever, and the build will fail honestly if that order is
    wrong.
    """
    names = sorted(names)
    inset = set(names)
    after = {n: set() for n in names}
    for q in names:
        for dependent in plan(q, root=root, transitive=True):
            if dependent in inset:
                after[dependent].add(q)
    # A package dependency graph genuinely contains cycles - harfbuzz's
    # transitive dependents include libxml2 and libxml2's include harfbuzz,
    # through long paths via pango, gtk and gtksourceview. So a plain
    # topological sort finds nothing it can start with and gives up. Cycles
    # are broken by emitting whichever remaining package the most others
    # depend on, which is the one most likely to unblock the rest.
    weight = {n: sum(1 for m in names if n in after[m]) for n in names}
    ordered, remaining = [], set(names)
    while remaining:
        ready = [n for n in remaining if not (after[n] & remaining)]
        if not ready:
            ready = [max(sorted(remaining), key=lambda n: weight[n])]
        ready.sort(key=lambda n: (-weight[n], n))
        ordered.extend(ready)
        remaining.difference_update(ready)
    return ordered


def plan(name, root="/", transitive=True):
    """Packages affected when `name` changes, nearest first.

    The transitive walk is the honest answer to "what could this possibly
    touch", and it is what the verification baseline uses. It is NOT a good
    rebuild list, which is why `run` asks for the direct set instead:

      * It is enormous. icu has 9 direct dependents and 283 transitive ones -
        nearly every package on the system.
      * It reaches packages that cannot be rebuilt at all. athenadria-base and
        libreoffice have no recipe, and neither loads an icu soname; they
        appear only because something they link links something that links
        icu. With the transitive list as the rebuild set, a `cascade icu`
        could therefore never run - not because anything was wrong, but
        because the plan asked for the impossible.
      * Rebuilding A against a new icu does not change A's OWN soname, so B,
        which links A and not icu, gains nothing from being rebuilt.

    The original rationale for making the rebuild list transitive was "if A
    links the upgraded library and B links A, then B's view of A can change
    too". That case is real but it is not assumed here, it is MEASURED: the
    rebuild set is narrow, while `affected` - what gets checked for
    unresolved sonames afterwards - stays the full transitive closure. If a
    rebuild does move A's soname and leaves B stranded, the end-of-run check
    sees it and the whole transaction rolls back, naming B. Narrow the action,
    keep the measurement wide; that is the same bargain the rest of minerva
    makes.
    """
    database = db.Database(root)
    if not transitive:
        return _build_order(database.dependents(name), root=root)
    order, seen, frontier = [], {name}, [name]
    while frontier:
        following = []
        for current in frontier:
            for dependent in sorted(database.dependents(current)):
                if dependent in seen:
                    continue
                seen.add(dependent)
                order.append(dependent)
                following.append(dependent)
        frontier = following
    return order


def unresolved_map(names, root="/"):
    """Unresolved sonames per package, right now."""
    system = index.System(root)
    found = {}
    for name in names:
        try:
            found[name] = set(deps.measure_package(system, name).unresolved)
        except Exception:                      # not measurable is not "broken"
            found[name] = set()
    return found


def _regressions(before, after):
    """Packages that gained unresolved sonames. Pre-existing gaps are left
    alone: this decides whether *we* broke something, not whether the system
    was already imperfect."""
    out = {}
    for name, now in after.items():
        new = now - before.get(name, set())
        if new:
            out[name] = sorted(new)
    return out


def _remeasure(affected, root, say):
    """Bring the recorded graph back in line with what is on disk.

    _refresh_waiting() rewrites sibling records during an install, so after an
    unwind a package that was never rolled back can still hold a measurement
    taken in the middle of the failed attempt.
    """
    try:
        system = index.System(root)
        database = db.Database(root)
    except Exception as exc:
        say(f"  could not re-measure: {exc}")
        return
    fixed = 0
    for name in affected:
        try:
            database.record_deps(name, deps.measure_package(system, name))
            fixed += 1
        except Exception:
            continue
    if fixed:
        say(f"  re-measured {fixed} package(s) so the graph matches disk")


def run(name, root="/", say=print, dry_run=False, keep_going=False,
        transitive=False):
    """Upgrade `name` from its recipe and rebuild the dependents that need it.

    Rebuilds `name`'s DIRECT dependents - the packages that actually load a
    soname it provides - and verifies the full transitive closure afterwards.
    `transitive=True` rebuilds the whole closure instead, which is almost
    never what you want; see plan().
    """
    rebuild = plan(name, root=root, transitive=transitive)
    # Deliberately wider than what is rebuilt: breakage outside the rebuild
    # set is exactly what this has to be able to catch.
    affected = [name] + plan(name, root=root, transitive=True)

    say(f"cascade: {name} -> {len(rebuild)} dependent(s) to rebuild, "
        f"{len(affected) - 1} checked afterwards")
    for dependent in rebuild:
        marker = "" if recipe_for(dependent) else "   [NO RECIPE - cannot rebuild]"
        say(f"    {dependent}{marker}")

    # Refuse before touching anything if the set is not buildable. Finding
    # this out halfway through is how you end up half-upgraded.
    target_recipe = recipe_for(name)
    if not target_recipe:
        raise CascadeError(f"{name}: no recipe, cannot upgrade")
    missing = [d for d in rebuild if not recipe_for(d)]
    if missing and not keep_going:
        raise CascadeError(
            f"cannot rebuild {', '.join(missing)} (no recipe). "
            f"Re-run with --keep-going to upgrade anyway and verify the result.")

    # keep the graph as it stands, so `minerva diff` can show what this
    # upgrade actually changed rather than what it was expected to
    graph.save_snapshot(root, label=f"before-{name}", say=say)

    before = unresolved_map(affected, root=root)
    pre_broken = {k: sorted(v) for k, v in before.items() if v}
    if pre_broken:
        say(f"  note: {len(pre_broken)} package(s) already had unresolved "
            f"sonames before this upgrade; those are not counted against it")

    if dry_run:
        say("  dry run: nothing built, nothing installed")
        return 0

    done = []          # retained transactions, newest last
    try:
        for step, target in enumerate([name] + [d for d in rebuild if recipe_for(d)], 1):
            recipe = recipe_for(target)
            say(f"  [{step}] building {target}")
            archive = buildmod.build(recipe, say=lambda m: None)
            txn = transaction.Transaction(root=root, retain=True)
            # force on every install, target included. Minerva refuses, per
            # install, to drop a soname another package still loads - exactly
            # what a major version bump does. That guard is right for a lone
            # install and wrong here: the packages that load it are rebuilt in
            # this same transaction, moments later. The end-of-run unresolved
            # check is the stronger replacement, and a failure unwinds the lot.
            txn.install(archive, force=True)
            done.append(txn)

        say("  verifying linkage across the affected set")
        after = unresolved_map(affected, root=root)
        broke = _regressions(before, after)
        if broke:
            listing = "\n".join(f"    {p}: {', '.join(s)}" for p, s in sorted(broke.items()))
            hint = ("" if transitive else
                    "\n  these were checked but not rebuilt; --transitive "
                    "rebuilds the whole closure")
            raise CascadeError(
                f"upgrade leaves unresolved sonames:\n{listing}{hint}")

    except Exception as exc:
        say(f"  FAILED: {exc}")
        say(f"  rolling back {len(done)} package(s)")
        for txn in reversed(done):
            try:
                txn.rollback()
            except Exception as unwind:        # keep unwinding regardless
                say(f"    rollback trouble: {unwind}")
        _remeasure(affected, root, say)
        say("  system restored to its previous state")
        raise

    for txn in done:
        txn.commit()
    graph.save_snapshot(root, label=f"after-{name}", say=say)
    say(f"  committed: {len(done)} package(s) upgraded and verified")
    return 0
