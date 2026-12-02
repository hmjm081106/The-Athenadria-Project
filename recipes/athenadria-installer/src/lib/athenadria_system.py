# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
"""Write the system identity into the target root.

Stage 3 of the installer. Stage 1 made the filesystems, stage 2 filled them
with 299 packages. This writes everything the packages do not carry.

WHY THERE IS ANYTHING LEFT TO WRITE

`minerva owns` was asked about each of these, and the answer decided this
module's whole contents:

    /etc/fstab      /etc/passwd     /etc/hostname    /etc/nsswitch.conf
    /etc/crypttab   /etc/shadow     /etc/hosts       /etc/ld.so.conf
    /etc/machine-id /etc/group      /etc/localtime   /etc/profile

Every one is unowned - no package contains it, so after stage 2 the target
has none of them. A root with no /etc/passwd cannot resolve uid 0, and one
with no /etc/fstab cannot find its own disk on the second boot.

The desktop is the same story, and worse. Nothing under /home, /etc/skel or
/root belongs to any package: i3, polybar, dunst, picom and the rice live in
39 directories of one user's ~/.config and are owned by nothing. Without this
stage, an install that succeeded at every earlier step would boot to a bare
shell, which is not what "i3 and the theme are preinstalled" means.

WHY passwd AND group ARE COPIED, NOT GENERATED

13,758 files in the exported packages are owned by uid 1001, and the rest by
uid 0. A regenerated passwd that gave athenadriauser any other number would
leave 13,758 files owned by a user that does not exist. The UIDs are part of
the package set, so the file that defines them travels with it. Neither file
holds a secret: every password field in /etc/passwd is "x".

WHY shadow IS GENERATED, LOCKED

The live /etc/shadow holds this machine's real password hashes, and copying
it would put them on every install. It is written fresh with every account
locked, and stage 5 unlocks exactly two - root and athenadriauser - with the
passwords the installer collected. A target that never reaches stage 5 has no
way in at all, which is the right direction for that failure.

WHY THE HOME SKELETON IS AN ALLOWLIST

~/.config also holds 113 MiB of Firefox profile, 20 MiB of VS Code state, and
alongside it ~/.ssh, ~/.pki, ~/.ollama and ~/.bash_history. A denylist fails
open: the next directory someone's browser invents ships by default, with
whatever is in it. So nothing is copied unless it is named in HOME_SKELETON,
and what is named is scanned for secrets anyway before it goes.
"""

import os
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
# The sweep asks the database what it owns, so this module needs Minerva.
# Finding it is this module's job, not the caller's: a test that imported
# only lib/ failed here with ModuleNotFoundError.
REPO = os.path.join(HERE, "..")
if REPO not in sys.path:
    sys.path.insert(0, REPO)

import athenadria_disk as D  # noqa: E402
from minerva import db as mdb  # noqa: E402
from minerva import elf  # noqa: E402

TARGET = "/mnt/athenadria"
HOSTNAME = "athenadria"
USERNAME = "athenadriauser"
USER_UID = 1001          # not a choice: 13,758 package files are owned by it
USER_GID = 1001

# Copied verbatim from the source root. Each is needed for the target to
# function and holds no machine identity. passwd and group are here for the
# reason in the module docstring; the rest are plain configuration that the
# packages expect to exist and that nothing generates.
COPY_ETC = (
    "/etc/passwd",
    "/etc/group",
    "/etc/nsswitch.conf",
    "/etc/ld.so.conf",
    "/etc/profile",
    "/etc/inputrc",
    "/etc/shells",
    "/etc/login.defs",
)

# Everything else under /etc that no package owns gets swept up, because
# hand-listing it was not safe: the first version of this module named 8
# files and missed 186, among them the ones that fix real bugs -
# /etc/modprobe.d/snd-hda-power.conf (the speaker static),
# /etc/vulkan/nvidia_icd.json (without which Vulkan finds no driver),
# /etc/pam.d/i3lock (without which the lock screen cannot authenticate).
# A sweep with explicit exclusions fails safe; a hand-list fails silent.
ETC_NEVER = re.compile(
    r"(/etc/ssh/ssh_host_[^/]*"        # this machine's SSH identity
    r"|/etc/\.pwd\.lock"               # a runtime lock
    r"|/etc/(passwd|group|shadow|gshadow)-?$"   # written, or their backups
    r"|/etc/machine-id"
    # (/etc/udev/hwdb.bin is NOT here any more: systemd-hwdb, which could
    # make it again, went with systemd, so the target gets this one.)
    r"|/etc/opt/ivpn/mutable/"         # VPN session state, mode 0600
    # The install medium's marker and the unit it arms. They reached an
    # installed system once (VM test, 2026-11-08) and the installer ran on
    # its first boot. They must exist ONLY on the medium.
    r"|/etc/athenadria/live-installer$"
    r"|/etc/systemd/system/(multi-user\.target\.wants/)?athenadria-install\.service$"
    # /etc/ssl/certs is deliberately NOT here. It looks regenerated, and on
    # most distributions it is - but this system has no update-ca-certificates
    # and no make-ca, so ca-certificates.crt is unowned and nothing can
    # rebuild it. Excluding it would leave the install with no CA bundle and
    # every HTTPS client failing.
    r"|\.bak[^/]*$|\.pre-[^/]*$|\.orig$|~$"
    r"|/__pycache__/|\.pyc$)")

