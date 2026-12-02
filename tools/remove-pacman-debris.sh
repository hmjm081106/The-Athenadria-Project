#!/bin/bash
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
# Remove the pacman-era debris still shipped inside athenadria-base.
#
# pacman itself is long gone and holds nothing: no pacman/pacman-key/makepkg/
# repo-add binary, no libalpm, no /var/lib/pacman database, no
# /var/cache/pacman, no /etc/pacman.conf. Minerva is the only package manager
# and the only thing that can own a file. The `origin=pacman` field in some
# db records is Minerva's own note of where a package first came from, not a
# second manager holding it.
#
# What is left is 130 records in athenadria-base:
#
#   127  translation catalogues - pacman.mo, libalpm.mo, pacman-scripts.mo
#     1  /usr/bin/pacman-db-upgrade - a bash script on PATH that dies on
#        line 33 for a missing /usr/share/makepkg/util/message.sh, so it is
#        inert, but it is a command implying a package manager that was removed
#     1  /usr/share/bash-completion/completions/pacman-key -> pacman, a symlink
#        whose target does not exist - ALREADY DANGLING, so bash-completion has
#        been sourcing a missing file
#     1  /usr/share/makepkg-template, an empty directory
#
# vim's /usr/share/vim/vim92/syntax/pacmanlog.vim is NOT touched: it is a
# syntax file for reading pacman logs and legitimately part of vim.
set -uo pipefail
[ "$(id -u)" = 0 ] || { echo "needs root: sudo bash $0" >&2; exit 1; }
export LC_ALL=C

MANIFEST=/var/lib/minerva/db/athenadria-base/files
WORK=/var/tmp/pacman-debris
SAVE=/var/lib/minerva/rollback/pacman-debris-$(date +%Y%m%d-%H%M%S)
PAT='/(pacman|makepkg|libalpm)'

step() { printf '\n=== %s ===\n' "$1"; }
mkdir -p "$WORK" "$SAVE"

step "0. refuse if a build or transaction is in flight"
if pgrep -f 'update-20261023\.sh' >/dev/null 2>&1 \
   || pgrep -x cc1plus >/dev/null 2>&1 || pgrep -x cc1 >/dev/null 2>&1; then
    echo "   a build is running - refusing to touch athenadria-base's records" >&2
    exit 1
fi
echo "   nothing building"

step "1. verify clean first"
out=$(minerva verify 2>&1); printf '%s\n' "$out" | tail -2 | sed 's/^/   /'
printf '%s\n' "$out" | grep -qE '[0-9]+ package\(s\) checked, 0 with problems' \
    || { echo "   not clean; refusing" >&2; exit 1; }

step "2. derive the set, and prove nothing else owns any of it"
grep -E "$PAT" "$MANIFEST" | awk -F'\t' '$1=="f"||$1=="l"{print $3}' | sort -u > "$WORK/paths"
grep -E "$PAT" "$MANIFEST" | awk -F'\t' '$1=="d"{print $3}' | sort -u > "$WORK/dirs"
printf '   files+links %s   directories %s\n' "$(grep -c . "$WORK/paths")" "$(grep -c . "$WORK/dirs")"
for d in /var/lib/minerva/db/*/files; do
    p=$(basename "$(dirname "$d")"); [ "$p" = athenadria-base ] && continue
    awk -F'\t' -v p="$p" '$1=="f"||$1=="l"{print $3"\t"p}' "$d"
done | sort -u -k1,1 > "$WORK/others"
overlap=$(join -t$'\t' "$WORK/paths" "$WORK/others" | grep -c . || true)
if [ "$overlap" != 0 ]; then
    echo "   $overlap path(s) are owned by another package too - refusing:" >&2
    join -t$'\t' "$WORK/paths" "$WORK/others" | sed 's/^/     /' >&2
    exit 1
fi
echo "   0 owned by anything else"

step "3. back up the records AND the files themselves"
cp -a "$MANIFEST" "$SAVE/files"
tar -czf "$SAVE/pacman-debris.tar.gz" --ignore-failed-read -T "$WORK/paths" 2>/dev/null || true
printf '   %s\n' "$SAVE"
printf '   archive holds %s entries\n' "$(tar -tzf "$SAVE/pacman-debris.tar.gz" 2>/dev/null | grep -c . || echo 0)"

restore() { cp -a "$SAVE/files" "$MANIFEST"; echo "   RECORDS RESTORED" >&2; }

step "4. remove the records"
before=$(grep -c . "$MANIFEST")
python3 -I - "$MANIFEST" "$WORK/paths" "$WORK/dirs" <<'PYEOF'
import sys
manifest, pathfile, dirfile = sys.argv[1:4]
drop_fl = {l for l in open(pathfile, encoding="utf-8").read().split("\n") if l}
drop_d  = {l for l in open(dirfile, encoding="utf-8").read().split("\n") if l}
kept = r_fl = r_d = 0
out = []
for line in open(manifest, encoding="utf-8"):
    p = line.rstrip("\n").split("\t")
    if len(p) == 3 and p[0] in ("f", "l") and p[2] in drop_fl:
        r_fl += 1; continue
    if len(p) == 3 and p[0] == "d" and p[2] in drop_d:
        r_d += 1; continue
    out.append(line); kept += 1
assert r_fl == len(drop_fl), f"removed {r_fl} files, expected {len(drop_fl)}"
assert r_d == len(drop_d), f"removed {r_d} dirs, expected {len(drop_d)}"
open(manifest, "w", encoding="utf-8").writelines(out)
print(f"   removed {r_fl} file/link record(s) and {r_d} directory record(s)")
PYEOF
[ $? -eq 0 ] || { restore; exit 1; }
printf '   records %s -> %s\n' "$before" "$(grep -c . "$MANIFEST")"

step "5. delete the files from disk"
# -e follows symlinks, so a dangling one reads as absent; test the link itself.
gone=0
while read -r f; do
    if [ -e "$f" ] || [ -L "$f" ]; then rm -f "$f" && gone=$((gone+1)); fi
done < "$WORK/paths"
echo "   deleted $gone path(s)"
while read -r d; do rmdir "$d" 2>/dev/null && echo "   removed empty dir $d"; done < "$WORK/dirs"

step "6. nothing pacman-shaped is left on PATH"
for b in pacman pacman-key pacman-conf makepkg repo-add pacman-db-upgrade; do
    printf '   %-20s ' "$b"
    command -v "$b" >/dev/null 2>&1 && { echo "STILL PRESENT"; } || echo "absent"
done

step "7. verify"
out=$(minerva verify athenadria-base 2>&1); echo "$out" | sed 's/^/   /'
printf '%s\n' "$out" | grep -q "^athenadria-base: ok" || { echo "   base not clean" >&2; restore; exit 1; }
out=$(minerva verify 2>&1); printf '%s\n' "$out" | tail -2 | sed 's/^/   /'
printf '%s\n' "$out" | grep -qE '[0-9]+ package\(s\) checked, 0 with problems' \
    || { echo "   NOT CLEAN" >&2; exit 1; }

step "8. re-export athenadria-base (also clears the export owed since the cascade fix)"
if minerva export athenadria-base; then echo "   exported"; else echo "   EXPORT FAILED" >&2; exit 1; fi
python3 -I /home/athenadriauser/src/athenadria/bin/athenadria-packages --audit-cache 2>&1 | sed 's/^/   /'
minerva verify 2>&1 | tail -2 | sed 's/^/   /'
echo
echo "files are archived at $SAVE/pacman-debris.tar.gz"
echo "to undo the records:  sudo cp -a $SAVE/files $MANIFEST"
