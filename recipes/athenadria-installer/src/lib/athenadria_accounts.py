# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
"""Set the passwords and point Timeshift at the right disk.

Stage 5, the last one. Stage 3 wrote /etc/shadow with every account locked,
so after stage 4 the target boots and nobody can log in. This unlocks exactly
two accounts, and fixes the one config file that stage 3's sweep copies with
the wrong disk in it.

HOW THE PASSWORDS ARE HANDLED

Never stored. apply() takes a callback and calls it immediately before the
command that consumes the secret; the secret goes down a pipe to chpasswd and
the local reference is dropped. It is never written to a file, a log, the
screen, the installer's own state, or an argv - which is why this is a
callback rather than a parameter. A password in argv is readable by any
process that can run ps.

WHY chpasswd INSIDE THE TARGET, AND NOT A HASH COMPUTED HERE

/etc/login.defs says ENCRYPT_METHOD YESCRYPT. `openssl passwd` cannot produce
a yescrypt hash at all, and Python has no crypt module since 3.13, so there
is no way to compute the right hash outside the target. chroot + the target's
own chpasswd uses the target's own login.defs and gets it right by
construction.

WHY THE DISK PASSWORD IS NOT HERE

It was consumed in stage 1, by `cryptsetup luksFormat`. There is nothing left
to apply it to; a LUKS container's passphrase is set when the container is
created.

WHY timeshift.json IS REWRITTEN

/etc/timeshift/timeshift.json is unowned, so stage 3's /etc sweep copies it -
and it contains

    "backup_device_uuid" : "15f31f30-46d6-46b3-a160-3f072218d68f"

which is the installing USB's root filesystem. Copied verbatim onto a new
machine, Timeshift would aim its snapshots at the installer's disk, or at
nothing once that stick is unplugged. Every other setting in that file is a
policy choice worth keeping - btrfs mode, 5 daily / 3 weekly / 2 monthly - so
the file is rewritten with the target's UUID rather than regenerated or
dropped.
"""

import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

TARGET = "/mnt/athenadria"
USERNAME = "athenadriauser"

# The accounts stage 3 locked that must end up usable. Everything else in
# /etc/shadow stays locked, which is what a system account should be.
UNLOCK = ("root", USERNAME)

TIMESHIFT_CONF = "/etc/timeshift/timeshift.json"


class AccountError(Exception):
    """Raised for anything that should stop stage 5 before it writes."""


def read_install_conf(target=TARGET):
    """The UUIDs stage 3 recorded."""
    path = os.path.join(target, "etc/athenadria/install.conf")
    if not os.path.exists(path):
        raise AccountError(f"{path} does not exist; run stage 3 first")
    out = {}
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, _, v = line.partition("=")
                out[k.strip()] = v.strip()
    return out


def shadow_state(target=TARGET):
    """Each account's lock state, without revealing any hash.

    Returns {name: "locked" | "no password" | "set"}. The hash itself is
    never returned or printed: the only question worth asking is whether an
    account can be logged into, and "set" answers it.
    """
    path = os.path.join(target, "etc/shadow")
    if not os.path.exists(path):
        raise AccountError(f"{path} does not exist; run stage 3 first")
    out = {}
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            if not line.strip() or line.startswith("#"):
                continue
            parts = line.split(":")
            if len(parts) < 2:
                continue
            name, field = parts[0], parts[1]
            if field in ("!", "*", "!!"):
                out[name] = "locked"
            elif field == "":
                # Not the same as locked: an empty field means no password is
                # NEEDED. If this ever appears, the account is wide open.
                out[name] = "no password"
            else:
                out[name] = "set"
    return out