# NVIDIA's unowned /etc files. The proprietary installer wrote them, not a
# package, so the sweep above picks all twelve up - which is right for a
# machine with an NVIDIA card and wrong for one without. On an AMD- or
# Intel-only target they are not merely redundant, they break things:
#
#   /etc/modules-load.d/nvidia.conf    systemd-modules-load fails four times
#                                      at every boot, for modules not on disk
#   the five systemd-*.service.wants/  dangling symlinks to nvidia-suspend,
#   nvidia-*.service symlinks          -resume and -hibernate units, which
#                                      makes suspend and hibernate fail
#   the ICD and layer JSON files       point Vulkan and OpenCL at
#                                      libGLX_nvidia and friends
#
# So these travel only when the target is actually getting the NVIDIA driver.
# Every path that carries the vendor's name is vendor-specific here; nothing
# generic matches, which is why a plain name search is enough.
ETC_NVIDIA = re.compile(r"nvidia", re.IGNORECASE)

# The same decision, one layer down: the NVIDIA USERSPACE DRIVER, which is not
# unowned /etc config but 195 files athenadria-base owns outright, 642 MiB of
# them. ETC_NVIDIA stops the Vulkan ICD pointing at a driver that is not there;
# this stops the driver itself travelling to a machine that has no NVIDIA card.
#
# It is not only waste. On 2026-10-25 Minecraft died on the AMD box with
#
#     X Error of failed request:  BadValue
#     Major opcode of failed request:  151 (GLX)
#     Minor opcode of failed request:  3 (X_GLXCreateContext)
#
# because Prism Launcher's "use discrete GPU" sets
# __GLX_VENDOR_LIBRARY_NAME=nvidia, and libglvnd then loaded the leftover
# libGLX_nvidia on a machine whose X server is modesetting. Reduced to a 50
# line GLX program, the behaviour is:
#
#     (nothing set)                      OK, radeonsi
#     __GLX_VENDOR_LIBRARY_NAME=nvidia   the error above
#     __GLX_VENDOR_LIBRARY_NAME=bogus    OK, radeonsi
#     __GLX_VENDOR_LIBRARY_NAME=mesa     OK, radeonsi
#
# The third line is the one that decides this. glvnd asked for a vendor that
# does not exist and FELL BACK cleanly; it breaks only when the library is
# present and cannot talk to the server. So these files are not a dormant
# spare - they are the hazard, and a target without them is strictly safer
# than a target with them.
#
# WHAT IS DELIBERATELY KEPT
#
#   libcuda.so.1 and the libcu*/libnv* CUDA MATH AND RUNTIME LIBRARIES stay.
#   blender and ollama have a DT_NEEDED on libcuda.so.1, and base's own
#   libcusolverMg.so has one on libnvJitLink.so.13 - a first version of this
#   pattern also matched /lib/libnv*.so and would have removed that one out
#   from under it. A library that is PRESENT but can never initialise means
#   CUDA is unavailable, which blender and ollama both handle; a library that
#   is MISSING is a hard loader failure and they would not start at all. So
#   the pattern is the vendor's name and nothing cleverer, exactly as
#   ETC_NVIDIA is, plus libGLX_indirect - which carries no vendor name but is
#   a symlink to libGLX_nvidia and is the second route glvnd takes to it.
#
#   DIRECTORIES are never removed. /usr/share/glvnd/egl_vendor.d holds mesa's
#   50_mesa.json beside NVIDIA's 10_nvidia.json, and an empty directory left
#   behind costs nothing.
NVIDIA_USERSPACE = re.compile(r"(nvidia|/lib/libGLX_indirect\.so)",
                              re.IGNORECASE)

