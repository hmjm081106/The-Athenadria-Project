# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
"""Finding out what upstream has released.

Athenadria is its own distributor, so there is no repository database to sync
against. Instead each recipe declares where its upstream publishes releases,
and Minerva asks that source directly:

    watch=github:pciutils/pciutils
    watch=index:https://mj.ucw.cz/download/linux/pci/
    watch=cmd:curl -s https://example.org/latest

Every backend returns a bare version string or None with a reason. Nothing here
raises on a network failure: an upstream being unreachable is normal and must
not break an update check across every other package.
"""

import http.client
import json
import re
import subprocess
import urllib.error
import urllib.parse
import urllib.request

from . import version as vers

USER_AGENT = "minerva/0.1 (Athenadria package manager)"
TIMEOUT = 30

ARCHIVE = r"\.(?:tar\.(?:gz|xz|bz2|zst)|tgz|zip)"


class Result:
    """What upstream said: a version, or why there is no answer.

    Falsy when there is no version, so a caller can write `if result:`
    without having to know which of the failure modes it hit.
    """
    def __init__(self, version=None, error=None, source=None):
        self.version = version
        self.error = error
        self.source = source

    def __bool__(self):
        """True only when a version was actually found."""
        return self.version is not None


class RateLimited(Exception):
    """The host asked us to stop. Not a per-package failure."""


# GitHub allows 60 unauthenticated requests an hour. Athenadria has 80 packages
# watching GitHub, so a full check will hit the wall. Once it does, every
# further request is guaranteed to fail, and hammering the API to collect 60
# identical errors is both useless and rude - so the first refusal stops the
# rest of the run for that host.
_blocked = set()


def _host_of(url):
    """The hostname of `url`, for per-host rate limiting."""
    m = re.match(r"^[a-z]+://([^/]+)", url)
    return m.group(1) if m else url


def reset_limits():
    """Forget the recorded rate limits. For tests, and for a new run."""
    _blocked.clear()


def _get(url, as_json=False):
    """Fetch `url`, respecting this host's rate limit.

    Returns None rather than raising on any network or HTTP failure: a
    version check is advisory, and one unreachable host should not stop a
    sweep over 300 recipes.
    """
    host = _host_of(url)
    if host in _blocked:
        raise RateLimited(host)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT,
                                               "Accept": "*/*"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            raw = r.read()
    except urllib.error.HTTPError as exc:
        remaining = exc.headers.get("X-RateLimit-Remaining") if exc.headers else None
        if exc.code in (403, 429) and (remaining == "0" or
                                       exc.code == 429 or
                                       "rate limit" in str(exc.reason).lower()):
            _blocked.add(host)
            raise RateLimited(host) from exc
        raise
    if as_json:
        return json.loads(raw.decode("utf-8"))
    return raw.decode("utf-8", "replace")


# A release directory holds more than releases: documentation tarballs,
# bundled variants, patch sets. Scraping picked up "2.16.03-xdoc",
# "3.129-with-nspr-4.39" and "5c-1.20" as if they were versions. A real
# version starts with a digit and is digits, dots and at most a trailing
# alphanumeric part - no embedded hyphens.
_PLAUSIBLE = re.compile(r"^\d[\d.]*(\.?[a-z]+\d*)?$", re.I)


# Pre-release markers. With git ls-remote every tag is visible, not just what
# the project marked as its latest release, so this has to catch more:
# 1.0a1 / 2.0b3 as well as rc, nightly builds and previews.
_UNSTABLE = re.compile(
    r"(?i)(rc|alpha|beta|pre|dev|nightly|snapshot|preview|test|\d(?:a|b)\d)")


def _git_tags(url):
    """Tag names of a git remote, or None if git cannot be asked.

    Uses the git protocol rather than the GitHub REST API: there is no quota,
    so a full check no longer stops partway through with ~80 GitHub-hosted
    recipes against a limit of 60 requests an hour.
    """
    env = {"GIT_TERMINAL_PROMPT": "0", "PATH": "/usr/bin:/bin", "LC_ALL": "C"}
    try:
        out = subprocess.run(["git", "ls-remote", "--tags", "--refs", url],
                             capture_output=True, text=True, timeout=TIMEOUT, env=env)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if out.returncode != 0:
        return None
    return [line.split("refs/tags/", 1)[1]
            for line in out.stdout.splitlines() if "refs/tags/" in line]


def _pick_newest(candidates):
    """Highest version among candidates, ignoring pre-releases when a stable
    one exists, and discarding strings that are not versions at all."""
    candidates = [c for c in candidates if c and _PLAUSIBLE.match(c)]
    if not candidates:
        return None
    stable = [c for c in candidates if not _UNSTABLE.search(c)]
    pool = stable or candidates
    best = pool[0]
    for c in pool[1:]:
        if vers.newer(c, best):
            best = c
    return best


# -- backends --------------------------------------------------------------

