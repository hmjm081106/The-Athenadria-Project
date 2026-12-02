#!/bin/bash
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
# Build libcounter.so.1 from counter.aeg with aegis build --library, link
# a C program against it (and against its symbol versions), and run it:
# values both ways, C ints, Booleans, C strings, six values, dlvsym, and
# eight threads at once. Usage: tests/library/run.sh [AEGIS]
set -eu
cd "$(dirname "$0")"
aegis="$(realpath "${1:-../../aegis}")"
"$aegis" build --library libcounter.so.1 counter.aeg
cc -O2 -o use_counter use_counter.c -L. -l:libcounter.so.1 -pthread -ldl
LD_LIBRARY_PATH=. ./use_counter
