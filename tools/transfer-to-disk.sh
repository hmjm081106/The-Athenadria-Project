#!/usr/bin/env bash
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
# Carry everything that exists ONLY on this USB stick onto the installed
# Athenadria, before the stick is wiped.
#
# The installer deliberately ships a system, not a workshop: the home skeleton
# is an allowlist of desktop config and nothing else, so the new disk has a
# working Athenadria that cannot rebuild itself. Three absences matter most,
# and none of them is replaceable from the internet:
#
#   /var/lib/minerva/recipes     324 recipes - 0 on the target. Minerva builds
#                                from the STORE, not from the repo mirror, so
#                                without this nothing can be built at all.
#   /var/cache/minerva/packages  345 archives - 0 on the target. The install
#                                repo: reinstall, repair, and running the
#                                installer again all read this.
#   ~/src/athenadria             114 commits. It HAS a GitHub remote now, so
#                                this is no longer the only copy - but a
#                                target with no network and no credentials
#                                still cannot fetch it, so it still travels.
#
#   sudo bash tools/transfer-to-disk.sh            # the keep set
#   sudo bash tools/transfer-to-disk.sh --dry-run  # show, copy nothing
#   sudo bash tools/transfer-to-disk.sh --with-sources   # + /sources
#
# --dry-run is honest: it runs rsync -n, so the sizes it reports are measured.
#
# NOT carried, with reasons:
#   /sources (5.9G)                 upstream tarballs and build trees, all
#                                   re-downloadable; --with-sources overrides
#   ~/.cache, ~/.npm (320M)         caches, regenerate on use
#
# Nothing already on the target is overwritten unless it came from the same
# path here: rsync is run WITHOUT --delete, so the installed system's own
# files are never removed.

set -u

T=/mnt/athenadria
DRY=0
SOURCES=0
for a in "$@"; do
  case "$a" in
    --dry-run) DRY=1 ;;
    --with-sources) SOURCES=1 ;;
    *) echo "unknown option: $a" >&2; exit 2 ;;
  esac
done

fail=0
warn=0
die() { echo "  !! $*" >&2; exit 1; }

# path                                      owner-after
SETS=(
  "/var/lib/minerva/recipes                 root:root"
  "/var/cache/minerva/packages              root:root"
  "/usr/local/src                           root:root"
  "/home/athenadriauser/src                 1001:1001"
  "/home/athenadriauser/build-work          1001:1001"
  "/home/athenadriauser/athenadria-rescue   1001:1001"
  "/home/athenadriauser/Documents           1001:1001"
  "/home/athenadriauser/Pictures            1001:1001"
  "/home/athenadriauser/.config             1001:1001"
  "/home/athenadriauser/.var                1001:1001"
  "/home/athenadriauser/.local/share/PrismLauncher  1001:1001"
)

echo "transfer to the installed disk"
echo

# --- preflight -----------------------------------------------------------
[ "$(id -u)" = 0 ] || die "needs root: sudo bash $0"
mountpoint -q "$T" || die "$T is not mounted; boot the USB and mount the target first"
command -v rsync >/dev/null || die "rsync is not installed"
[ -d "$T/home/athenadriauser" ] || die "$T/home/athenadriauser does not exist; did the install finish?"

[ "$SOURCES" = 1 ] && SETS+=("/sources                                  root:root")

# How much has to fit. Measured, not guessed.
need=0
for row in "${SETS[@]}"; do
  src=${row%% *}
  [ -e "$src" ] || continue
  k=$(du -sk --apparent-size "$src" 2>/dev/null | cut -f1)
  need=$((need + k))
done
free=$(df -k --output=avail "$T" | tail -1 | tr -d ' ')
echo "  to copy   $((need / 1024)) MiB"
echo "  free      $((free / 1024)) MiB on $T"
[ "$free" -gt $((need + 2 * 1024 * 1024)) ] \
  || die "not enough room: wants $((need / 1024)) MiB plus 2 GiB headroom"

# The git history is the one thing here with no second copy anywhere.
REPO=/home/athenadriauser/src/athenadria
if [ -d "$REPO/.git" ]; then
  want_head=$(git -C "$REPO" rev-parse HEAD)
  want_count=$(git -C "$REPO" rev-list --count HEAD)
  echo "  repo      $want_count commits, HEAD ${want_head:0:7}"
else
  want_head=""; warn=$((warn + 1))
  echo "  !! $REPO/.git is missing; there is no history to carry"
fi

[ "$DRY" = 1 ] && echo && echo "  --dry-run: nothing will be written"

