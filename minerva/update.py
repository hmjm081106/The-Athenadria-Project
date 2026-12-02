# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
"""Update checking and upgrading.

Mirrors the workflow pacman gives, with a different source of truth:

    minerva check      ask every upstream what it has released   (like -Sy)
    minerva outdated   compare against what is installed         (like -Qu)
    minerva upgrade    rebuild at the new version and install    (like -Su)

Check results are cached so `outdated` is instant and offline, the same way
pacman separates syncing from querying.

Upgrading rewrites the recipe's version and digest in place. If anything after
that fails - the download, the build, the install - the original recipe is put
back. A failed upgrade must not leave a recipe claiming a version that was
never successfully built.
"""

import json
import os
import re
import time

from . import build as buildmod
from . import db, pkg, watch
from . import version as vers
from .recipe import Recipe, RecipeError
from .transaction import Transaction

RECIPES = "/var/lib/minerva/recipes"
CACHE = "/var/cache/minerva/upstream.json"


def recipe_paths(root="/", names=None):
    """Every recipe under the recipe tree, or just the named ones."""
    base = RECIPES if root == "/" else os.path.join(root, RECIPES.lstrip("/"))
    if not os.path.isdir(base):
        return {}
    out = {}
    for entry in sorted(os.listdir(base)):
        path = os.path.join(base, entry, "recipe")
        if os.path.isfile(path) and (names is None or entry in names):
            out[entry] = path
    return out


def load_cache(root="/"):
    """The saved upstream-version answers.

    Cached because `minerva check` over 300 recipes is 300 network requests,
    and the answers change on upstream's schedule, not on ours.
    """
    path = CACHE if root == "/" else os.path.join(root, CACHE.lstrip("/"))
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_cache(data, root="/"):
    """Write the upstream-version cache, creating its directory."""
    path = CACHE if root == "/" else os.path.join(root, CACHE.lstrip("/"))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, sort_keys=True)
    os.replace(tmp, path)


def check(root="/", names=None, say=print):
    """Query every watched upstream and refresh the cache."""
    cache = load_cache(root)
    paths = recipe_paths(root, names)
    if not paths:
        say("no recipes found")
        return cache

    for name, path in paths.items():
        try:
            recipe = Recipe(path)
        except RecipeError as exc:
            say(f"  {name}: unreadable recipe ({exc})")
            continue
        spec = recipe.scalars.get("watch")
        pattern = recipe.scalars.get("watch_pattern")
        installed = db.Database(root).get(name)
        current = installed.version if installed else recipe.version
        result = watch.latest(spec, name, pattern, current)
        entry = {"checked": int(time.time()), "recipe": recipe.version}
        if result:
            entry["latest"] = result.version
            entry["source"] = result.source
            previous = None
            mark = ""
            if vers.newer(result.version, recipe.version):
                mark = "  <- newer"
            say(f"  {name:<20} recipe {recipe.version:<12} upstream {result.version}{mark}")
        else:
            entry["error"] = result.error
            # A failed check must not erase what we already knew. Rate limits
            # and offline hosts are routine; forgetting a version we resolved
            # yesterday because today's request was refused would make
            # `outdated` silently shrink.
            previous = cache.get(name, {})
            if previous.get("latest"):
                entry["latest"] = previous["latest"]
                entry["source"] = previous.get("source")
                entry["stale"] = True
            say(f"  {name:<20} {result.error}")
        cache[name] = entry
    save_cache(cache, root)
    write_status(root)
    return cache


STATUS = "/var/cache/minerva/status"


def write_status(root="/"):
    """Write a status file cheap enough for a status bar to poll.

    First line is the count, so a bar module can read it with head -1 without
    parsing anything.
    """
    rows = outdated(root)
    path = STATUS if root == "/" else os.path.join(root, STATUS.lstrip("/"))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(f"{len(rows)}\n")
        for name, current, latest in rows:
            f.write(f"{name}\t{current}\t{latest}\n")
    os.replace(tmp, path)
    return rows


def outdated(root="/", names=None):
    """Packages whose upstream version is newer than what is installed.

    Returns a list of (name, installed, latest).
    """
    cache = load_cache(root)
    database = db.Database(root)
    rows = []
    for name, entry in sorted(cache.items()):
        if names and name not in names:
            continue
        latest = entry.get("latest")
        if not latest:
            continue
        installed = database.get(name)
        current = installed.version if installed else entry.get("recipe")
        if current and vers.newer(latest, current):
            rows.append((name, current, latest))
    return rows


def blessed(root="/", names=None, unreadable=None):
    """Installed packages whose RECIPE is ahead of what is installed.

    This is Athenadria's update source (see LIFECYCLE.md). A recipe's committed
    version-release is the vetted, known-good release; nothing reaches it
    except by a maintainer bumping, testing and committing the recipe. So these
    are safe by construction, unlike `outdated`, which is only what upstream
    has published and is informational.

    Returns a list of (name, installed, blessed) as full version-releases.
    Packages with no recipe (athenadria-base, adopted ones) are never listed:
    there is nothing vetted to move them to. A recipe that EXISTS but cannot
    be read is not "nothing to do" -- it is "could not check": its name is
    appended to `unreadable` when a list is passed, so callers never turn a
    blind spot into an all-clear (2026-11-08: spirv-tools' store recipe was
    a 0-byte file and was silently skipped).
    """
    database = db.Database(root)
    rows = []
    for name, path in recipe_paths(root, names).items():
        entry = database.get(name)
        if entry is None:
            continue
        try:
            recipe = Recipe(path)
        except (RecipeError, OSError, ValueError):
            if unreadable is not None:
                unreadable.append(name)
            continue
        iv, ir = entry.version, str(entry.release)
        rv, rr = recipe.version, str(recipe.release)
        if vers.newer(rv, iv) or (rv == iv and ir.isdigit() and rr.isdigit()
                                  and int(rr) > int(ir)):
            rows.append((name, f"{iv}-{ir}", f"{rv}-{rr}"))
    return rows


