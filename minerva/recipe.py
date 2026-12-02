# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
"""Recipes: how Minerva is told to build a package.

A recipe is a shell file. Metadata is plain variables; the work is done by
build() and stage(), with an optional prepare() before them for patching an
extracted tree. Shell is the right language here because
building software from source *is* running shell commands, and pretending
otherwise adds a translation layer that leaks as soon as a package needs
something unusual.

    name=zlib
    version=1.3.1
    release=1
    summary="Compression library"
    sources=(https://zlib.net/zlib-${version}.tar.gz)
    sha256=(9a93b2b7df...)

    build() {
        cd "zlib-${version}"
        ./configure --prefix=/usr
        make
    }

    stage() {
        cd "zlib-${version}"
        make DESTDIR="$STAGE" install
    }

$STAGE is a staging directory that becomes the package root; nothing is
installed onto the live system during a build.
"""

import os
import subprocess

SCALARS = ["name", "version", "release", "summary", "homepage", "license",
           "watch", "watch_pattern"]
ARRAYS = ["sources", "sha256", "needs_build", "needs_run", "options"]

# The only functions a recipe may define, in the order build.py runs them.
# Anything else is rejected rather than ignored - see _validate().
PHASES = ("prepare", "build", "stage")

# Sourcing the recipe and asking bash for the values avoids reimplementing
# shell quoting, expansion and array syntax in Python - badly.
_DUMP = r"""
set -eu
. "$1"
for v in {scalars}; do
    printf '%s\t%s\n' "S:$v" "${{!v-}}"
done
for v in {arrays}; do
    eval 'items=("${{'"$v"'[@]-}}")'
    for i in "${{items[@]}}"; do
        [ -n "$i" ] && printf '%s\t%s\n' "A:$v" "$i"
    done
done
while read -r fn; do
    printf '%s\t%s\n' "F:$fn" "yes"
done < <(declare -F | awk '{{print $3}}')
""".format(scalars=" ".join(SCALARS), arrays=" ".join(ARRAYS))



# Functions every recipe phase can call. Defined before the recipe is sourced
# so a recipe can override them, and harmless if never used.
_MINERVA_HELPERS = r"""
# needs_patch LABEL TEST
#   TEST is a shell expression describing the DEFECT. True means the defect is
#   present and the patch should run. False means upstream fixed it, and the
#   patch is stale - Minerva says so rather than letting it rot in the recipe.
needs_patch() {
    local _label="$1" _test="$2"
    if eval "$_test" >/dev/null 2>&1; then
        printf 'APPLIED	%s
' "$_label" >> "${MINERVA_PATCH_LOG:-/dev/null}"
        return 0
    fi
    printf 'STALE	%s
' "$_label" >> "${MINERVA_PATCH_LOG:-/dev/null}"
    return 1
}
"""

class RecipeError(Exception):
    """Raised when a recipe cannot be read, or says something impossible."""
    pass


