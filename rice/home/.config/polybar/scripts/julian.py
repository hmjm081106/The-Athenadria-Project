#!/usr/bin/env python3
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
"""Julian calendar helpers for the rice - a shim over the system library.

The real implementation lives at /usr/local/lib/athenadria/jlib.py, installed
by the athenadria-julian package, so the bar, the fullscreen calendar and the
jdate/jls/julian-holiday tools all share one set of conversions and cannot
drift apart. This file only re-exports it and keeps the CLI the bar's date
module calls.
"""
import sys

sys.path.insert(0, "/usr/local/lib/athenadria")
from jlib import (                                            # noqa: F401
    MONTHS, DAYS, JDate,
    gregorian_to_jdn, julian_to_jdn, jdn_to_julian, jdn_to_gregorian,
    julian_is_leap, julian_month_length, weekday,
)

MON, TUE, WED, THU, FRI, SAT, SUN = range(7)


def today_julian():
    d = JDate.today()
    return (d.year, d.month, d.day)


if __name__ == "__main__":
    fmt = sys.argv[1] if len(sys.argv) > 1 else "label"
    d = JDate.today()
    if fmt == "label":
        print(d.short())
    elif fmt == "long":
        print(d.long())
    else:
        print(d.iso())
