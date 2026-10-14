#!/bin/bash
# Build the private LLVM that mesa's AMD drivers need. BUILD-TIME ONLY.
#
#     bash ~/build-work/build-llvm-amdgpu.sh [prefix]
#
# Default prefix: /sources/llvm-amdgpu/prefix
#
# WHY THIS EXISTS
#
# radeonsi and RADV need LLVM's AMDGPU backend. The LLVM on this system has
# `llvm-config --targets-built` = X86 and nothing else, and it belongs to
# athenadria-base - 4047 files - so changing it means re-exporting a 2.9 GB
# package. `-Damd-use-llvm=false` does not get around it: mesa 26.2.4 asks for
# the `amdgpu` LLVM component whenever radeonsi or RADV is enabled
# (meson.build:1964), which was checked by running configure, not assumed.
#
# So LLVM is built here with X86;AMDGPU, STATIC but PIC, and mesa links it in.
# Three things that buys:
#   - nothing new is installed on the system; the prefix can be deleted
#   - no second libLLVM.so at runtime, so no two copies of LLVM's global state
#     in one process, which is how a dual-LLVM setup crashes
#   - mesa ends up in the configuration distributions actually ship, which
#     matters because no AMD hardware exists here to test a clever alternative
#
# RTTI IS NOT OPTIONAL HERE
#
# LLVM defaults to building without RTTI, and mesa refuses to link a non-RTTI
# LLVM unless mesa itself is built with cpp_rtti=false:
#     "LLVM was built without RTTI, so Mesa must also disable RTTI"
# The system LLVM reports `--has-rtti YES`, which is why mesa 26.2.4-1 built
# against it without any such flag. Matching that here keeps mesa's own build
# identical to the release that is running today, with the driver lists as the
# only difference - rather than introducing a mesa-wide compiler change to
# work around a choice made in this script.
#
# The cost is that a future mesa rebuild needs this prefix again. That is what
# this script is for. ~25 minutes on 24 cores, ~5 GB of build tree.
set -euo pipefail

PREFIX=${1:-/sources/llvm-amdgpu/prefix}
VER=23.1.1
ROOT=$(dirname "$PREFIX")
SRC=/var/cache/minerva/sources/llvm-project-$VER.src.tar.xz
URL=https://github.com/llvm/llvm-project/releases/download/llvmorg-$VER/llvm-project-$VER.src.tar.xz

# Match the system LLVM's version so mesa sees one LLVM dialect, not two.
sysver=$(llvm-config --version 2>/dev/null || echo none)
[ "$sysver" = "$VER" ] || echo "NOTE: system LLVM is $sysver, building $VER"

mkdir -p "$ROOT"
cd "$ROOT"

if [ ! -f "$SRC" ]; then
    echo "==> fetching llvm-project $VER"
    curl -fL -o "$SRC.part" "$URL" && mv "$SRC.part" "$SRC"
fi

if [ ! -d "$ROOT/llvm" ]; then
    echo "==> unpacking (llvm, cmake, third-party, libc)"
    # libc is NOT optional despite nothing here using it: LLVM 23's top-level
    # CMakeLists includes FindLibcCommonUtils and dies with "LLVM libc is not
    # found" if the directory is absent. Found the hard way.
    tar -xf "$SRC" --strip-components=1 \
        llvm-project-$VER.src/llvm llvm-project-$VER.src/cmake \
        llvm-project-$VER.src/third-party llvm-project-$VER.src/libc
fi

echo "==> configuring"
cmake -G Ninja -S llvm -B build \
  -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX="$PREFIX" \
  -DLLVM_TARGETS_TO_BUILD="X86;AMDGPU" -DLLVM_ENABLE_PROJECTS="" \
  -DLLVM_INCLUDE_TESTS=OFF -DLLVM_INCLUDE_EXAMPLES=OFF \
  -DLLVM_INCLUDE_BENCHMARKS=OFF -DLLVM_INCLUDE_DOCS=OFF \
  -DLLVM_ENABLE_ASSERTIONS=OFF -DLLVM_ENABLE_BINDINGS=OFF \
  -DLLVM_ENABLE_TERMINFO=OFF \
  -DBUILD_SHARED_LIBS=OFF -DLLVM_BUILD_LLVM_DYLIB=OFF -DLLVM_LINK_LLVM_DYLIB=OFF \
  -DLLVM_ENABLE_PIC=ON -DCMAKE_POSITION_INDEPENDENT_CODE=ON \
  -DLLVM_ENABLE_RTTI=ON \
  -DLLVM_PARALLEL_LINK_JOBS=2

echo "==> building"
nice -n 10 ninja -C build -j"$(( $(nproc) > 16 ? 16 : $(nproc) ))"
nice -n 10 ninja -C build install

echo
echo "==> what came out"
"$PREFIX/bin/llvm-config" --version
"$PREFIX/bin/llvm-config" --targets-built
# The whole point. If AMDGPU is not in that list, mesa will fail exactly the
# way it did with the system LLVM and this build achieved nothing.
"$PREFIX/bin/llvm-config" --targets-built | grep -qw AMDGPU \
    && echo "    AMDGPU backend present - mesa can build radeonsi against this" \
    || { echo "    AMDGPU MISSING - do not build mesa against this"; exit 1; }
echo
echo "Now build mesa with:"
echo "    AMD_LLVM_PREFIX=$PREFIX minerva build <recipes>/mesa/recipe"
echo "Afterwards the prefix and $ROOT/build can both be deleted."
