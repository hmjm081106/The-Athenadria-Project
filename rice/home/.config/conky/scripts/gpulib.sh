#!/usr/bin/env bash
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
# Shared GPU discovery for the conky widget scripts.
#
# the laptop is a hybrid laptop: Intel Arrow Lake iGPU drives the panel, the RTX 5060
# sits idle under PRIME render offload until something actually uses it. That
# matters here because conky polls these scripts on a timer, and nvidia-smi
# *wakes a suspended dGPU just by being run* — a widget in the corner of the
# screen would otherwise hold the discrete card at runtime-active forever and
# cost real battery life for numbers that read 0%.
#
# So: always check runtime_status via sysfs first (free, no wakeup) and only
# shell out to nvidia-smi when the card is already awake.

# Locate the discrete NVIDIA GPU, if there is one. Sets GPU_SYS, or leaves empty.
GPU_SYS=""
for _d in /sys/bus/pci/devices/*/; do
    [ "$(cat "$_d/vendor" 2>/dev/null)" = "0x10de" ] || continue
    case "$(cat "$_d/class" 2>/dev/null)" in
        0x03*) GPU_SYS="$_d"; break ;;
    esac
done

# "suspended" | "active" | "unknown"
nvidia_power_state() {
    [ -n "$GPU_SYS" ] || { echo unknown; return; }
    cat "$GPU_SYS/power/runtime_status" 2>/dev/null || echo unknown
}

# True only when it is safe AND useful to query nvidia-smi.
nvidia_awake() {
    [ -n "$GPU_SYS" ] || return 1
    command -v nvidia-smi >/dev/null 2>&1 || return 1
    [ "$(nvidia_power_state)" != "suspended" ]
}

# First AMD card exposing the busy/VRAM sysfs knobs (the rice came from an AMD
# desktop, so keep that path working).
amd_sys() {
    for d in /sys/class/drm/card*/device; do
        [ -r "$d/gpu_busy_percent" ] && { echo "$d"; return 0; }
    done
    return 1
}

# MiB -> GiB with one decimal.
mib_to_gib() { awk -v m="$1" 'BEGIN { printf "%.1f", m / 1024 }'; }

# nvidia-smi prints its failures to STDOUT, not stderr:
#   "NVIDIA-SMI has failed because it couldn't communicate with the NVIDIA
#    driver. Make sure that the latest NVIDIA driver is installed and running."
# so 2>/dev/null does not suppress it and a non-empty check happily accepts the
# whole paragraph and paints it into the widget. Validate the SHAPE of every
# value before using it, never merely that something came back.
is_num() { case "${1:-}" in ''|*[!0-9]*) return 1 ;; *) return 0 ;; esac; }

# Query nvidia-smi for one numeric field; prints nothing unless the result is
# actually a number.
nvidia_num() {
    local v
    v=$(nvidia-smi --query-gpu="$1" --format=csv,noheader,nounits 2>/dev/null \
        | head -1 | tr -d '[:space:]')
    is_num "$v" && printf '%s' "$v"
}
