#!/bin/bash
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
# Athenadria (Ryzen box): upgrade the 16 routine outdated packages.
#
#     sudo bash ~/build-work/update-20261023.sh
#
# Targets pinned from `minerva outdated` as it stood on 2026-10-23. Excluded,
# same reasons as every prior run on this project:
#
#   curl                owned by athenadria-base, not an installed package of
#                        its own - "upgrading" it means a file-conflict fight
#                        that only --force wins. Out of scope.
#   fmt, visual-studio-code, ollama
#                        each needs a human: fmt because cemu is a binary
#                        repack that can never absorb a new libfmt soname,
#                        vscode because its real download URL is not
#                        derivable from ${version}, ollama because its own
#                        bump gate requires reading LLAMA_CPP_VERSION by hand
#                        AND because this box has no NVIDIA GPU at all - the
#                        installed build's CUDA backend is dead weight here.
#                        (Separately being rebuilt for ROCm; not this script.)
#
# RESUMABLE, same mechanism as update-20261019.sh: every package that lands
# is written to the state file, and a re-run skips it.
#
# icu's DEPENDENTS, measured with `minerva rdeps icu` before writing this,
# not assumed: alpaca-python-deps, boost, harfbuzz, libical, libpsl,
# libspelling, libxml2, sword, webkitgtk - AND athenadria-base. That last one
# is the whole 2.9 GiB foundational package; if icu's soname moves, the
# normal cascade path would try to rebuild athenadria-base too, which is a
# different order of operation than "upgrade a library" and not something
# this script should do without telling you first. The icu step below
# checks for that specific case and STOPS instead of cascading if it shows
# up - see the guard in the loop.
#
# harfbuzz depends on icu (both measured dependents of icu AND harfbuzz
# itself appear together), so icu must land first; imagemagick links
# harfbuzz, so it goes after. Order below reflects that - not negotiable,
# per the usual rule - then cheapest first among the independent leaves.
#
# gst-plugins-bad/good staying on the 1.29.2 "development" minor is not a
# new decision - gstreamer + gst-plugins-base already moved to that series
# in an earlier run; this just catches the rest of that family up.
#
# xorg-server, gst-plugins-bad, gst-plugins-good: `minerva rdeps` says
# nothing installed links any of them directly (plugins are dlopen'd, not
# linked), so these carry no cascade risk by construction.
set -uo pipefail

STATE=/var/lib/minerva/update-20261023.state
LOG=/var/log/minerva-update-20261023.log
RESERVE_DEFAULT=4

SKIP=""
while [ $# -gt 0 ]; do
    case "$1" in
        --skip) SKIP="$2"; shift 2 ;;
        --skip=*) SKIP="${1#--skip=}"; shift ;;
        *) printf 'unknown argument: %s\n' "$1" >&2; exit 2 ;;
    esac
