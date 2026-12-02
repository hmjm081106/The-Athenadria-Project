#!/usr/bin/env python3
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
"""Tests for stage 3: the system identity into the target. No root needed.

The target gets none of this from the packages - every file stage 3 writes
was checked with `minerva owns` and is unowned - so a mistake here is not
caught by anything else. Two in particular would be silent and serious:

    an empty hash field in /etc/shadow means NO PASSWORD IS NEEDED, where "!"
    means no password can match. One character, and whether the installed
    system has an open root account.

    a copied /etc/machine-id gives every install the same identity.

    python3 tests/test_system.py
"""

import os
import shutil
import stat
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))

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


PASSWD = (
    "root:x:0:0:root:/root:/bin/bash\n"
    "daemon:x:6:6:Daemon User:/dev/null:/usr/bin/false\n"
    "nobody:x:65534:65534:Unprivileged User:/dev/null:/usr/bin/false\n"
    "builder:x:1000:1000::/home/builder:/bin/bash\n"
    "athenadriauser:x:1001:1001::/home/athenadriauser:/bin/bash\n"
)
GROUP = (
    "root:x:0:\n"
    "tty:x:5:\n"
    "wheel:x:97:athenadriauser\n"
    "athenadriauser:x:1001:\n"
)


class Fixture:
    """A fake source system and a fake target directory."""

    def __init__(self):
        self.tmp = tempfile.mkdtemp(prefix="athenadria-sys-test-")
        self.src = os.path.join(self.tmp, "src")
        self.target = os.path.join(self.tmp, "target")
        self.home = os.path.join(self.src, "home", S.USERNAME)
        os.makedirs(os.path.join(self.src, "etc"))
        os.makedirs(self.home)
        os.makedirs(self.target)
        for name, text in (("passwd", PASSWD), ("group", GROUP)):
            self.write_src(f"/etc/{name}", text)
        for name in ("nsswitch.conf", "ld.so.conf", "profile", "inputrc",
                     "shells", "login.defs"):
            self.write_src(f"/etc/{name}", f"# {name}\n")
        self.write_src("/etc/shadow", "root:$6$REALHASHDONOTCOPY:20000:0:::::\n")

    def write_src(self, path, text):
        full = os.path.join(self.src, path.lstrip("/"))
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w") as fh:
            fh.write(text)
        return full

    def write_home(self, rel, text):
        full = os.path.join(self.home, rel)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w") as fh:
            fh.write(text)
        return full

    def target_text(self, path):
        with open(os.path.join(self.target, path.lstrip("/"))) as fh:
            return fh.read()

    def target_path(self, path):
        return os.path.join(self.target, path.lstrip("/"))

    def close(self):
        shutil.rmtree(self.tmp, ignore_errors=True)


# ------------------------------------------------------------------ shadow --
print("the locked shadow file")
text = S.shadow_file(PASSWD)
fields = {l.split(":")[0]: l.split(":")[1]
          for l in text.splitlines() if l and not l.startswith("#")}
check("every account in passwd has a shadow line",
      set(fields) == {"root", "daemon", "nobody", "builder", "athenadriauser"},
      str(sorted(fields)))
check("the hash field is '!', meaning no password can match",
      set(fields.values()) == {"!"}, str(fields))
check("NO account has an empty hash field, which would mean no password "
      "is needed",
      "" not in fields.values(), str(fields))
check("root in particular is locked", fields.get("root") == "!")
check("no real hash from the source shadow appears",
      "$6$" not in text and "REALHASH" not in text)
check("each line has the nine fields shadow expects",
      all(l.count(":") == 8 for l in text.splitlines()
          if l and not l.startswith("#")), text)

gs = S.gshadow_file(GROUP)
check("gshadow locks every group",
      all(l.split(":")[1] == "!" for l in gs.splitlines() if l), gs)
check("gshadow keeps the group members",
      "wheel:!::athenadriauser" in gs, gs)

# --------------------------------------------------------------- machine-id --
print("\nmachine identity is not inherited")
f = Fixture()
actions = S.etc_actions("LUKSUUID", "ROOTUUID", "ESPUUID", "SWAPUUID",
                        source_root=f.src)