# --- copy ----------------------------------------------------------------
echo
echo "=== copying ==="
for row in "${SETS[@]}"; do
  src=${row%% *}
  own=${row##* }
  if [ ! -e "$src" ]; then
    echo "   skip     $src  (not on this stick)"
    continue
  fi
  dest="$T$src"
  parent=$(dirname "$dest")
  if [ "$DRY" = 0 ]; then
    install -d -m 755 "$parent" || die "could not create $parent"
  fi
  # -H keeps hardlinks (the export stages rely on them), -A -X keep ACLs and
  # xattrs, --numeric-ids stops rsync remapping uids through the host's passwd.
  opts=(-a -H -A -X --numeric-ids --info=stats2,progress2)
  [ "$DRY" = 1 ] && opts+=(-n)
  if rsync "${opts[@]}" "$src/" "$dest/" > /tmp/rs.$$ 2>&1; then
    n=$(grep -oE 'Number of regular files transferred: [0-9,]+' /tmp/rs.$$ \
        | tail -1 | tr -d ', ' | sed 's/[^0-9]*//')
    echo "   ok       $src  (${n:-?} file(s))"
  else
    echo "   FAILED   $src"
    sed 's/^/              /' /tmp/rs.$$ | tail -5
    fail=$((fail + 1))
  fi
  rm -f /tmp/rs.$$
  if [ "$DRY" = 0 ] && [ "$own" != "root:root" ]; then
    chown -R "$own" "$dest" || { echo "   !! chown $own failed on $dest"; fail=$((fail + 1)); }
  fi
done

if [ "$DRY" = 1 ]; then
  echo
  echo "Dry run only. Re-run without --dry-run to copy."
  exit 0
fi

# --- proof ---------------------------------------------------------------
echo
echo "=== proof ==="

# 1. rsync again, in dry-run: anything it still wants to send did not land.
left=0
for row in "${SETS[@]}"; do
  src=${row%% *}
  [ -e "$src" ] || continue
  n=$(rsync -a -H -n --out-format='%n' "$src/" "$T$src/" 2>/dev/null \
      | grep -v '/$' | wc -l)
  [ "$n" = 0 ] || { echo "   !! $src still has $n file(s) not transferred"; left=$((left + n)); }
done
[ "$left" = 0 ] && echo "   rsync    a second pass finds nothing left to send"
[ "$left" = 0 ] || fail=$((fail + 1))

# 2. The git history, which is the whole point of carrying ~/src.
if [ -n "$want_head" ]; then
  got_head=$(git -C "$T$REPO" rev-parse HEAD 2>/dev/null || echo none)
  got_count=$(git -C "$T$REPO" rev-list --count HEAD 2>/dev/null || echo 0)
  if [ "$got_head" = "$want_head" ] && [ "$got_count" = "$want_count" ]; then
    echo "   git      $got_count commits, HEAD ${got_head:0:7} - identical"
  else
    echo "   !! git history differs: $got_count commits at ${got_head:0:7}, wanted $want_count at ${want_head:0:7}"
    fail=$((fail + 1))
  fi
  if git -C "$T$REPO" fsck --no-progress --no-dangling >/dev/null 2>&1; then
    echo "   git fsck no corruption in the copied object store"
  else
    echo "   !! git fsck reports problems in the copy"
    fail=$((fail + 1))
  fi
fi

# 3. The three absences this script exists to close.
for pair in "/var/lib/minerva/recipes:324" "/var/cache/minerva/packages:345"; do
  p=${pair%:*}; expect=${pair#*:}
  got=$(ls "$T$p" 2>/dev/null | wc -l)
  if [ "$got" -ge "$expect" ]; then
    echo "   store    $p  $got entries (wanted >= $expect)"
  else
    echo "   !! $p has $got entries, wanted >= $expect"
    fail=$((fail + 1))
  fi
done

# 4. Can the new system actually build? The store is only useful if minerva
#    is there to read it.
if [ -x "$T/usr/bin/minerva" ] || [ -d "$T/usr/lib/minerva" ]; then
  echo "   minerva  present on the target to read that store"
else
  echo "   !! no minerva on the target; the recipe store has nothing to read it"
  warn=$((warn + 1))
fi

echo
if [ "$fail" = 0 ]; then
  echo "Everything in the keep set is on the disk, and the git history is intact."
  [ "$warn" -gt 0 ] && echo "($warn warning(s) above - read them, none of them blocks the wipe.)"
  echo
  echo "The stick is now safe to wipe. Boot the NVMe first and confirm the"
  echo "repo is there - 'git -C ~/src/athenadria log --oneline -4' - before"
  echo "anything is erased."
  exit 0
fi
echo "TRANSFER INCOMPLETE - $fail problem(s). DO NOT WIPE THE STICK."
exit 1
