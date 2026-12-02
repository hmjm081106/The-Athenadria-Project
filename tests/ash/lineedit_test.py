#!/usr/bin/env python3
"""Tests for ash's own line editor (lineedit.c), driven like a person would.

Each test starts ash in a pseudo-terminal, types keys, and checks two
things: what the command that ran received (via printf '[%s]'), and what is
on the SCREEN, through a small built-in terminal emulator that understands
exactly the sequences the editor sends (cursor moves, clears, line wrap) and
answers the editor's cursor-position query the way a real terminal does.

    tests/ash/lineedit_test.py --ash /usr/local/bin/ash
    tests/ash/lineedit_test.py --ash ./ash -v       # show each screen

Exit status 0 when every test passes.

Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
Originally created by The Athenadria Project.
"""
import argparse
import codecs
import fcntl
import os
import pty
import select
import shutil
import signal
import struct
import sys
import tempfile
import termios
import time

ESC = "\x1b"


class Term:
    """Just enough of a VT100 to see what the editor draws."""

    def __init__(self, rows, cols):
        self.rows, self.cols = rows, cols
        self.grid = [[" "] * cols for _ in range(rows)]
        self.r = self.c = 0
        self.wrap = False           # past the last column, wrap on next char
        self.dec = codecs.getincrementaldecoder("utf-8")("replace")
        self.esc = None             # escape sequence being collected
        self.replies = []

    def _lf(self):
        self.r += 1
        if self.r >= self.rows:
            self.grid.pop(0)
            self.grid.append([" "] * self.cols)
            self.r = self.rows - 1

    def _csi(self, params, final):
        nums = [int(x) if x.isdigit() else 0 for x in params.split(";")] if params else []
        n = nums[0] if nums and nums[0] > 0 else 1
        self.wrap = False
        if final == "A":
            self.r = max(0, self.r - n)
        elif final == "B":
            self.r = min(self.rows - 1, self.r + n)
        elif final == "C":
            self.c = min(self.cols - 1, self.c + n)
        elif final == "D":
            self.c = max(0, self.c - n)
        elif final == "K":
            if not params or params == "0":
                for i in range(self.c, self.cols):
                    self.grid[self.r][i] = " "
        elif final == "H":
            self.r = (nums[0] - 1) if nums and nums[0] else 0
            self.c = (nums[1] - 1) if len(nums) > 1 and nums[1] else 0
        elif final == "J":
            if params == "2":
                self.grid = [[" "] * self.cols for _ in range(self.rows)]
        elif final == "n" and params == "6":
            self.replies.append(f"{ESC}[{self.r + 1};{self.c + 1}R".encode())

    def feed(self, data):
        for ch in self.dec.decode(data):
            if self.esc is not None:
                self.esc += ch
                if len(self.esc) == 1 and ch != "[":
                    self.esc = None         # ESC + one char: nothing we use
                elif len(self.esc) > 1 and "\x40" <= ch <= "\x7e":
                    self._csi(self.esc[1:-1], ch)
                    self.esc = None
                continue
            if ch == ESC:
                self.esc = ""
            elif ch == "\r":
                self.c, self.wrap = 0, False
            elif ch == "\n":
                self._lf()
                self.wrap = False
            elif ch == "\x07":
                pass
            elif ch >= " ":
                if self.wrap:
                    self.c, self.wrap = 0, False
                    self._lf()
                self.grid[self.r][self.c] = ch
                if self.c == self.cols - 1:
                    self.wrap = True
                else:
                    self.c += 1

    def lines(self):
        return ["".join(row).rstrip() for row in self.grid]

    def text(self):
        return "\n".join(self.lines()).rstrip("\n")


