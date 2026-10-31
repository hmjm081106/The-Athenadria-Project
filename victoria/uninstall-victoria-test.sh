#!/bin/bash
# Undo install-victoria-test.sh: remove the Victoria test GRUB entry and its
# initramfs. Restores grub.cfg from the backup if present.
#   sudo bash uninstall-victoria-test.sh
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "run with sudo"; exit 1; }

ESP=/boot
GCFG="$ESP/grub/grub.cfg"

if [ -f "$GCFG.before-victoria" ]; then
    mv -f "$GCFG.before-victoria" "$GCFG"
    echo "restored grub.cfg from backup."
else
    # fall back to stripping just the Victoria menuentry block
    python3 - "$GCFG" <<'PY'
import sys, re
p = sys.argv[1]
s = open(p).read()
s = re.sub(r'\nmenuentry "Victoria \(test.*?\n\}\n', '\n', s, flags=re.S)
open(p, 'w').write(s)
PY
    echo "stripped the Victoria entry from grub.cfg."
fi

rm -f "$ESP/victoria-hwtest.cpio.gz"
echo "removed the test initramfs. Back to just Athenadria."
