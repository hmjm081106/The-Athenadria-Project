#!/usr/bin/env bash
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
# RAM usage for the conky SYSTEM widget, as "used / total GiB".
# Referenced by conky.conf but never shipped in the rice package.
#
# "Used" is MemTotal - MemAvailable, which is what free(1) reports as used and
# what people actually mean: it counts reclaimable page cache as free, so the
# number matches the ${membar} drawn directly beneath it.

awk '
    /^MemTotal:/     { total = $2 }
    /^MemAvailable:/ { avail = $2 }
    END {
        if (total == 0) { print "N/A"; exit }
        printf "%.1f / %.1f GiB", (total - avail) / 1048576, total / 1048576
    }
' /proc/meminfo
