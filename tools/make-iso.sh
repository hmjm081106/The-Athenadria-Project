#!/bin/bash
# Build a bootable Athenadria ISO: a live system that carries its own
# installer, its package cache and its recipe store.
#
#   sudo bash tools/make-iso.sh --dry-run      measure, build nothing
#   sudo bash tools/make-iso.sh                build it
#   sudo bash tools/make-iso.sh --out /path/athenadria.iso
#   sudo bash tools/make-iso.sh --overlay DIR   add DIR's tree to the image only
#
# WHAT COMES OUT
#
# A hybrid ISO that boots on BIOS and UEFI. It holds a squashfs of this root
# filesystem, so the installed-from medium is the system itself rather than a
# reconstruction of it. Because /var/cache/minerva/packages and
# /var/lib/minerva/recipes are inside that squashfs, a machine installed from
# this ISO can reinstall and rebuild packages - which the USB install could
# never do, and which transfer-to-disk.sh existed to work around.
#
# HOW THE LIVE BOOT WORKS
#
# dracut's dmsquash-live finds LiveOS/squashfs.img on the medium. A squashfs
# whose root contains /usr is used directly as the read-only root with an
# overlayfs on top (dmsquash-live-root.sh:352) - there is no nested ext4
# rootfs.img, and this script must not create one.
#
# WHAT IS DELIBERATELY LEFT OUT, AND WHY
#
# An ISO is a thing you hand to another machine, so everything that
# identifies or authenticates THIS machine is excluded:
#
#   ~/.ssh, /root/.ssh          the GitHub deploy key among them
#   /etc/wireguard              the VPN's private keys
#   /etc/NetworkManager/...     wifi pre-shared keys
#   /etc/ssh/ssh_host_*         host keys must be unique per machine; shipping
#                               them would give every install the same identity
#   ~/.config/mozilla           cookies, saved logins, history
#   /var/log, /var/tmp          this machine's history, not its configuration
#
# /home is excluded WHOLESALE and then rebuilt from rice/home/ - the snapshot
# tools/export-home-rice.py makes, which is the HOME_SKELETON allowlist and
# nothing else. That inverts the risk: instead of listing what to remove from
# a home full of personal data and hoping the list is complete, only what is
# named gets in.
#
# WHAT IS ADDED THAT THIS MACHINE DOES NOT HAVE
#
# The ISO is squashed from this machine, but it is for others. Two things go
# into the IMAGE ONLY, never onto this running system:
#
#   live/nvidia-etc/   NVIDIA's /etc config (modules-load, modprobe options,
#                      the Vulkan and OpenCL ICDs, the suspend/resume units'
#                      wants-links). Every path is named for the vendor, so
#                      the installer's ETC_NVIDIA rule drops them on a target
#                      with no NVIDIA card.
#   --overlay DIR      build outputs, e.g. boot/System.map-<kver> and
#                      usr/lib/modules/<kver>/extra/nvidia*.ko from a rebuilt
#                      kernel tree (tools/build-iso-overlay.sh makes it).
#
# The upstream source tarballs are not carried. Reinstalling from the package
# cache works with no network; BUILDING a recipe still fetches its source, so
# a from-source rebuild on a fresh install needs one.
set -euo pipefail

REPO="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"
WORK=/var/tmp/athenadria-iso
OUT=""
LABEL=ATHENADRIA
DRY=0
KEEP_SQUASH=0
OVERLAY=""

while [ $# -gt 0 ]; do
    case "$1" in
        --work)  WORK="${2:?--work needs a path}"; shift 2 ;;
        --out)   OUT="${2:?--out needs a path}"; shift 2 ;;
        --label) LABEL="${2:?--label needs a value}"; shift 2 ;;
        --dry-run) DRY=1; shift ;;
        --keep-squashfs) KEEP_SQUASH=1; shift ;;
        --overlay) OVERLAY="$(readlink -f "${2:?--overlay needs a path}")"; shift 2 ;;
        -h|--help) sed -n '2,64p' "$0"; exit 0 ;;
        *) echo "unknown argument: $1" >&2; exit 1 ;;
    esac
done

KVER="$(uname -r)"
[ -n "$OUT" ] || OUT="$WORK/athenadria-${KVER}-$(date +%Y%m%d).iso"
ISODIR="$WORK/iso"
SQUASH="$ISODIR/LiveOS/squashfs.img"
PF="$WORK/pseudo-files"

