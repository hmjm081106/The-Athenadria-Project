#!/usr/bin/env bash
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
# Temporal Desktop -- data for the conky SKY panel. Every date is JULIAN.
# Values come from jdate/jlib (Julian date), athenadria-sun (solar) and
# orrery (planets); this script only surfaces them, it computes nothing.
set -uo pipefail
SUN_CACHE="$HOME/.cache/athenadria/sun"
_hhmm() { printf '%02d:%02d' $(( ${1:-0} / 60 )) $(( ${1:-0} % 60 )); }

case "${1:-}" in
  julian)   # short Julian date, e.g. "21 Oct 2026" -- jdate's long form is too wide
    python3 - <<'PY' 2>/dev/null || jdate
import sys
sys.path.insert(0, "/usr/local/lib/athenadria")
from jlib import JDate
print(JDate.today().short())
PY
    ;;
  alt)      # the sun's current altitude
    a=$(athenadria-sun --altitude "$(date +%H:%M)" 2>/dev/null | awk 'NR==1{print $1}')
    printf '%s°\n' "${a:-?}"
    ;;
  riseset)  # today's sunrise/sunset from the cache daynight.sh maintains
    if [ -r "$SUN_CACHE" ]; then
        printf '%s – %s\n' \
            "$(_hhmm "$(sed -n 2p "$SUN_CACHE")")" \
            "$(_hhmm "$(sed -n 3p "$SUN_CACHE")")"
    else
        echo '?'
    fi
    ;;
  moon)     # the Moon's phase name + lit %; a dash until orrery ships the Moon
    orrery moon --json 2>/dev/null | python3 -c '
import sys, json
try:
    m = json.load(sys.stdin)
    name = m["name"]; pct = m["fraction"] * 100
    print(f"{name} {pct:.0f}%")
except Exception:
    print("—")
'
    ;;
  planets)  # one compact line per planet: heliocentric longitude + distance from Earth
    orrery --json 2>/dev/null | python3 -c '
import sys, json
try:
    d = json.load(sys.stdin)
except Exception:
    sys.exit(0)
for n in ["Mercury","Venus","Mars","Jupiter","Saturn","Uranus","Neptune","Pluto"]:
    if n not in d:
        continue
    p = d[n]
    lon = p.get("helio_lon") or 0.0
    ed  = p.get("earth_dist_au") or 0.0
    print(f"{n:<8}{lon:4.0f}° {ed:5.2f}AU")
'
    ;;
  *)
    echo "usage: sky.sh julian|alt|riseset|planets" >&2; exit 1 ;;
esac