# Under the installing user's home. An allowlist, for the reason in the
# docstring. These are the desktop and application configs that make the
# system look and behave like Athenadria rather than like a bare i3.
#
# .config/OpenRGB was dropped on 2026-10-24 along with the openrgb package:
# the RGB control is not wanted any more, and a config for software the
# system no longer ships is just clutter on a new install.
HOME_SKELETON = (
    ".config/i3",
    ".config/i3status",
    ".config/polybar",
    ".config/dunst",
    ".config/picom",
    ".config/rofi",
    ".config/alacritty",
    ".config/conky",
    ".config/btop",
    ".config/fastfetch",
    ".config/gtk-3.0",
    ".config/fontconfig",
    ".config/glib-2.0",
    ".config/autostart",
    ".config/pcmanfm",
    ".config/libfm",
    ".config/dosbox",
    ".config/Cemu",
    ".config/atmosphere",
    ".config/mimeapps.list",
    ".bashrc",
    ".fehbg",
    # The rice's own wallpapers - day, night and the lock screen - which
    # daynight.sh and lock.sh load from here. Without them a new install's
    # desktop is black. (Only this folder: the rest of Pictures is yours.)
    "Pictures/wallpapers",
    # The two launcher folders, named as FILES and not as directories on
    # purpose. "vms" and "games/dos" as directory entries would sweep every
    # ISO, qcow2 and installed game into the repository and the ISO image -
    # tens of gigabytes of content that is the user's, not the system's. The
    # document is the only part that belongs to Athenadria, and copying it
    # creates its parent directory, which is what makes the folder appear on
    # a fresh install. athenadria-qemu and athenadria-dos create the empty
    # iso/ and disks/ subfolders themselves on first run, for the same
    # reason: an empty directory cannot be carried by a file list.
    "vms/README.txt",
    "games/dos/HOW-TO-PLAY.txt",
    # The Prism Launcher theme - and ONLY themes/. Its siblings under
    # .local/share/PrismLauncher are accounts.json, which holds Microsoft
    # auth tokens at mode 0600, and instances/, which is gigabytes of
    # Minecraft. Neither belongs in a repository that is pushed to GitHub.
    #
    # This entry was missing while the theme was already committed under
    # rice/home/, which was a quiet landmine: export-home-rice.py --apply
    # rmtree's rice/home and rebuilds it from this list, so the next export
    # would have deleted the theme from the repo and nothing would have said
    # so.
    #
    # ONE VARIANT, ON PURPOSE. Everything in apply_rice_variant.sh's FILES
    # list has a .day and a .night; this does not, and is deliberately absent
    # from that list. Prism reads its theme once at startup, so a day/night
    # swap would mean killing and relaunching the launcher - and unlike
    # Firefox, which is restarted for exactly that reason, Prism may be
    # sitting in front of a running game. A launcher whose colours never move
    # is also simply easier to live with, which is the reason the user gave.
    #
    # prismlauncher.cfg is NOT carried: it is state, not configuration -
    # window geometry, LastHostname, SelectedInstance - so on a fresh install
    # the theme is present and has to be chosen once in Prism's settings.
    ".local/share/PrismLauncher/themes",
    # Firefox wearing the Athenadria mark. An XDG user entry that overrides
    # the athenadria-base one by desktop-file ID, so the owned system file
    # stays pristine - see the comment in the file itself.
    #
    # The FILE, not .local/share/applications: that directory also holds
    # mimeinfo.cache, which is generated, a userapp-Firefox-* entry GIO
    # writes when you pick "open with", and a URL handler belonging to a tool
    # that is not part of Athenadria. None of the three should reach an ISO.
    #
    # It was committed in b99ca29 and NOT on this list, which made it the
    # same landmine as the Prism theme: the next export-home-rice.py --apply
    # would have deleted it from the repository without a word.
    ".local/share/applications/firefox.desktop",
)

# Never copied, even from inside an allowlisted directory. The rice tree
# carries 23 of these: config.pre-nolock-20260927-165830 and friends, left by
# edits that worked. They are this machine's history, not configuration.
#
# .log is here for the same reason, found when the rice was first exported to
# the repository: .config/OpenRGB/logs/ holds this machine's run logs, which
# are no more configuration than the .pre-* backups are, and have no business
# on a freshly installed disk or in a git remote.
SKELETON_EXCLUDE = re.compile(
    r"(\.bak[^/]*|\.pre-[^/]*|\.before-[^/]*|\.orig|\.rej|~|\.swp|"
    r"\.root-version|\.old|\.log)$")

# Belt and braces over the allowlist. A hit refuses the install rather than
# shipping it: the point of the allowlist is that a secret cannot reach the
# image, so one appearing means the list is wrong.
SECRET_CONTENT = re.compile(
    rb"-----BEGIN [A-Z ]*PRIVATE KEY|"
    rb"aws_secret_access_key|"
    rb"(api[_-]?key|access[_-]?token|refresh[_-]?token|client[_-]?secret)"
    rb"\s*[:=]\s*[\"']?[A-Za-z0-9/+_-]{16}",
    re.IGNORECASE)
