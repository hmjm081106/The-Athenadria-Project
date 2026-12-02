# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
"""Turn a failed build's output into a diagnosis.

Minerva could always tell you THAT a build failed - the last 25 lines were
right there. What it could not do was say what KIND of failure it was, and
every one of these patterns cost real time to work out by hand:

  - meson reporting an undefined variable turned out to be a missing subdir()
    for an in-tree library, not a typo
  - a C++ macro "not declared in this scope" turned out to be defined only in
    the project's CMake config template, never the meson one
  - a missing header turned out to be a source compiled despite its feature
    being switched off, because nobody had guarded it
  - "source directory does not exist" was a source-cache collision serving
    another project's tarball

None of this is repair. Minerva does not guess at your source tree. It names
the class of problem and where to look, which is the part that takes the time.
"""

import re

# (label, pattern, what it usually means)
# Ordered most-specific first: the first match wins for a given line.
RULES = [
    (
        "soname still in use",
        re.compile(r"no longer provides (\S+), which \d+ package", re.I),
        "A major version bump moved the soname. The packages still loading the "
        "old one must be rebuilt against the new version first - that is what "
        "`minerva cascade` is for. Use --force only if you accept breaking them.",
    ),
    (
        "digest mismatch",
        re.compile(r"digest mismatch for (\S+)", re.I),
        "What arrived is not what the recipe recorded. Either upstream replaced "
        "the file under a fixed version, or the source cache handed over the "
        "wrong archive. Check `minerva provenance`-style facts before trusting it.",
    ),
    (
        "wrong source tree",
        re.compile(r"source directory \"?([^\"\n]+)\"? does not exist", re.I),
        "The extracted tree is not where the recipe expects. Usually the archive "
        "unpacked under a different directory name than the recipe assumes - or "
        "the cache served an archive belonging to another project that happens "
        "to share a filename.",
    ),
    (
        "meson: undefined variable",
        re.compile(r"ERROR: Unknown variable name [\"']?(\w+)[\"']?"),
        "A meson variable is used before anything defines it. Most often the "
        "meson.build that defines it is never pulled in - look for a missing "
        "subdir() in the top-level meson.build. Second most likely: the name is "
        "the build target where the dependency object (usually NAME_dep) belongs.",
    ),
    (
        "meson: index out of range",
        re.compile(r"ERROR: Index \d+ out of bounds of array of size (\d+)"),
        "Something split a string that did not have the expected shape - very "
        "often meson.project_version() in a release tarball, where the version "
        "script needs a git checkout and returns a bare string.",
    ),
    (
        "undefined macro or symbol",
        re.compile(r"error: [\"']?(\w+)[\"']? was not declared in this scope"),
        "A macro or symbol the build never defined. Check whether it is set only "
        "in a different build system's config template - projects that carry both "
        "CMake and meson often update one and forget the other.",
    ),
    (
        "missing header",
        re.compile(r"fatal error: ([\w./+-]+): No such file or directory"),
        "A header is not there. Either a build dependency is not installed, or a "
        "source file is being compiled although its feature is switched off - an "
        "option that gates the dependency lookup but not the sources, with no "
        "#ifdef guard in the file.",
    ),
    (
        "linker: undefined reference",
        re.compile(r"undefined reference to [`'](.+?)'"),
        "Compiled but did not link. Usually a library is missing from the link "
        "line, or a source file that defines the symbol was excluded from the "
        "build target.",
    ),
    (
        "meson/cmake: dependency not found",
        re.compile(r"(?:Dependency|Run-time dependency|Program) [\"']?([\w.+-]+)[\"']? (?:not found|found: NO)", re.I),
        "A build dependency is absent. Install it, or check whether the recipe "
        "means to disable the feature that wants it.",
    ),
    (
        "compiler out of memory",
        re.compile(r"(?:cc1plus|cc1|ld): (?:out of memory|Killed)", re.I),
        "The compiler was killed, almost always by the OOM killer. Lower the "
        "parallelism in build() - -j$(nproc) on 24 threads can exhaust RAM on a "
        "heavy C++ target.",
    ),
]


def diagnose(text, limit=3):
    """Return [(label, detail, explanation)] for a failed build's output."""
    found = []
    seen = set()
    for line in text.splitlines():
        for label, pattern, explanation in RULES:
            m = pattern.search(line)
            if not m:
                continue
            if label in seen:
                break
            seen.add(label)
            detail = m.group(1) if m.groups() else ""
            found.append((label, detail, explanation))
            break
    return found[:limit]


def report(text, say=print, limit=3):
    """Print a diagnosis, if anything in the output is recognisable."""
    hits = diagnose(text, limit=limit)
    if not hits:
        return False
    say("")
    say("  what this looks like:")
    for label, detail, explanation in hits:
        say(f"    {label}{': ' + detail if detail else ''}")
        for chunk in _wrap(explanation, 72):
            say(f"        {chunk}")
    return True


def _wrap(s, width):
    """Wrap `s` to `width`, for printing a diagnosis in a terminal."""
    out, line = [], ""
    for word in s.split():
        if len(line) + len(word) + 1 > width:
            out.append(line)
            line = word
        else:
            line = f"{line} {word}".strip()
    if line:
        out.append(line)
    return out
