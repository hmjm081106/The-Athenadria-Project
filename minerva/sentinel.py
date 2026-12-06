# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
"""Sentinel: the system reading itself, through its own package manager.

Minerva is Athenadria's control plane, and this is where it stops being a tool
you operate and becomes the organ that watches the machine. Sentinel asks the
questions a self-tending system has to answer first -- is anything damaged,
anything failed, anything out of room -- across more than packages alone.

Everything here is READ-ONLY. It reports; it never changes the system. Acting
on what it finds is a separate, authorized step (see the act layer). And it is
engineered, not clever: every number comes from a real source Minerva already
trusts -- `transaction.verify`, the provenance records, `update.outdated`,
systemd, the filesystem -- parsed into plain facts.

The one discipline that makes it worth trusting: **fail honest**. A subsystem
that cannot be read becomes an `error` in its slice of the reading, never a
fabricated "all clear". A reader that reports a healthy system as broken gets
ignored; a reader that reports a broken system as healthy gets someone hurt.

The dicts these return are the stable contract the GTK face (Leaena) consumes
through `minerva sentinel ... --json`. Add fields; do not quietly repurpose one.
"""
import os
import subprocess
import time

from . import db, graph, knowledge, transaction, update, provenance
from .transaction import TransactionError


# Never repaired without the owner, whatever the damage looks like. Restoring
# athenadria-base from its cached archive reverts the live package manager --
# including this file -- to whatever was exported last (2026-11-07: the cached
# base predated Sentinel, so a "repair" would have deleted Sentinel itself).
NEVER_AUTOFIX = frozenset({"athenadria-base"})


# A package's files under /etc are the owner's configuration. A modified one
# is a setting, not damage: restoring it from the cache would erase it.
CONFIG_PREFIX = "/etc/"


def repair_class(name, missing, changed):
    """May Sentinel restore `name` from its cache on her own? -> (safe, why).

    Repair is hers to do (2026-11-08: "she should do it on her own"). A
    package file that is missing or no longer matches its record is drift
    from what Minerva installed, and anything meant to change goes through
    Minerva (or is re-recorded), so restoring it is a repair. Two things are
    never restored unattended, because there the restore is the damage:
      * NEVER_AUTOFIX (athenadria-base): reverts the package manager itself;
      * a modified file under /etc: the owner's configuration.
    A MISSING /etc file is still restored -- a file that is gone is not a
    setting. This is the gate for unattended repair; the root side re-checks it.
    """
    if name in NEVER_AUTOFIX:
        return False, "it holds the package manager itself"
    if not missing and not changed:
        return False, "nothing is damaged"
    edited = [p for p in changed if p.startswith(CONFIG_PREFIX)]
    if edited:
        return False, f"{edited[0]} is your setting"
    return True, f"{len(missing)} missing, {len(changed)} modified"


def blessed(root="/"):
    """Blessed updates (recipe ahead of installed), for the face.

    Returns {updates:[{name, current, blessed}], unreadable:[names], error}.
    `unreadable` are installed packages whose recipe could not be read, so
    they were NOT checked -- a caller must not call the system current while
    it is non-empty. See update.blessed.
    """
    result = {"updates": [], "unreadable": [], "error": None}
    try:
        result["updates"] = [{"name": n, "current": c, "blessed": b}
                             for n, c, b in update.blessed(
                                 root, unreadable=result["unreadable"])]
    except Exception as exc:                              # noqa: BLE001
        result["error"] = str(exc)
    return result


