#!/usr/bin/env python3
"""victoria-plan: derive Victoria's service boot order from Minerva's graph.

This is the Minerva bridge - the soul of Victoria. Minerva already measured,
from real ELF binaries, which package links against which. This turns that
measured graph into Victoria's service boot order, so the order is computed
from reality instead of hand-written.

Milestone 3, step 1+2: load the services and map each to its owning package.
Steps 3-5 (dependency closure, ordering, writing the plan) come next.
"""
import json
import os
import shutil
import socket
import sys
import time
from collections import namedtuple

# Minerva lives under /usr/lib (see /home/athenadriauser/src/athenadria/minerva-entrypoint.py).
sys.path.insert(0, "/usr/lib")
from minerva import db, deps, elf, index

# For development, read the service files from the repo. On a real Athenadria
# system this would be /etc/victoria/sv.
SV_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sv")

# Where the minerva3d live overlay reads service state from. Plain text,
# "package<TAB>state" per line - the same cat-readable style as Minerva's db.
STATE_FILE = "/run/victoria/services.state"

# One service, parsed from its .conf: name, the binary it runs, an optional
# package it stands for, and the other services it must start after.
Service = namedtuple("Service", "name binary package needs")


def load_services(sv_dir=SV_DIR):
    """Return a list of (service_name, binary_path) for every <name>.conf.

    The .conf format is the same one Victoria reads (see victoria.c load_one):
    key=value lines with a 'command=' line, e.g. ticker.conf is
    'command=exec sleep 3600'. We reduce that command down to just the binary.
    """
    services = []                                    # what we'll hand back

    for fname in sorted(os.listdir(sv_dir)):         # every name in the folder
        if not fname.endswith(".conf"):              # ignore anything not a .conf
            continue
        name = fname.removesuffix(".conf")           # "ticker.conf" -> "ticker"

        # Read the 'command=' line, plus an optional 'package=' line that names
        # the package a service stands for (used by the overlay when the binary
        # isn't itself the daemon - e.g. a demo stand-in running `sleep`).
        command = None
        package = ""
        needs = []
        with open(os.path.join(sv_dir, fname)) as f:
            for line in f:
                line = line.strip()                  # drop the trailing newline/spaces
                if line.startswith("command="):
                    command = line.split("=", 1)[1]  # text after the first '='
                elif line.startswith("package="):
                    package = line.split("=", 1)[1].strip()
                elif line.startswith("needs="):
                    # the other services this one must start after
                    needs = line.split("=", 1)[1].replace(",", " ").split()
        if not command:
            continue                                 # a .conf with no command: skip

        # Turn the command into just its binary:  "exec sleep 3600" -> "sleep"
        binary = command.removeprefix("exec ").split()[0]

        # Minerva's owner() needs a real path, so resolve a bare name like
        # "sleep" to "/usr/bin/sleep" using the PATH (what `which` does).
        if not os.path.isabs(binary):
            binary = shutil.which(binary) or binary  # keep the name if not found

        services.append(Service(name, binary, package, needs))

    return services


def service_package(database, binary):
    """Return the name of the package that owns `binary`, or None.

    Minerva already knows which package owns every installed file, so this is
    a single lookup. owner() returns None if nothing owns the path.
    """
    return database.owner(binary)


def provides_index(database):
    """Build a lookup: soname -> the package that provides it.

    We walk every package once and record what each one 'provides' (the
    sonames of the libraries it ships). Doing it once up front means every
    later soname lookup is instant instead of re-scanning the whole db.
    """
    index = {}
    for name in database.names():
        for soname in database.deps(name).provides:
            index[soname] = name
    return index


def binary_direct_packages(binary, index):
    """The packages THIS binary links against - its own ELF needs, nothing more.

    This is the fix for what step 2 revealed: instead of the owning package's
    whole aggregate dependency list, we read the binary itself and see exactly
    which libraries it pulls in, then map each to the package that provides it.
    """
    packages = set()
    if not binary or not elf.is_elf(binary):
        return packages
    obj = elf.read(binary)           # read the ELF headers
    if obj is None:
        return packages
    for soname in obj.needed:        # every DT_NEEDED the binary carries
        provider = index.get(soname)
        if provider:
            packages.add(provider)
    return packages


def deps_closure(database, start_packages):
    """Every package reachable from start_packages by following measured deps.

    A breadth/depth-first walk of the graph: start with a set of packages,
    keep adding what each one depends on, until nothing new turns up. `seen`
    both records the answer and stops us looping forever on cycles.
    """
    seen = set()
    queue = list(start_packages)
    while queue:
        pkg = queue.pop()            # take one off the work list
        if pkg in seen:
            continue                 # already handled it; skip
        seen.add(pkg)
        for dep in database.deps(pkg).packages:   # its direct deps
            if dep not in seen:
                queue.append(dep)    # queue anything we haven't seen
    return seen


def check_integrity(system, binary):
    """What Minerva knows about whether THIS binary can actually run.

    We measure the binary itself - not its owning package - using the same
    resolver Minerva uses everywhere (deps.measure_files). That resolver reads
    the binary's DT_NEEDED, follows RUNPATH, and resolves each soname exactly
    as the loader would. It hands back:
      - unresolved: sonames nothing on the system provides   -> will not run
      - unowned:    sonames that resolve to a file no package owns (it loads,
                    but Minerva can't track it - the libx264 situation) -> warn

    No other init can answer this, because no other package manager measured it.
    Returns (ok, problems).
    """
    if not binary or not os.path.isfile(binary):
        return False, [f"FAIL  binary not found: {binary}"]

    m = deps.measure_files(system, [binary])
    problems = []
    ok = True
    for soname in sorted(m.unresolved):
        problems.append(f"FAIL  needs {soname} - nothing on the system provides it")
        ok = False
    for soname, f in sorted(m.unowned.items()):
        problems.append(f"WARN  needs {soname} -> {f} (owned by no package)")
    return ok, problems