def check_contents(target=TARGET, users=UNLOCK):
    """Refuse a target whose files the earlier stages did not write.

    Separate from check_target so it can be tested without a real mount: the
    mount check fires first and would otherwise hide every one of these.
    """
    for rel in ("etc/shadow", "etc/passwd", "etc/login.defs"):
        if not os.path.exists(os.path.join(target, rel)):
            raise AccountError(f"{target}/{rel} is missing; run stage 3 "
                               f"(athenadria-system --apply) first")
    if not os.path.exists(os.path.join(target, "usr/sbin/chpasswd")):
        raise AccountError(f"{target} has no chpasswd; run stage 2 first")
    state = shadow_state(target)
    missing = [u for u in users if u not in state]
    if missing:
        raise AccountError(f"{target}/etc/shadow has no entry for "
                           f"{', '.join(missing)}")
    return True


def check_target(target=TARGET, users=UNLOCK):
    """Refuse a target the earlier stages have not finished with."""
    if not os.path.isdir(target) or not os.path.ismount(target):
        raise AccountError(f"{target} is not a mounted target")
    return check_contents(target, users)


def set_password(target, user, secret, dry_run=True):
    """Set one account's password, inside the target. Returns True on success.

    `secret` is passed on stdin, never in argv: an argument is visible to
    anything that can read /proc. Nothing about it is returned or logged, and
    the caller is expected to drop its own reference straight after.
    """
    if not secret:
        raise AccountError(f"{user}: refusing to set an empty password - an "
                           f"empty hash field means no password is needed")
    argv = ["chroot", target, "chpasswd"]
    if dry_run:
        return None
    p = subprocess.run(argv, input=f"{user}:{secret}\n",
                       capture_output=True, text=True)
    if p.returncode != 0:
        # chpasswd's stderr does not contain the password, but it can quote
        # the line it failed on, so only the first word is kept.
        first = (p.stderr.strip().split("\n") or [""])[0]
        safe = first.split(":")[0] if ":" in first else first[:80]
        raise AccountError(f"{user}: chpasswd failed (rc={p.returncode}): "
                           f"{safe}")
    return True


def timeshift_config(root_uuid, source_root="/"):
    """The target's timeshift.json: the source's policy, the target's disk.

    Keeps every scheduling and retention setting from the installing system -
    those are deliberate choices - and replaces only the device the snapshots
    live on. If the source file cannot be read, a default is built rather
    than leaving Timeshift unconfigured.
    """
    path = os.path.join(source_root, TIMESHIFT_CONF.lstrip("/")) \
        if source_root != "/" else TIMESHIFT_CONF
    conf = {}
    try:
        with open(path, encoding="utf-8") as fh:
            conf = json.load(fh)
    except (OSError, ValueError):
        conf = {
            "btrfs_mode": "true",
            "include_btrfs_home_for_backup": "true",
            "include_btrfs_home_for_restore": "true",
            "stop_cron_emails": "true",
            "schedule_monthly": "true", "schedule_weekly": "true",
            "schedule_daily": "true", "schedule_hourly": "false",
            "schedule_boot": "true",
            "count_monthly": "2", "count_weekly": "3", "count_daily": "5",
            "count_hourly": "6", "count_boot": "5",
            "snapshot_size": "0", "snapshot_count": "0",
            "date_format": "%Y-%m-%d %H:%M:%S",
            "exclude": [], "exclude-apps": [],
        }
    conf["backup_device_uuid"] = root_uuid
    conf["parent_device_uuid"] = ""
    # The installing system has snapshots; the new one has none, and its
    # first run should be allowed to establish a baseline.
    conf["do_first_run"] = "false"
    conf["snapshot_size"] = "0"
    conf["snapshot_count"] = "0"
    return json.dumps(conf, indent=2) + "\n"


def plan(target=TARGET, users=UNLOCK, source_root="/", conf=None):
    """What stage 5 would do, as a list of (what, detail) pairs.

    No secrets are involved in planning: the plan says which accounts get a
    password, not what any password is.
    """
    conf = conf if conf is not None else read_install_conf(target)
    root_uuid = conf.get("root_uuid", "")
    if not root_uuid:
        raise AccountError("install.conf has no root_uuid; stage 3 did not "
                           "finish")
    state = shadow_state(target)
    out = []
    for user in users:
        out.append(("set a password", f"{user}  (currently "
                                      f"{state.get(user, 'absent')})"))
    out.append(("point Timeshift at the target's own filesystem",
                f"{TIMESHIFT_CONF}  backup_device_uuid -> {root_uuid}"))
    still_locked = sorted(n for n, s in state.items()
                          if s == "locked" and n not in users)
    out.append(("leave every other account locked",
                f"{len(still_locked)} system account(s)"))
    return out, conf