class Recipe:
    """One parsed recipe: its scalars, its arrays and the phases it defines.

    Everything is read by sourcing the file in bash and dumping what it
    declared, so what Minerva believes a recipe says and what bash would do
    with it cannot diverge. See _load.
    """

    def __init__(self, path):
        self.path = os.path.abspath(path)
        self.dir = os.path.dirname(self.path)
        with open(self.path, encoding="utf-8") as f:
            self.text = f.read()
        self.scalars = {}
        self.arrays = {k: [] for k in ARRAYS}
        self.functions = set()
        self._load()
        self._validate()

    def _load(self):
        """Ask bash what the recipe defines, rather than parsing it.

        A recipe is a bash script, so only bash knows what it means: a
        version built from a variable, a source list assembled in a loop. A
        parser would be a second, worse bash. The 60-second timeout is there
        because a recipe that reads stdin would otherwise hang forever.
        """
        try:
            out = subprocess.run(
                ["bash", "-c", _DUMP, "bash", self.path],
                capture_output=True, text=True, timeout=60,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise RecipeError(f"{self.path}: cannot read recipe: {exc}") from exc
        if out.returncode != 0:
            raise RecipeError(f"{self.path}: {out.stderr.strip() or 'failed to source'}")
        for line in out.stdout.splitlines():
            parts = line.split("\t", 1)
            if len(parts) != 2:
                continue
            tag, value = parts
            kind, _, key = tag.partition(":")
            if kind == "S" and value:
                self.scalars[key] = value
            elif kind == "A":
                self.arrays[key].append(value)
            elif kind == "F":
                self.functions.add(key)

    def _validate(self):
        """Reject a recipe whose contents cannot produce a package.

        Each check is a failure that otherwise appears much later: a missing
        stage() packages nothing, a phase Minerva does not run is work that
        silently never happens, and a sha256 list of the wrong length means
        some source is unverified. Refuse rather than guess.
        """
        for required in ("name", "version"):
            if not self.scalars.get(required):
                raise RecipeError(f"{self.path}: missing {required}=")
        if "stage" not in self.functions:
            raise RecipeError(f"{self.path}: missing stage() - nothing would be packaged")
        unknown = sorted(self.functions - set(PHASES))
        if unknown:
            raise RecipeError(
                f"{self.path}: defines {', '.join(n + '()' for n in unknown)}, "
                f"which Minerva does not run. The phases are "
                f"{', '.join(n + '()' for n in PHASES)}. Fold the work into one "
                f"of those, or add the phase to PHASES and to build.build().")
        sums = self.arrays["sha256"]
        srcs = self.arrays["sources"]
        if sums and len(sums) != len(srcs):
            raise RecipeError(
                f"{self.path}: {len(srcs)} sources but {len(sums)} sha256 entries")

    # -- accessors ----------------------------------------------------------

    @property
    def name(self):
        return self.scalars["name"]

    @property
    def version(self):
        return self.scalars["version"]

    @property
    def release(self):
        return self.scalars.get("release", "1")

    @property
    def sources(self):
        return list(self.arrays["sources"])

    @property
    def sha256(self):
        return list(self.arrays["sha256"])

    def metadata(self):
        """The recipe's fields as the key=value metadata a package carries."""
        meta = {
            "name": self.name,
            "version": self.version,
            "release": self.release,
        }
        for k in ("summary", "homepage", "license"):
            if self.scalars.get(k):
                meta[k] = self.scalars[k]
        for k in ("needs_build", "needs_run"):
            if self.arrays[k]:
                meta[k] = " ".join(self.arrays[k])
        return meta

    # -- execution ----------------------------------------------------------

    def run(self, phase, workdir, stage, log=None, patch_log=None):
        """Run one recipe phase with the build environment set up."""
        if phase not in self.functions:
            return True
        env = dict(os.environ)
        env.update({
            "STAGE": stage,
            "SRC": workdir,
            "RECIPE_DIR": self.dir,
            "name": self.name,
            "version": self.version,
            "release": self.release,
            "LC_ALL": "C",
            # A bare `make` builds on ONE core. 112 of the recipes call one;
            # only 26 pass -j themselves, so most source builds on an 8-thread
            # machine used one thread and left seven idle (measured: wxwidgets
            # 3.3.4 compiling at load average 1.03, a single cc1plus at 100%).
            # Setting it here - the one place that owns the build environment
            # - means no recipe has to remember. A -j on a recipe's own make
            # command line still wins over MAKEFLAGS, so the 26 that already
            # pass one are unchanged.
            #
            # If a package ever turns out to have a Makefile that is not
            # parallel-safe, the symptom is a build failure, not a bad
            # package: minerva refuses the build and restores the recipe. The
            # fix in that case is `make -j1` in that one recipe, not removing
            # this.
            "MAKEFLAGS": f"-j{os.cpu_count() or 1}",
        })
        if patch_log:
            env["MINERVA_PATCH_LOG"] = patch_log
        script = (f'set -euo pipefail\n{_MINERVA_HELPERS}\n'
                  f'. "{self.path}"\ncd "{workdir}"\n{phase}\n')
        proc = subprocess.run(
            ["bash", "-c", script],
            cwd=workdir, env=env, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        )
        if log is not None:
            log.write(proc.stdout or "")
        if proc.returncode != 0:
            tail = "\n".join((proc.stdout or "").splitlines()[-25:])
            raise RecipeError(f"{self.name}: {phase}() failed\n{tail}")
        return True
