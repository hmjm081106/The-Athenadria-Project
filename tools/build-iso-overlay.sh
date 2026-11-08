#!/usr/bin/env bash
# Build the image-only files `make-iso.sh --overlay` needs for an NVIDIA
# machine, from a kernel tree rebuilt for the RUNNING kernel. No root, and
# nothing on this system changes:
#
#     bash tools/build-iso-overlay.sh [KERNEL_TREE] [OUT]
#
# defaults: ~/build-work/pm6-tree/linux-<ver>  and  ~/build-work/pm6-tree/overlay
#
# OUT receives, laid out as they go into the image:
#   boot/System.map-<kver>                      the installer refuses a kernel
#                                               without it
#   usr/lib/modules/<kver>/extra/nvidia*.ko     NVIDIA open modules, 595.99.02
#
# WHY A REBUILT TREE IS GOOD ENOUGH
#
# The tree must be the running kernel's: same source (sha256-checked), same
# config (/proc/config.gz), same compiler, and the same build stamp
# (KBUILD_BUILD_TIMESTAMP/USER/HOST/VERSION), because that string sits inside
# the image and moves every symbol after it. This script refuses the tree
# unless its version banner is byte-identical to /proc/version.
# make-iso.sh, running as root, then checks System.map against /proc/kallsyms.
#
# WHY THE NVIDIA SOURCE IS COPIED
#
# /usr/src/nvidia-<ver> belongs to the nvidia-src package. Building in place
# rewrites package files, which Leaena would rightly see as drift and restore.
set -euo pipefail

KVER="$(uname -r)"
BASE="$HOME/build-work/pm6-tree"
TREE="$(readlink -f "${1:-$BASE/linux-${KVER%%-*}}")"
OUT="${2:-$BASE/overlay}"
NVSRC=/usr/src/nvidia-595.99.02
NVBUILD="$BASE/nvidia-595.99.02"

die() { echo "build-iso-overlay: $*" >&2; exit 1; }
step() { printf '\n=== %s ===\n' "$1"; }

step "1. is this the running kernel's tree?"
[ -s "$TREE/System.map" ] || die "$TREE has no System.map - is the build finished?"
[ -s "$TREE/Module.symvers" ] || die "$TREE has no Module.symvers"
rel=$(cat "$TREE/include/config/kernel.release")
[ "$rel" = "$KVER" ] || die "tree builds $rel, running kernel is $KVER"
banner=$(strings "$TREE/vmlinux" | grep -m1 '^Linux version ') || true
[ "$banner" = "$(cat /proc/version)" ] || die "version banner differs:
  tree:    $banner
  running: $(cat /proc/version)"
echo "  $TREE"
echo "  banner identical to /proc/version"

step "2. NVIDIA open modules against it"
rm -rf "$NVBUILD"
cp -a "$NVSRC" "$NVBUILD"
make -C "$NVBUILD" clean >/dev/null 2>&1 || true
make -C "$NVBUILD" -j"$(nproc)" modules SYSSRC="$TREE" > "$BASE/nvidia-build.log" 2>&1 \
    || die "NVIDIA build failed; see $BASE/nvidia-build.log"
ref=$(find "/usr/lib/modules/${KVER}/kernel" -name '*.ko*' -print -quit)
want=$(modinfo -F vermagic "$ref")
for m in nvidia nvidia-modeset nvidia-drm nvidia-uvm; do
    [ -f "$NVBUILD/$m.ko" ] || die "$m.ko was not built"
    have=$(modinfo -F vermagic "$NVBUILD/$m.ko")
    [ "$have" = "$want" ] || die "$m.ko vermagic '$have' != '$want'"
    echo "  $m.ko  $have"
done

step "3. stage the overlay"
rm -rf "$OUT"
install -Dm644 "$TREE/System.map" "$OUT/boot/System.map-${KVER}"
for m in nvidia nvidia-modeset nvidia-drm nvidia-uvm nvidia-peermem; do
    [ -f "$NVBUILD/$m.ko" ] && install -Dm644 "$NVBUILD/$m.ko" \
        "$OUT/usr/lib/modules/${KVER}/extra/$m.ko"
done
(cd "$OUT" && find . -type f | sort | sed 's/^/  /')
echo
echo "Overlay ready: $OUT"
echo "Build the ISO with:  sudo bash tools/make-iso.sh --overlay $OUT"