mid = [a for a in actions if a.path == "/etc/machine-id"]
check("machine-id is written, not copied",
      len(mid) == 1 and mid[0].kind == "write", str(mid))
check("and it is a fresh id: 32 hexadecimal digits",
      len(mid[0].content.strip()) == 32
      and all(c in "0123456789abcdef" for c in mid[0].content.strip()),
      repr(mid[0].content))
check("and a different one for every install",
      S.new_machine_id() != S.new_machine_id())
check("machine-id is not in the copy list",
      "/etc/machine-id" not in S.COPY_ETC)
check("shadow is not in the copy list either",
      "/etc/shadow" not in S.COPY_ETC and "/etc/gshadow" not in S.COPY_ETC)

print("\nhosts does not inherit the QEMU address")
hosts = S.hosts_file()
check("the live file's 10.0.2.9 is nowhere in it", "10.0.2.9" not in hosts)
check("the hostname resolves to loopback",
      "127.0.1.1" in hosts and S.HOSTNAME in hosts, hosts)
check("localhost is defined", "127.0.0.1   localhost" in hosts, hosts)
check("IPv6 loopback is defined", "::1" in hosts, hosts)

print("\nthe other generated files")
check("hostname is the fixed one plus a newline",
      S.hostname_file() == f"{S.HOSTNAME}\n", repr(S.hostname_file()))
check("vconsole carries the chosen keymap",
      "KEYMAP=de\n" in S.vconsole_conf("de"), S.vconsole_conf("de"))
check("locale carries the chosen locale",
      S.locale_conf("fr_FR.UTF-8") == "LANG=fr_FR.UTF-8\n")
check("adjtime says UTC", S.adjtime_file().strip().endswith("UTC"))
check("adjtime inherits no drift", S.adjtime_file().startswith("0.0 0 0.0"))

tz = [a for a in actions if a.path == "/etc/localtime"]
check("localtime is a relative symlink into zoneinfo",
      tz[0].kind == "symlink"
      and tz[0].content == "../usr/share/zoneinfo/UTC",
      str(tz[0]))
conf = [a for a in actions if a.path == "/etc/athenadria/install.conf"][0]
check("install.conf carries the UUIDs for stages 4 and 5",
      "luks_uuid=LUKSUUID" in conf.content
      and "root_uuid=ROOTUUID" in conf.content
      and "esp_uuid=ESPUUID" in conf.content, conf.content)
check("install.conf carries the kernel cmdline, built from the same UUIDs",
      "cmdline=" in conf.content and "rd.luks.uuid=LUKSUUID" in conf.content
      and "root=UUID=ROOTUUID" in conf.content, conf.content)
f.close()

print("\nrefusing a source with no user account")
f = Fixture()
f.write_src("/etc/passwd", "root:x:0:0:root:/root:/bin/bash\n")
try:
    S.etc_actions("a", "b", "c", source_root=f.src)
    check("a source without the user account is refused", False)
except S.SystemError_ as exc:
    check("a source without the user account is refused",
          S.USERNAME in str(exc), str(exc))
f.close()

print("\nrefusing a source with no accounts at all")
f = Fixture()
os.unlink(os.path.join(f.src, "etc/passwd"))
try:
    S.etc_actions("a", "b", "c", source_root=f.src)
    check("an unreadable source passwd is refused", False)
except S.SystemError_ as exc:
    check("an unreadable source passwd is refused",
          "accounts" in str(exc), str(exc))
f.close()

# ------------------------------------------------------- the home skeleton --
print("\nthe home skeleton is an allowlist")
f = Fixture()
f.write_home(".config/i3/config", "bar { }\n")
f.write_home(".config/polybar/config.ini", "[bar/main]\n")
f.write_home(".bashrc", "export PATH\n")
# things that must NOT travel, named the way they really are
f.write_home(".config/mozilla/profile/logins.json", '{"logins":[]}\n')
f.write_home(".ssh/id_ed25519", "-----BEGIN OPENSSH PRIVATE KEY-----\n")
f.write_home(".bash_history", "sudo cryptsetup luksOpen\n")
f.write_home(".config/Code/User/settings.json", "{}\n")