step() { printf '\n=== %s ===\n' "$1"; }
die()  { echo "make-iso: $*" >&2; exit 1; }

# The root check deliberately comes AFTER --dry-run exits. Measuring what an
# ISO would contain needs no privilege, and requiring sudo to answer "how big
# would it be, and is anything missing" meant the preflight could never be
# exercised except on a real build.
step "0. preflight"
for t in mksquashfs dracut grub-mkrescue xorriso mformat; do
    command -v "$t" >/dev/null || die "missing tool: $t"
done
# grub-mkrescue silently produces a BIOS-only ISO if the EFI target is absent,
# and the failure only shows up on the machine you were trying to install.
for d in /usr/lib/grub/x86_64-efi /usr/lib/grub/i386-pc; do
    [ -d "$d" ] || die "missing grub target: $d (the ISO would not boot everywhere)"
done
KERNEL=""
for cand in "/boot/athenadria/vmlinuz-${KVER}.efi" "/boot/athenadria/vmlinuz-${KVER}" \
            "/boot/vmlinuz-${KVER}"; do
    [ -f "$cand" ] && { KERNEL="$cand"; break; }
done
[ -n "$KERNEL" ] || die "no kernel image found for ${KVER}"
[ -d "$REPO/rice/home" ] || die "rice/home is missing - run tools/export-home-rice.py --apply first"
# staging-root is .gitignore'd, so a fresh clone does not have it. The repo
# ships the script that builds it, and that script defaults to exactly this
# directory, so generate it rather than making the ISO unbuildable from a
# clean checkout.
if [ ! -d "$REPO/live/staging-root" ]; then
    echo "  live/staging-root absent; generating it"
    ( cd "$REPO/live" && ./install-live-autostart.sh >/dev/null )
    [ -d "$REPO/live/staging-root" ] || die "could not generate live/staging-root"
fi
# The installer's boot stage copies /boot/System.map-<kver> and refuses the
# kernel without it (tests/test_boot.py: "7.2.8-pm6 is installable"). This box
# has none for pm6, so it has to come from the overlay; an ISO that cannot
# finish an install is not worth 40 minutes of mksquashfs.
SYSMAP=""
for cand in "/boot/System.map-${KVER}" "${OVERLAY:+$OVERLAY/boot/System.map-${KVER}}"; do
    [ -n "$cand" ] && [ -s "$cand" ] && { SYSMAP="$cand"; break; }
done
[ -n "$SYSMAP" ] || die "no System.map-${KVER} in /boot or --overlay: the installer would refuse this kernel"
NVKO=""
if [ -n "$OVERLAY" ]; then
    [ -d "$OVERLAY" ] || die "--overlay $OVERLAY is not a directory"
    NVKO=$(find "$OVERLAY/usr/lib/modules/${KVER}" -name 'nvidia.ko*' 2>/dev/null | head -1)
fi
if [ -n "$NVKO" ]; then
    # A module whose vermagic differs from the kernel's is refused at load,
    # which on the target means a black screen. Compare with a module this
    # kernel already loads, not with a string typed here.
    ref=$(find "/usr/lib/modules/${KVER}/kernel" -name '*.ko*' -print -quit)
    want=$(modinfo -F vermagic "$ref")
    have=$(modinfo -F vermagic "$NVKO")
    [ "$have" = "$want" ] || die "nvidia.ko vermagic '$have' != kernel's '$want'"
fi
echo "  repo     $REPO"
echo "  kernel   $KERNEL"
echo "  sysmap   $SYSMAP"
echo "  nvidia   ${NVKO:-not included - this ISO cannot drive an NVIDIA GPU}"
echo "  work     $WORK"
echo "  output   $OUT"