def apply(target=TARGET, get_secret=None, users=UNLOCK, source_root="/",
          dry_run=True, say=None, conf=None):
    """Set the passwords and write timeshift.json. Returns how many ran.

    `get_secret(user)` is called immediately before the command that uses its
    result, once per account, and its return value is not kept afterwards.
    dry_run defaults to True and never calls it at all.
    """
    say = say or (lambda *_a: None)
    conf = conf if conf is not None else read_install_conf(target)
    done = 0

    for user in users:
        say(f"  password for {user}")
        if dry_run:
            say("      would prompt, then pipe it to chpasswd in the target")
            continue
        if get_secret is None:
            raise AccountError("apply() needs get_secret to set a password")
        secret = get_secret(user)
        try:
            set_password(target, user, secret, dry_run=False)
        finally:
            # Drop this frame's reference straight away. Python makes no
            # promise about zeroing the memory, but keeping it reachable for
            # the rest of the install is a choice, and this is not it.
            secret = None
            del secret
        say("      set")
        done += 1

    path = os.path.join(target, TIMESHIFT_CONF.lstrip("/"))
    say(f"  {TIMESHIFT_CONF}")
    say(f"      backup_device_uuid -> {conf['root_uuid']}")
    if not dry_run:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if os.path.lexists(path):
            os.unlink(path)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(timeshift_config(conf["root_uuid"], source_root))
        os.chmod(path, 0o644)
        done += 1
    return done


def verify(target=TARGET, users=UNLOCK, conf=None):
    """Check stage 5 finished. Returns a list of problems."""
    problems = []
    try:
        state = shadow_state(target)
    except AccountError as exc:
        return [str(exc)]
    for user in users:
        s = state.get(user)
        if s is None:
            problems.append(f"{user} has no /etc/shadow entry")
        elif s == "locked":
            problems.append(f"{user} is still locked; nobody can log in as it")
        elif s == "no password":
            problems.append(f"{user} has an EMPTY password field, which means "
                            f"no password is needed - anyone can log in")
    # Nothing else should have become usable.
    unexpected = sorted(n for n, s in state.items()
                        if s != "locked" and n not in users)
    if unexpected:
        problems.append(f"account(s) that should be locked are not: "
                        f"{', '.join(unexpected)}")

    path = os.path.join(target, TIMESHIFT_CONF.lstrip("/"))
    if not os.path.exists(path):
        problems.append(f"{TIMESHIFT_CONF} is missing; Timeshift has no "
                        f"configuration")
    else:
        try:
            with open(path, encoding="utf-8") as fh:
                tc = json.load(fh)
        except (OSError, ValueError) as exc:
            problems.append(f"{TIMESHIFT_CONF} is not readable JSON: {exc}")
            tc = None
        if tc is not None:
            conf = conf if conf is not None else read_install_conf(target)
            want = conf.get("root_uuid", "")
            got = tc.get("backup_device_uuid", "")
            if not got:
                problems.append(f"{TIMESHIFT_CONF} names no backup device")
            elif want and got != want:
                problems.append(
                    f"{TIMESHIFT_CONF} points at {got}, but the target's root "
                    f"is {want} - Timeshift would snapshot the wrong disk, or "
                    f"the installer's, which will be unplugged")
            if tc.get("btrfs_mode") != "true":
                problems.append(f"{TIMESHIFT_CONF} is not in btrfs mode; "
                                f"snapshots would be rsync copies of a btrfs "
                                f"root")
    return problems


def locked_report(target=TARGET):
    """A line per account, for the installer to print. No hashes."""
    state = shadow_state(target)
    return [f"{name}: {s}" for name, s in sorted(state.items())]