present, absent = S.skeleton_sources(f.home)
acts = S.home_actions(f.home)
copied = {a.source for a in acts if a.kind in ("copy", "tree")}
check("the allowlisted config is copied",
      any(p.endswith(".config/i3") for p in copied), str(copied))
check("a Firefox profile is not copied",
      not any("mozilla" in p for p in copied), str(copied))
check("an ssh private key is not copied",
      not any(".ssh" in p for p in copied), str(copied))
check("shell history is not copied",
      not any("bash_history" in p for p in copied), str(copied))
check("VS Code state is not copied",
      not any("/Code" in p for p in copied), str(copied))
check("nothing outside the allowlist is copied at all",
      all(any(p.endswith(rel) for rel in S.HOME_SKELETON) for p in copied),
      str(copied))
check("the home is chowned to the uid the package files use",
      any(a.kind == "chown" and a.owner == (S.USER_UID, S.USER_GID)
          for a in acts), str([str(a) for a in acts]))
f.close()

print("\nthe audit catches a secret inside an allowlisted directory")
f = Fixture()
f.write_home(".config/i3/config", "bar { }\n")
f.write_home(".config/i3/secrets.sh", 'api_key = "abcdefghijklmnop1234"\n')
sus = S.audit_skeleton(f.home)
check("a planted api key is found",
      any("secrets.sh" in p for p, _ in sus), str(sus))
f.close()

f = Fixture()
f.write_home(".config/i3/id_rsa", "anything\n")
sus = S.audit_skeleton(f.home)
check("a file named like a private key is found by name",
      any("id_rsa" in p for p, _ in sus), str(sus))
f.close()

f = Fixture()
f.write_home(".config/i3/config", "bar { }\n")
f.write_home(".config/i3/lock.sh",
             '# a password prompt has nothing to pipe in\nrofi -password\n')
f.write_home(".config/polybar/wifi_menu.sh",
             'nmcli device wifi connect "$ssid" password "$pass"\n')
sus = S.audit_skeleton(f.home)
check("the word 'password' in a comment or a flag is NOT a secret",
      sus == [], str(sus))
f.close()

print("\nstale backup files do not travel")
f = Fixture()
f.write_home(".config/i3/config", "real\n")
f.write_home(".config/i3/config.pre-nolock-20260927-165830", "old\n")
f.write_home(".config/i3/config.bak-clock", "older\n")
f.write_home(".config/i3/gtk.css.orig", "oldest\n")
acts = S.home_actions(f.home)
S.apply(acts[:-1], target=f.target, dry_run=False)
landed = sorted(os.listdir(
    f.target_path(f"/home/{S.USERNAME}/.config/i3")))
check("the real config lands", "config" in landed, str(landed))
check("a .pre- backup does not",
      not any(x.startswith("config.pre-") for x in landed), str(landed))
check("a .bak- backup does not",
      not any(".bak" in x for x in landed), str(landed))
check("a .orig does not", not any(x.endswith(".orig") for x in landed),
      str(landed))
check("the audit skips them too, rather than flagging them",
      S.audit_skeleton(f.home) == [])
f.close()

# -------------------------------------------------------------- the writer --
print("\napply defaults to writing nothing")
f = Fixture()
actions = S.etc_actions("L", "R", "E", "S", source_root=f.src)
said = []
done = S.apply(actions, target=f.target, say=said.append)
check("the default is a dry run", done == 0)
check("it says what it would do", any("/etc/fstab" in s for s in said))
check("and writes nothing at all", os.listdir(f.target) == [],
      str(os.listdir(f.target)))
check("a secret file's content is never printed",
      not any("$6$" in s or "20000:0:99999" in s for s in said))
f.close()

print("\napply writes what the plan said")
f = Fixture()
f.write_home(".config/i3/config", "bar { }\n")
actions, excluded = S.plan("LUKS-U", "ROOT-U", "ESP-U", "SWAP-U",
                           source_root=f.src, source_home=f.home)
