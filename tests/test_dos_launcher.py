#!/usr/bin/env python3
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
"""Tests for athenadria-dos's choice of which executable to run.

A DOS game folder is a heap of programs with no marking to say which one is
the game. Picking wrong is not harmless: SimCity 2000's folder put
ATISET.EXE first, a video card configuration tool, so the menu offered to
reconfigure a graphics card nobody has instead of playing the game.

    python3 tests/test_dos_launcher.py
"""

import importlib.machinery
import importlib.util
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
LAUNCHER = os.path.join(REPO, "recipes", "athenadria-dos", "src",
                        "athenadria-dos")

_loader = importlib.machinery.SourceFileLoader("athenadria_dos", LAUNCHER)
_spec = importlib.util.spec_from_loader("athenadria_dos", _loader)
dos = importlib.util.module_from_spec(_spec)
_loader.exec_module(dos)

PASS = FAIL = 0


def check(label, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok    {label}")
    else:
        FAIL += 1
        print(f"  FAIL  {label}" + (f"\n          {detail}" if detail else ""))


def folder(name, files):
    """A game folder called `name` holding `files` as {name: size}."""
    tmp = tempfile.mkdtemp(prefix="ath-dos-")
    game = os.path.join(tmp, name)
    os.makedirs(game)
    for fn, size in files.items():
        with open(os.path.join(game, fn), "wb") as f:
            f.write(b"\0" * size)
    return tmp, game


print("reducing a title to the 8.3 name it was squeezed into")
check("SimCity 2000 -> sc2000", dos.initials("SimCity 2000") == "sc2000",
      dos.initials("SimCity 2000"))
check("Duke Nukem 3D -> dn3d", dos.initials("Duke Nukem 3D") == "dn3d",
      dos.initials("Duke Nukem 3D"))
check("joining words are dropped", dos.initials("Prince of Persia") == "pp",
      dos.initials("Prince of Persia"))
check("digits are kept whole, not reduced to one",
      dos.initials("Commander Keen 4") == "ck4", dos.initials("Commander Keen 4"))
check("a single word gives a single letter", dos.initials("Doom") == "d")
check("punctuation never yields an empty initial",
      all(dos.initials(t) and " " not in dos.initials(t)
          for t in ["X-COM: UFO Defense", "Sam & Max", "Indiana Jones 3",
                    "  spaced  out  ", "Lemmings!"]))

print("\na hyphenated title is handled by the direct test, not by initials")
# initials("X-COM: UFO Defense") is "xcud", because the hyphen splits X from
# COM - but that value never matters, because "xcom" is inside
# "xcomufodefense" and the containment test fires first. What is worth
# testing is the outcome, not the intermediate.
tmp, game = folder("X-COM UFO Defense", {"XCOM.EXE": 100, "BIGTOOL.EXE": 900000})
ranked = dos.rank_executables(game, sorted(os.listdir(game)))
check("XCOM.EXE is first", ranked[0] == "XCOM.EXE", str(ranked))
shutil.rmtree(tmp)

print("\nthe case this was written for")
tmp, game = folder("SimCity 2000", {
    "SC2000.EXE": 1052000, "MUNGE.EXE": 1034760, "ATISET.EXE": 5496,
    "INSTALL.EXE": 82996, "README.COM": 1105, "VRF_DLL.EXE": 186022,
})
ranked = dos.rank_executables(game, sorted(os.listdir(game)))
check("SC2000.EXE is first, not ATISET.EXE", ranked[0] == "SC2000.EXE",
      str(ranked))
check("INSTALL and README are last",
      set(ranked[-2:]) == {"INSTALL.EXE", "README.COM"}, str(ranked))
shutil.rmtree(tmp)

print("\na name match still beats a bigger file")
# The game is TINY and a tool is huge: the name must still win, or the size
# tiebreak would have quietly become the main rule.
tmp, game = folder("Doom", {"DOOM.EXE": 1000, "HUGETOOL.EXE": 900000})
ranked = dos.rank_executables(game, sorted(os.listdir(game)))
check("DOOM.EXE wins on name despite being 900x smaller",
      ranked[0] == "DOOM.EXE", str(ranked))
shutil.rmtree(tmp)

print("\nsize decides only when no name matches")
tmp, game = folder("Some Game", {"AAA.EXE": 100, "ZZZ.EXE": 500000})
ranked = dos.rank_executables(game, sorted(os.listdir(game)))
check("the biggest is first when nothing matches the name",
      ranked[0] == "ZZZ.EXE", str(ranked))
shutil.rmtree(tmp)

print("\nsetup and friends stay at the bottom whatever their size")
tmp, game = folder("Some Game", {"SETUP.EXE": 900000, "PLAY.EXE": 100})
ranked = dos.rank_executables(game, sorted(os.listdir(game)))
check("SETUP.EXE is last even though it is the biggest",
      ranked[-1] == "SETUP.EXE", str(ranked))
shutil.rmtree(tmp)

print("\na one-letter name must not match by being inside the folder name")
# "i" is a substring of "simcity2000". Before MIN_SUBSTRING this sorted
# first, ahead of the game.
tmp, game = folder("SimCity 2000", {"I.EXE": 100, "SC2000.EXE": 500000})
ranked = dos.rank_executables(game, sorted(os.listdir(game)))
check("I.EXE does not outrank the game", ranked[0] == "SC2000.EXE", str(ranked))
shutil.rmtree(tmp)

print("\nnothing is lost or duplicated by ranking")
names = {"A.EXE": 1, "B.COM": 2, "C.BAT": 3, "SETUP.EXE": 4, "GAME.EXE": 5}
tmp, game = folder("Game", names)
ranked = dos.rank_executables(game, sorted(os.listdir(game)))
check("every executable survives", sorted(ranked) == sorted(names), str(ranked))
check("the order is deterministic",
      ranked == dos.rank_executables(game, sorted(os.listdir(game))))
check("a missing file is a zero size, not a crash",
      dos.rank_executables(game, sorted(names) + ["GONE.EXE"])[-1] is not None)
shutil.rmtree(tmp)

print("\nthe folders the launcher reads")
tmp = tempfile.mkdtemp(prefix="ath-dos-")
os.makedirs(os.path.join(tmp, "A Game"))
os.makedirs(os.path.join(tmp, ".hidden"))
open(os.path.join(tmp, "HOW-TO-PLAY.txt"), "w").write("not a game\n")
saved = dos.GAMES
dos.GAMES = tmp
found = [os.path.basename(g) for g in dos.find_games()]
dos.GAMES = saved
check("a directory is a game", "A Game" in found, str(found))
check("the how-to document is not a game", "HOW-TO-PLAY.txt" not in found,
      str(found))
check("a dotted directory is not a game", ".hidden" not in found, str(found))
shutil.rmtree(tmp)

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
