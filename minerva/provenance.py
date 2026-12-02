# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
"""Build provenance: a tamper-evident attestation of how a package was built.

`attest()` gathers the inputs a build saw -- the recipe, the verified source
digests, the toolchain, the build-relevant environment, and the versions of the
packages linked against -- and derives a content hash over those INPUTS. Two
reproducible builds of the same recipe yield the same `input_id`, so the
attestation does not merely describe a build: it is checkable evidence of the
reproducibility claim. `built_at` and other host-specific facts are recorded but
deliberately kept OUT of the hash, or identical rebuilds on two machines would
disagree.

Where it plugs in (you wire these -- it is your core):
  - build.py, just before pkg.create(): build the attestation and pass it on.
  - pkg.py create(): add a 4th _add_blob(tar, "PROVENANCE", json).
  - install/db.py: write the blob to db/<pkg>/provenance.
  - cli.cmd_verify(): call check() and report ok/FAIL (treat "no provenance"
    as UNATTESTED, never FAIL, so the existing packages don't all go red).
"""
import hashlib
import json
import os
import subprocess
import time

FORMAT = "minerva-prov-1"

# The single source of truth for what the hash covers. inputs() produces exactly
# these keys and check() recomputes over exactly these keys, so the two can never
# drift apart (a drift would make verify reject good packages or accept tampered
# ones -- the checker must be provably consistent with the recorder).
INPUT_KEYS = ("name", "version", "release", "recipe_sha256", "sources",
              "toolchain", "build_env", "deps")

# Only the environment variables that actually change a build's output. PATH,
# HOME, the build directory and the like are host facts, not inputs, and must
# not enter the hash -- otherwise two machines building the same recipe produce
# different ids and the reproducibility proof is lost.
ENV_KEYS = ("CFLAGS", "CXXFLAGS", "LDFLAGS", "CPPFLAGS", "MAKEFLAGS")


def _canon(obj):
    """Canonical JSON bytes: sorted keys, no insignificant whitespace. The hash
    is taken over this, so its stability is the entire contract. Everything fed
    in is plain JSON types (str/int/list/dict), so a round-trip through the
    on-disk provenance file re-serializes here identically."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False).encode("utf-8")


def toolchain():
    """Capture the toolchain identity, once per build (never per source)."""
    def first_line(cmd):
        try:
            out = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
            return (out.stdout or out.stderr).splitlines()[0].strip()
        except (OSError, subprocess.SubprocessError, IndexError):
            return None
    return {
        "gcc": first_line(["gcc", "-dumpfullversion"]),   # e.g. "16.0.1"
        "ld": first_line(["ld", "--version"]),            # e.g. "GNU ld (GNU Binutils) 2.46"
        "libc": first_line(["ldd", "--version"]),         # e.g. "ldd (GNU libc) 2.42"
    }


def inputs(recipe, env, deps, tool=None):
    """The hashed part: everything that determines the build's output.

    recipe - needs .name .version .release .text .sources .sha256
    env    - the environment recipe.run() used (build.py has it in hand)
    deps   - {package: version} this build linked against (the measured graph)
    tool   - pass a captured toolchain() dict; omitted, it is captured now
    """
    return {
        "name": recipe.name,
        "version": recipe.version,
        "release": recipe.release,
        "recipe_sha256": hashlib.sha256(recipe.text.encode("utf-8")).hexdigest(),
        # sources and sha256 run in parallel (see build.fetch); on a plain build
        # recipe.sha256 is authoritative. NOTE: on a --no-verify version BUMP the
        # recipe still carries the PREVIOUS release's digests, so attest a bump
        # only after the digest is recorded, or record the fetched digest instead.
        "sources": [{"src": s, "sha256": h}
                    for s, h in zip(recipe.sources, recipe.sha256)],
        "toolchain": tool if tool is not None else toolchain(),
        "build_env": {k: env[k] for k in ENV_KEYS if k in env},
        "deps": dict(sorted(deps.items())),
    }


def input_id(inp):
    """The content hash over the INPUTS. Stable across reproducible rebuilds."""
    return hashlib.sha256(_canon(inp)).hexdigest()


def attest(recipe, env, deps, tool=None, built_at=None):
    """The full attestation: hashed inputs, the input_id, and recorded (NOT
    hashed) host facts. This JSON rides in the package as the PROVENANCE blob
    and lands at db/<pkg>/provenance on install."""
    inp = inputs(recipe, env, deps, tool=tool)
    att = {"format": FORMAT}
    att.update(inp)
    att["built_at"] = int(built_at if built_at is not None else time.time())
    att["input_id"] = input_id(inp)
    return att


def check(attestation):
    """Recompute input_id from the attestation's OWN recorded inputs and confirm
    it matches the stored id. Returns (ok, recomputed_or_None).

    It never trusts the stored id: it rebuilds the hashed subset from the
    recorded input fields, so tampering with any one of them is detected. A
    malformed attestation missing an input field fails closed.
    """
    if not all(k in attestation for k in INPUT_KEYS):
        return (False, None)
    inp = {k: attestation[k] for k in INPUT_KEYS}
    recomputed = input_id(inp)
    return (recomputed == attestation.get("input_id"), recomputed)


# --- the verify brain, so cli.cmd_verify is a one-line call -----------------

UNATTESTED = "unattested"   # no provenance recorded -- predates it, NOT a fault
OK = "ok"
FAIL = "fail"


def sha256_file(path):
    """sha256 of a file's bytes, chunked (recipe files are small, but this is
    the same primitive the rest of verify uses)."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def load(path):
    """Read a stored attestation, or None if there is no provenance file."""
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return None


def verify_installed(pkgdir):
    """Verify one installed package's provenance. `pkgdir` is its db directory,
    holding `provenance` and `recipe`. Returns (status, detail):

      UNATTESTED - no provenance file (the package predates provenance). NOT a
                   fault; cmd_verify should report it, never fail on it.
      OK         - attestation intact AND the installed recipe matches it.
      FAIL       - detail says which check failed.

    Two checks, in order: the attestation recomputes (nothing in it was
    altered), then the recipe it claims to be built from still matches, by
    comparing recipe_sha256 to the sha256 of the installed recipe file. (That
    cross-check holds only if install writes the RECIPE blob to db/<pkg>/recipe
    verbatim -- the same utf-8 bytes that were hashed at build.)
    """
    att = load(os.path.join(pkgdir, "provenance"))
    if att is None:
        return (UNATTESTED, "no provenance recorded")
    ok, _ = check(att)
    if not ok:
        return (FAIL, "attestation altered (input_id does not recompute)")
    recipe_path = os.path.join(pkgdir, "recipe")
    if not os.path.exists(recipe_path):
        return (FAIL, "attestation present but no recipe to cross-check")
    if att.get("recipe_sha256") != sha256_file(recipe_path):
        return (FAIL, "installed recipe does not match the attested recipe")
    return (OK, (att.get("input_id") or "")[:12])
