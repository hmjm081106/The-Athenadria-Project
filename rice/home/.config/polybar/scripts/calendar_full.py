#!/usr/bin/env python3
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
"""Fullscreen JULIAN calendar for the bar's date button.

The grid is the Julian calendar - leap year every fourth year with no century
exception, currently running 13 days behind the Gregorian one. Nothing
Gregorian is shown: on Athenadria the Julian date is the date.

Holidays are placed at their true Julian position: Christmas is 25 December
Gregorian, which is 12 December Julian, so that is the cell it lands in.
Their dates come from the installed `holidays` script rather than being
restated, so the calendar and the bar module cannot disagree.

Colours come from the environment; the caller sources palette.sh so this
follows the day/night signal.
"""
import datetime
import importlib.machinery
import importlib.util
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))

GOLD = os.environ.get("C_GOLD_BRIGHT", "#F2C744")
CREAM = os.environ.get("C_CREAM", "#EDE0C8")
DIM = os.environ.get("C_CREAM_DIM", "#8FA0BC")
ACCENT = os.environ.get("C_TURQUOISE", "#2AACB8")
BGDARK = os.environ.get("C_BG_DARK", "#081022")

# body text as a fraction of the theme font; see the note in main()
BODY = "67%"


def _load(name, path):
    loader = importlib.machinery.SourceFileLoader(name, path)
    spec = importlib.util.spec_from_loader(name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


j = _load("julian", os.path.join(HERE, "julian.py"))

try:
    hol = _load("holidays", "/usr/local/bin/holidays")
except Exception:
    hol = None


def esc(t):
    return t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def julian_holidays(jyear, jmonth):
    """Holidays whose Julian date falls in this Julian month."""
    if not hol:
        return {}
    found = {}
    # a Julian month can straddle two Gregorian years, so check both
    for gy in (jyear, jyear + 1):
        try:
            entries = hol.for_year(gy)
        except Exception:
            continue
        for name, icon, federal, gdate in entries:
            jy, jm, jd = j.jdn_to_julian(
                j.gregorian_to_jdn(gdate.year, gdate.month, gdate.day))
            if (jy, jm) == (jyear, jmonth):
                found[jd] = (name, gdate)
    return found


def main():
    g_today = datetime.date.today()
    jy, jm, jd = j.jdn_to_julian(
        j.gregorian_to_jdn(g_today.year, g_today.month, g_today.day))

    if len(sys.argv) > 2:
        jy, jm = int(sys.argv[1]), int(sys.argv[2])

    holidays = julian_holidays(jy, jm)
    out = []

    out.append(f'<span foreground="{GOLD}"><b>'
               f'{j.MONTHS[jm - 1]} {jy}</b></span>')
    out.append(f'<span foreground="{DIM}">Julian calendar</span>')
    out.append("")

    out.append("  ".join(f'<span foreground="{DIM}"><b>{d}</b></span>'
                         for d in ("Su", "Mo", "Tu", "We", "Th", "Fr", "Sa")))

    first_jdn = j.julian_to_jdn(jy, jm, 1)
    lead = j.weekday(first_jdn)                 # 0 = Sunday
    length = j.julian_month_length(jy, jm)

    cells = ["  "] * lead
    for day in range(1, length + 1):
        label = f"{day:2d}"
        if (jy, jm, day) == j.today_julian():
            cells.append(f'<span background="{GOLD}" foreground="{BGDARK}">'
                         f'<b>{label}</b></span>')
        elif day in holidays:
            cells.append(f'<span foreground="{ACCENT}"><b>{label}</b></span>')
        else:
            cells.append(f'<span foreground="{CREAM}">{label}</span>')
    while len(cells) % 7:
        cells.append("  ")
    for i in range(0, len(cells), 7):
        out.append("  ".join(cells[i:i + 7]))

    if holidays:
        out.append("")
        for day in sorted(holidays):
            name, gdate = holidays[day]
            out.append(f'<span foreground="{ACCENT}">{day:2d} {j.MONTHS[jm-1][:3]}'
                       f'</span>  <span foreground="{CREAM}">{esc(name)}</span>')

    # rofi sizes a row from the THEME font, not from the markup inside it,
    # and then clips the row to that height - so text scaled UP loses its
    # descenders (the "p" in September was sliced off at the baseline, and
    # x-large clipped just as badly as xx-large). Scaling DOWN cannot clip.
    # So the theme font is now the TITLE size and everything else shrinks to
    # BODY of it, which lands the grid back at the size it has always been.
    print("\n".join([out[0]] + [f'<span size="{BODY}">{r}</span>' if r else r
                                for r in out[1:]]))


if __name__ == "__main__":
    main()