# The squashfs is written INTO $WORK, so $WORK must not be inside what is
# being squashed, or the build feeds on itself. /var/tmp is excluded below,
# which covers the default; anywhere else has to be checked.
case "$WORK" in
    /var/tmp/*|/tmp/*) ;;
    *) echo "  NOTE: --work is outside /var/tmp; it is excluded explicitly" ;;
esac

avail=$(df --output=avail -BG "$(dirname "$WORK")" 2>/dev/null | tail -1 | tr -dc '0-9')
echo "  free     ${avail}G where the work directory goes"
[ "${avail:-0}" -ge 25 ] || die "need at least 25G free, have ${avail}G"

step "0b. no file claimed by two archives"
python3 -I "$REPO/tools/check-archive-overlap.py" \
    || die "the package cache would stop the installer at stage 2 - re-export the older package"

step "1. what goes in"
# `du` exits non-zero on any unreadable directory, and under `set -o pipefail`
# that makes the whole pipeline fail - so a plain `du ... || echo '?'` appends
# a stray "?" to a perfectly good number. Measure first, then report.
measure() {                     # $1 = path -> size in KiB, 0 if unreadable
    # `|| true` on the ASSIGNMENT, not inside the pipeline. du exits non-zero
    # whenever it meets a directory it cannot read, and under `set -o pipefail`
    # that fails the substitution and `set -e` then kills the script - which is
    # exactly what happened here, silently, after the first attempt only
    # papered over the stray output it produced.
    local out=""
    out=$(du -sxk "$1" 2>/dev/null | head -1) || true
    out=${out%%[!0-9]*}
    printf '%s' "${out:-0}"
}
human() { numfmt --to=iec --suffix=B --format='%.1f' $(( $1 * 1024 )); }

root_kb=$(measure /)
cache_kb=$(measure /var/cache/minerva/packages)
recipes_kb=$(measure /var/lib/minerva/recipes)
# Everything that is not the package cache is ordinary files and compresses
# well; the cache is 325 .mnv.zst archives that are ALREADY compressed and
# will not shrink again. Estimating them together is what made the first
# guess at this ISO's size wrong by half.
rest_kb=$(( root_kb - cache_kb ))
est_kb=$(( cache_kb + rest_kb / 3 ))

echo "  root filesystem        $(human $root_kb) (/home excluded)"
echo "    of which cache       $(human $cache_kb)  already compressed, will not shrink"
echo "    of which the rest    $(human $rest_kb)  compresses roughly 3:1"
echo "  recipe store           $(human $recipes_kb)"
echo "  ESTIMATED ISO          ~$(human $est_kb)   (a rough figure, not a promise)"
echo "  home skeleton          $(find "$REPO/rice/home" -type f | wc -l) files from rice/home"
echo "  installer              $(find "$REPO/live/staging-root" -type f -o -type l | wc -l) files from live/staging-root"

if [ "$DRY" = 1 ]; then
    echo
    echo "dry run: nothing was built. Drop --dry-run to build (needs root)."
    exit 0
fi

[ "$(id -u)" = 0 ] || die "needs root to build: sudo bash $0"

if [ "$SYSMAP" != "/boot/System.map-${KVER}" ]; then
    step "1b. does the rebuilt System.map describe THIS kernel?"
    # It came from a rebuilt tree, so prove it against the live symbol table
    # (root-only: kptr_restrict hides addresses from users). Every uniquely
    # named text symbol must sit at the same offset from _stext in both; KASLR
    # moves the base, not the layout. One mismatch means a different build.
    # The hardening sysctl sets kptr_restrict=2, which hides addresses even
    # from root: drop it to 1 only long enough to snapshot, then put it back.
    mkdir -p "$WORK"
    kr=$(cat /proc/sys/kernel/kptr_restrict)
    echo 1 > /proc/sys/kernel/kptr_restrict
    cat /proc/kallsyms > "$WORK/kallsyms"
    echo "$kr" > /proc/sys/kernel/kptr_restrict
    python3 -I - "$SYSMAP" "$WORK/kallsyms" <<'PY' || die "System.map does not match the running kernel"
import sys
def table(lines, cols):
    seen, dup = {}, set()
    for l in lines:
        p = l.split()
        if len(p) != cols or p[1] not in ("T", "t"):
            continue
        if p[2] in seen:
            dup.add(p[2])
        seen[p[2]] = int(p[0], 16)
    return {n: a for n, a in seen.items() if n not in dup}
m = table(open(sys.argv[1]), 3)
k = table(open(sys.argv[2]), 3)            # 3 columns: built-in, not modules
if not k.get("_stext"):
    sys.exit("  /proc/kallsyms shows no addresses - run as root")
off = k["_stext"] - m["_stext"]
common = [n for n in m if n in k]
bad = [n for n in common if k[n] - m[n] != off]
print(f"  {len(common)} symbols compared, {len(bad)} at a different offset")
sys.exit(1 if bad or len(common) < 10000 else 0)
PY
    rm -f "$WORK/kallsyms"
fi
mkdir -p "$ISODIR/LiveOS" "$ISODIR/boot/grub" "$WORK"

step "2. the live initramfs"
# --no-hostonly is the whole point: a host-only initramfs contains only the
# drivers THIS machine needs, and the ISO is for other machines. Without it
# the server boots to a dracut shell with no disk driver.
# A cached initramfs is only worth reusing if it is a GOOD one. The first
# run of this script left behind a 37MB image that dracut had refused to
# finish, and the next run happily reused it - the existence of the file
# said nothing about whether it could boot. Validate before trusting it.
# No pipeline here, deliberately. `lsinitrd ... | grep -q` looks obvious and
# is wrong under `set -o pipefail`: grep -q exits at the first match, lsinitrd
# gets SIGPIPE, and the pipeline reports failure BECAUSE the string was found.
# That is a race - it passed 60 consecutive runs here and still failed in the
# real build - and it condemned a perfectly good initramfs twice. Read the
# listing into a variable, ignore lsinitrd's exit status, and match in bash.
live_hook_present() {
    local listing
    listing=$(lsinitrd "$1" 2>/dev/null) || true
    case "$listing" in
        *dmsquash-live-root*) return 0 ;;
        *)                    return 1 ;;
    esac
}
if [ -f "$WORK/initramfs.img" ] && live_hook_present "$WORK/initramfs.img"; then
    echo "  reusing $WORK/initramfs.img (delete it to rebuild)"
else
    if [ -f "$WORK/initramfs.img" ]; then
        echo "  cached initramfs has no dmsquash-live hook - discarding it"
        rm -f "$WORK/initramfs.img"
    fi
    # --add-drivers names some things this kernel has BUILT IN
    # (CONFIG_SQUASHFS, ISO9660_FS, BLK_DEV_LOOP, USB_STORAGE and USB_UAS are
    # all =y here, confirmed in /proc/filesystems). dracut ignores a driver it
    # cannot find as a module, so listing them costs nothing and keeps the
    # list correct for a kernel built with them as modules. Only overlay and
    # nvme are actually =m and actually get copied in.
    # Athenadria's initramfs is deliberately systemd-free: 10-athenadria.conf
    # omits "systemd". But dracut ships a growing family of systemd-* modules,
    # and any one of them that is NOT omitted still declares a dependency on
    # "systemd", at which point dracut refuses to build - and still exits 0.
    # systemd-battery-check did exactly that. Omitting the whole family by
    # enumerating it keeps this correct as dracut adds more of them.
    sd_omit=$(find /usr/lib/dracut/modules.d -maxdepth 1 -mindepth 1 -type d \
                -printf '%f\n' 2>/dev/null \
              | sed 's/^[0-9]*//' \
              | grep -E '^(systemd|dracut-systemd)' | sort -u | tr '\n' ' ')
    echo "  omitting systemd modules: ${sd_omit:-(none found)}"
    dracut --force --no-hostonly --no-hostonly-cmdline \
           --omit "$sd_omit" \
           --add "dmsquash-live" \
           --add-drivers "squashfs overlay loop iso9660 usb_storage uas nvme sd_mod ahci" \
           "$WORK/initramfs.img" "$KVER" 2>&1 | sed 's/^/  /'
    [ -f "$WORK/initramfs.img" ] || die "dracut produced no initramfs"
