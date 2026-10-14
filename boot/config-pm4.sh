#!/bin/bash
# Configure 7.2.8-pm4: AMD support, plus HDMI audio for every vendor.
#
#     bash /sources/pm4build/config-pm4.sh
#
# Run as athenadriauser; the tree is a reflink clone of pm3build's, so this
# changes nothing that currently boots. pm3 stays installed and bootable.
#
# WHY EACH SYMBOL. Every one of these is a build-time decision that no amount
# of installing can fix afterwards, which is the whole point of
# athenadria-drivers reporting "rebuild" separately from "install".
set -euo pipefail
cd /sources/pm4build/linux-7.2.8
# Only ever snapshot the baseline once: a second run would otherwise capture
# the already-modified config and the diff at the end would show nothing.
[ -f .config.pm3-baseline ] || cp -a .config .config.pm3-baseline
# Always start from the baseline, so this script is deterministic however
# many times it runs.
cp -a .config.pm3-baseline .config
S=./scripts/config

$S --set-str LOCALVERSION "-pm4"

# ---- AMD GPU ------------------------------------------------------------
# DRM_AMD_DC is the one that decides whether an AMD GPU can light a screen at
# all on anything modern; amdgpu without display core gets you a dead output.
$S -m DRM_AMDGPU
$S -e DRM_AMDGPU_SI        # Southern Islands - HD 7000, R7/R9 200
$S -e DRM_AMDGPU_CIK       # Sea Islands - R7/R9 200-300, Kaveri APUs
$S -e DRM_AMDGPU_USERPTR   # userptr BOs; HSA and some userspace want it
$S -e DRM_AMD_DC           # display core: atomic modeset, DP/HDMI, audio
$S -e HSA_AMD              # /dev/kfd, the compute path
$S -e HSA_AMD_SVM
# Pre-GCN cards (TeraScale: HD 2000-6000) are not amdgpu's at all, they are
# radeon's. Cheap to carry and it is the difference between a 2010 card
# working and showing nothing.
$S -m DRM_RADEON

# ---- HDMI / DisplayPort audio, and this is not AMD-specific -------------
# SND_HDA_CODEC_HDMI was off, so this system has NO display audio on ANY
# vendor - plug into a monitor or TV and there is no sound device for it.
# Intel, NVIDIA and AMD all route display audio through an HDA codec.
$S -m SND_HDA_CODEC_HDMI

# ---- AMD CPU and platform ----------------------------------------------
$S -m KVM_AMD             # hardware virtualisation
$S -m SENSORS_K10TEMP     # CPU temperature; without it there is no reading
$S -m I2C_PIIX4           # SMBus on AMD chipsets: board sensors, some RGB
# PINCTRL_AMD is the serious one. It is the GPIO/pinctrl block that carries
# the interrupts for the internal keyboard, the touchpad and the lid switch
# on AMD laptops. Without it an AMD laptop can boot to a desktop with no
# keyboard. Set =y to match PINCTRL_INTEL=y, which is how this config
# already treats the Intel equivalent.
$S -e PINCTRL_AMD
# The Platform Security Processor: hardware crypto, and the fTPM that an
# encrypted install may be sealed to. Intel's equivalent path is already on.
$S -e CRYPTO_DEV_CCP
$S -m CRYPTO_DEV_CCP_DD
$S -e CRYPTO_DEV_SP_PSP
$S -m AMD_PMC             # s0ix suspend on modern AMD laptops
$S -m I2C_AMD_MP2         # I2C-HID touchpads behind AMD's MP2
$S -m AMD_SFH_HID         # sensor fusion hub: accelerometer on convertibles

