#!/bin/bash
# Install kernel 7.2.8-pm4 on Athenadria: AMD support, and display audio.
#
#     sudo bash /sources/pm4build/install-pm4.sh
#
# pm4 = pm3's exact config plus 95 changed symbols, nothing removed:
#   - AMD GPU: DRM_AMDGPU with DC/SI/CIK, and DRM_RADEON for pre-GCN cards
#   - AMD CPU: KVM_AMD, SENSORS_K10TEMP, I2C_PIIX4, AMD_PMC, PINCTRL_AMD=y
#   - AMD audio: ACP 3x/5x/6x/63/7X and machine drivers, plus SOUNDWIRE_AMD
#   - AMD PSP: CRYPTO_DEV_CCP and SP_PSP (hardware crypto, fTPM)
#   - every vendor: SND_HDA_CODEC_HDMI, which was off, so this system has had
#     NO HDMI or DisplayPort audio on Intel, NVIDIA or AMD
# 197 -> 263 modules. None of the AMD code runs on this machine; it is carried
# for the other machines the installer targets.
#
# Nothing here touches pm3, pm2, pm or 7.2.8 - they stay installed and bootable
# as entries 1-4. grub.cfg is backed up before it is replaced, and pm3 remains
# a known-good fallback that runs everything this laptop actually uses.
set -euo pipefail

KVER=7.2.8-pm4
KSRC=/sources/pm4build/linux-7.2.8
NVSRC=/sources/pm4build/nvidia-595.99.02
BOOTDIR=/boot/athenadria
NEWGRUB=/sources/pm4build/grub.cfg.pm4

say() { printf '\n==> %s\n' "$*"; }
die() { printf '\nERROR: %s\n' "$*" >&2; exit 1; }

[ "$(id -u)" = 0 ] || die "must run as root"

# ---------------------------------------------------------------- pre-flight
say "Pre-flight checks"
[ -f "$KSRC/arch/x86/boot/bzImage" ] || die "no bzImage at $KSRC"
grep -q "version $KVER " <<<"$(file "$KSRC/arch/x86/boot/bzImage")" \
  || die "bzImage is not version $KVER"
# The NVIDIA tree is a reflink clone of pm3's and still holds pm3-built .ko
# files until it is rebuilt, so checking vermagic is not a formality - it is
# the difference between graphics and no graphics on the new kernel.
for k in nvidia nvidia-modeset nvidia-drm nvidia-uvm nvidia-peermem; do
  [ -f "$NVSRC/$k.ko" ] || die "missing $NVSRC/$k.ko - build it first with
       make -C $NVSRC SYSSRC=$KSRC modules"
  grep -q "vermagic: *$KVER " <<<"$(modinfo "$NVSRC/$k.ko")" \
    || die "$k.ko was built for a different kernel, not $KVER - rebuild it"
done
[ -f "$NEWGRUB" ] || die "no new grub.cfg at $NEWGRUB"
avail=$(df -k /boot | awk 'NR==2{print $4}')
[ "$avail" -gt 120000 ] || die "/boot has only ${avail}K free; need ~120M"
command -v dracut >/dev/null || die "dracut not found"
echo "    bzImage $KVER, 5 NVIDIA modules at $KVER, /boot ${avail}K free - OK"

# ------------------------------------------------------------ kernel modules
say "Installing kernel modules to /lib/modules/$KVER"
make -C "$KSRC" modules_install

say "Installing NVIDIA 595.99.02 modules for $KVER"
make -C "$NVSRC" SYSSRC="$KSRC" modules_install

say "Running depmod"
depmod -a "$KVER"

say "Do the modules this kernel exists for actually resolve?"
# Two groups. The first is what pm4 ADDS - if any of these is unresolvable the
# rebuild achieved nothing. The second is what pm3 already had, because a new
# kernel that gains AMD support and loses the cameras is not an improvement.
added="amdgpu radeon kvm-amd k10temp i2c-piix4 ccp spi-amd amd-pmc amd_sfh
       i2c-amd-mp2-pci snd-hda-codec-hdmi snd-pci-acp3x snd-rn-pci-acp3x
       snd-pci-acp5x snd-pci-ps snd-pci-acp7x snd-soc-acp-rt5645-mach"
kept="uvcvideo snd-usb-audio videobuf2-v4l2 nvidia i915 xe snd-hda-intel"
bad=""
for m in $added $kept; do
  modinfo -k "$KVER" "$m" >/dev/null 2>&1 || bad="$bad $m"
