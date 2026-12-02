# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
"""Version comparison.

Upstream version strings are not consistent enough to compare as text or as
tuples of integers: 1.10 is newer than 1.9, 1.0 is newer than 1.0rc1, and
2.0.1 is newer than 2.0.

The rule used here, which matches rpm and pacman closely enough for practical
use: split each version into alternating runs of digits and letters, ignoring
separators, then compare run by run. Digit runs compare numerically, letter
runs alphabetically, and a digit run outranks a letter run. When one version
runs out of segments first, it is newer - unless the other continues with a
letter run, which marks a pre-release and is therefore older.
"""

import re

_SEGMENT = re.compile(r"\d+|[A-Za-z]+")

# Markers that indicate a pre-release. Deliberately excludes bare single
# letters: OpenSSL-style 1.1.1a is a patch revision and is NEWER than 1.1.1,
# whereas 1.0rc1 is a candidate for 1.0 and is OLDER than it.
PRERELEASE = {"alpha", "beta", "rc", "pre", "dev", "snapshot"}


def split(version):
    """Break a version into comparable segments."""
    return _SEGMENT.findall(version or "")


def _is_digits(seg):
    """Whether a version segment is purely numeric, so it compares as a
    number rather than as text - 10 is after 9, but "10" sorts before "9"."""
    return seg[0].isdigit()


def compare(a, b):
    """Return -1 if a < b, 0 if equal, 1 if a > b."""
    if a == b:
        return 0
    sa, sb = split(a), split(b)

    for x, y in zip(sa, sb):
        dx, dy = _is_digits(x), _is_digits(y)
        if dx and dy:
            ix, iy = int(x), int(y)
            if ix != iy:
                return -1 if ix < iy else 1
        elif dx != dy:
            # A number ranks above letters at the same position: 1.0 > 1.0rc.
            return 1 if dx else -1
        else:
            lx, ly = x.lower(), y.lower()
            px, py = lx in PRERELEASE, ly in PRERELEASE
            if px != py:
                return -1 if px else 1
            if lx != ly:
                return -1 if lx < ly else 1

    if len(sa) == len(sb):
        return 0

    # One ran out. What the longer one continues with decides: a pre-release
    # marker makes it older (1.0rc1 < 1.0), anything else makes it newer
    # (1.0.1 > 1.0, and 1.1.1a > 1.1.1).
    longer, sign = (sa, 1) if len(sa) > len(sb) else (sb, -1)
    nxt = longer[min(len(sa), len(sb))]
    if nxt.lower() in PRERELEASE:
        return -sign
    return sign


def newer(candidate, current):
    """Is `candidate` a newer version than `current`?"""
    return compare(candidate, current) > 0


def clean(tag):
    """Strip the decoration upstreams put on release tags: v1.2.3, release-1.2,
    pciutils-3.13.0 all become the bare version."""
    if not tag:
        return tag
    tag = tag.strip()
    if re.match(r"^[vV]\d", tag):
        # v prefix. Checked first, or v2_03_39 (lvm2) reads as a project
        # called "v2" and comes back as version 03.39.
        tag = tag[1:]
    else:
        # name- prefix: stop at the first separator followed by a digit. The
        # old greedy form ate into the version - asio-1-38-2 came back as "2".
        tag = re.sub(r"^[A-Za-z][A-Za-z0-9+]*(?:[-_][A-Za-z][A-Za-z0-9+]*)*[-_](?=\d)", "", tag)
    # 1-38-2 / 1_6_1: numbers joined by dashes or underscores are a dotted
    # version spelled for a tag name.
    if re.fullmatch(r"\d+(?:[-_]\d+)+", tag):
        tag = re.sub(r"[-_]", ".", tag)
    return tag