fi

# Without this hook the initramfs cannot find a live medium at all and drops
# to a dracut shell on the target machine. dracut reports success even when a
# module it was asked for was skipped, so the presence of the module is
# checked rather than dracut's exit status.
live_hook_present "$WORK/initramfs.img" \
    || die "the initramfs has no dmsquash-live hook - it could not boot the ISO"
echo "  dmsquash-live hook present"
install -Dm644 "$WORK/initramfs.img" "$ISODIR/boot/initramfs.img"
install -Dm644 "$KERNEL" "$ISODIR/boot/vmlinuz"
echo "  kernel + initramfs staged ($(du -sh "$ISODIR/boot" | cut -f1))"

step "3. the pseudo-file list"
# Files that must exist in the live root but must NOT be created on this
# running machine. /etc/athenadria/live-installer in particular ARMS the
# autostart installer: writing it here would mean this laptop launches a disk
# installer at its next boot. mksquashfs's pseudo definitions put the file in
# the image only, which is why the whole live overlay is built this way.
: > "$PF"
# $1 = source dir, $2 = destination prefix in the image, $3/$4 = uid/gid.
# Ownership is a parameter rather than something patched in afterwards: an
# earlier version rewrote the uid with sed over the finished list, which is
# the sort of thing that works until a path or a mode happens to look like
# the pattern.
emit_tree() {
    local src="$1" dst="$2" uid="$3" gid="$4" rel path mode
    # Parents first: a pseudo definition fails outright if its directory is
    # not defined yet, which is how the first version of this died.
    while IFS= read -r path; do
        rel="${path#"$src"}"; rel="${rel#/}"
        [ -z "$rel" ] && continue
        # pseudo names split on spaces: escape them ("Getting Started.txt")
        printf '%s/%s d 755 %s %s\n' "$dst" "${rel// /\\ }" "$uid" "$gid" >> "$PF"
    done < <(find "$src" -mindepth 1 -type d | sort)
    while IFS= read -r path; do
        rel="${path#"$src"}"; rel="${rel#/}"
        if [ -L "$path" ]; then
            printf '%s/%s s 777 %s %s %s\n' "$dst" "${rel// /\\ }" "$uid" "$gid" \
                   "$(readlink "$path")" >> "$PF"
        else
            mode=$(stat -c %a "$path")
            printf '%s/%s f %s %s %s cat %q\n' "$dst" "${rel// /\\ }" "$mode" \
                   "$uid" "$gid" "$path" >> "$PF"
        fi
    done < <(find "$src" -mindepth 1 \( -type f -o -type l \) | sort)
}

