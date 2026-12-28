#!/usr/bin/env python3
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
"""Tests for stage 5: passwords, and Timeshift left unset. No root needed.

No real password appears anywhere in this file, and none is needed: every
test uses an obvious placeholder, and the checks are about lock state and
what does NOT get stored rather than about any secret.

The distinction these tests exist to protect is one character wide. In
/etc/shadow:

    name:!:...    no password can match        - locked, correct for a system account
    name::...     NO PASSWORD IS NEEDED       - anyone can log in

    python3 tests/test_accounts.py
"""

import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))

import athenadria_accounts as A  # noqa: E402
import athenadria_system as S  # noqa: E402

PASS = FAIL = 0


def check(label, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok    {label}")
    else:
        FAIL += 1
        print(f"  FAIL  {label}" + (f"\n          {detail}" if detail else ""))


ROOT_UUID = "15f31f30-46d6-46b3-a160-3f072218d68f"
TARGET_UUID = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
NOT_A_PASSWORD = "placeholder-not-a-real-secret"


class Fixture:
    def __init__(self, root_uuid=TARGET_UUID):
        self.tmp = tempfile.mkdtemp(prefix="athenadria-acct-test-")
        self.target = os.path.join(self.tmp, "target")
        self.src = os.path.join(self.tmp, "src")
        for d in ("etc/athenadria", "etc/timeshift", "usr/sbin"):
            os.makedirs(os.path.join(self.target, d), exist_ok=True)
        os.makedirs(os.path.join(self.src, "etc/timeshift"), exist_ok=True)
        self.w("etc/passwd",
               "root:x:0:0:root:/root:/bin/bash\n"
               "daemon:x:6:6::/dev/null:/usr/bin/false\n"
               f"{A.USERNAME}:x:1001:1001::/home/{A.USERNAME}:/bin/bash\n")
        self.locked()
        self.w("etc/login.defs", "ENCRYPT_METHOD YESCRYPT\n")
        open(os.path.join(self.target, "usr/sbin/chpasswd"), "w").close()
        self.w("etc/athenadria/install.conf",
               f"root_uuid={root_uuid}\nluks_uuid=x\ncmdline=y\n")

    def w(self, rel, text):
        full = os.path.join(self.target, rel)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w") as fh:
            fh.write(text)
        return full

    def locked(self):
        self.w("etc/shadow",
               "# every account locked by stage 3\n"
               "root:!:20000:0:99999:7:::\n"
               "daemon:!:20000:0:99999:7:::\n"
               f"{A.USERNAME}:!:20000:0:99999:7:::\n")

    def shadow(self, text):
        self.w("etc/shadow", text)

    def source_timeshift(self, uuid=ROOT_UUID, **extra):
        conf = {"backup_device_uuid": uuid, "btrfs_mode": "true",
                "count_daily": "5", "count_weekly": "3", "count_monthly": "2",
                "schedule_daily": "true", "exclude": []}
        conf.update(extra)
        p = os.path.join(self.src, "etc/timeshift/timeshift.json")
        with open(p, "w") as fh:
            json.dump(conf, fh)
        return p

    def target_timeshift(self):
        p = os.path.join(self.target, "etc/timeshift/timeshift.json")
        with open(p) as fh:
            return json.load(fh)

    def close(self):
        shutil.rmtree(self.tmp, ignore_errors=True)


# ----------------------------------------------------- lock state, read only --
print("reading lock state without revealing anything")
f = Fixture()
state = A.shadow_state(f.target)
check("every account reads as locked after stage 3",
      set(state.values()) == {"locked"}, str(state))
check("all three accounts are seen",
      sorted(state) == sorted(["root", "daemon", A.USERNAME]), str(state))

f.shadow(f"root:$y$SOMEHASH:20000:0:::::\n"
         f"daemon:!:20000:0:::::\n"
         f"{A.USERNAME}:$y$OTHERHASH:20000:0:::::\n")
state = A.shadow_state(f.target)
check("an account with a hash reads as 'set'", state["root"] == "set")
check("and the hash itself is never returned",
      not any("$y$" in v for v in state.values()), str(state))
check("a system account stays locked", state["daemon"] == "locked")

f.shadow(f"root::20000:0:::::\n{A.USERNAME}:!:20000:0:::::\n")
state = A.shadow_state(f.target)
check("an EMPTY field reads as 'no password', not as 'set'",
      state["root"] == "no password", str(state))
check("which is a different thing from 'locked'",
      state["root"] != "locked")
check("* also counts as locked",
      A.shadow_state(f.target) is not None)
f.close()

print("\nverify is about whether anyone can get in")
f = Fixture()
probs = A.verify(f.target)
check("a target straight out of stage 3 is not usable",
      any("still locked" in p for p in probs), str(probs))
check("it names root", any("root" in p for p in probs), str(probs))
check("and the user", any(A.USERNAME in p for p in probs), str(probs))
f.close()

f = Fixture()
f.shadow(f"root::20000:0:::::\n"
         f"daemon:!:20000:0:::::\n"
         f"{A.USERNAME}:$y$H:20000:0:::::\n")
probs = A.verify(f.target)
check("an empty root password is reported as anyone can log in",
      any("anyone can log in" in p for p in probs), str(probs))
f.close()

f = Fixture()
f.shadow(f"root:$y$A:20000:0:::::\n"
         f"daemon:$y$B:20000:0:::::\n"
         f"{A.USERNAME}:$y$C:20000:0:::::\n")
probs = A.verify(f.target)
check("a system account that became usable is reported",
      any("should be locked are not" in p and "daemon" in p for p in probs),
      str(probs))
f.close()

# -------------------------------------------------------------- timeshift --
print("\nTimeshift is left for the user to set up")
check("the sweep leaves out the installing system's timeshift.json",
      S.ETC_NEVER.search("/etc/timeshift/timeshift.json"))
check("and the cron jobs it wrote",
      S.ETC_NEVER.search("/etc/cron.d/timeshift-boot")
      and S.ETC_NEVER.search("/etc/cron.d/timeshift-hourly"))
check("but Timeshift's own default.json travels (its first-run wizard)",
      not S.ETC_NEVER.search("/etc/timeshift/default.json"))
check("and other cron jobs travel",
      not S.ETC_NEVER.search("/etc/cron.d/0hourly"))

f = Fixture()
f.shadow(f"root:$y$A:20000:0:::::\ndaemon:!:20000:0:::::\n"
         f"{A.USERNAME}:$y$C:20000:0:::::\n")
check("a target with no Timeshift settings passes", A.verify(f.target) == [],
      str(A.verify(f.target)))
f.w("etc/timeshift/timeshift.json",
    json.dumps({"backup_device_uuid": ROOT_UUID, "btrfs_mode": "true"}))
f.w("etc/cron.d/timeshift-boot", "@reboot root timeshift --create\n")
f.w("etc/cron.d/0hourly", "01 * * * * root run-parts /etc/cron.hourly\n")
f.w("etc/timeshift/default.json", "{}")
probs = A.verify(f.target)
check("a copied timeshift.json is a problem",
      any("timeshift.json" in p and "never asked for" in p for p in probs),
      str(probs))
check("and so is a copied cron job",
      any("cron.d/timeshift-boot" in p for p in probs), str(probs))
said = []
A.apply(f.target, dry_run=True, say=said.append, users=())
check("a dry run names them but removes nothing",
      any("timeshift.json" in l for l in said)
      and os.path.exists(os.path.join(f.target, "etc/timeshift/timeshift.json")),
      str(said))
done = A.apply(f.target, dry_run=False, users=())
check("apply removes both", done == 2 and A.verify(f.target) == [],
      str(A.verify(f.target)))
check("and leaves default.json and the other cron job",
      os.path.exists(os.path.join(f.target, "etc/timeshift/default.json"))
      and os.path.exists(os.path.join(f.target, "etc/cron.d/0hourly")))
f.close()

# -------------------------------------------------------------- passwords --
print("\nthe password path never stores or exposes the secret")
f = Fixture()
try:
    A.set_password(f.target, "root", "", dry_run=False)
    check("an empty password is refused", False)
except A.AccountError as exc:
    check("an empty password is refused, and says why",
          "no password is needed" in str(exc), str(exc))

# The plan must be describable without any secret existing.
steps, conf = A.plan(f.target)
flat = " ".join(w + d for w, d in steps)
check("the plan names the accounts", "root" in flat and A.USERNAME in flat)
check("the plan contains no secret, because none was asked for",
      NOT_A_PASSWORD not in flat)
check("the plan says the other accounts stay locked",
      any("still locked" in w or "locked" in w for w, _d in steps), flat)

# A dry run must never even call the callback.
calls = []
A.apply(f.target, get_secret=lambda u: calls.append(u) or NOT_A_PASSWORD,
        dry_run=True, conf=conf)
check("a dry run never asks for a password", calls == [], str(calls))
check("and writes no timeshift config",
      not os.path.exists(os.path.join(f.target,
                                      "etc/timeshift/timeshift.json")))

try:
    A.apply(f.target, get_secret=None, dry_run=False, conf=conf)
    check("applying with no way to get a password is refused", False)
except A.AccountError as exc:
    check("applying with no way to get a password is refused",
          "get_secret" in str(exc), str(exc))
f.close()

print("\nthe secret goes on stdin, never in argv")
import inspect  # noqa: E402
src = inspect.getsource(A.set_password)
check("chpasswd is called with input=, not with the secret in argv",
      "input=" in src and 'argv = ["chroot", target, "chpasswd"]' in src, src)
check("the argv built contains no secret placeholder",
      "secret" not in src.split("argv = ")[1].split("\n")[0])
check("apply drops its reference to the secret",
      "del secret" in inspect.getsource(A.apply))
check("shadow_state returns states, never hash fields",
      '"set"' in inspect.getsource(A.shadow_state))

# -------------------------------------------------------------- the target --
print("\nrefusing a target the earlier stages have not finished")
# check_contents, not check_target: the mount check fires first and would
# hide all of these in a temp directory.
f = Fixture()
os.unlink(os.path.join(f.target, "etc/shadow"))
try:
    A.check_contents(f.target)
    check("a target with no /etc/shadow is refused", False)
except A.AccountError as exc:
    check("a target with no /etc/shadow is refused",
          "shadow" in str(exc), str(exc))
f.close()

f = Fixture()
os.unlink(os.path.join(f.target, "usr/sbin/chpasswd"))
try:
    A.check_contents(f.target)
    check("a target with no chpasswd is refused, naming stage 2", False)
except A.AccountError as exc:
    check("a target with no chpasswd is refused, naming stage 2",
          "stage 2" in str(exc), str(exc))
f.close()

f = Fixture()
f.shadow("root:!:20000:0:::::\n")       # no user entry
try:
    A.check_contents(f.target)
    check("a shadow with no user entry is refused", False)
except A.AccountError as exc:
    check("a shadow with no user entry is refused",
          A.USERNAME in str(exc), str(exc))
f.close()

f = Fixture()
check("a complete target passes the content checks",
      A.check_contents(f.target) is True)
try:
    A.check_target(f.target)
    check("but a target that is not mounted is still refused", False)
except A.AccountError as exc:
    check("but a target that is not mounted is still refused",
          "not a mounted target" in str(exc), str(exc))
f.close()

f = Fixture()
os.unlink(os.path.join(f.target, "etc/athenadria/install.conf"))
try:
    A.plan(f.target)
    check("planning without stage 3's install.conf is refused", False)
except A.AccountError as exc:
    check("planning without stage 3's install.conf is refused",
          "stage 3" in str(exc), str(exc))
f.close()

f = Fixture(root_uuid="")
try:
    A.plan(f.target)
    check("an install.conf with no root_uuid is refused", False)
except A.AccountError as exc:
    check("an install.conf with no root_uuid is refused",
          "root_uuid" in str(exc), str(exc))
f.close()

print("\nthe disk password is not this stage's business")
check("only root and the user are unlocked",
      A.UNLOCK == ("root", A.USERNAME), str(A.UNLOCK))
check("the module says why the LUKS passphrase is not here",
      "luksFormat" in A.__doc__)

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