class Session:
    def __init__(self, ash, home, rows=24, cols=80):
        self.term = Term(rows, cols)
        pid, fd = pty.fork()
        if pid == 0:
            fcntl.ioctl(0, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
            os.chdir(home)
            os.execve(ash, [ash], {"HOME": home, "USER": "u", "TERM": "xterm",
                                   "PATH": "/usr/local/bin:/usr/bin:/bin", "LC_ALL": "C.UTF-8"})
        self.pid, self.fd = pid, fd
        self.pump(0.6)

    def pump(self, t=0.35):
        end = time.time() + t
        while time.time() < end:
            r, _, _ = select.select([self.fd], [], [], 0.03)
            if r:
                try:
                    data = os.read(self.fd, 65536)
                except OSError:
                    return
                if not data:
                    return
                self.term.feed(data)
                for rep in self.term.replies:
                    os.write(self.fd, rep)
                self.term.replies.clear()

    def keys(self, data, t=0.35):
        if isinstance(data, str):
            data = data.encode()
        os.write(self.fd, data)
        self.pump(t)

    def alive(self):
        w, _ = os.waitpid(self.pid, os.WNOHANG)
        return w == 0

    def finish(self):
        """End the session; returns its exit status (or 'killed')."""
        end = time.time() + 2
        while time.time() < end:
            w, st = os.waitpid(self.pid, os.WNOHANG)
            if w:
                os.close(self.fd)
                return os.waitstatus_to_exitcode(st)
            self.pump(0.05)
        os.kill(self.pid, signal.SIGKILL)
        os.waitpid(self.pid, 0)
        os.close(self.fd)
        return "killed"


LEFT, RIGHT, UP, DOWN = ESC + "[D", ESC + "[C", ESC + "[A", ESC + "[B"
HOME_K, END_K, DEL = ESC + "[H", ESC + "[F", ESC + "[3~"
PGUP = ESC + "[5~"
CTRL_LEFT, CTRL_RIGHT = ESC + "[1;5D", ESC + "[1;5C"
ALT_B, ALT_F = ESC + "b", ESC + "f"
C = {ch: chr(ord(ch) - 96) for ch in "abcdefghklnpruwy"}   # Ctrl-letter
TAB, ENTER, BS = "\t", "\r", "\x7f"

PROMPT = "u@" + os.uname().nodename + ":~$ "


def printed(term):
    """Every [..] the commands printed, in order. Output wider than the
    screen wraps, so a [ row is joined with the rows after it up to its ]."""
    out = []
    lines = term.lines()
    i = 0
    while i < len(lines):
        s = lines[i]
        if s.startswith("[") and PROMPT.rstrip() not in s:
            j = i
            while not s.endswith("]") and j + 1 < len(lines):
                j += 1
                s += lines[j]
            if s.endswith("]"):
                out.append(s[1:-1])
            i = j
        i += 1
    return out


TESTS = []


def test(fn):
    TESTS.append(fn)
    return fn


@test
def typing_and_enter(ash, home):
    s = Session(ash, home)
    s.keys("printf '[%s]\\n' hello" + ENTER)
    ok = printed(s.term) == ["hello"] and (PROMPT + "printf '[%s]\\n' hello") in s.term.lines()
    s.finish()
    return ok, s.term


@test
def cursor_editing(ash, home):
    s = Session(ash, home)
    # type with a typo, go back and fix it in the middle
    s.keys("printf '[%s]\\n' wrld" + LEFT * 3 + "o" + ENTER)
    # Home/End and Ctrl-A/E
    s.keys("rintf '[%s]\\n' x" + HOME_K + "p" + END_K + "y" + ENTER)
    s.keys("rintf '[%s]\\n' a" + C["a"] + "p" + C["e"] + "b" + ENTER)
    # Backspace and Delete
    s.keys("printf '[%s]\\n' abXc" + LEFT + BS + ENTER)
    s.keys("printf '[%s]\\n' abXc" + LEFT * 2 + DEL + ENTER)
    # Ctrl-D on a non-empty line deletes under the cursor
    s.keys("printf '[%s]\\n' qZr" + LEFT * 2 + C["d"] + ENTER)
    got = printed(s.term)
    s.finish()
    return got == ["world", "xy", "ab", "abc", "abc", "qr"], s.term


@test
def words_and_kill_yank(ash, home):
    s = Session(ash, home)
    s.keys("printf '[%s]\\n' one two three" + CTRL_LEFT + C["k"] + "3" + ENTER)  # cut "three"
    s.keys("printf '[%s]\\n' one two" + ALT_B + ALT_B + ALT_F + C["k"] + C["y"] + C["y"] + ENTER)
    s.keys("junk words" + C["u"] + "printf '[%s]\\n' kept" + ENTER)
    s.keys("printf '[%s]\\n' a bad" + C["w"] + "good" + ENTER)
    s.keys("printf '[%s]\\n' x" + CTRL_LEFT + CTRL_RIGHT + "y" + ENTER)
    got = printed(s.term)
    s.finish()
    # line 2: Alt-B twice -> start of "one", Alt-F -> end of "one", Ctrl-K
    # cuts " two", Ctrl-Y twice pastes it back twice: "one two two"
    want = ["one", "two", "3", "one", "two", "two", "kept", "a", "good", "xy"]
    return got == want, s.term


@test
def history_and_persistence(ash, home):
    s = Session(ash, home)
    s.keys("printf '[%s]\\n' first" + ENTER)
    s.keys("printf '[%s]\\n' second" + ENTER)
    s.keys("printf '[%s]\\n' draft" + UP + UP + ENTER)          # runs "first"
    s.keys("printf '[%s]\\n' draft2" + UP + DOWN + ENTER)       # draft comes back
    s.keys(PGUP + ENTER)                                        # oldest = "first"
    got1 = printed(s.term)
    s.keys(C["d"])
    rc = s.finish()
    t = Session(ash, home)                                      # a new login
    t.keys(UP + ENTER)
    got2 = printed(t.term)
    t.finish()
    hist = open(os.path.join(home, ".ash_history")).read().splitlines()
    ok = (got1 == ["first", "second", "first", "draft2", "first"]
          and got2 == ["first"] and rc == 0
          and hist[-1] == "printf '[%s]\\n' first")
    return ok, t.term


@test
def reverse_search(ash, home):
    s = Session(ash, home)
    for w in ("alpha", "beta", "alpine"):
        s.keys(f"printf '[%s]\\n' {w}" + ENTER)
    s.keys(C["r"] + "alp" + ENTER)                  # newest match: alpine
    s.keys(C["r"] + "alp" + C["r"] + ENTER)         # one older: alpha
    s.keys(C["r"] + "bet")
    shown = "(reverse-i-search)`bet': printf '[%s]\\n' beta" in s.term.lines()
    s.keys(C["g"])                                  # cancel
    s.keys("printf '[%s]\\n' after-cancel" + ENTER)
    s.keys(C["r"] + "zzz")
    failed = any(ln.startswith("(failed reverse-i-search)`zzz'") for ln in s.term.lines())
    s.keys(C["g"] + C["u"] + C["r"] + "beta" + END_K + " more" + ENTER)  # edit the found line
    got = printed(s.term)
    s.finish()
    ok = shown and failed and got == ["alpha", "beta", "alpine", "alpine", "alpha",
                                      "after-cancel", "beta", "more"]
    return ok, s.term


@test
def tab_completion(ash, home):
    d = os.path.join(home, "c")
    os.makedirs(os.path.join(d, "subdir"))
    for f in ("alpha.txt", "alpine.txt", "My File.txt", ".hidden"):
        open(os.path.join(d, f), "w").write(f + "\n")
    s = Session(ash, home)
    s.keys("cd c" + ENTER)
    s.keys("printf '[%s]\\n' al" + TAB)
    partial = s.term.lines()[s.term.r].endswith("printf '[%s]\\n' alp")
    s.keys(TAB, 0.5)                                    # second Tab: list
    listed = any("alpha.txt" in ln and "alpine.txt" in ln for ln in s.term.lines())
    s.keys("ha" + TAB + ENTER)                          # alpha.txt + space
    s.keys("cat My" + TAB + ENTER)                      # My\ File.txt
    s.keys("printf '[%s]\\n' sub" + TAB + ENTER)        # subdir/
    s.keys("printf '[%s]\\n' .hi" + TAB + ENTER)        # hidden only if asked
    s.keys("printf '[%s]\\n' zz" + TAB + ENTER)         # no match: unchanged
    got = printed(s.term)
    catted = "My File.txt" in s.term.lines()
    s.finish()
    ok = partial and listed and catted and got == ["alpha.txt", "subdir/", ".hidden", "zz"]
    return ok, s.term


@test
def long_lines_wrap(ash, home):
    s = Session(ash, home, rows=24, cols=40)
    word = "".join(chr(ord("a") + i % 26) for i in range(70))
    s.keys("printf '[%s]\\n' " + word)
    line = PROMPT + "printf '[%s]\\n' " + word
    rows_shown = [line[i:i + 40] for i in range(0, len(line), 40)]
    lines = s.term.lines()
    start = lines.index(rows_shown[0]) if rows_shown[0] in lines else -1
    drawn = start >= 0 and lines[start:start + len(rows_shown)] == rows_shown
    # move back across the row boundary and insert there
    s.keys(LEFT * 30 + "XY" + ENTER)
    want = word[:40] + "XY" + word[40:]
    got = printed(s.term)
    s.finish()
    return drawn and got == [want], s.term


@test
def exact_width_edge(ash, home):
    s = Session(ash, home, rows=24, cols=40)
    fill = 40 - len(PROMPT) - len("printf '[%s]\\n' ")
    word = "x" * fill
    s.keys("printf '[%s]\\n' " + word)              # ends exactly at column 40
    edge_ok = s.term.c == 0 and s.term.lines()[s.term.r] == ""
    s.keys("Z" + BS + BS + "y" + ENTER)
    got = printed(s.term)
    s.finish()
    return edge_ok and got == ["x" * (fill - 1) + "y"], s.term


@test
def utf8(ash, home):
    s = Session(ash, home)
    s.keys("printf '[%s]\\n' héllo wörld" + BS + "D" + ENTER)
    s.keys("printf '[%s]\\n' añb" + LEFT + BS + "n" + ENTER)
    s.keys("printf '[%s]\\n' ünï" + CTRL_LEFT + DEL + "u" + ENTER)
    got = printed(s.term)
    s.finish()
    return got == ["héllo", "wörlD", "anb", "unï"], s.term


@test
def signal_keys_at_prompt(ash, home):
    s = Session(ash, home)
    s.keys("printf '[%s]\\n' never" + C["c"])               # Ctrl-C abandons
    abandoned = any(ln.endswith("never^C") for ln in s.term.lines())
    s.keys("\x1c\x1a\x13")                                   # Ctrl-\ Ctrl-Z Ctrl-S
    s.keys(ESC, 0.3)                                         # a lone ESC
    s.keys("printf '[%s]\\n' still-here" + ENTER)
    got = printed(s.term)
    alive = s.alive()
    s.keys("false" + ENTER)
    s.keys(C["d"])                                           # Ctrl-D: exit 1
    rc = s.finish()
    return abandoned and alive and got == ["still-here"] and rc == 1, s.term


@test
def ctrl_c_during_a_command(ash, home):
    s = Session(ash, home)
    # control: left alone, the second command runs
    s.keys("sleep 0.3; printf '[%s]\\n' ran" + ENTER, 1.0)
    # interrupted: Ctrl-C stops sleep AND abandons the rest of the line
    s.keys("sleep 3; printf '[%s]\\n' never" + ENTER, 0.6)
    s.keys(C["c"], 1.0)
    s.keys("printf '[%s]\\n' next" + ENTER)
    got = printed(s.term)
    alive = s.alive()
    s.finish()
    return got == ["ran", "next"] and alive, s.term


@test
def paste_several_lines(ash, home):
    s = Session(ash, home)
    s.keys("printf '[%s]\\n' p1\rprintf '[%s]\\n' p2\rprintf '[%s]\\n' p3\r", 1.0)
    got = printed(s.term)
    s.finish()
    return got == ["p1", "p2", "p3"], s.term


@test
def terminal_restored_for_commands(ash, home):
    s = Session(ash, home)
    s.keys("stty -a" + ENTER, 0.6)
    text = " ".join(s.term.lines())
    s.finish()
    ok = all(f" {f} " in f" {text} " for f in ("icanon", "echo", "isig", "icrnl", "ixon"))
    return ok, s.term


@test
def output_without_newline(ash, home):
    s = Session(ash, home)
    s.keys("printf abc" + ENTER)
    lines = s.term.lines()
    s.finish()
    # "abc" keeps its own row; the prompt starts on the next one
    return "abc" in lines and lines[s.term.r].startswith(PROMPT.rstrip()), s.term


@test
def clear_screen(ash, home):
    s = Session(ash, home)
    s.keys("printf '[%s]\\n' before" + ENTER)
    s.keys("par" + C["l"])
    lines = s.term.lines()
    s.finish()
    return lines[0] == PROMPT + "par" and "[before]" not in lines, s.term


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--ash", default="/usr/local/bin/ash")
    ap.add_argument("-v", "--verbose", action="store_true")
    a = ap.parse_args()
    ash = os.path.abspath(a.ash) if os.sep in a.ash else shutil.which(a.ash)
    failed = 0
    for fn in TESTS:
        home = tempfile.mkdtemp(prefix="ash-le-")
        try:
            ok, term = fn(ash, home)
        except Exception as ex:          # a test that crashes is a failure
            ok, term = False, None
            print(f"  ERROR {fn.__name__}: {ex!r}")
        finally:
            shutil.rmtree(home, ignore_errors=True)
        print(f"  {'ok  ' if ok else 'FAIL'}  {fn.__name__}")
        if (not ok or a.verbose) and term is not None:
            for ln in term.text().splitlines():
                print("        |" + ln)
        failed += not ok
    print(f"\n  {len(TESTS) - failed}/{len(TESTS)} line-editor tests passed ({ash})")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