# The installer, its unit and the marker that arms it: root's, like the rest
# of /etc and /usr.
emit_tree "$REPO/live/staging-root" "" 0 0
# The six install stages and their library, which athenadria-guided runs. They
# live in the repository, under /home, which the image leaves out - without
# this the medium booted to an installer with nothing to install with.
INST="$WORK/installer-tree"
rm -rf "$INST"; mkdir -p "$INST/opt/athenadria-installer/bin" "$INST/opt/athenadria-installer/lib"
for s in disk packages extras system boot accounts stages drivers; do
    install -m 755 "$REPO/bin/athenadria-$s" "$INST/opt/athenadria-installer/bin/"
done
install -m 644 "$REPO"/lib/*.py "$INST/opt/athenadria-installer/lib/"
# lib/ imports `minerva` from its parent directory, as in the repository.
mkdir -p "$INST/opt/athenadria-installer/minerva"
install -m 644 "$REPO"/minerva/*.py "$INST/opt/athenadria-installer/minerva/"
emit_tree "$INST" "" 0 0
# NVIDIA's /etc config, and the build outputs this machine lacks. Image only.
emit_tree "$REPO/live/nvidia-etc" "" 0 0
[ -n "$OVERLAY" ] && emit_tree "$OVERLAY" "" 0 0
# The desktop rice, owned by the user the installer creates - root-owned
# config in a user's home means the live desktop cannot write its own state.
printf '/home d 755 0 0\n' >> "$PF"
printf '/home/athenadriauser d 755 1001 1001\n' >> "$PF"
emit_tree "$REPO/rice/home" "/home/athenadriauser" 1001 1001
echo "  $(wc -l < "$PF") pseudo definitions"

step "4. squashfs"
# zstd at 19: noticeably smaller than gzip and still fast to read at boot.
# -b 1M trades a little memory for a better ratio on a multi-GB image.
if [ "$KEEP_SQUASH" = 1 ] && [ -f "$SQUASH" ]; then
    echo "  reusing $SQUASH (--keep-squashfs)"
else
    rm -f "$SQUASH"
    mksquashfs / "$SQUASH" \
        -comp zstd -Xcompression-level 19 -b 1M \
        -noappend -no-recovery -wildcards -pf "$PF" \
        -e \
          proc sys dev run tmp mnt media lost+found \
          home \
          var/tmp var/log var/cache/minerva/sources sources \
          var/lib/systemd/coredump \
          'etc/ssh/ssh_host_*' etc/wireguard etc/NetworkManager/system-connections \
          root/.ssh root/.gnupg 'root/.*history' \
          'root/*' 'root/.*' .cache .ollama \
          etc/sudoers.d/zz-npw-rule 'etc/wpa_supplicant/*.conf' \
          etc/opt/ivpn/mutable \
          'var/lib/bluetooth/*' 'var/lib/NetworkManager/*' \
          var/lib/ollama/.ollama var/lib/sudo var/lib/systemd/random-seed \
          "${WORK#/}" \
        2>&1 | tail -6 | sed 's/^/  /'
    [ -f "$SQUASH" ] || die "mksquashfs produced no image"
fi
echo "  squashfs $(du -sh "$SQUASH" | cut -f1)"

step "5. prove the image before it is burned in"
# A squashfs that dmsquash-live cannot use produces a dracut shell on the
# target machine and nothing else. These are the three facts it depends on,
# checked here where they can still be fixed.
# The listing is taken ONCE, to a file, and every check greps that file.
#
# `unsquashfs -l ... | grep -q ...` is wrong under `set -o pipefail`, and it
# is how a perfectly good 15GB image was condemned with "the squashfs has no
# /usr": grep -q exits at the first match, unsquashfs takes SIGPIPE, and the
# pipeline reports failure BECAUSE the thing was found. The identical mistake
# had already been fixed in the initramfs check above; these four were missed
# because I fixed the instance in front of me instead of grepping for its
# siblings. grep against a FILE has no producer to kill, so it cannot happen.
#
# Listing a multi-GB image is not cheap either, and this does it once rather
# than five times.
LIST="$WORK/squashfs.list"
unsquashfs -l "$SQUASH" > "$LIST" 2>/dev/null || true
[ -s "$LIST" ] || die "could not list $SQUASH - it is not a readable squashfs"

grep -qx 'squashfs-root/usr' "$LIST" \
    || die "the squashfs has no /usr - dmsquash-live would refuse it"
grep -qx 'squashfs-root/etc/athenadria/live-installer' "$LIST" \
    || die "the live-installer marker is missing - the installer would not start"
for leak in 'squashfs-root/home/athenadriauser/.ssh' \
            'squashfs-root/etc/wireguard' \
            'squashfs-root/home/athenadriauser/.config/mozilla' \
            'squashfs-root/etc/sudoers.d/zz-npw-rule' \
            'squashfs-root/etc/wpa_supplicant/wpa_supplicant-wlp6s0.conf' \
            'squashfs-root/etc/opt/ivpn/mutable' \
            'squashfs-root/var/lib/NetworkManager/secret_key' \
            'squashfs-root/var/lib/ollama/.ollama/id_ed25519' \
            'squashfs-root/.ollama' \
            'squashfs-root/root/.mozilla'; do
    if grep -qx "$leak" "$LIST"; then
        die "SECRET LEAKED INTO THE IMAGE: ${leak#squashfs-root}"
    fi
done
grep -qx "squashfs-root/boot/System.map-${KVER}" "$LIST" \
    || die "System.map-${KVER} is not in the image - the installer would refuse the kernel"
grep -qx 'squashfs-root/opt/athenadria-installer/bin/athenadria-disk' "$LIST" \
    || die "the install stages are not in the image - the installer has nothing to run"
grep -qx 'squashfs-root/etc/modules-load.d/nvidia.conf' "$LIST" \
    || die "the NVIDIA /etc overlay is not in the image"
if [ -n "$NVKO" ]; then
    grep -qx "squashfs-root/usr/lib/modules/${KVER}/extra/nvidia.ko" "$LIST" \
        || die "nvidia.ko was staged but is not in the image"
fi
echo "  /usr present, installer armed, no secret path present"
echo "  System.map, NVIDIA config${NVKO:+ and nvidia.ko} present"

step "6. grub"
cat > "$ISODIR/boot/grub/grub.cfg" <<GRUBCFG
# Athenadria live medium.
#
# root=live:CDLABEL=$LABEL is what dmsquash-live parses; the label here and
# the -volid given to xorriso below MUST match, or the initramfs searches for
# a medium that does not exist and drops to a shell.
set default=0
set timeout=10

insmod all_video
insmod gfxterm
insmod regexp
insmod probe
# gfxterm with no font draws every letter as a box (the laptop showed a
# screen of them). Load the font first; without it stay on the text console.
if loadfont \$prefix/fonts/unicode.pf2; then
    terminal_output gfxterm
fi

# NOT root=live:CDLABEL. grub-mkrescue always adds an HFS+ partition that
# carries the same label, udev points /dev/disk/by-label/$LABEL at it, and
# this kernel has no hfsplus: dracut dies "unknown filesystem type 'hfsplus'"
# (first seen on the laptop, 2026-11-08). The ISO 9660 UUID is unique to the
# whole-disk filesystem (the HFS+ view has none), so read it off the disk GRUB
# booted from - partition stripped - and hand dracut that instead.
regexp --set=1:isodisk '^([^,]+)' "\$root"
probe --set=isouuid --fs-uuid "(\$isodisk)"
if [ -n "\$isouuid" ]; then
    set liveroot="live:UUID=\$isouuid"
else
    set liveroot="live:CDLABEL=$LABEL"
fi
export liveroot
# The image carries THIS machine's /etc/fstab and /etc/crypttab (the installer
# writes fresh ones for the target). Booted live, systemd waited for disks
# that exist only here and fell into emergency mode. Ignore both.
# And mask the desktop: athenadria-desktop-user runs Xorg on vt1, the same
# console the installer owns, and the desktop came up over it.
set livefix="fstab=no luks=no systemd.mask=athenadria-desktop-user.service"
export livefix

menuentry "Install Athenadria" {
    linux /boot/vmlinuz root=\$liveroot rd.live.image \$livefix quiet
    initrd /boot/initramfs.img
}

menuentry "Install Athenadria (verbose, for when it will not boot)" {
    linux /boot/vmlinuz root=\$liveroot rd.live.image \$livefix rd.debug rd.shell
    initrd /boot/initramfs.img
}

menuentry "Boot from the first hard disk" {
    set root=(hd0)
    chainloader +1
}
GRUBCFG
echo "  grub.cfg written, label $LABEL"

step "7. the ISO"
rm -f "$OUT"
# -iso-level 3: plain ISO 9660 caps a file at 4GiB and squashfs.img is ~16GB.
# Level 3 stores it in several extents; the Linux isofs driver reads those.
# No `--` before it: grub-mkrescue hands what follows `--` to xorriso's
# native mode, which does not know -iso-level.
grub-mkrescue -o "$OUT" "$ISODIR" --volid "$LABEL" -iso-level 3 2>&1 | sed 's/^/  /'
[ -f "$OUT" ] || die "grub-mkrescue produced no ISO"

step "8. verify the ISO"
# xorriso writes its report to STDERR, so 2>&1 is load-bearing: sending
# stderr to /dev/null here parsed an empty volume id and aborted a finished
# build. Found by assembling a miniature ISO and running this check against
# it, which is the only reason it was not found after a 40-minute build.
vol=$(xorriso -indev "$OUT" -toc 2>&1 \
      | sed -n "s/.*Volume id *: *'\(.*\)'.*/\1/p" | head -1)
