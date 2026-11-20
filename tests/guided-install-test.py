#!/usr/bin/env python3
"""The guided installer, used as a person would, into a disk image.

    tests/guided-install-test.py IMAGE

A pseudo-terminal plays the person at the keyboard: the disk (the image,
offered only because ATHENADRIA_INSTALL_TEST=1), its name typed to choose
it, the three passwords (twice each), i, ERASE - then it waits for the six
stages. Everything the installer shows goes to guided-install.log beside
the image. The passwords are test ones, for that image only.
"""
import os, pty, re, select, subprocess, sys, time

img = os.path.realpath(sys.argv[1])
here = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
log = open(os.path.join(os.path.dirname(img), "guided-install.log"), "w")
loop = subprocess.run(["losetup", "-fP", "--show", img], capture_output=True,
                      text=True, check=True).stdout.strip()
env = dict(os.environ, ATHENADRIA_INSTALL_TEST="1", NO_COLOR="1", TERM="linux")
pid, fd = pty.fork()
if pid == 0:
    os.execve(sys.executable, [sys.executable, os.path.join(here, "bin", "athenadria-install")], env)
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
subprocess.run(["losetup", "-d", loop])
sys.exit(0 if "Athenadria is installed on" in seen else 1)
