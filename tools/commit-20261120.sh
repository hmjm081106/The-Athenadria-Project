#!/bin/bash
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
# Commit 2026-11-20s work, one commit per piece. Run it yourself, as
# athenadriauser, in the repo:   bash tools/commit-20261120.sh
# (It leaves out older uncommitted work: recipes/athenutilis, gcc-ada,
# minerva-fs and athenadria-shell/src/warmup.c - commit those as you decide.)
set -euo pipefail
cd "$(dirname "$0")/.."
git add recipes/aegis
git commit -m "aegis: 0.6-3 -- shared libraries, C calls, variadic and data exports, aegis check"
git add recipes/vesta
git commit -m "vesta: 0.3-6 -- Athenadria's init and its helpers, in place of systemd"
git add recipes/victoria
git commit -m "victoria: 0.3-1 -- the Athenadria bootloader, now starting Linux"
git add recipes/athenadria-tuning/recipe
git commit -m "athenadria-tuning: 1.0-2 -- no systemd service; vesta-dev sets bfq"
git add recipes/leaena
git commit -m "leaena: 1.0-16 -- sized to the screen (330 px tall on 1080 lines)"
git add recipes/aegis-understanding
git commit -m "aegis-understanding: 0.1-1 -- the IDE for Aegis"
git add recipes/nvidia-driver
git commit -m "nvidia-driver: 595.99.02-1 -- NVIDIA user-space for the open kernel modules"
git add bin lib tests/test_boot.py tests/test_disk.py tests/test_system.py \
        tests/guided-install-test.py tests/vm-install-test.sh STAGE0.sha256sums \
        recipes/athenadria-installer tools/commit-20261120.sh
git commit -m "installer: one guided installer; Victoria, Vesta, no systemd or GRUB"
git log --oneline -8