done = S.apply(actions, target=f.target, dry_run=False)
check("every action ran", done == len(actions), f"{done} of {len(actions)}")
check("fstab names the root UUID", "ROOT-U" in f.target_text("/etc/fstab"))
check("fstab names the ESP UUID", "ESP-U" in f.target_text("/etc/fstab"))
check("crypttab names the LUKS UUID", "LUKS-U" in f.target_text("/etc/crypttab"))
check("crypttab does NOT name the root UUID (a classic mix-up)",
      "ROOT-U" not in f.target_text("/etc/crypttab"))
check("hostname is written", f.target_text("/etc/hostname").strip() == S.HOSTNAME)
check("machine-id exists and is a fresh 32-digit id",
      os.path.exists(f.target_path("/etc/machine-id"))
      and len(f.target_text("/etc/machine-id").strip()) == 32)
check("passwd came over with the user at uid 1001",
      f"{S.USERNAME}:x:1001:1001" in f.target_text("/etc/passwd"))
check("shadow is locked on the target",
      all(l.split(":")[1] == "!" for l in
          f.target_text("/etc/shadow").splitlines()
          if l and not l.startswith("#")))
mode = stat.S_IMODE(os.lstat(f.target_path("/etc/shadow")).st_mode)
check("shadow is mode 0600", mode == 0o600, oct(mode))
check("gshadow is mode 0600",
      stat.S_IMODE(os.lstat(f.target_path("/etc/gshadow")).st_mode) == 0o600)
check("fstab is mode 0644",
      stat.S_IMODE(os.lstat(f.target_path("/etc/fstab")).st_mode) == 0o644)
check("localtime is a symlink",
      os.path.islink(f.target_path("/etc/localtime")))
check("localtime points into zoneinfo",
      os.readlink(f.target_path("/etc/localtime")).endswith(
          "zoneinfo/UTC"))
check("resolv.conf is a plain file for NetworkManager",
      not os.path.islink(f.target_path("/etc/resolv.conf")))
check("install.conf landed for the later stages",
      "cmdline=" in f.target_text("/etc/athenadria/install.conf"))
check("the i3 config reached the target home",
      os.path.exists(f.target_path(f"/home/{S.USERNAME}/.config/i3/config")))
check("applying twice is not an error",
      S.apply(actions, target=f.target, dry_run=False) == len(actions))
f.close()

# --------------------------------------------------------------- the sweep --
# The first version of this module hand-listed 8 /etc files and missed 186,
# among them every one that fixes a real bug. A hand-list fails silently; a
# sweep with explicit exclusions fails safe.
print("\nthe /etc sweep")
check("ssh host keys are never copied",
      all(S.ETC_NEVER.search(f"/etc/ssh/ssh_host_{k}_key")
          and S.ETC_NEVER.search(f"/etc/ssh/ssh_host_{k}_key.pub")
          for k in ("rsa", "ed25519", "ecdsa", "mldsa44_ed25519")))
check("but the rest of /etc/ssh is",
      not S.ETC_NEVER.search("/etc/ssh/ssh_config")
      and not S.ETC_NEVER.search("/etc/ssh/moduli"))
check("the shadow backups are not copied",
      all(S.ETC_NEVER.search(f"/etc/{n}-")
          for n in ("passwd", "group", "shadow", "gshadow")))
check("the runtime lock is not copied", S.ETC_NEVER.search("/etc/.pwd.lock"))
check("the hwdb is copied (nothing can rebuild it now)",
      not S.ETC_NEVER.search("/etc/udev/hwdb.bin"))
check("the VPN's mutable session state is not copied",
      S.ETC_NEVER.search("/etc/opt/ivpn/mutable/settings.json"))
check("editor leftovers are not copied",
      S.ETC_NEVER.search("/etc/tlp.conf.bak-audiofix2")
      and S.ETC_NEVER.search("/etc/profile.pre-profiled"))
