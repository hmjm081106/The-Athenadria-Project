#!/usr/bin/env python3
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
"""The guided installer, used as a person would, into a disk image.

    tests/guided-install-test.py IMAGE

A pseudo-terminal plays the person at the keyboard: the disk (the image,
offered only because ATHENADRIA_INSTALL_TEST=1), its name typed to choose
it, the three passwords (twice each), i, ERASE - then it waits for the six
stages. Everything the installer shows goes to guided-install.log beside
the image. The passwords are test ones, for that image only.
"""
import atexit, os, pty, re, select, signal, subprocess, sys, time

# The installer's own names for what it opens on the target (athenadria-disk
# defaults). A finished install closes them itself; a failed one leaves them
# open - mounted, swap on, the VG active, LUKS open, the loop attached - and
# the next run cannot start. Close exactly these, never the running system's.
TARGET, VG, LUKS = "/mnt/athenadria", "athenadria_new", "athenadria_crypt"
child = None


def close_all():
    if child:
        # The menu and every stage it started share its process group (the
        # pty made it a session leader): stop them all, or a stage still
        # writing keeps the target busy.
        try:
            os.killpg(child, signal.SIGTERM)
        except ProcessLookupError:
            pass
        for _ in range(100):
            try:
                if os.waitpid(child, os.WNOHANG)[0]:
                    break
            except ChildProcessError:
                break
            time.sleep(0.1)
        try:
            os.killpg(child, signal.SIGKILL)
        except ProcessLookupError:
            pass
        time.sleep(1)
    q = dict(capture_output=True)
    mounts = [line.split()[1] for line in open("/proc/mounts")]
    for m in sorted((m for m in mounts if m == TARGET or m.startswith(TARGET + "/")),
                    reverse=True):
        if subprocess.run(["umount", m], **q).returncode:
            subprocess.run(["umount", "-l", m], **q)
    subprocess.run(["swapoff", f"/dev/{VG}/swap"], **q)
    subprocess.run(["vgchange", "-an", VG], **q)
    if os.path.exists(f"/dev/mapper/{LUKS}"):
        subprocess.run(["cryptsetup", "close", LUKS], **q)
    out = subprocess.run(["losetup", "-j", img], capture_output=True, text=True).stdout
    for line in out.splitlines():
        subprocess.run(["losetup", "-d", line.split(":")[0]], **q)


img = os.path.realpath(sys.argv[1])
here = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
log = open(os.path.join(os.path.dirname(img), "guided-install.log"), "w")
loop = subprocess.run(["losetup", "-fP", "--show", img], capture_output=True,
                      text=True, check=True).stdout.strip()
env = dict(os.environ, ATHENADRIA_INSTALL_TEST="1", NO_COLOR="1", TERM="linux")
atexit.register(close_all)
signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))   # so atexit runs
pid, fd = pty.fork()
if pid == 0:
    os.execve(sys.executable, [sys.executable, os.path.join(here, "bin", "athenadria-install")], env)
child = pid
seen = ""

def read_until(pattern, timeout):
    global seen
    end = time.time() + timeout
    while time.time() < end:
        r, _, _ = select.select([fd], [], [], 1)
        if r:
            try:
                b = os.read(fd, 65536).decode(errors="replace")
            except OSError:
                return False
            seen += b
            log.write(b); log.flush()
            if re.search(pattern, seen[-4000:]):
                return True
    return False

def send(text):
    time.sleep(0.3)
    os.write(fd, (text + "\n").encode())

def answer(pattern, text, timeout=30):
    if not read_until(pattern, timeout):
        sys.exit(f"never saw {pattern!r}")
    send(text)

answer(r"> $", "3")
read_until(r"> $", 30)
n = None
for line in seen.splitlines():
    m = re.match(r"\s+(\d+)\s+" + re.escape(loop) + r"\s", line)
    if m:
        n = m.group(1)
if n is None:
    sys.exit(f"{loop} was not offered")
send(n)
answer(r"type its name", os.path.basename(loop))
# the GPU drivers: add NVIDIA (the user-space package then goes in too)
answer(r"> $", "5")
read_until(r"> $", 30)
if re.search(r"\[x\] nvidia", seen[-1500:]) is None:
    send("3")
    read_until(r"> $", 30)
send("b")
for item, secret in (("6", "athenadriatest"), ("7", "roottest"), ("8", "usertest")):
    answer(r"> $", item)
    answer(r": $", secret)
    answer(r"\(again\): $", secret)
answer(r"> $", "i")
answer(r"Type ERASE", "ERASE")
done = read_until(r"Athenadria is installed on|failed", 4 * 3600)
read_until(r"restart the machine|\$x", 10)
print("\n".join(seen.splitlines()[-12:]))
sys.exit(0 if "Athenadria is installed on" in seen else 1)