SECRET_NAMES = re.compile(
    r"(^|/)(id_(rsa|dsa|ecdsa|ed25519)|\.netrc|\.pgpass|"
    r"credentials|cookies\.sqlite|logins\.json|key4\.db)$")


class SystemError_(Exception):
    """Raised for anything that should stop stage 3 before it writes."""


class Action:
    """One thing stage 3 does to the target.

    kind is "write", "copy", "tree", "symlink" or "chown". `secret` marks a
    file whose content must not be printed or logged - not because this stage
    writes a password, it does not, but because /etc/shadow's shape should
    not be echoed to a screen someone is watching.
    """

    def __init__(self, kind, path, content=None, source=None, mode=None,
                 why="", secret=False, owner=None):
        self.kind = kind
        self.path = path
        self.content = content
        self.source = source
        self.mode = mode
        self.why = why
        self.secret = secret
        self.owner = owner

    def __str__(self):
        if self.kind == "write":
            size = len(self.content or "")
            shown = "(not shown)" if self.secret else f"{size} bytes"
            return f"write    {self.path}  {shown}"
        if self.kind == "copy":
            return f"copy     {self.source} -> {self.path}"
        if self.kind == "tree":
            return f"copy -r  {self.source} -> {self.path}"
        if self.kind == "symlink":
            return f"symlink  {self.path} -> {self.content}"
        if self.kind == "chown":
            return f"chown    {self.owner[0]}:{self.owner[1]}  {self.path}"
        return f"{self.kind} {self.path}"


# ------------------------------------------------------------- generators --

def hostname_file(hostname=HOSTNAME):
    return f"{hostname}\n"


def hosts_file(hostname=HOSTNAME):
    """A loopback-only /etc/hosts.

    The live one carries "10.0.2.9 athenadria.local athenadria", a QEMU NAT
    address from when this was a virtual machine. Copying it would hard-code
    an address that is wrong on every real machine, and resolving the system's
    own name to an unreachable host makes anything that looks itself up hang
    until it times out.
    """
    return (
        "# Begin /etc/hosts\n"
        "#\n"
        "# Written by athenadria-install. Loopback only: the hostname\n"
        "# resolves locally, and anything else comes from the network.\n"
        "\n"
        f"127.0.0.1   localhost\n"
        f"127.0.1.1   {hostname}.localdomain {hostname}\n"
        "::1         localhost ip6-localhost ip6-loopback\n"
        "ff02::1     ip6-allnodes\n"
        "ff02::2     ip6-allrouters\n"
        "\n"
        "# End /etc/hosts\n"
    )


def vconsole_conf(keymap="us", font="lat0-16"):
    return f"KEYMAP={keymap}\nFONT={font}\n"


def locale_conf(locale="en_US.UTF-8"):
    return f"LANG={locale}\n"


def adjtime_file():
    """A fresh /etc/adjtime: no drift measured yet, hardware clock in UTC.

    The live file carries this machine's measured RTC drift, which is a
    property of one piece of hardware. The third line is what matters and is
    not a measurement: UTC, so the clock is not reinterpreted as local time.
    """
    return "0.0 0 0.0\n0\nUTC\n"


def shadow_file(passwd_text):
    """A locked /etc/shadow for every account in `passwd_text`.

    "!" in the hash field means no password can match, which is not the same
    as "" - an empty field means no password is NEEDED, and would let anyone
    log in as root. The difference is one character and the whole security of
    the installed system, so it has a test.
    """
    lines = ["# Written by athenadria-install. Every account is locked;",
             "# the installer sets root and the user's passwords after this.",
             ""]
    for line in passwd_text.splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        name = line.split(":", 1)[0]
        # name:!:lastchange:min:max:warn:inactive:expire:reserved
        lines.append(f"{name}:!:20000:0:99999:7:::")
    return "\n".join(lines) + "\n"


def gshadow_file(group_text):
    """A locked /etc/gshadow for every group in `group_text`."""
    lines = []
    for line in group_text.splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        parts = line.split(":")
        name = parts[0]
        members = parts[3] if len(parts) > 3 else ""
        lines.append(f"{name}:!::{members}")
    return "\n".join(lines) + "\n"


