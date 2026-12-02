# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
"""Julian calendar support for Athenadria.

Athenadria keeps dates in the Julian calendar; Gregorian is a lookup. This is
the single implementation everything else calls - jdate, jls, julian-holiday,
the polybar date module and the fullscreen calendar.

Conversion goes through Julian Day Number rather than adding a fixed offset.
The offset is only constant within a century (13 days from 1900-03-01 to
2100-02-28) because the Julian calendar keeps every fourth year as a leap year
with no century exception. Weekdays come straight off the JDN: the 1582 reform
skipped dates, not days, so the weekly cycle ran through it unbroken.
"""

import datetime

MONTHS = ("January", "February", "March", "April", "May", "June", "July",
          "August", "September", "October", "November", "December")
DAYS = ("Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday")


# -- conversions -------------------------------------------------------------

def gregorian_to_jdn(year, month, day):
    a = (14 - month) // 12
    y = year + 4800 - a
    m = month + 12 * a - 3
    return (day + (153 * m + 2) // 5 + 365 * y
            + y // 4 - y // 100 + y // 400 - 32045)


def julian_to_jdn(year, month, day):
    a = (14 - month) // 12
    y = year + 4800 - a
    m = month + 12 * a - 3
    return day + (153 * m + 2) // 5 + 365 * y + y // 4 - 32083


def jdn_to_julian(jdn):
    c = jdn + 32082
    d = (4 * c + 3) // 1461
    e = c - (1461 * d) // 4
    m = (5 * e + 2) // 153
    return (d - 4800 + m // 10, m + 3 - 12 * (m // 10),
            e - (153 * m + 2) // 5 + 1)


def jdn_to_gregorian(jdn):
    a = jdn + 32044
    b = (4 * a + 3) // 146097
    c = a - (146097 * b) // 4
    d = (4 * c + 3) // 1461
    e = c - (1461 * d) // 4
    m = (5 * e + 2) // 153
    return (100 * b + d - 4800 + m // 10, m + 3 - 12 * (m // 10),
            e - (153 * m + 2) // 5 + 1)


def julian_is_leap(year):
    """Every fourth year, with no century exception. 1900 was a leap year."""
    return year % 4 == 0


def julian_month_length(year, month):
    if month == 2:
        return 29 if julian_is_leap(year) else 28
    return 31 if month in (1, 3, 5, 7, 8, 10, 12) else 30


def weekday(jdn):
    """0 = Sunday ... 6 = Saturday."""
    return (jdn + 1) % 7


# -- a date object that knows both calendars ---------------------------------

class JDate:
    def __init__(self, jdn):
        self.jdn = jdn
        self.year, self.month, self.day = jdn_to_julian(jdn)
        self.gyear, self.gmonth, self.gday = jdn_to_gregorian(jdn)
        self.dow = weekday(jdn)

    # constructors
    @classmethod
    def today(cls):
        g = datetime.date.today()
        return cls(gregorian_to_jdn(g.year, g.month, g.day))

    @classmethod
    def from_gregorian(cls, year, month, day):
        return cls(gregorian_to_jdn(year, month, day))

    @classmethod
    def from_julian(cls, year, month, day):
        return cls(julian_to_jdn(year, month, day))

    @classmethod
    def from_timestamp(cls, ts):
        g = datetime.date.fromtimestamp(ts)
        return cls(gregorian_to_jdn(g.year, g.month, g.day))

    # rendering
    @property
    def gap(self):
        """How many days behind the Gregorian calendar this date currently is."""
        return julian_to_jdn(self.year, self.month, self.day) - \
            gregorian_to_jdn(self.year, self.month, self.day)

    def iso(self):
        return f"{self.year:04d}-{self.month:02d}-{self.day:02d}"

    def greg_iso(self):
        return f"{self.gyear:04d}-{self.gmonth:02d}-{self.gday:02d}"

    def short(self):
        return f"{DAYS[self.dow][:3]}, {MONTHS[self.month - 1][:3]} {self.day}"

    def long(self):
        return (f"{DAYS[self.dow]}, {self.day} {MONTHS[self.month - 1]} "
                f"{self.year}")

    def format(self, spec):
        """A small strftime subset, enough for scripts to build labels."""
        out = spec
        pairs = [
            ("%Y", f"{self.year:04d}"), ("%m", f"{self.month:02d}"),
            ("%d", f"{self.day:02d}"), ("%-d", str(self.day)),
            ("%B", MONTHS[self.month - 1]), ("%b", MONTHS[self.month - 1][:3]),
            ("%A", DAYS[self.dow]), ("%a", DAYS[self.dow][:3]),
            ("%j", str(self.jdn)),
            ("%G", self.greg_iso()), ("%F", self.iso()),
        ]
        for token, value in pairs:
            out = out.replace(token, value)
        return out

    def __str__(self):
        return self.long()


def parse_gregorian(text):
    """Accept YYYY-MM-DD, or 'today'/'tomorrow'/'yesterday'."""
    text = text.strip().lower()
    today = datetime.date.today()
    if text in ("today", "now"):
        return today
    if text == "tomorrow":
        return today + datetime.timedelta(days=1)
    if text == "yesterday":
        return today - datetime.timedelta(days=1)
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%d %B %Y", "%d %b %Y", "%B %d %Y"):
        try:
            return datetime.datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"cannot read {text!r} as a date (try YYYY-MM-DD)")