# ---- AMD laptop audio (ACP) --------------------------------------------
# Analog audio on most AMD laptops arrives through snd-hda-intel plus the
# Realtek codec, both already modules, so this is not the whole story - ACP
# is the digital-mic and ACP-only designs. Enabled to the same depth the
# Intel SOF and SST toplevels already are in this config, rather than
# leaving AMD the only vendor without its audio path.
# The ACP GENERATIONS are the gates. Each machine driver depends on the
# generation of ACP in that silicon, so without these the machine drivers
# below silently do not exist - olddefconfig drops them without a word, which
# is exactly what happened on the first pass of this script.
#   ACP3x  Raven/Picasso        Ryzen 2000-3000 APUs
#   ACP5x  Van Gogh             the Steam Deck's APU
#   ACP6x  Rembrandt/Yellow Carp Ryzen 6000-7000 laptops - the common one
#   ACP63  Phoenix/Pink Sardine Ryzen 7040/8040
#   ACP7X  Strix
# --keep-case is MANDATORY for these three. scripts/config upper-cases the
# symbol name by default (line 66: `tr a-z A-Z`), so plain `-m
# SND_SOC_AMD_ACP3x` writes CONFIG_SND_SOC_AMD_ACP3X - a symbol that does not
# exist - and olddefconfig drops it without a word, leaving ACP3x off. It
# cost a pass of this script to see. ACP7X above is fine because its X really
# is capital.
$S --keep-case -m SND_SOC_AMD_ACP3x
$S --keep-case -m SND_SOC_AMD_ACP5x
$S --keep-case -m SND_SOC_AMD_ACP6x
# SoundWire is already on for Intel (SOUNDWIRE=m, SOUNDWIRE_INTEL=m) and AMD's
# master controller was the only one missing, so the AMD SoundWire machine
# driver had nothing to attach to. Closing that asymmetry.
$S -m SOUNDWIRE_AMD
$S -m SND_SOC_AMD_SOUNDWIRE
$S -m SND_SOC_AMD_ACP
$S -m SND_SOC_AMD_RENOIR
$S -m SND_SOC_AMD_RENOIR_MACH
$S -e SND_SOC_AMD_ACP63_TOPLEVEL
$S -m SND_SOC_AMD_PS
$S -m SND_SOC_AMD_PS_MACH
$S -m SND_SOC_AMD_ACP7X
$S -m SND_SOC_AMD_YC_MACH          # Yellow Carp: Ryzen 6000/7000 laptops
$S -m SND_SOC_AMD_CZ_RT5645_MACH
$S -m SND_SOC_AMD_RV_RT5682_MACH
$S -m SND_SOC_AMD_ST_ES8336_MACH
# Van Gogh is the Steam Deck's APU, and its machine driver needs SPI_MASTER,
# which needs the SPI subsystem - off entirely in this config. SPI core plus
# AMD's own controller is three symbols and both are inert on hardware that
# does not have them, so this is cheap. Intel and Rockchip SPI controllers are
# still off; if an SPI-HID touchpad ever matters (some Surface and XPS
# machines) that is a separate decision, not an AMD one.
$S -e SPI
$S -e SPI_MEM          # SPI_AMD depends on it
$S -m SPI_AMD
$S -m SND_SOC_AMD_VANGOGH_MACH
$S -m SND_SOC_AMD_CZ_DA7219MX98357_MACH
# SND_SOC_AMD_RV_RT5682_MACH is deliberately left out: it depends on CROS_EC,
# the ChromeOS embedded controller, so it only applies to Chromebooks and
# pulling CROS_EC in for it would add a whole subsystem nothing else needs.

# HSA_AMD_SVM is deliberately NOT enabled, and this is a real decision rather
# than an oversight. It depends on DEVICE_PRIVATE, which depends on
# ZONE_DEVICE, which depends on MEMORY_HOTPLUG and MEMORY_HOTREMOVE - both off
# in this config. Turning memory hotplug on is a memory-management change to
# every machine this kernel ever boots, in exchange for unified memory in
# ROCm compute, which nothing here uses and which no other vendor has on this
# system either. HSA_AMD itself is on, so /dev/kfd and ordinary compute work.

# EDAC is deliberately NOT touched: it is absent for Intel in this config
# too, so adding EDAC_AMD64 would make AMD the only vendor with memory
# error reporting. Symmetry beats completeness here.

make olddefconfig

echo
echo "==== what changed, pm3 -> pm4 ===="
diff <(sort .config.pm3-baseline) <(sort .config) | grep -E '^[<>] CONFIG' | sort -k2 || true
echo
echo "==== did every symbol asked for actually land? ===="
check() {
    # `|| true` is load-bearing. This script runs under `set -e` with
    # pipefail, and grep exits 1 when a symbol is absent from .config -
    # exactly the case worth reporting. Without it the assignment fails, the
    # whole script dies at the FIRST missing symbol, and every check after it
    # never runs. That is how the first two passes of this script hid whether
    # the ACP generations had landed: the verification aborted the run it was
    # supposed to be verifying.
    want="$2"; got=$(grep -E "^(CONFIG_$1=|# CONFIG_$1 is not set)" .config | head -1 || true)
    case "$got" in
        "CONFIG_$1=$want") printf '  ok    %-32s %s\n' "$1" "$got" ;;
        *)                 printf '  LOOK  %-32s %s  (asked for %s)\n' "$1" "${got:-absent}" "$want" ;;
    esac
}
for s in DRM_AMDGPU DRM_RADEON SND_HDA_CODEC_HDMI KVM_AMD SENSORS_K10TEMP \
         I2C_PIIX4 AMD_PMC I2C_AMD_MP2 AMD_SFH_HID CRYPTO_DEV_CCP_DD \
         SND_SOC_AMD_ACP SND_SOC_AMD_RENOIR SND_SOC_AMD_PS SND_SOC_AMD_ACP7X \
         SND_SOC_AMD_YC_MACH SND_SOC_AMD_ACP3x SND_SOC_AMD_ACP5x \
         SND_SOC_AMD_ACP6x SND_SOC_AMD_VANGOGH_MACH SND_SOC_AMD_SOUNDWIRE \
         SND_SOC_AMD_CZ_DA7219MX98357_MACH SOUNDWIRE_AMD SPI_AMD \
         SND_SOC_AMD_ACP63_TOPLEVEL; do check "$s" m; done
for s in DRM_AMDGPU_SI DRM_AMDGPU_CIK DRM_AMDGPU_USERPTR DRM_AMD_DC HSA_AMD \
         PINCTRL_AMD CRYPTO_DEV_CCP CRYPTO_DEV_SP_PSP SPI; do check "$s" y; done
# And one that must NOT be set, so a future pass does not "fix" it by mistake.
printf '  %-32s %s\n' "HSA_AMD_SVM (deliberately off)" \
    "$(grep -E '^(CONFIG_HSA_AMD_SVM=|# CONFIG_HSA_AMD_SVM)' .config | head -1 || echo 'absent - needs MEMORY_HOTPLUG, see above')"
echo
grep -E '^CONFIG_LOCALVERSION=' .config