def install_conf(luks_uuid, root_uuid, esp_uuid, swap_uuid, vg, luks_name,
                 timezone, keymap):
    """What stages 4 and 5 need to know, written where they can read it.

    Stage 4 builds a bootloader entry from the same UUIDs stage 3 wrote into
    fstab. Recomputing them there would mean running blkid twice and hoping
    both runs saw the same disk; reading them from one file means a mismatch
    is impossible rather than unlikely.
    """
    cmdline = D.kernel_cmdline(luks_uuid, root_uuid, vg=vg)
    return (
        "# Written by athenadria-install, stage 3. Read by stages 4 and 5.\n"
        f"luks_uuid={luks_uuid}\n"
        f"root_uuid={root_uuid}\n"
        f"esp_uuid={esp_uuid}\n"
        f"swap_uuid={swap_uuid or ''}\n"
        f"vg={vg}\n"
        f"luks_name={luks_name}\n"
        f"timezone={timezone}\n"
        f"keymap={keymap}\n"
        f"cmdline={cmdline}\n"
    )


# ----------------------------------------------------------------- the plan --

def etc_actions(luks_uuid, root_uuid, esp_uuid, swap_uuid=None,
                vg=D.VG_NAME, luks_name=D.LUKS_NAME, timezone="UTC",
                keymap="us", locale="en_US.UTF-8", hostname=HOSTNAME,
                source_root="/"):
    """Everything stage 3 writes under /etc. Pure: builds a list, writes none."""
    src = (lambda p: p) if source_root == "/" else \
        (lambda p: os.path.join(source_root, p.lstrip("/")))

    try:
        with open(src("/etc/passwd"), encoding="utf-8") as fh:
            passwd_text = fh.read()
        with open(src("/etc/group"), encoding="utf-8") as fh:
            group_text = fh.read()
    except OSError as exc:
        raise SystemError_(f"cannot read the source accounts: {exc}") from exc

    if f"\n{USERNAME}:" not in "\n" + passwd_text:
        raise SystemError_(f"{USERNAME} is not in {src('/etc/passwd')}; the "
                           f"target would have no user account")

    out = [
        Action("write", "/etc/fstab",
               D.fstab(root_uuid, esp_uuid, swap_uuid), mode=0o644,
               why="how the target finds its own filesystems on every boot"),
        Action("write", "/etc/crypttab",
               D.crypttab(luks_uuid, luks_name), mode=0o644,
               why="how the initramfs knows which container to unlock"),
        Action("write", "/etc/hostname", hostname_file(hostname), mode=0o644,
               why="the system's name"),
        Action("write", "/etc/hosts", hosts_file(hostname), mode=0o644,
               why="loopback resolution; the live file hard-codes a QEMU address"),
        Action("write", "/etc/vconsole.conf", vconsole_conf(keymap), mode=0o644,
               why="the keyboard layout chosen in the installer"),
        Action("write", "/etc/locale.conf", locale_conf(locale), mode=0o644,
               why="the system locale"),
        Action("write", "/etc/adjtime", adjtime_file(), mode=0o644,
               why="hardware clock in UTC, with no drift inherited"),
        Action("symlink", "/etc/localtime",
               content=f"../usr/share/zoneinfo/{timezone}",
               why="the timezone chosen in the installer"),
        # A plain file: NetworkManager writes each network's name servers into
        # it (there is no systemd-resolved to link to any more).
        Action("write", "/etc/resolv.conf",
               "# NetworkManager writes the name servers here\n", mode=0o644,
               why="NetworkManager fills it in when a network is joined"),
        # A new one, made here. Copying this machine's would give every
        # install the same identity (a fingerprint, and D-Bus keys on it);
        # leaving it empty only worked while systemd filled it in on the
        # first boot, and nothing does that now.
        Action("write", "/etc/machine-id", new_machine_id(), mode=0o444,
               why="this install's own identity (D-Bus needs one)"),
        # LVM's settings for a system with no udev: owned by the lvm2
        # package but changed here, so the sweep (unowned files only) would
        # leave the target with LVM waiting for a udev that never comes.
    ]
    if os.path.exists(src("/etc/lvm/lvmlocal.conf")):
        out.append(Action("copy", "/etc/lvm/lvmlocal.conf",
                          source=src("/etc/lvm/lvmlocal.conf"), mode=0o644,
                          why="LVM makes its own device nodes: there is no udev"))
    for path in COPY_ETC:
        out.append(Action("copy", path, source=src(path), mode=0o644,
                          why="needed by the target, holds no machine identity"))
    out += [
        Action("write", "/etc/shadow", shadow_file(passwd_text), mode=0o600,
               secret=True,
               why="every account locked; stage 5 sets the two real passwords"),
        Action("write", "/etc/gshadow", gshadow_file(group_text), mode=0o600,
               secret=True, why="group passwords, all locked"),
        Action("write", "/etc/athenadria/install.conf",
               install_conf(luks_uuid, root_uuid, esp_uuid, swap_uuid, vg,
                            luks_name, timezone, keymap),
               mode=0o644,
               why="the UUIDs stages 4 and 5 must agree with"),
    ]
    return out