def packages(root="/", quick=False):
    """The package domain: integrity, provenance and available updates.

    Integrity and provenance are exactly what `minerva verify` reports, read
    the same way (`transaction.verify` + `provenance.verify_installed`) so the
    two can never disagree. `blessed` is what "update" will apply: recipes
    ahead of the system (see LIFECYCLE.md). `updates` is UPSTREAM, from the
    last `minerva check` -- informational only, never applied automatically.

    Returns {checked, problems, bad:[{name, missing, modified, safe_fix, why}
    | {name, error}], prov_fail:[{name, detail}], blessed:[{name, current,
    blessed}], updates:[{name, current, latest}], error}.
    """
    result = {"checked": 0, "problems": 0, "bad": [], "prov_fail": [],
              "blessed": [], "updates": [], "integrity_checked": not quick,
              "error": None}
    try:
        database = db.Database(root)
        names = list(database.names())
    except Exception as exc:                              # noqa: BLE001
        result["error"] = f"package database unreadable: {exc}"
        return result

    # `quick` skips the per-file digest check (the one expensive part, ~26s for
    # 348 packages) and reports updates only -- for frequent background checks
    # where a full integrity scan would make an always-on companion a CPU hog.
    for name in ([] if quick else names):
        try:
            missing, changed, _unv, _unr, _vol = transaction.verify(root, name)
        except TransactionError as exc:
            result["bad"].append({"name": name, "error": str(exc)})
            continue
        except Exception as exc:                          # noqa: BLE001
            result["bad"].append({"name": name, "error": str(exc)})
            continue
        result["checked"] += 1
        if missing or changed:
            result["problems"] += 1
            safe, why = repair_class(name, missing, changed)
            result["bad"].append({"name": name,
                                  "missing": len(missing),
                                  "modified": len(changed),
                                  "safe_fix": safe, "why": why})
        try:
            pstatus, pdetail = provenance.verify_installed(
                os.path.join(database.path, name))
            if pstatus == provenance.FAIL:
                result["prov_fail"].append({"name": name, "detail": pdetail})
        except Exception:                                 # noqa: BLE001
            pass          # provenance is additive; its absence is not a fault

    try:
        bl = blessed(root)
        result["blessed"] = bl["updates"]
        result["blessed_unreadable"] = bl["unreadable"]
    except Exception as exc:                              # noqa: BLE001
        result["blessed_error"] = str(exc)
    try:
        rows = update.outdated(root)
        result["updates"] = [{"name": n, "current": c, "latest": l}
                             for n, c, l in rows]
    except Exception as exc:                              # noqa: BLE001
        # A failed update read must not hide a good integrity read.
        result["updates_error"] = str(exc)
    return result


def _systemctl(args):
    """Run `systemctl <args>` and return stdout, or None if it cannot be asked.

    Querying systemd is unprivileged, so this works as the user. It reads the
    LIVE system manager; `root` does not apply (you cannot ask another root's
    systemd), which is why the service reading is not parameterised by root.
    """
    try:
        p = subprocess.run(["systemctl", *args], capture_output=True,
                           text=True, timeout=15)
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        return None
    if p.returncode not in (0, 1):   # 1 is normal when units are failed
        return None
    return p.stdout


VESTA_CONF = "/etc/vesta/vesta.conf"
VESTA_LOG = "/var/log/vesta/vesta.log"
VESTA_BOOT = "is keeping the hearth"     # vesta's first line on every boot
# vesta restarts a `start` service after 2 s, doubling each time it ended
# within 5 s of starting (cap 60 s). 16 s therefore means it has died at once
# four times running: a crash loop, not a logout or one bad moment.
VESTA_LOOP_SECONDS = 16


def _vesta_init():
    """True when PID 1 is vesta, Athenadria's own init."""
    try:
        with open("/proc/1/comm") as f:
            return f.read().strip() == "vesta"
    except OSError:
        return False


def _vesta_services(conf=VESTA_CONF, log=VESTA_LOG):
    """The service domain read from vesta: its config and its log.

    vesta has no status command; what it knows it writes to its log. This
    boot is everything after the last "keeping the hearth" line. Failed = a
    `once` job that ended non-zero, or a `start` service whose latest restart
    is at the crash-loop backoff. A single restart (the desktop after a
    logout) is not a failure. Same shape as the systemd reading; vesta has no
    user manager, so user_failed stays empty with no user_error.
    """
    result = {"failed": [], "user_failed": [], "error": None,
              "init": "vesta", "restarts": {}}
    kinds = {}
    try:
        with open(conf) as f:
            for line in f:
                parts = line.split()
                if len(parts) >= 2 and parts[0] in ("once", "start", "every"):
                    kinds[parts[1]] = parts[0]
    except OSError as exc:
        result["error"] = f"cannot read {conf}: {exc.strerror}"
        return result
    try:
        with open(log, errors="replace") as f:
            lines = f.read().splitlines()
    except OSError as exc:
        result["error"] = f"cannot read {log}: {exc.strerror}"
        return result
    start = 0
    for i, line in enumerate(lines):
        if VESTA_BOOT in line:
            start = i
    looping = {}
    for line in lines[start:]:
        msg = line.removeprefix("vesta: ")
        name, _, rest = msg.partition(" ")
        if rest.startswith("ended with wait status") and kinds.get(name) == "once":
            if name not in result["failed"]:
                result["failed"].append(name)
        elif rest.startswith("ended (wait status") and "starting it again in" in rest:
            result["restarts"][name] = result["restarts"].get(name, 0) + 1
            try:
                secs = int(rest.rsplit("again in ", 1)[1].split()[0])
            except (IndexError, ValueError):
                continue
            looping[name] = secs >= VESTA_LOOP_SECONDS
    result["failed"] += sorted(n for n, bad in looping.items()
                               if bad and n not in result["failed"])
    return result


