# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
"""Converting PKGBUILDs into Minerva recipes.

Athenadria's 210 adopted packages were built with makepkg before Minerva
existed. Their PKGBUILDs hold exactly what a recipe needs - source URL,
version, build steps - so the conversion is mechanical rather than a rewrite.

This is a migration aid, not a permanent part of Minerva. Once every package
has a recipe it has no further use.

The mapping:

    pkgname pkgver pkgrel      ->  name version release
    pkgdesc url license        ->  summary homepage license
    source=() sha256sums=()    ->  sources=() sha256=()
    depends=() makedepends=()  ->  needs_run=() needs_build=()
    build()                    ->  build()
    package()  with $pkgdir    ->  stage()  with $STAGE

Two things do not convert and are reported rather than guessed at:
`sha256sums=(SKIP)` means no digest was ever recorded, so it has to be fetched
and computed; and a PKGBUILD whose pkgname is an array builds several packages
from one file, which Minerva has no equivalent for.
"""

import base64
import re
import subprocess

# Sourcing the PKGBUILD and asking bash for the values avoids reimplementing
# shell array and expansion semantics in Python, badly. Function bodies come
# back base64-encoded so newlines survive the tab-separated protocol.
_DUMP = r'''
# No `set -u`: these are other people's scripts and many reference variables
# makepkg would have defined. The placeholder values are never used - function
# bodies come from `declare -f`, which prints source text, not expansions.
export pkgdir=/pkgdir srcdir=/srcdir startdir=/startdir CARCH=x86_64
export CFLAGS="" CXXFLAGS="" LDFLAGS="" MAKEFLAGS=""
. "$1" >/dev/null 2>&1 || true
emit(){ printf '%s\t%s\n' "$1" "$2"; }
for v in pkgver pkgrel pkgdesc url; do
    eval "val=\${$v-}"
    [ -n "$val" ] && emit "S:$v" "$val"
done
eval 'names=("${pkgname[@]-}")'
for n in "${names[@]}"; do [ -n "$n" ] && emit "A:pkgname" "$n"; done
for arr in source sha256sums md5sums depends makedepends license options; do
    eval "items=(\"\${$arr[@]-}\")"
    for i in "${items[@]}"; do [ -n "$i" ] && emit "A:$arr" "$i"; done
done
for fn in prepare build package check; do
    if declare -F "$fn" >/dev/null 2>&1; then
        body=$(declare -f "$fn" | base64 -w0)
        emit "F:$fn" "$body"
    fi
done
'''

_FUNC_WRAPPER = re.compile(r"^\s*\w+\s*\(\)\s*\n?\{\s*\n(.*)\n\}\s*$", re.S)


class ImportError_(Exception):
    """Raised when a PKGBUILD cannot be converted into a recipe.

    Named with a trailing underscore because ImportError is a builtin, and
    shadowing it in a module about importing would be a trap.
    """
    pass


def _body(encoded):
    """Strip the `name () { ... }` wrapper bash prints around a function.

    The body is used exactly as bash printed it. Do not re-indent: an
    unquoted here-document delimiter must sit at column 0, so adding leading
    whitespace to every line turns a valid function into a syntax error. Bash
    already indents its output sensibly.
    """
    text = base64.b64decode(encoded).decode("utf-8", "replace")
    m = _FUNC_WRAPPER.match(text.strip())
    return m.group(1) if m else text