def new_machine_id():
    """A machine id: 32 random hexadecimal digits and a newline."""
    import uuid
    return uuid.uuid4().hex + "\n"


def etc_sweep(source_root="/", handled=(), never=ETC_NEVER,
              gpu_vendors=None):
    """Every unowned file under /etc that the explicit actions do not cover.

    Returns (actions, excluded). Asks the database what it owns, so a file a
    package installs is never copied over itself.

    gpu_vendors is the list of GPU vendors the target is being built for, as
    athenadria-drivers names them. Given one that does not include "nvidia",
    the NVIDIA files are left behind - see ETC_NVIDIA for why that matters.
    None means the target's hardware is not known, and then everything
    travels: shipping a redundant config is recoverable, and silently
    dropping the file that makes Vulkan work on an NVIDIA box is not.
    """
    skip_nvidia = gpu_vendors is not None and \
        "nvidia" not in {v.strip().lower() for v in gpu_vendors}
    database = mdb.Database(source_root)
    owned = set()
    for name in database.names():
        entry = database.get(name)
        if entry is not None:
            owned.update(entry.paths())

    base = os.path.join(source_root, "etc") if source_root != "/" else "/etc"
    handled = set(handled)
    actions, excluded = [], []
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames[:] = [d for d in dirnames if d != "__pycache__"]
        names = filenames + [d for d in dirnames
                             if os.path.islink(os.path.join(dirpath, d))]
        for name in names:
            full = os.path.join(dirpath, name)
            shown = "/" + os.path.relpath(full, source_root) \
                if source_root != "/" else full
            if shown in owned or shown in handled:
                continue
            if never.search(shown):
                excluded.append((shown, "machine identity, runtime state or "
                                        "regenerated"))
                continue
            if skip_nvidia and ETC_NVIDIA.search(shown):
                excluded.append((shown, "NVIDIA-specific, and this target "
                                        "has no NVIDIA GPU"))
                continue
            actions.append(Action("copy", shown, source=full, mode=None,
                                  why="unowned /etc file, swept"))
    actions.sort(key=lambda a: a.path)
    return actions, excluded


def post_install_commands(target=TARGET):
    """What must run in the target because stage 3 deliberately left it out.

    Each line here is the other half of an exclusion: a file not copied has
    to be created, or the thing that needed it is broken. SSH host keys are
    the clearest - excluding them is right, and without `ssh-keygen -A` the
    target's sshd will not start at all.
    """
    return [
        # 8 host key files were excluded. Without new ones, sshd refuses to
        # start; with copied ones, every install shares an identity.
        ["chroot", target, "ssh-keygen", "-A"],
        # (hwdb.bin used to be rebuilt here with systemd-hwdb; it is copied
        # now, by the sweep - there is nothing to rebuild it with.)
    ]


def skeleton_sources(source_home, names=HOME_SKELETON):
    """Which allowlisted paths actually exist in `source_home`."""
    present, absent = [], []
    for rel in names:
        full = os.path.join(source_home, rel)
        (present if os.path.exists(full) else absent).append(rel)
    return present, absent


def audit_skeleton(source_home, names=HOME_SKELETON, exclude=SKELETON_EXCLUDE):
    """Files in the skeleton that look like secrets. Empty is the only pass.

    Reads every file that would be copied. A hit means the allowlist is
    wrong, so the caller refuses rather than filtering - quietly dropping it
    would leave the next one to be found by whoever receives the image.
    """
    suspect = []
    present, _ = skeleton_sources(source_home, names)
    for rel in present:
        full = os.path.join(source_home, rel)
        paths = [full]
        if os.path.isdir(full):
            paths = [os.path.join(dp, f)
                     for dp, _dn, fn in os.walk(full) for f in fn]
        for path in paths:
            shown = os.path.relpath(path, source_home)
            if exclude.search(path):
                continue
            if SECRET_NAMES.search(path):
                suspect.append((shown, "the name is one secrets use"))
                continue
            try:
                if os.path.getsize(path) > 4 * 1024 * 1024:
                    continue          # not a config file; not scanned
                with open(path, "rb") as fh:
                    blob = fh.read()
            except OSError:
                continue
            m = SECRET_CONTENT.search(blob)
            if m:
                suspect.append((shown, f"content matches {m.group(0)[:24]!r}"))
    return suspect