def services(root="/"):
    """The service domain: services that have failed (read-only).

    Returns {failed:[names], user_failed:[names], error}. On vesta (this
    box's init) that comes from vesta's config and log; otherwise from
    systemd. The systemd user manager may be unreachable in a desktop started
    outside a login session; that is reported as `user_error`, not crashed,
    and never invented.
    """
    if _vesta_init():
        return _vesta_services()
    result = {"failed": [], "user_failed": [], "error": None}
    out = _systemctl(["--failed", "--plain", "--no-legend", "--no-pager"])
    if out is None:
        result["error"] = "could not query systemd"
        return result
    for line in out.splitlines():
        parts = line.split()
        if parts:
            result["failed"].append(parts[0])

    uout = _systemctl(["--user", "--failed", "--plain", "--no-legend",
                       "--no-pager"])
    if uout is None:
        result["user_error"] = "user manager unreachable"
    else:
        for line in uout.splitlines():
            parts = line.split()
            if parts:
                result["user_failed"].append(parts[0])
    return result


def storage(root="/"):
    """The storage domain: how full the root filesystem is (read-only).

    Returns {root_pct, root_free_gib, error}. A simple statvfs for now; btrfs
    allocation detail can come later without changing this shape.
    """
    result = {"root_pct": None, "root_free_gib": None, "error": None}
    try:
        st = os.statvfs(root)
        total = st.f_blocks * st.f_frsize
        free = st.f_bfree * st.f_frsize
        if total:
            result["root_pct"] = round((total - free) / total * 100)
            result["root_free_gib"] = round(free / (1024 ** 3), 1)
    except OSError as exc:
        result["error"] = str(exc)
    return result


def whole(root="/", quick=False):
    """One reading across every domain Sentinel currently sees.

    This is the snapshot the system speaks when asked how it is. Each domain
    fails on its own -- one unreadable subsystem does not take the others down.
    """
    return {"packages": packages(root, quick=quick),
            "services": services(root),
            "storage":  storage(root)}


# --- the package domain, in depth (the measured graph) ---------------------
# The deeper questions about one package, path or soname, answered straight
# from Minerva's internals -- db for linkage and ownership, graph for the
# measured provider/loader walk. No subprocess, no text parsing: the data at
# its source, which is the whole point of living inside the package manager.

def deps(name, root="/"):
    """What `name` links against, measured from its binaries.

    Returns {name, installed, measured, packages:[...], unowned:[...],
    missing:[...], error}. `missing` is the alarm -- a soname something needs
    that nothing on the system provides.
    """
    result = {"name": name, "installed": True, "measured": True,
              "packages": [], "unowned": [], "missing": [], "error": None}
    try:
        database = db.Database(root)
        if not database.installed(name):
            result["installed"] = False
            return result
        d = database.deps(name)
    except Exception as exc:                              # noqa: BLE001
        result["error"] = str(exc)
        return result
    if not d.measured:
        result["measured"] = False
        return result
    result["packages"] = d.packages
    result["unowned"] = d.with_provider(db.UNOWNED)
    result["missing"] = d.with_provider(db.MISSING)
    return result


def integrity(name, root="/"):
    """One package's integrity: its files vs their recorded digests (read-only).

    Returns {name, installed, missing, modified, error}. Read-only -- this is
    the DETECT half of self-repair, the preview before `fix`. Root-owned files
    are simply unreadable to a normal user, which verify counts separately and
    we do not report as damage (fail honest, not fail loud).
    """
    result = {"name": name, "installed": True, "missing": 0, "modified": 0,
              "error": None}
    try:
        database = db.Database(root)
        if not database.installed(name):
            result["installed"] = False
            return result
        missing, changed, *_ = transaction.verify(root, name)
    except Exception as exc:                              # noqa: BLE001
        result["error"] = str(exc)
        return result
    result["missing"], result["modified"] = len(missing), len(changed)
    return result


def impact(name, root="/"):
    """What touching `name` would affect: packages that link against it.

    Returns {name, installed, dependents:[...], error}. Measured from real ELF
    linkage (`db.dependents`), not guessed.
    """
    result = {"name": name, "installed": True, "dependents": [], "error": None}
    try:
        database = db.Database(root)
        if not database.installed(name):
            result["installed"] = False
            return result
        result["dependents"] = sorted(database.dependents(name))
    except Exception as exc:                              # noqa: BLE001
        result["error"] = str(exc)
    return result


def owns(path, root="/"):
    """Which installed package owns `path`, if any.

    Retries through the canonical path, because /lib, /bin and /sbin are
    symlinks into /usr here, so one file has two spellings and only one is in
    the database. Returns {path, owner, error}; owner None = owned by nothing.
    """
    result = {"path": path, "owner": None, "error": None}
    try:
        database = db.Database(root)
        p = os.path.abspath(path)
        owner = database.owner(p)
        if owner is None:
            resolved = os.path.join(os.path.realpath(os.path.dirname(p)),
                                    os.path.basename(p))
            if resolved != p:
                owner = database.owner(resolved)
                if owner:
                    p = resolved
        result["path"], result["owner"] = p, owner
    except Exception as exc:                              # noqa: BLE001
        result["error"] = str(exc)
    return result