def live_states(sock_path):
    """Ask a running Victoria for current service states via its control socket.

    Talks the same 'json' verb victoriactl uses - connect, send "json\\n", read
    the reply - and returns {service_name: state}. Returns {} if Victoria isn't
    reachable (not running, wrong socket), so callers can carry on.
    """
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(2)
        s.connect(sock_path)
        s.sendall(b"json\n")
        buf = b""
        while True:
            chunk = s.recv(4096)
            if not chunk:
                break
            buf += chunk
        s.close()
        return {d["name"]: d["state"] for d in json.loads(buf.decode())}
    except Exception:
        return {}


def boot_order(services):
    """Sort services so each starts after everything in its `needs`.

    A topological sort (Kahn's method): repeatedly take the services whose needs
    are all already placed, append them, remove them, repeat. If a round finds
    nothing ready while services remain, what's left is a cycle. Returns
    (order, problems); a need that names no known service is reported but does
    not block (so one typo doesn't wedge the whole boot).
    """
    names = {s.name for s in services}
    needs = {s.name: list(s.needs) for s in services}
    problems = []
    for name, ds in needs.items():
        for d in ds:
            if d not in names:
                problems.append(f"{name} needs '{d}', which is not a defined service")

    placed, remaining = [], dict(needs)
    while remaining:
        ready = sorted(n for n, ds in remaining.items()
                       if all(d in placed or d not in names for d in ds))
        if not ready:
            problems.append("dependency cycle among: " + ", ".join(sorted(remaining)))
            break
        for n in ready:
            placed.append(n)
            del remaining[n]
    return placed, problems


def write_overlay(services, database, outfile, live_states=None):
    """Write 'package<TAB>state' lines for the minerva3d overlay to read.

    Each service maps to a package: its declared `package=`, else the package
    that owns its binary. That's the node the overlay lights up. `live_states`
    is {service_name: state} from Victoria; pass None for the static demo (mark
    everything 'running'), or a dict for the live loop (a service missing from
    it is treated as down). If two services share a package, 'running' wins.
    """
    by_pkg = {}
    for svc in services:
        pkg = svc.package or database.owner(svc.binary)
        if not pkg:
            continue
        if live_states is None:
            state = "running"                      # static demo
        else:
            state = live_states.get(svc.name, "stopped")   # live: reflect reality
        if by_pkg.get(pkg) != "running":
            by_pkg[pkg] = state
    with open(outfile, "w") as f:
        for pkg, state in sorted(by_pkg.items()):
            f.write(f"{pkg}\t{state}\n")
    return by_pkg


def main():
    args = sys.argv[1:]
    mode = "report"
    if args and args[0] in ("overlay", "watch", "order"):
        mode, args = args[0], args[1:]
    sv_dir = args[0] if args else SV_DIR

    database = db.Database("/")
    services = load_services(sv_dir)

    if mode == "overlay":
        out = args[1] if len(args) > 1 else STATE_FILE
        by_pkg = write_overlay(services, database, out)
        print(f"wrote {len(by_pkg)} package states -> {out}")
        for pkg, st in sorted(by_pkg.items()):
            print(f"  {pkg:18} {st}")
        return

    if mode == "watch":
        # The live loop: poll Victoria's socket and keep the state file in sync,
        # so the overlay tracks real service state. ctrl-C to stop.
        out = args[1] if len(args) > 1 else STATE_FILE
        sock = args[2] if len(args) > 2 else os.environ.get(
            "VICTORIA_SOCK", "/run/victoria/control.sock")
        print(f"watch: Victoria@{sock} -> {out} (every 1s)")
        while True:
            write_overlay(services, database, out, live_states=live_states(sock))
            time.sleep(1)

    if mode == "order":
        order, problems = boot_order(services)
        print(f"boot order for {sv_dir} (derived from declared 'needs'):\n")
        for i, nm in enumerate(order, 1):
            svc = next(s for s in services if s.name == nm)
            after = f"  (after {', '.join(svc.needs)})" if svc.needs else ""
            print(f"  {i:2}. {nm}{after}")
        # Minerva's part: validate that each service's package is real.
        for svc in services:
            pkg = svc.package or database.owner(svc.binary)
            if pkg and not database.installed(pkg):
                problems.append(f"{svc.name}: package '{pkg}' is not installed (per Minerva)")
            elif not pkg:
                problems.append(f"{svc.name}: no package owns {svc.binary} (per Minerva)")
        if problems:
            print("\nproblems:")
            for p in problems:
                print(f"  ! {p}")
        else:
            print("\nall needs resolve, no cycles, every package installed.")
        return

    system = index.System("/")
    print(f"services from {sv_dir}\n")
    for svc in services:
        owner = service_package(database, svc.binary)
        ok, problems = check_integrity(system, svc.binary)
        verdict = "OK - Minerva says this can start" if ok else "WILL NOT START"
        print(f"  {svc.name:16} {svc.binary}  ({owner})")
        print(f"  {'':16} {verdict}")
        for p in problems:
            print(f"  {'':16}   {p}")
        print()


if __name__ == "__main__":
    main()