def _release_redirect(repo):
    """The project's own "latest release" tag, via github.com/<repo>/releases/latest.

    That page redirects to the release the maintainers marked as latest - the
    same answer the REST API gives - but it is an ordinary web page with no
    60-requests-an-hour quota. None when the project publishes no releases.
    """
    try:
        conn = http.client.HTTPSConnection("github.com", timeout=TIMEOUT)
        conn.request("HEAD", f"/{repo}/releases/latest", headers={"User-Agent": USER_AGENT})
        resp = conn.getresponse()
        location = resp.getheader("Location") or ""
        conn.close()
    except (OSError, http.client.HTTPException):
        return None
    marker = "/releases/tag/"
    if resp.status in (301, 302) and marker in location:
        return urllib.parse.unquote(location.split(marker, 1)[1])
    return None


def _major(version):
    """The leading numeric component, used to spot a major-version jump."""
    m = re.match(r"(\d+)", version or "")
    return int(m.group(1)) if m else None


def _near(candidate, current):
    """Is `candidate` a plausible next version of `current`?

    Every tag a repository ever made is visible through git, including 1999
    date tags (lvm2), a sibling product line (SDL 3 in the SDL 2 repo) and
    one-off oddities (conky 1.999). Accept only the same major version or the
    next one; with no numeric current version there is nothing to compare to.
    """
    cur, cand = _major(current), _major(candidate)
    if cur is None or cand is None:
        return True
    return cur <= cand <= cur + 1


def _from_pattern(tags, pattern):
    """Versions from tags matched by a recipe's watch_pattern. Several groups
    are joined with dots: libnl3_12_0 with libnl(\\d+)_(\\d+)_(\\d+) is 3.12.0."""
    rx = re.compile(pattern)
    out = []
    for tag in tags:
        m = rx.fullmatch(tag)
        if m:
            out.append(".".join(g for g in m.groups() if g) if m.groups() else m.group(0))
    return out


def _github(spec, pattern=None, current=None):
    """The latest release of a GitHub project.

    Reads the releases atom feed rather than the REST API: it gives the same
    answer and has no 60-requests-an-hour quota, which matters when checking
    300 recipes in one run.
    """
    repo = spec.strip("/")

    # 1. The release the maintainers marked as latest - unless it is really a
    #    pre-release (libfyaml and libxkbcommon mark betas as latest).
    if not pattern:
        tag = _release_redirect(repo)
        if tag:
            version = vers.clean(tag)
            if version and not _UNSTABLE.search(version) and _near(version, current):
                return Result(version, source=f"github:{repo}")

    # 2. Tags over the git protocol (no quota), filtered.
    tags = _git_tags(f"https://github.com/{repo}.git")
    if tags:
        if pattern:
            candidates = _from_pattern(tags, pattern)
        else:
            candidates = [vers.clean(t) for t in tags]
            candidates = [c for c in candidates
                          if re.match(r"^\d", c or "") and _near(c, current)]
        best = _pick_newest(candidates)
        if best:
            return Result(best, source=f"github:{repo} (tags)")
        if pattern:
            return Result(error=f"no tag matches watch_pattern {pattern!r}")

    # 3. Last resort: the REST API (quota-limited).
    try:
        data = _get(f"https://api.github.com/repos/{repo}/releases/latest", True)
        tag = data.get("tag_name")
        if tag and _near(vers.clean(tag), current):
            return Result(vers.clean(tag), source=f"github:{repo}")
    except RateLimited:
        return Result(error="github rate limit reached - try again later")
    except (urllib.error.HTTPError, urllib.error.URLError, ValueError, OSError):
        pass
    return Result(error="no usable release or tag")


def _index(url, name, pattern=None):
    """Scrape a directory listing for versioned archive names."""
    try:
        html = _get(url)
    except RateLimited:
        return Result(error="host rate limit reached - try again later")
    except (urllib.error.HTTPError, urllib.error.URLError, OSError) as exc:
        return Result(error=f"index: {exc}")
    rx = re.compile(pattern) if pattern else re.compile(
        re.escape(name) + r"[-_]([0-9][0-9A-Za-z.+~-]*?)" + ARCHIVE)
    found = [m.group(1) for m in rx.finditer(html)]
    best = _pick_newest(found)
    return Result(best, source=f"index:{url}") if best else Result(
        error="no versioned archives found")


def _cmd(command):
    """Run a recipe-supplied command and take its output as the version.

    The escape hatch for upstreams that publish versions nowhere machine
    readable. Short timeout, and any failure is a None rather than an error.
    """
    try:
        out = subprocess.run(["bash", "-c", command], capture_output=True,
                             text=True, timeout=TIMEOUT)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return Result(error=f"cmd: {exc}")
    if out.returncode != 0:
        return Result(error=f"cmd exited {out.returncode}")
    lines = [l.strip() for l in out.stdout.splitlines() if l.strip()]
    if not lines:
        return Result(error="cmd produced no output")
    return Result(vers.clean(lines[-1]), source="cmd")


def latest(spec, name, pattern=None, current=None):
    """Resolve a watch specification to the newest upstream version.

    `current` is the installed version; GitHub resolution uses it to reject
    tags that cannot be the next release of this package."""
    if not spec:
        return Result(error="no watch= in recipe")
    kind, _, rest = spec.partition(":")
    kind = kind.strip().lower()
    rest = rest.strip()
    if kind == "github":
        return _github(rest, pattern, current)
    if kind == "index":
        return _index(rest, name, pattern)
    if kind == "cmd":
        return _cmd(rest)
    if kind in ("http", "https"):
        return _index(spec, name, pattern)
    return Result(error=f"unknown watch backend: {kind}")