done
SKIP=${SKIP//,/ }
skipping() { for s in $SKIP; do [ "$s" = "$1" ] && return 0; done; return 1; }

[ "$(id -u)" = 0 ] || { printf '\nERROR: must run as root\n' >&2; exit 1; }

mkdir -p "$(dirname "$STATE")" "$(dirname "$LOG")"
touch "$LOG" "$STATE"

say()  { printf '\n==> %s\n' "$*" | tee -a "$LOG"; }
note() { printf '    %s\n' "$*" | tee -a "$LOG"; }
die()  { printf '\nERROR: %s\n' "$*" | tee -a "$LOG" >&2; exit 1; }

PACKAGES=(
  # -- structural: icu before harfbuzz, harfbuzz before imagemagick --------
  "icu:79.1:5"
  "harfbuzz:15.0.0:4"
  # -- light, independent leaves --------------------------------------------
  "brotli:1.2.1:4"
  "libconfig:1.8.3:4"
  "usbutils:020:4"
  "pygobject:3.58.1:4"
  "ruby:3.4.12:5"
  "snapshot:48.0.1:4"
  "balena-etcher:2.1.9:4"
  "conky:1.25.4:4"
  "gst-plugins-bad:1.29.2:5"
  "gst-plugins-good:1.29.2:5"
  "xorg-server:21.1.25:5"
  "wxwidgets:3.3.4:6"
  "imagemagick:7.1.2-34:5"
  # -- heaviest, last on purpose ---------------------------------------------
  "firefox:158.0.1:14"
)

free_gib() { df -BG --output=avail / | tail -1 | tr -dc '0-9'; }
done_already() { grep -Fxq "$1" "$STATE"; }

say "Pre-flight. Nothing is built or installed until all of this passes."
command -v minerva >/dev/null || die "minerva is not on PATH"

note "verifying the system BEFORE touching it"
pre=$(minerva verify 2>&1)
printf '%s\n' "$pre" | tail -4 | sed 's/^/      /' | tee -a "$LOG"
CLEAN='[0-9]+ package\(s\) checked, 0 with problems'
printf '%s\n' "$pre" | grep -qE "$CLEAN" || die "minerva verify is not clean. Fix that first."

inst_before=$(minerva list | grep -c .)
note "installed packages before: $inst_before"

avail=$(free_gib)
note "free on /: ${avail} GiB"
[ "$avail" -ge "$RESERVE_DEFAULT" ] || die "only ${avail} GiB free"

note "checking the network"
if ! timeout 25 curl -sSf -o /dev/null https://ftp.gnu.org/ 2>/dev/null; then
    note "WARNING: could not reach ftp.gnu.org. Fetches may fail."
fi

todo=0
for entry in "${PACKAGES[@]}"; do
    name=${entry%%:*}
    skipping "$name" && continue
    done_already "$name" || todo=$((todo + 1))
done
[ -z "$SKIP" ] || note "deferring on request:$SKIP"
note "$todo of ${#PACKAGES[@]} packages still to do"
[ "$todo" -gt 0 ] || { say "Everything in this run is already done."; exit 0; }

note "recording current linkage, then saving a real snapshot"
minerva measure >>"$LOG" 2>&1 || note "measure returned non-zero; continuing"
python3 -I -c "
import sys; sys.path.insert(0, '/home/athenadriauser/src/athenadria')
from minerva import graph
graph.save_snapshot('/', label='before-update-20261023', say=print)
" >>"$LOG" 2>&1 || note "could not save a snapshot; diff will be less useful"

say "Upgrading. Log: $LOG"
ok=0; failed=""

for entry in "${PACKAGES[@]}"; do
    name=${entry%%:*}
    rest=${entry#*:}
    version=${rest%%:*}
    reserve=${rest##*:}

    if done_already "$name"; then
        note "skip $name (already done in an earlier run)"
        continue
    fi

    if skipping "$name"; then
        note "DEFERRED by --skip: $name (not recorded as done)"
        continue
    fi

    avail=$(free_gib)
    if [ "$avail" -lt "$reserve" ]; then
        say "STOPPING at $name: ${avail} GiB free, this one wants ${reserve} GiB"
        failed="$name (no space)"; break
    fi

    say "[$((ok + 1))/$todo] $name -> $version   (${avail} GiB free)"

    out=$(minerva upgrade --to "$version" "$name" 2>&1)
    status=$?
    printf '%s\n' "$out" | sed 's/^/      /' >>"$LOG"

    if [ $status -ne 0 ]; then
        if printf '%s\n' "$out" | grep -q "rebuild them against the new version"; then
            note "soname change: $name needs its dependents rebuilt"

            # The one case this script will NOT walk into unattended: a
            # cascade that would rebuild athenadria-base (2.9 GiB, the
            # foundational package) as a side effect of a library bump.
            deps=$(minerva rdeps "$name" 2>&1)
            if printf '%s\n' "$deps" | grep -qx "athenadria-base"; then
                say "STOPPING: cascading $name would also rebuild athenadria-base"
                note "That is a much bigger operation than this script should do"
                note "on its own. Dependents of $name:"
                printf '%s\n' "$deps" | sed 's/^/        /' | tee -a "$LOG"
                note "Decide by hand, then re-run - everything before this is"
                note "installed and recorded in $STATE."
                failed="$name (would cascade athenadria-base)"; break
            fi

            # --build-only bumps the recipe and leaves it bumped on purpose:
            # the artifact it produces IS the new version, and the cascade
            # below builds from that recipe. But if the cascade then fails,
            # minerva rolls the system back and nothing puts the recipe
            # back - it is left describing a version that is not installed.
            # That drift is what produced the false success this script now
            # also guards against above. Snapshot the file and restore it.
            rcp="/var/lib/minerva/recipes/$name/recipe"
            snap=$(mktemp)
            cp -a "$rcp" "$snap"

            note "building $name without installing it"
            if ! minerva upgrade --build-only --to "$version" "$name" >>"$LOG" 2>&1; then
                note "BUILD FAILED; recipe was restored by minerva"
                rm -f "$snap"
                failed="$name (build)"; break
            fi
            note "cascading - $name plus every package that links it, atomically"
            if ! minerva cascade "$name" >>"$LOG" 2>&1; then
                note "CASCADE FAILED. minerva rolls the whole set back."
                cp -a "$snap" "$rcp"
                note "recipe restored to its pre-run state, so it cannot sit"
                note "describing a version that is not installed."
                rm -f "$snap"
                failed="$name (cascade)"; break
            fi
            rm -f "$snap"
        else
            note "FAILED. minerva restored the recipe. Last lines:"
            printf '%s\n' "$out" | tail -6 | sed 's/^/        /'
            failed="$name"; break
        fi
    fi

    if ! minerva verify "$name" 2>&1 | grep -q "^$name: ok"; then
        note "VERIFY FAILED for $name immediately after installing it"
        minerva verify "$name" 2>&1 | sed 's/^/        /' | tee -a "$LOG"
        failed="$name (verify)"; break
    fi

    # Confirm the VERSION actually moved before recording this as done.
    #
    # `minerva verify` above is not enough: it compares installed files to the
    # database record, so a package that was never touched verifies perfectly.
    # On 2026-10-24 wxwidgets passed every gate here and was recorded as
    # upgraded while 3.3.3 stayed installed - a failed cascade the day before
    # had left its recipe bumped to 3.3.4, so `minerva upgrade --to 3.3.4`
    # found nothing newer to do, said "already at or ahead" and exited 0.
    # Trusting an exit status is what let that through.
    got=$(minerva info "$name" 2>/dev/null | sed -n 's/^version  *//p' | sed 's/-[0-9]\+$//')
    if [ "$got" != "$version" ]; then
        say "REFUSING to record $name as done"
        note "minerva exited 0 but $got is installed, not $version."
        note "Something claimed success without changing the system - do not"
        note "re-run until you know why. $name is NOT written to $STATE."
        failed="$name (reported success, version did not move)"; break
    fi

    minerva measure "$name" >>"$LOG" 2>&1 || true
    echo "$name" >> "$STATE"
    ok=$((ok + 1))
    note "ok: $name $version"
done

say "Re-measuring the whole linkage graph"
minerva measure >>"$LOG" 2>&1 || note "measure returned non-zero"

say "Verifying every installed package"
post=$(minerva verify 2>&1)
printf '%s\n' "$post" | tail -4 | sed 's/^/      /' | tee -a "$LOG"

inst_after=$(minerva list | grep -c .)

say "Done"
note "upgraded this run : $ok"
note "packages before   : $inst_before"
note "packages after    : $inst_after"
[ "$inst_before" = "$inst_after" ] || note "NOTE: the package COUNT changed."
if [ -n "$failed" ]; then
    note "stopped at        : $failed"
    note "Everything before it is installed, verified and recorded in $STATE."
fi
if ! printf '%s\n' "$post" | grep -qE "$CLEAN"; then
    note "VERIFY IS NOT CLEAN. Read $LOG."
    exit 1
fi
note "verify is clean. Log: $LOG"