done
[ -z "$bad" ] || die "these do not resolve in the installed $KVER tree:$bad"
printf '    all %s added and %s kept modules resolve - OK\n' \
       "$(echo $added | wc -w)" "$(echo $kept | wc -w)"
# PINCTRL_AMD is =y, so it is not a module at all - look for it in the image.
grep -q '^CONFIG_PINCTRL_AMD=y' "$KSRC/.config" \
  && echo "    PINCTRL_AMD is built in (not a module), as intended"

# -------------------------------------------------------------------- kernel
say "Installing kernel image"
install -m 755 "$KSRC/arch/x86/boot/bzImage" "$BOOTDIR/vmlinuz-$KVER.efi"
install -m 644 "$KSRC/System.map" "/boot/System.map-$KVER"
install -m 644 "$KSRC/.config"    "/boot/config-$KVER"
ls -la "$BOOTDIR/vmlinuz-$KVER.efi"

# ----------------------------------------------------------------- initramfs
# dracut will print:  Module 'systemd-battery-check' depends on module
# 'systemd', which can't be installed.  That is the intended consequence of
# omitting the systemd module on purpose (see /etc/dracut.conf.d); dracut
# carries on and the image is fine.
say "Building initramfs (uses /etc/dracut.conf.d/10-athenadria.conf)"
dracut --force --kver "$KVER" "$BOOTDIR/initramfs-$KVER.img"
ls -la "$BOOTDIR/initramfs-$KVER.img"

say "Verifying the initramfs can actually unlock the root filesystem"
# The failure the dracut policy file warns about: a bad run can silently omit
# cryptsetup, producing an image that cannot unlock root at all.
#
# Capture the listing ONCE into a file, then grep the file. Do NOT pipe
# lsinitrd into `grep -q`: grep -q exits at the first match, lsinitrd takes
# SIGPIPE, the pipeline returns 141, and under `set -o pipefail` every check
# then "fails" precisely because it matched. That produced a false alarm on
# 2026-10-07 claiming a perfectly good image was missing all five items - and
# the same mistake cost two runs again on 2026-10-14 in a different script.
lst=$(mktemp)
trap 'rm -f "$lst"' EXIT
lsinitrd "$BOOTDIR/initramfs-$KVER.img" > "$lst"
entries=$(wc -l < "$lst")
[ "$entries" -gt 500 ] || die "lsinitrd listed only $entries entries; the image looks truncated"

missing=""
for pat in sbin/cryptsetup lvm btrfs BT_RAM_CODE_MT7925 regulatory.db; do
  grep -q "$pat" "$lst" || missing="$missing $pat"
done
if [ -n "$missing" ]; then
  die "initramfs is missing:$missing - do NOT reboot into pm4. Delete
       $BOOTDIR/initramfs-$KVER.img and investigate; grub.cfg has not been
       touched yet, so pm3 is still the default."
fi
echo "    $entries entries; cryptsetup, lvm, btrfs, MT7925 BT firmware and"
echo "    regulatory.db all present - OK"

# ---------------------------------------------------------------------- grub
say "Updating grub.cfg (pm4 becomes entry 0 / default; pm3 becomes entry 1)"
cp -a /boot/grub/grub.cfg "/boot/grub/grub.cfg.bak-$(date +%Y%m%d-%H%M%S)"
install -m 644 "$NEWGRUB" /boot/grub/grub.cfg
grep -n 'menuentry' /boot/grub/grub.cfg

say "Done."
cat <<'NEXT'

Reboot to pick up pm4. It is GRUB entry 0 (the default); entry 1 is pm3, which
is untouched and runs everything this laptop uses - pick it if pm4 misbehaves.

After booting into pm4, the things to check are mostly that NOTHING CHANGED,
because this machine has no AMD hardware:

    uname -r                      # expect 7.2.8-pm4
    nvidia-smi                    # the rebuilt NVIDIA modules loaded
    ls /dev/video*                # both cameras still there
    aplay -l                      # HDA cards, plus any USB audio
    lsmod | grep -E 'i915|xe|nvidia'

Then the one thing pm4 adds that THIS machine can actually show, display
audio - plug in a monitor or TV over HDMI or DisplayPort and look for it:

    aplay -l | grep -i hdmi       # expect an HDMI device now, where pm3 had none
    lsmod | grep snd_hda_codec_hdmi

The AMD half cannot be tested here. What can be checked is that the modules
are present and would load on hardware that has it:

    modinfo -k 7.2.8-pm4 amdgpu | head -5
    modinfo -k 7.2.8-pm4 amdgpu | grep -c ^firmware
    athenadria-drivers --cpu amd --gpu amd --family 25
NEXT