echo "  volume id    ${vol:-<none>}"
[ "$vol" = "$LABEL" ] || die "volume id is '${vol}', not '$LABEL' - dmsquash-live searches by CDLABEL and would find no medium"

# Both boot platforms must be present. A BIOS-only ISO installs happily from
# a legacy machine and then does nothing at all on a UEFI one, which is the
# kind of failure that only shows up on the machine you were trying to
# install - so it is asserted, not merely printed.
torito=$(xorriso -indev "$OUT" -report_el_torito plain 2>&1 || true)
printf '%s\n' "$torito" | sed -n '/El Torito images/,/^$/p' | sed 's/^/  /'
# Matched in bash rather than piped into grep -q, for the same reason as the
# squashfs checks above: a pipeline under pipefail can fail because the match
# was found.
_re_bios='El Torito boot img.*BIOS'
_re_uefi='El Torito boot img.*UEFI'
[[ $torito =~ $_re_bios ]] \
    || die "no BIOS boot image - this ISO would not boot a legacy machine"
[[ $torito =~ $_re_uefi ]] \
    || die "no UEFI boot image - this ISO would not boot a modern machine"
echo "  boot records BIOS and UEFI both present"
echo "  size         $(du -sh "$OUT" | cut -f1)"

printf '\nDone: %s\n' "$OUT"
printf 'Write it with:  dd if=%s of=/dev/sdX bs=4M status=progress oflag=sync\n' "$OUT"
printf 'Check the target device name twice; dd does not ask.\n'