def why(soname, root="/"):
    """Who provides a soname and who loads it, measured.

    Returns {soname, providers:[...], loaders:[...], unresolved, error}.
    `unresolved` is True when something loads it that nothing provides -- the
    one state here that is a defect rather than information.
    """
    result = {"soname": soname, "providers": [], "loaders": [],
              "unresolved": False, "error": None}
    try:
        data = graph.why_data(soname, root)
    except Exception as exc:                              # noqa: BLE001
        result["error"] = str(exc)
        return result
    result["providers"] = data["providers"]
    result["loaders"] = sorted(data["needers"])
    result["unresolved"] = db.MISSING in data["needers"].values()
    return result


def stale(limit=10, root="/"):
    """Installed packages by the age of their newest file, oldest first.

    Returns {packages:[{name, days, version}], error}. Age in days since the
    newest file was written -- a proxy for 'last built'. No epoch in the shape;
    days is calendar-neutral, leaving the caller free to render Julian.
    """
    result = {"packages": [], "error": None}
    try:
        rows = graph.stale_data(root)
    except Exception as exc:                              # noqa: BLE001
        result["error"] = str(exc)
        return result
    now = time.time()
    for newest, name, version in rows[:limit]:
        result["packages"].append({"name": name,
                                   "days": int((now - newest) / 86400),
                                   "version": version})
    return result


def orphans(root="/"):
    """Library packages nothing else links against (understand before remove).

    Returns {candidates:[...], tools:[...], plugins:[...], error}. A candidate
    is a removal CANDIDATE, never a verdict: Minerva cannot see a dlopen() or a
    script. `tools` ship programs; `plugins` are loaded by name at runtime.
    """
    result = {"candidates": [], "tools": [], "plugins": [], "error": None}
    try:
        database = db.Database(root)
        candidates, tools, plugins = graph._classify_orphans(database, root)
    except Exception as exc:                              # noqa: BLE001
        result["error"] = str(exc)
        return result
    result["candidates"] = sorted(candidates)
    result["tools"] = sorted(tools)
    result["plugins"] = sorted(plugins)
    return result


def explain(query):
    """An engineered answer about Athenadria/Minerva, or None if unknown.

    Pure lookup over hand-authored, source-grounded topics (knowledge.py). Not
    AI: the same question returns the same words every time.
    """
    return knowledge.lookup(query)


def installed(root="/"):
    """Every installed package name. Returns {names:[...], error}.

    What the face matches a typed word against, so it need not parse `list`.
    """
    result = {"names": [], "error": None}
    try:
        result["names"] = list(db.Database(root).names())
    except Exception as exc:                              # noqa: BLE001
        result["error"] = str(exc)
    return result


def timeline(limit=12, root="/"):
    """Recently installed or upgraded packages, newest first.

    Read from each package's recorded `installed` epoch -- the real event time
    Minerva wrote. Returns {changes:[{name, epoch, version}], error}. The epoch
    stays raw; the caller renders the date, because Athenadria speaks Julian and
    Minerva's core does not import the calendar.
    """
    result = {"changes": [], "error": None}
    try:
        database = db.Database(root)
        rows = []
        for name in database.names():
            entry = database.get(name)
            if not entry:
                continue
            ts = entry.meta.get("installed", "")
            if ts.isdigit():
                rows.append({"name": name, "epoch": int(ts),
                             "version": entry.fullversion})
    except Exception as exc:                              # noqa: BLE001
        result["error"] = str(exc)
        return result
    rows.sort(key=lambda r: r["epoch"], reverse=True)
    result["changes"] = rows[:limit]
    return result


def upgrade_preview(name, root="/"):
    """Everything needed to propose (not perform) an upgrade of `name`.

    Returns {name, installed, dependents:[...], available:{current,latest}|None,
    upstream:{current,latest}|None, error}. Read-only -- the preview the act
    layer shows before it asks for a password. `available` is the BLESSED
    version (the recipe's), the only one `sentinel apply` will install; None
    when the package is already at it. `upstream` is informational.
    """
    imp = impact(name, root)
    result = {"name": name, "installed": imp["installed"],
              "dependents": imp["dependents"], "available": None,
              "upstream": None, "error": imp["error"]}
    if imp["error"] or not imp["installed"]:
        return result
    try:
        for n, cur, bl in update.blessed(root, [name]):
            result["available"] = {"current": cur, "latest": bl}
        for n, cur, latest in update.outdated(root, [name]):
            result["upstream"] = {"current": cur, "latest": latest}
    except Exception as exc:                              # noqa: BLE001
        result["error"] = str(exc)
    return result
