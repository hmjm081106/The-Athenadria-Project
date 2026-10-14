#!/bin/bash
# Build mesa_clc and vtn_bindgen2 against the SYSTEM LLVM.
#
#     bash ~/build-work/build-mesa-clc-tools.sh [outdir]
#
# Default outdir: /sources/llvm-amdgpu/clc-bin
#
# WHY THESE ARE BUILT SEPARATELY
#
# mesa precompiles shaders with mesa_clc at build time, required whenever
# with_driver_using_cl is true - a list that includes with_gallium_iris, so
# the Intel driver is what pulls it in, not AMD.
#
# Built against the private static LLVM+clang that radeonsi needs, mesa_clc
# crashes at runtime: "double free or corruption (!prev)", 1219 targets in,
# while compiling src/intel/shaders/*.cl. Statically linking LLVM together
# with clang is not what upstream tests.
#
# It does not need that LLVM at all. mesa_clc compiles OpenCL C to SPIR-V,
# which is target-independent - no AMDGPU backend involved. So it is built
# here against the system LLVM (shared, RTTI, the configuration mesa 26.2.4-1
# already used successfully) and the real build picks it up through
# -Dmesa-clc=system, which resolves both tools from PATH.
#
# Only two small binaries come out; the rest of this build tree is discarded.
set -euo pipefail

OUT=${1:-/sources/llvm-amdgpu/clc-bin}
VER=26.2.4
# Minerva keys its source cache on a digest of the whole URL, with the
# readable basename underneath - so the tarball is NOT at a flat path.
SRC=$(find /var/cache/minerva/sources -name "mesa-$VER.tar.xz" -print -quit 2>/dev/null)
WORK=$(mktemp -d)   # /tmp is tmpfs here; the USB has little room to spare
trap 'rm -rf "$WORK"' EXIT

[ -n "$SRC" ] && [ -f "$SRC" ] || { echo "no mesa $VER tarball under /var/cache/minerva/sources" >&2; exit 1; }
echo "==> source: $SRC"
echo "==> unpacking mesa $VER"
tar -xf "$SRC" -C "$WORK"

cd "$WORK/mesa-$VER"
echo "==> configuring against the system LLVM ($(llvm-config --version), rtti $(llvm-config --has-rtti))"
# Deliberately NO amd drivers here: this build only has to produce the two
# tools, and keeping it to iris means the system LLVM is enough.
meson setup build --prefix=/usr --buildtype=release \
    -Dgallium-drivers=iris -Dvulkan-drivers=intel -Dplatforms=x11 \
    -Dglx=dri -Dglvnd=enabled -Degl=enabled -Dllvm=enabled -Dgbm=enabled \
    > "$WORK/configure.log" 2>&1

echo "==> building just the two tools"
ninja -C build src/compiler/clc/mesa_clc src/compiler/spirv/vtn_bindgen2

install -d "$OUT"
install -m755 build/src/compiler/clc/mesa_clc "$OUT/mesa_clc"
install -m755 build/src/compiler/spirv/vtn_bindgen2 "$OUT/vtn_bindgen2"

echo
echo "==> do they actually run? (the crash this exists to avoid was at RUNTIME)"
# --help exercises argument handling only, so compile a real kernel: that is
# the code path that died when these were linked statically.
printf 'kernel void k(global int *o) { o[0] = 1; }\n' > "$WORK/t.cl"
printf '#include <stdint.h>\n' > "$WORK/t.h"
if "$OUT/mesa_clc" "$WORK/t.h" "$WORK/t.cl" -o "$WORK/t.spv" -- -cl-std=cl2.0 2>"$WORK/clc.err"; then
    echo "    mesa_clc compiled a kernel: $(stat -c%s "$WORK/t.spv") bytes of SPIR-V"
else
    echo "    mesa_clc FAILED on a trivial kernel:"; sed 's/^/      /' "$WORK/clc.err"; exit 1
fi
"$OUT/vtn_bindgen2" --help >/dev/null 2>&1 || true
ls -la "$OUT"
echo
echo "Now build mesa with:"
echo "    AMD_LLVM_PREFIX=... MESA_CLC_BIN=$OUT minerva build <recipes>/mesa/recipe"
