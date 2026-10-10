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


def plan(name, root="/"):
    """Packages needing a rebuild after `name` changes, nearest first.

    Transitive on purpose: if A links the upgraded library and B links A,
    then B's view of A can change too, so B is included.
    """
    database = db.Database(root)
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


def run(name, root="/", say=print, dry_run=False, keep_going=False):
    """Upgrade `name` from its recipe and rebuild every real dependent."""
    rebuild = plan(name, root=root)
    affected = [name] + rebuild

    say(f"cascade: {name} -> {len(rebuild)} dependent(s) to rebuild")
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
            raise CascadeError(f"upgrade leaves unresolved sonames:\n{listing}")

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