# -- recipe rewriting -------------------------------------------------------

_VERSION_LINE = re.compile(r"^(\s*version=).*$", re.MULTILINE)
_RELEASE_LINE = re.compile(r"^(\s*release=).*$", re.MULTILINE)
_SHA_BLOCK = re.compile(r"^\s*sha256=\((?:[^)]*)\)\s*$", re.MULTILINE)


def bump(path, new_version, new_sha=None):
    """Rewrite a recipe's version, reset its release, and replace its digest."""
    with open(path, encoding="utf-8") as f:
        text = f.read()
    updated, n = _VERSION_LINE.subn(lambda m: m.group(1) + new_version, text, count=1)
    if n == 0:
        raise RecipeError(f"{path}: no version= line to update")
    updated = _RELEASE_LINE.sub(lambda m: m.group(1) + "1", updated, count=1)
    if new_sha is not None:
        updated, n = _SHA_BLOCK.subn(f"sha256=({new_sha})", updated, count=1)
        if n == 0:
            # Recipes imported from PKGBUILDs have no sha256 block at all,
            # because those PKGBUILDs used sha256sums=(SKIP). Insert one after
            # sources= rather than failing: the first upgrade is exactly when
            # a digest becomes knowable.
            updated, n = re.subn(r"^(\s*sources=\([^)]*\)\s*)$",
                                 lambda m: m.group(1) + f"\nsha256=({new_sha})",
                                 updated, count=1, flags=re.MULTILINE)
            if n == 0:
                raise RecipeError(
                    f"{path}: no sha256=(...) block, and no sources=(...) "
                    f"line to put one after")
    with open(path, "w", encoding="utf-8") as f:
        f.write(updated)
    return text          # the original, for restoring on failure


def upgrade(name, new_version=None, root="/", install=True, say=print):
    """Rebuild a package at a newer upstream version and install it."""
    paths = recipe_paths(root, [name])
    if name not in paths:
        raise RecipeError(f"no recipe for {name} in {RECIPES}")
    path = paths[name]
    recipe = Recipe(path)

    if new_version is None:
        entry = load_cache(root).get(name, {})
        new_version = entry.get("latest")
        if not new_version:
            raise RecipeError(f"{name}: no upstream version known - run 'minerva check' first")

    # Whether to skip is a question about the SYSTEM, not about the recipe.
    # The two can disagree: a failed cascade rolls the system back but leaves
    # the recipe bumped, and on 2026-10-24 that drift turned this function
    # into a silent false success. wxwidgets' recipe said 3.3.4 after a failed
    # cascade, 3.3.3 was still installed, and `upgrade(name, "3.3.4")` found
    # newer("3.3.4", "3.3.4") False, printed "already at or ahead", and
    # returned None with exit status 0 - so the caller recorded an upgrade
    # that had never happened and never retried it.
    entry = db.Database(root).get(name)
    inst = entry.version if entry else None
    if inst and inst != "?" and vers.newer(recipe.version, inst):
        say(f"  note: {name}'s recipe says {recipe.version} but {inst} is "
            f"installed - the recipe has drifted ahead of the system")
    reference = inst if inst and inst != "?" else recipe.version
    if not vers.newer(new_version, reference):
        say(f"  {name} {reference} is already at or ahead of {new_version}")
        return None

    # Auto-bumping only works when the recipe derives its source URL from
    # ${version}. Anything else would silently rebuild the old tarball.
    if len(recipe.sources) != 1:
        raise RecipeError(
            f"{name}: has {len(recipe.sources)} sources; bump the recipe by hand")
    raw = _raw_source_line(path)
    # Any expansion of version counts, including ${version//./-} for tags
    # spelled asio-1-38-2.
    if raw and not re.search(r"\$\{?version\b", raw):
        raise RecipeError(
            f"{name}: sources= does not use ${{version}}, so an automatic bump "
            f"would fetch the old release; update the recipe by hand")

    say(f"upgrading {name} {recipe.version} -> {new_version}")
    original = bump(path, new_version, new_sha=None)

    try:
        bumped = Recipe(path)
        # Fetch unverified: the recipe still holds the previous release's
        # digest. What arrives is recorded below and enforced by the build.
        say("  fetching new source")
        local = buildmod.fetch(bumped, say=lambda *_: None, verify=False)
        digest = pkg.hash_file(local[0])
        bump(path, new_version, new_sha=digest)
        say(f"  sha256 {digest}")

        archive = buildmod.build(path, say=say)
        if install:
            Transaction(root).install(archive)
        return archive
    except BaseException as exc:
        # BaseException, not Exception: Ctrl+C, or the terminal closing
        # mid-download, must still put the recipe back. An interrupted
        # xorg-server upgrade once left its recipe claiming 26.0.99.902.
        say(f"  failed: {exc or type(exc).__name__}")
        with open(path, "w", encoding="utf-8") as f:
            f.write(original)
        say("  recipe restored to its previous version")
        raise


def _raw_source_line(path):
    """The literal sources= line, so a bump can edit the text in place.

    Editing the file rather than regenerating it keeps the recipe's comments
    and formatting, which are often the only record of why a patch exists.
    """
    with open(path, encoding="utf-8") as f:
        for line in f:
            if line.strip().startswith("sources="):
                return line
    return None