# The one exclusion that was wrong, and why it is not there any more.
check("the CA bundle IS copied: nothing on this system can rebuild it",
      not S.ETC_NEVER.search("/etc/ssl/certs/ca-certificates.crt"))
check("the files that fix real bugs are not excluded",
      not any(S.ETC_NEVER.search(p) for p in (
          "/etc/modprobe.d/snd-hda-power.conf",
          "/etc/modprobe.d/nvidia.conf",
          "/etc/vulkan/icd.d/nvidia_icd.json",
          "/etc/pam.d/i3lock",
          "/etc/sysctl.d/99-athenadria-hardening.conf",
          "/etc/udev/rules.d/90-athenadria-platform-profile.rules")))

print("\nthe sweep does not fight the explicit actions")
f = Fixture()
f.write_src("/etc/modprobe.d/snd-hda-power.conf", "options snd_hda_intel power_save=0\n")
f.write_src("/etc/fstab", "THE SOURCE MACHINE'S OWN FSTAB - MUST NOT TRAVEL\n")
f.write_src("/etc/ssh/ssh_host_rsa_key", "PRIVATE\n")
f.write_src("/etc/ssl/certs/ca-certificates.crt", "the CA bundle\n")
explicit = S.etc_actions("L", "R", "E", "S", source_root=f.src)
swept, excluded = S.etc_sweep(f.src, {a.path for a in explicit})
spaths = {a.path for a in swept}
check("a file only the sweep knows about is picked up",
      "/etc/modprobe.d/snd-hda-power.conf" in spaths, str(sorted(spaths)))
check("fstab is NOT swept: the explicit action generates it",
      "/etc/fstab" not in spaths, str(sorted(spaths)))
check("the ssh host key is excluded", "/etc/ssh/ssh_host_rsa_key" not in spaths)
check("and the exclusion is reported",
      any("ssh_host_rsa_key" in p for p, _ in excluded), str(excluded))
check("the CA bundle is swept",
      "/etc/ssl/certs/ca-certificates.crt" in spaths, str(sorted(spaths)))
check("passwd is not swept either: it is an explicit copy",
      "/etc/passwd" not in spaths)

actions, excluded = S.plan("L", "R", "E", "S",
                           source_root=f.src, source_home=f.home)
S.apply(actions, target=f.target, dry_run=False)
check("the swept file lands in the target",
      os.path.exists(f.target_path("/etc/modprobe.d/snd-hda-power.conf")))
check("the target's fstab is the GENERATED one, not the source's",
      "MUST NOT TRAVEL" not in f.target_text("/etc/fstab")
      and "ROOT-U" not in f.target_text("/etc/fstab"))
check("no ssh host key reached the target",
      not os.path.exists(f.target_path("/etc/ssh/ssh_host_rsa_key")))
f.close()

print("\nthe NVIDIA config travels only to a target with an NVIDIA GPU")
f = Fixture()
# All five shapes the real system has: modules-load, modprobe, a Vulkan ICD,
# an OpenCL ICD, and a .wants symlink to a unit the target would not have.
f.write_src("/etc/modules-load.d/nvidia.conf", "nvidia\nnvidia_drm\n")
f.write_src("/etc/modprobe.d/nvidia.conf", "options nvidia ...\n")
f.write_src("/etc/vulkan/icd.d/nvidia_icd.json", "{}\n")
f.write_src("/etc/OpenCL/vendors/nvidia.icd", "libnvidia-opencl.so.1\n")
f.write_src("/etc/systemd/system/systemd-suspend.service.wants/"
            "nvidia-suspend.service", "[Unit]\n")
# A neighbour in each directory, to prove the exclusion is not by directory.
f.write_src("/etc/modules-load.d/other.conf", "loop\n")
f.write_src("/etc/modprobe.d/snd-hda-power.conf", "options ...\n")

NV = ("/etc/modules-load.d/nvidia.conf",
      "/etc/modprobe.d/nvidia.conf",
      "/etc/vulkan/icd.d/nvidia_icd.json",
      "/etc/OpenCL/vendors/nvidia.icd",
      "/etc/systemd/system/systemd-suspend.service.wants/"
      "nvidia-suspend.service")

