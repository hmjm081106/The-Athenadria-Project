#!/usr/bin/env bash
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
# Installs the archiver + image-viewer stack and fixes the PCManFM right-click
# menu icons. Run as root:   sudo bash tools/install-archiver-viewer.sh
#
# Builds/installs three new packages and rebuilds athenadria-rice so the new
# context-menu icons are package-owned (keeps `minerva verify` clean):
#   7zip       7-Zip 23.01 -> /usr/bin/7zz (+ 7z, 7za symlinks)   (7z backend)
#   xarchiver  GTK3 archive manager; libfm already registers it   (right-click Extract)
#   nsxiv      Imlib2 image viewer                                 (view/flip through images)
#   athenadria-rice  r5: adds edit-cut/copy/paste/delete/rename, document-new, system-run
#
# After this finishes, run the USER-session commands it prints (NOT as root).
set -u

REPO=/home/athenadriauser/src/athenadria

if [ "$(id -u)" != 0 ]; then
    echo "This part must run as root:  sudo bash $0" >&2
    exit 1
fi
cd "$REPO" || { echo "repo not found at $REPO" >&2; exit 1; }

build_install() {
    local recipe="$1"
    echo
    echo "=== minerva build --install $recipe ==="
    if ! minerva build --install "$recipe"; then
        echo "!! FAILED on $recipe - stopping so nothing half-installs." >&2
        exit 1
    fi
}

build_install recipes/7zip/recipe
build_install recipes/xarchiver/recipe
build_install recipes/nsxiv/recipe
build_install recipes/athenadria-rice/recipe     # r5: the missing menu icons

echo
echo "=== refresh icon caches + desktop database ==="
gtk-update-icon-cache -f /usr/share/icons/AthenadriaLapis || true
gtk-update-icon-cache -f /usr/share/icons/AthenadriaGold || true
update-desktop-database /usr/share/applications 2>/dev/null || true

echo
echo "=== sanity ==="
echo -n "  7zz:       "; command -v 7zz || echo MISSING
echo -n "  xarchiver: "; command -v xarchiver || echo MISSING
echo -n "  nsxiv:     "; command -v nsxiv || echo MISSING
echo "  minerva verify:"; minerva verify | tail -2

cat <<'EOF'

DONE (system side). Now run these in your own i3 session, NOT as root:

  # make nsxiv the default image viewer (double-click + "Open With")
  for m in image/png image/jpeg image/gif image/bmp image/webp \
           image/tiff image/x-xpixmap image/x-portable-pixmap; do
      xdg-mime default nsxiv.desktop "$m"
  done

  # restart PCManFM so GTK reloads the icon theme + sees the Extract menu
  pcmanfm --quit 2>/dev/null   # then just reopen your file manager normally

Then right-click an archive -> "Extract Here"/"Extract To", and the Cut/Copy/
Paste/Delete/Rename icons will be filled in.
EOF