def home_actions(source_home, target_home=None, names=HOME_SKELETON):
    """Copy the allowlisted desktop config into the target user's home."""
    target_home = target_home or f"/home/{USERNAME}"
    present, _ = skeleton_sources(source_home, names)
    out = []
    for rel in present:
        full = os.path.join(source_home, rel)
        kind = "tree" if os.path.isdir(full) else "copy"
        out.append(Action(kind, os.path.join(target_home, rel), source=full,
                          why="the desktop configuration no package owns"))
    out.append(Action("chown", target_home, owner=(USER_UID, USER_GID),
                      why=f"create the home if the skeleton did not, and give "
                          f"it uid {USER_UID}, which the package files use"))
    return out


def nvidia_userspace_plan(target=TARGET, gpu_vendors=None,
                          pattern=NVIDIA_USERSPACE, package="athenadria-base"):
    """The NVIDIA driver files to take back out of `target`, and what blocks it.

    Returns (paths, blockers). `paths` is every file and symlink `package`
    owns in the target whose name the pattern matches; directories are left
    alone for the reason in NVIDIA_USERSPACE. `blockers` is a list of
    (consumer, path, soname) for anything in the target that still has a
    DT_NEEDED on a soname those files provide.

    Both are empty when gpu_vendors says the target IS getting NVIDIA, or is
    None - unknown hardware means everything travels, the same rule etc_sweep
    follows, because shipping a redundant driver is recoverable and removing
    the one the machine needs is a black screen.

    The linkage check is done HERE, against the target, rather than trusted
    from when this was written: the state that matters is the state when it
    runs. A non-empty `blockers` means the pattern has grown to cover
    something another package links, and the caller must refuse rather than
    prune - that is not a hypothetical, it is how /usr/lib/libcusolverMg.so
    needing libnvJitLink.so.13 was found.
    """
    if gpu_vendors is None or \
            "nvidia" in {v.strip().lower() for v in gpu_vendors}:
        return [], []

    database = mdb.Database(target)
    entry = database.get(package)
    if entry is None:
        return [], []

    kinds = {path: kind for kind, _digest, path in entry.records}
    doomed = sorted(p for p in entry.paths()
                    if pattern.search(p) and kinds.get(p) != "d")
    if not doomed:
        return [], []

    doomed_set = set(doomed)
    sonames = set()
    for rel in doomed:
        full = os.path.join(target, rel.lstrip("/"))
        if not os.path.isfile(full) or os.path.islink(full):
            continue
        try:
            info = elf.read(full)
        except Exception:                                   # noqa: BLE001
            continue
        if info and getattr(info, "soname", None):
            sonames.add(info.soname)

    blockers = []
    for name in database.names():
        other = database.get(name)
        if other is None:
            continue
        for _digest, rel in other.files():
            if rel in doomed_set:
                continue
            full = os.path.join(target, rel.lstrip("/"))
            if not os.path.isfile(full):
                continue
            try:
                info = elf.read(full)
            except Exception:                               # noqa: BLE001
                continue
            if not info:
                continue
            for need in getattr(info, "needed", ()) or ():
                if need in sonames:
                    blockers.append((name, rel, need))
    return doomed, blockers


def prune_nvidia_userspace(target=TARGET, gpu_vendors=None, dry_run=True,
                           say=None, package="athenadria-base"):
    """Delete the NVIDIA driver files from `target` and forget them.

    Both halves or neither. Deleting the files alone would leave 195 records
    pointing at nothing, and `minerva verify` would call the fresh install
    damaged for the rest of its life; forgetting the records alone would
    leave the files unowned, and etc_sweep's sibling problem - an unowned
    file nothing can account for - is exactly what this is meant to avoid.

    The record is rewritten through db.record, which is the same call an
    install goes through, rather than by editing the files list by hand.
    """
    say = say or (lambda *_a: None)
    paths, blockers = nvidia_userspace_plan(target, gpu_vendors,
                                            package=package)
    if blockers:
        shown = "\n".join(f"    {n}: {p} needs {s}" for n, p, s in blockers[:10])
        raise SystemError_(
            f"refusing to remove the NVIDIA driver: {len(blockers)} "
            f"recorded linkage(s) would break\n{shown}")
    if not paths:
        return 0

    if dry_run:
        say(f"  would remove {len(paths)} NVIDIA driver file(s) from "
            f"{package} and forget them")
        return 0

    removed = 0
    for rel in paths:
        full = os.path.join(target, rel.lstrip("/"))
        try:
            os.unlink(full)
            removed += 1
        except FileNotFoundError:
            removed += 1          # already gone; the record still must go
        except OSError as exc:
            raise SystemError_(f"cannot remove {full}: {exc}") from exc

    database = mdb.Database(target)
    entry = database.get(package)
    gone = set(paths)
    kept = [r for r in entry.records if r[2] not in gone]
    database.record(package, entry.meta, kept, entry.recipe)
    say(f"  removed {removed} NVIDIA driver file(s); {package} now records "
        f"{len(kept)} paths, was {len(entry.records)}")
    return removed