# The control first: the gate must pass a target that DOES have the card.
swept, excluded = S.etc_sweep(f.src, set(), gpu_vendors=["nvidia"])
spaths = {a.path for a in swept}
check("--gpu nvidia: all five NVIDIA files travel",
      all(n in spaths for n in NV),
      str(sorted(n for n in NV if n not in spaths)))

swept, excluded = S.etc_sweep(f.src, set(), gpu_vendors=["amd"])
spaths = {a.path for a in swept}
expaths = {p for p, _ in excluded}
check("--gpu amd: no NVIDIA file travels",
      not any(n in spaths for n in NV),
      str(sorted(n for n in NV if n in spaths)))
check("--gpu amd: and each one is reported as excluded, not dropped quietly",
      all(n in expaths for n in NV),
      str(sorted(n for n in NV if n not in expaths)))
check("--gpu amd: the reason names the GPU, not machine identity",
      all("NVIDIA" in w for p, w in excluded if p in NV),
      str([(p, w) for p, w in excluded if p in NV]))
check("--gpu amd: the non-NVIDIA neighbours still travel",
      "/etc/modules-load.d/other.conf" in spaths
      and "/etc/modprobe.d/snd-hda-power.conf" in spaths,
      str(sorted(spaths)))

swept, _ = S.etc_sweep(f.src, set(), gpu_vendors=["amd", "nvidia"])
check("a hybrid target counts as having NVIDIA",
      all(n in {a.path for a in swept} for n in NV))

swept, _ = S.etc_sweep(f.src, set(), gpu_vendors=["NVIDIA"])
check("the vendor match is case-insensitive",
      all(n in {a.path for a in swept} for n in NV))

# The default must stay as it was: unknown hardware ships everything.
swept, _ = S.etc_sweep(f.src, set())
check("no --gpu at all: everything travels, as before",
      all(n in {a.path for a in swept} for n in NV))

actions, _ = S.plan("L", "R", "E", "S", source_root=f.src,
                    source_home=f.home, gpu_vendors=["amd"])
S.apply(actions, target=f.target, dry_run=False)
check("end to end: no NVIDIA file reached an AMD target",
      not any(os.path.exists(f.target_path(n)) for n in NV),
      str([n for n in NV if os.path.exists(f.target_path(n))]))
check("end to end: the AMD target still got its other config",
      os.path.exists(f.target_path("/etc/modprobe.d/snd-hda-power.conf")))
f.close()

print("\na swept file keeps its own permissions")
f = Fixture()
src = f.write_src("/etc/opt/thing/private.conf", "sensitive\n")
os.chmod(src, 0o600)
f.write_src("/etc/opt/thing/public.conf", "fine\n")
swept, _ = S.etc_sweep(f.src, set())
S.apply([a for a in swept if "thing" in a.path], target=f.target,
        dry_run=False)
check("a 0600 source file is still 0600 in the target",
      stat.S_IMODE(os.lstat(
          f.target_path("/etc/opt/thing/private.conf")).st_mode) == 0o600,
      oct(stat.S_IMODE(os.lstat(
          f.target_path("/etc/opt/thing/private.conf")).st_mode)))
check("forcing 0644 on a sweep would have widened it",
      stat.S_IMODE(os.lstat(
          f.target_path("/etc/opt/thing/public.conf")).st_mode) == 0o644)
f.close()

print("\nwhat the exclusions oblige the installer to regenerate")
cmds = S.post_install_commands("/mnt/x")
check("the SSH host keys are regenerated, or sshd will not start",
      any("ssh-keygen" in c for c in cmds), str(cmds))
check("with -A, which makes every type the config asks for",
      any("-A" in c for c in cmds), str(cmds))
check("nothing runs systemd-hwdb",
      not any("systemd-hwdb" in c for c in cmds), str(cmds))
check("every command runs inside the target",
      all(c[:2] == ["chroot", "/mnt/x"] for c in cmds), str(cmds))

print("\nrefusing a target stage 2 has not filled")
f = Fixture()
try:
    S.check_target(os.path.join(f.tmp, "nope"))
    check("a nonexistent target is refused", False)
