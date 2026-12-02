#!/usr/bin/env bash
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
# Calendar dropdown, anchored under the bar, styled to match the rest of the rice.
# Shows the current month only; year/month/today are read fresh on every
# invocation (polybar runs this script from scratch on each click), so it
# always reflects the real current date.
export DISPLAY=${DISPLAY:-:0}

cal_text=$(python3 - <<'EOF'
import calendar, datetime

today = datetime.date.today()
year, month = today.year, today.month

cal = calendar.Calendar(firstweekday=6)  # Sunday-first, matches unix `cal`
weeks = cal.monthdayscalendar(year, month)
month_name = today.strftime('%B %Y')

def nth_weekday(year, month, weekday, n):
    # weekday: Monday=0 ... Sunday=6 (Python's convention)
    d = datetime.date(year, month, 1)
    offset = (weekday - d.weekday()) % 7
    return d.day + offset + 7 * (n - 1)

def last_weekday(year, month, weekday):
    last_day = calendar.monthrange(year, month)[1]
    d = datetime.date(year, month, last_day)
    offset = (d.weekday() - weekday) % 7
    return last_day - offset

# US federal holidays for the given year
holidays = {
    (1, 1): "New Year's Day",
    (1, nth_weekday(year, 1, 0, 3)): "MLK Jr. Day",
    (2, nth_weekday(year, 2, 0, 3)): "Presidents Day",
    (5, last_weekday(year, 5, 0)): "Memorial Day",
    (6, 19): "Juneteenth",
    (7, 4): "Independence Day",
    (9, nth_weekday(year, 9, 0, 1)): "Labor Day",
    (10, nth_weekday(year, 10, 0, 2)): "Columbus Day",
    (11, 11): "Veterans Day",
    (11, nth_weekday(year, 11, 3, 4)): "Thanksgiving",
    (12, 25): "Christmas Day",
}

lines = []
lines.append(f'<span foreground="#081022" background="#2AACB8"><b> {month_name} </b></span>')
lines.append("Su Mo Tu We Th Fr Sa")

for week in weeks:
    cells = []
    for day in week:
        if day == 0:
            cells.append("  ")
        elif day == today.day:
            cells.append(f'<span foreground="#081022" background="#D4AF37"><b>{day:2d}</b></span>')
        elif (month, day) in holidays:
            cells.append(f'<span foreground="#2AACB8"><b>{day:2d}</b></span>')
        else:
            cells.append(f"{day:2d}")
    lines.append(" ".join(cells))

month_holidays = [name for (h_month, day), name in holidays.items() if h_month == month]
if month_holidays:
    lines.append(f'<span foreground="#2AACB8" size="small">{", ".join(month_holidays)}</span>')

print("\n".join(lines))
EOF
)

echo -e "$cal_text" | rofi -dmenu \
    -markup-rows \
    -theme ~/.config/rofi/calendar.rasi \
    -lines "$(echo -e "$cal_text" | wc -l)" \
    -p "" \
    -no-custom \
    -selected-row 0