def plan(luks_uuid, root_uuid, esp_uuid, swap_uuid=None, source_root="/",
         source_home=None, gpu_vendors=None, **kw):
    """Every action stage 3 would take, and what it refused to copy.

    Returns (actions, excluded). Reads only; writes nothing.
    """
    source_home = source_home or os.path.join(source_root, "home", USERNAME)
    actions = etc_actions(luks_uuid, root_uuid, esp_uuid, swap_uuid,
                          source_root=source_root, **kw)
    # The sweep must not re-copy anything the explicit actions already write,
    # or a generated /etc/fstab would be overwritten by the source's own.
    handled = {a.path for a in actions}
    swept, excluded = etc_sweep(source_root, handled,
                                gpu_vendors=gpu_vendors)
    actions += swept
    actions += home_actions(source_home)
    return actions, excluded


# -------------------------------------------------------------- the writer --

def check_target(target=TARGET):
    """Refuse a target stage 2 has not finished with."""
    if not os.path.isdir(target):
        raise SystemError_(f"{target} does not exist; run the disk stage first")
    if not os.path.ismount(target):
        raise SystemError_(f"{target} is not a mount point")
    db_dir = os.path.join(target, "var/lib/minerva/db")
    if not os.path.isdir(db_dir) or not os.listdir(db_dir):
        raise SystemError_(f"{target} has no installed packages; run stage 2 "
                           f"(athenadria-packages --apply) first")
    if not os.path.isdir(os.path.join(target, "usr/bin")):
        raise SystemError_(f"{target}/usr/bin is missing; stage 2 did not "
                           f"finish")
    return True


def apply(actions, target=TARGET, dry_run=True, say=None,
          exclude=SKELETON_EXCLUDE):
    """Carry out `actions` against `target`. Returns how many ran.

    dry_run defaults to True, for the same reason the disk stage's executor
    does: a caller that forgets gets the harmless behaviour.

    Idempotent: every action can be applied again over its own result, so a
    run that failed halfway can simply be repeated.
    """
    say = say or (lambda *_a: None)
    done = 0
    for i, a in enumerate(actions, 1):
        say(f"  [{i}/{len(actions)}] {a}")
        if a.why:
            say(f"      {a.why}")
        if dry_run:
            continue
        dest = os.path.join(target, a.path.lstrip("/"))
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        if a.kind in ("write", "copy"):
            # Unlink first, so a second run works. /etc/machine-id is written
            # 0444, which is correct - and made a re-run die with
            # PermissionError on a path that explains nothing. A stage that
            # cannot be retried after a partial failure is a stage that turns
            # one problem into two.
            if os.path.lexists(dest):
                os.unlink(dest)
        if a.kind == "write":
            with open(dest, "w", encoding="utf-8") as fh:
                fh.write(a.content)
            if a.mode is not None:
                os.chmod(dest, a.mode)
        elif a.kind == "copy":
            if os.path.islink(a.source):
                os.symlink(os.readlink(a.source), dest)
            else:
                shutil.copy2(a.source, dest)
                # mode=None means keep what the source has. /etc/sudoers is
                # 0440 and /etc/opt files are 0600; forcing 0644 on a sweep
                # would quietly widen permissions across 186 files.
                if a.mode is not None:
                    os.chmod(dest, a.mode)
        elif a.kind == "tree":
            def ignore(dirpath, names):
                return [n for n in names
                        if exclude.search(os.path.join(dirpath, n))]
            if os.path.exists(dest):
                shutil.rmtree(dest)
            shutil.copytree(a.source, dest, symlinks=True, ignore=ignore)
        elif a.kind == "symlink":
            if os.path.lexists(dest):
                os.unlink(dest)
            os.symlink(a.content, dest)
        elif a.kind == "chown":
            uid, gid = a.owner
            # The home directory itself must exist even when the skeleton is
            # empty: an account whose home is missing cannot log in to a
            # desktop, and makedirs above only created its parent.
            os.makedirs(dest, exist_ok=True)
            for dirpath, dirnames, filenames in os.walk(dest):
                for n in dirnames + filenames:
                    p = os.path.join(dirpath, n)
                    if not os.path.islink(p):
                        os.chown(p, uid, gid)
            os.chown(dest, uid, gid)
        else:
            raise SystemError_(f"unknown action kind: {a.kind}")
        done += 1
    return done