except S.SystemError_ as exc:
    check("a nonexistent target is refused", "does not exist" in str(exc))
try:
    S.check_target(f.target)
    check("a target that is not a mount point is refused", False)
except S.SystemError_ as exc:
    check("a target that is not a mount point is refused",
          "mount point" in str(exc), str(exc))
f.close()

print("\ntaking the NVIDIA driver back out of a target with no NVIDIA card")


def nvidia_target(paths, extra_packages=()):
    """A throwaway target whose athenadria-base owns `paths`.

    Real files are written, because nvidia_userspace_plan reads them to find
    out what soname each provides. They are not ELF, so elf.read finds no
    soname and the linkage gate has nothing to flag - which is the right
    shape for the pattern tests. The gate itself is tested separately, with a
    record that names a soname directly.
    """
    tmp = tempfile.mkdtemp(prefix="ath-nvidia-")
    dbdir = os.path.join(tmp, "var/lib/minerva/db/athenadria-base")
    os.makedirs(dbdir)
    with open(os.path.join(dbdir, "meta"), "w") as f:
        f.write("name=athenadria-base\nversion=1.0\nrelease=1\n")
    with open(os.path.join(dbdir, "files"), "w") as f:
        for kind, path in paths:
            f.write(f"{kind}\t-\t{path}\n")
            if kind == "d":
                continue
            full = os.path.join(tmp, path.lstrip("/"))
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "w") as g:
                g.write("not an elf\n")
    for name, records in extra_packages:
        d = os.path.join(tmp, "var/lib/minerva/db", name)
        os.makedirs(d)
        with open(os.path.join(d, "meta"), "w") as f:
            f.write(f"name={name}\nversion=1.0\nrelease=1\n")
        with open(os.path.join(d, "files"), "w") as f:
            for kind, path in records:
                f.write(f"{kind}\t-\t{path}\n")
    return tmp


OWNED = [
    ("f", "/usr/lib/libGLX_nvidia.so.0"),
    ("f", "/usr/lib/libEGL_nvidia.so.0"),
    ("f", "/usr/lib/libGLX_indirect.so.0"),
    ("f", "/usr/share/glvnd/egl_vendor.d/10_nvidia.json"),
    ("d", "/usr/share/glvnd/egl_vendor.d"),
    ("d", "/usr/lib/nvidia"),
    # Must all survive: libcuda and the CUDA maths libraries are linked by
    # other packages, and nothing here carries the vendor's name.
    ("f", "/usr/lib/libcuda.so.1"),
    ("f", "/usr/lib/libnvJitLink.so.13"),
    ("f", "/usr/lib/libcusolverMg.so"),
    ("f", "/usr/lib/libGL.so.1"),
]

t = nvidia_target(OWNED)
paths, blockers = S.nvidia_userspace_plan(t, ["amd"])
check("the NVIDIA GLX vendor library is removed",
      "/usr/lib/libGLX_nvidia.so.0" in paths)
check("the NVIDIA EGL vendor library is removed",
      "/usr/lib/libEGL_nvidia.so.0" in paths)
check("libGLX_indirect goes too, though it has no vendor name",
      "/usr/lib/libGLX_indirect.so.0" in paths)
check("the NVIDIA glvnd json is removed",
      "/usr/share/glvnd/egl_vendor.d/10_nvidia.json" in paths)
check("the shared glvnd DIRECTORY is kept - mesa has a file in it",
      "/usr/share/glvnd/egl_vendor.d" not in paths)
check("a directory is never removed even when it is purely NVIDIA",
      "/usr/lib/nvidia" not in paths)
check("libcuda.so.1 is KEPT - blender and ollama link it",
      "/usr/lib/libcuda.so.1" not in paths)
check("libnvJitLink is KEPT - libcusolverMg links it",
      "/usr/lib/libnvJitLink.so.13" not in paths)
check("a generic library is untouched", "/usr/lib/libGL.so.1" not in paths)
check("nothing blocks the narrow pattern", blockers == [], str(blockers))