def read_pkgbuild(path):
    """Return a dict of the PKGBUILD's fields, or raise ImportError_."""
    script = _DUMP
    try:
        out = subprocess.run(["bash", "-c", script, "bash", path],
                             capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ImportError_(f"cannot read {path}: {exc}") from exc

    data = {"scalars": {}, "arrays": {}, "funcs": {}}
    for line in out.stdout.splitlines():
        parts = line.split("\t", 1)
        if len(parts) != 2:
            continue
        tag, value = parts
        kind, _, key = tag.partition(":")
        if kind == "S":
            data["scalars"][key] = value
        elif kind == "A":
            data["arrays"].setdefault(key, []).append(value)
        elif kind == "F":
            data["funcs"][key] = value
    if not data["arrays"].get("pkgname"):
        raise ImportError_(f"{path}: no pkgname")
    return data


def derive_watch(sources, name):
    """Work out where upstream publishes, from the source URL."""
    for s in sources:
        url = s.split("::")[-1]
        if "://" not in url:
            continue
        m = re.search(r"github\.com/([^/]+)/([^/]+?)(?:/|\.git|$)", url)
        if m:
            return f"github:{m.group(1)}/{m.group(2)}"
        m = re.search(r"gitlab\.com/([^/]+)/([^/]+?)(?:/|\.git|$)", url)
        if m:
            return f"index:https://gitlab.com/{m.group(1)}/{m.group(2)}/-/tags"
        # Anything else: watch the directory the tarball sits in.
        base = url.rsplit("/", 1)[0]
        if base.startswith("http"):
            return f"index:{base}/"
    return None


def _retemplate(url, version):
    """Put ${version} back into a source URL.

    Sourcing the PKGBUILD expands ${pkgver}, so the URL comes back with the
    version baked in. Minerva refuses to auto-bump a recipe whose source does
    not reference ${version} - otherwise an upgrade would silently re-fetch the
    old tarball - so the template has to be reconstructed.
    """
    if not version or version not in url:
        return url
    # Replace throughout the path, not just the filename: release URLs often
    # carry the version in a directory too, e.g.
    #   .../releases/download/3.7.2/polybar-3.7.2.tar.gz
    # Templating only the filename would fetch the new tarball from the old
    # version's directory. The scheme and host are left alone so a version-like
    # string in a hostname cannot be clobbered.
    m = re.match(r"^([a-zA-Z][a-zA-Z0-9+.-]*://[^/]+)(/.*)$", url)
    if not m:
        return url.replace(version, "${version}")
    host, path = m.group(1), m.group(2)
    return host + path.replace(version, "${version}")


def _subst(text):
    """PKGBUILD variables -> recipe variables."""
    for a, b in (("${pkgdir}", "${STAGE}"), ("$pkgdir", "$STAGE"),
                 ("${srcdir}", "${SRC}"), ("$srcdir", "$SRC"),
                 ("${pkgver}", "${version}"), ("$pkgver", "$version"),
                 ("${pkgrel}", "${release}"), ("$pkgrel", "$release"),
                 ("${pkgname}", "${name}"), ("$pkgname", "$name")):
        text = text.replace(a, b)
    return text


_QUOTED_HEREDOC = re.compile(r"""<<-?\s*(?:'([^']+)'|"([^"]+)"|\\(\w+))""")


def _retemplate_body(body, version):
    """Replace a hardcoded package version in a function body with ${version}.

    The generated PKGBUILDs wrote `cd feh-3.10.3` rather than `cd feh-$pkgver`,
    so after a version bump the build looked for a directory that no longer
    exists - 51 recipes failed that way. Only versions with a dot are touched
    ("1" or "git" would match far too much), only as whole tokens, and never
    inside a quoted heredoc, where ${version} would be written out literally.
    """
    if "." not in version or "$" in version:
        return body
    rx = re.compile(r"(?<![0-9A-Za-z.])" + re.escape(version) + r"(?![0-9A-Za-z])")
    out, quoted_end = [], None
    for line in body.split("\n"):
        if quoted_end is not None:
            out.append(line)
            if line.strip() == quoted_end:
                quoted_end = None
            continue
        out.append(rx.sub("${version}", line))
        m = _QUOTED_HEREDOC.search(line)
        if m:
            quoted_end = next(g for g in m.groups() if g)
    return "\n".join(out)


def convert(path, say=print):
    """Turn one PKGBUILD into recipe text. Returns (text, warnings)."""
    data = read_pkgbuild(path)
    warnings = []

    names = data["arrays"]["pkgname"]
    if len(names) > 1:
        raise ImportError_(
            f"builds {len(names)} packages from one file ({', '.join(names)}); "
            f"Minerva has no split-package equivalent")
    name = names[0]

    version = data["scalars"].get("pkgver", "0")
    release = data["scalars"].get("pkgrel", "1")
    sources = data["arrays"].get("source", [])
    sums = [s for s in data["arrays"].get("sha256sums", [])]

    if not sources:
        warnings.append("no source= (was built from a local tree?)")
    if any(s.upper() == "SKIP" for s in sums) or not sums:
        warnings.append("no usable sha256 - must be fetched and computed")
        sums = []
    if "package" not in data["funcs"]:
        raise ImportError_("no package() - nothing to stage")

    out = [f"name={name}", f"version={version}", f"release={release}"]
    if data["scalars"].get("pkgdesc"):
        out.append(f'summary="{data["scalars"]["pkgdesc"]}"')
    if data["scalars"].get("url"):
        out.append(f'homepage={data["scalars"]["url"]}')
    if data["arrays"].get("license"):
        out.append(f'license="{" ".join(data["arrays"]["license"])}"')
    out.append("")

    if sources:
        out.append("sources=(" + " ".join(_retemplate(_subst(s), version)
                                          for s in sources) + ")")
    if sums:
        out.append("sha256=(" + " ".join(sums) + ")")
    watch = derive_watch(sources, name)
    if watch:
        out.append(f"watch={watch}")
    else:
        warnings.append("could not derive watch= from the source URL")
    out.append("")

    for arr, key in (("makedepends", "needs_build"), ("depends", "needs_run")):
        vals = [re.split(r"[<>=]", v)[0] for v in data["arrays"].get(arr, [])]
        if vals:
            out.append(f"{key}=({' '.join(vals)})")
    if data["arrays"].get("options"):
        out.append(f"options=({' '.join(data['arrays']['options'])})")
    out.append("")

    for fn, target in (("prepare", "prepare"), ("build", "build"),
                       ("package", "stage")):
        if fn in data["funcs"]:
            body = _retemplate_body(_subst(_body(data["funcs"][fn])), version)
            out.append(f"{target}() {{")
            out.append(body)
            out.append("}")
            out.append("")

    return "\n".join(out).rstrip() + "\n", warnings
