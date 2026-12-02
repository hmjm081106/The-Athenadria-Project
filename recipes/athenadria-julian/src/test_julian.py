#!/usr/bin/env python3
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
"""Conversion tests for jlib - and a record of one that was written wrong.

Run: python3 /usr/local/lib/athenadria/test_julian.py

THE FOLK RULE, AND WHY IT FAILS AS A TEST
-----------------------------------------
Almost every source states the Julian/Gregorian gap as:

    "the difference became 13 days on 1 March 1900"

Written as an assertion against a Gregorian input, that gives:

    assert jdn_to_julian(gregorian_to_jdn(1900, 3, 1)) == (1900, 2, 16)

and it FAILS. The code returns (1900, 2, 17). The code is right.

The folk statement is about the JULIAN label, not the Gregorian date. Walk the
transition and it is obvious - the extra day accrues on the Julian leap day
that the Gregorian calendar skips:

    Gregorian      Julian        gap
    1900-02-28  -> 1900-02-16    12
    1900-03-01  -> 1900-02-17    12
    1900-03-13  -> 1900-02-29    12   <- Julian's leap day; Gregorian has none
    1900-03-14  -> 1900-03-01    13   <- the gap widens here

So the 13-day era begins at Julian 1 March 1900, which is Gregorian 14 March.
Two tests were originally written against the folk reading, failed, and were
mistaken for a bug in the conversion. They were not. Keep this file with the
tests so the same wrong correction is not made twice.
"""
import sys

sys.path.insert(0, "/usr/local/lib/athenadria")
import jlib

CHECKS = [
    # JDN anchor: 2000-01-01 Gregorian is JDN 2451545, and was a Saturday
    ("JDN of 2000-01-01 Greg", jlib.gregorian_to_jdn(2000, 1, 1), 2451545),
    ("weekday of it (6=Sat)", jlib.weekday(jlib.gregorian_to_jdn(2000, 1, 1)), 6),
    # the 1582 reform: 15 Oct Gregorian was 5 Oct Julian
    ("1582-10-15 Greg", jlib.jdn_to_julian(jlib.gregorian_to_jdn(1582, 10, 15)), (1582, 10, 5)),
    # the current era
    ("2000-01-01 Greg", jlib.jdn_to_julian(jlib.gregorian_to_jdn(2000, 1, 1)), (1999, 12, 19)),
    ("2026-09-29 Greg", jlib.jdn_to_julian(jlib.gregorian_to_jdn(2026, 9, 29)), (2026, 9, 16)),
    # THE ONE THAT LOOKS WRONG - see the module docstring
    ("1900-03-01 Greg (NOT 02-16)", jlib.jdn_to_julian(jlib.gregorian_to_jdn(1900, 3, 1)), (1900, 2, 17)),
    ("1900-03-14 Greg = gap widens", jlib.jdn_to_julian(jlib.gregorian_to_jdn(1900, 3, 14)), (1900, 3, 1)),
    # Julian leap rule has no century exception
    ("Julian 1900 is leap", jlib.julian_is_leap(1900), True),
    ("Julian Feb 1900 = 29d", jlib.julian_month_length(1900, 2), 29),
    ("Julian 2026 not leap", jlib.julian_is_leap(2026), False),
    # round trips
    ("round trip Julian", jlib.jdn_to_julian(jlib.julian_to_jdn(2026, 9, 16)), (2026, 9, 16)),
    ("round trip Gregorian", jlib.jdn_to_gregorian(jlib.gregorian_to_jdn(2026, 9, 29)), (2026, 9, 29)),
]


def main():
    bad = 0
    for label, got, want in CHECKS:
        ok = got == want
        bad += not ok
        print(f"  {'PASS' if ok else 'FAIL'}  {label:<32} {got}"
              f"{'' if ok else f'   expected {want}'}")
    print(f"\n  {len(CHECKS) - bad}/{len(CHECKS)} correct")

    print("\n  the 1900 transition, day by day:")
    for g in [(1900, 2, 28), (1900, 3, 1), (1900, 3, 13), (1900, 3, 14)]:
        d = jlib.JDate.from_gregorian(*g)
        print(f"    {g[0]}-{g[1]:02d}-{g[2]:02d} Greg -> "
              f"{d.iso()} Julian   gap {d.gap} days")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