check("an NVIDIA target is left alone",
      S.nvidia_userspace_plan(t, ["nvidia"]) == ([], []))
check("a mixed target including nvidia is left alone",
      S.nvidia_userspace_plan(t, ["amd", "nvidia"]) == ([], []))
check("unknown hardware is left alone - the rule etc_sweep follows",
      S.nvidia_userspace_plan(t, None) == ([], []))
check("vendor case and spacing do not matter",
      S.nvidia_userspace_plan(t, [" NVIDIA "]) == ([], []))

print("\nthe prune writes both halves or neither")
before = len(open(os.path.join(
    t, "var/lib/minerva/db/athenadria-base/files")).read().splitlines())
removed = S.prune_nvidia_userspace(t, ["amd"], dry_run=True)
check("a dry run removes nothing", removed == 0)
check("a dry run leaves the record alone",
      len(open(os.path.join(
          t, "var/lib/minerva/db/athenadria-base/files")).read().splitlines())
      == before)

removed = S.prune_nvidia_userspace(t, ["amd"], dry_run=False)
check("the files are gone from disk",
      not os.path.exists(os.path.join(t, "usr/lib/libGLX_nvidia.so.0")))
check("the kept files are still there",
      os.path.exists(os.path.join(t, "usr/lib/libcuda.so.1")))
after = open(os.path.join(
    t, "var/lib/minerva/db/athenadria-base/files")).read()
check("the records went with them - verify would call them missing otherwise",
      "libGLX_nvidia" not in after and "10_nvidia.json" not in after)
check("the kept records survived", "/usr/lib/libcuda.so.1" in after)
check("the directory records survived",
      "/usr/lib/nvidia" in after and "/usr/share/glvnd/egl_vendor.d" in after)
check("it reports what it removed", removed == len(paths), f"{removed} vs {len(paths)}")
check("running it twice is harmless",
      S.prune_nvidia_userspace(t, ["amd"], dry_run=False) == 0)
shutil.rmtree(t)

print("\nthe linkage gate refuses rather than breaking a consumer")
# The fixture has to be REAL ELF on both sides: the gate reads each doomed
# file for its SONAME and each other file for its DT_NEEDED, so a text file
# named like a library proves nothing - the first version of this test used
# one and reported no blockers against a target that plainly had one.
#
# So a library that really does carry a soname is copied in under an NVIDIA
# name, and a binary that really does need that soname is copied in as
# another package's file.
LIB = "/usr/lib/libz.so.1"
CONSUMER = "/usr/bin/git"
if os.path.exists(LIB) and os.path.exists(CONSUMER):
    t = nvidia_target([("f", "/usr/lib/libnvidia-pretend.so.1")],
                      extra_packages=[("someconsumer", [("f", "/usr/bin/git")])])
    shutil.copy2(os.path.realpath(LIB),
                 os.path.join(t, "usr/lib/libnvidia-pretend.so.1"))
    os.makedirs(os.path.join(t, "usr/bin"), exist_ok=True)
    shutil.copy2(os.path.realpath(CONSUMER), os.path.join(t, "usr/bin/git"))

    paths, blockers = S.nvidia_userspace_plan(t, ["amd"])
    check("the doomed library is still selected",
          "/usr/lib/libnvidia-pretend.so.1" in paths)
    check("a consumer that links it is reported",
          any(b[0] == "someconsumer" and b[2] == "libz.so.1"
              for b in blockers), str(blockers[:3]))
    try:
        S.prune_nvidia_userspace(t, ["amd"], dry_run=False)
        check("the prune refuses when a linkage would break", False)
    except S.SystemError_ as exc:
        check("the prune refuses when a linkage would break",
              "would break" in str(exc), str(exc))
    check("and it removed nothing on the way out",
          os.path.exists(os.path.join(t, "usr/lib/libnvidia-pretend.so.1")))
    check("and the record is untouched",
          "/usr/lib/libnvidia-pretend.so.1" in open(os.path.join(
              t, "var/lib/minerva/db/athenadria-base/files")).read())
    shutil.rmtree(t)

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
