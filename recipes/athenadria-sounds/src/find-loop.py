#!/usr/bin/env python3
# Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
# Originally created by The Athenadria Project.
"""Report the period of an audio file that is one sound repeated back to back.

WHY THIS EXISTS
---------------
The sources supplied for Athenadria's startup and shutdown sounds are ~12s of
audio followed by ~36s of digital silence. The silence is obvious padding and
the recipe already trims it. What is NOT obvious from looking at a waveform is
that the remaining 12s is the 6s sound played TWICE - seconds 6-12 are seconds
0-6 again. Shipping that gave a startup and a shutdown sound that played
themselves over and over and then stopped, which is exactly what it sounded
like.

HOW IT DECIDES
--------------
It computes the normalised cross-correlation of the file against itself at
every delay, and reports the shortest delay that scores at least 0.999. Audio
that is literally the same recording again scores ~1.0: the real sources score
0.99998, the remaining 0.00002 being mp3 quantisation noise. The two musical
halves WITHIN one 6s period score 0.407, so "a repeat" and "merely similar
music" are nowhere near each other and the threshold is not a fine judgement.

Two things that look like they would work and do not:

  - Comparing bytes. The sources are mp3, so the two copies decode to
    different samples. Correlation is the test that survives a lossy codec.

  - Assuming the file is a whole number of periods and testing only len/2,
    len/3, len/4. The first version of this script did that and reported NO
    LOOP on the very file that proved the bug: silence-trimming had left it
    11.77s long, so len/2 was 5.886s and the true 6.000s period was never
    tested. The period has to be searched for, not divided out.

The search is exact rather than sampled, and cheap, because the dot product of
the file with itself delayed by n IS its autocorrelation, which numpy gets by
FFT in one pass. The per-delay norms come from a cumulative sum of squares.

LIMITS, STATED PLAINLY
----------------------
A sound that is genuinely a held tone or a tight ostinato correlates with
itself at many delays and would be reported as a loop. That is a real false
positive, so the recipe lets it be switched off per sound with a marker file
rather than pretending this is infallible.

Prints the period in seconds if the file is a repeat, prints nothing if it is
not. Exit status is 0 either way. An unreadable file, or a missing numpy,
exits 1 - a build that cannot run this check must stop, not quietly ship a
sound that plays twice.
"""

import subprocess
import sys

import numpy as np

RATE = 16000          # ample for a correlation, and keeps the FFT small
THRESHOLD = 0.999     # measured: real repeat 0.99998, similar-but-not 0.407
MIN_PERIOD = 1.0      # below this, "a loop" stops being a meaningful claim
MIN_OVERLAP_S = 2.0   # a match on a sliver of audio is not evidence
MIN_OVERLAP_FRAC = 0.25


def decode(path):
    """Decode to mono 16kHz signed 16-bit via ffmpeg, as a float array."""
    out = subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-i", path,
         "-ac", "1", "-ar", str(RATE), "-f", "s16le", "-"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    if out.returncode != 0:
        sys.stderr.write(out.stderr.decode("utf-8", "replace"))
        sys.exit(1)
    return np.frombuffer(out.stdout, dtype="<i2").astype(np.float64)


def main():
    if len(sys.argv) != 2:
        sys.stderr.write("usage: find-loop.py <audiofile>\n")
        return 2

    x = decode(sys.argv[1])
    n = x.size
    if n < int(MIN_PERIOD * 2 * RATE):
        return 0

    # The overlap left at delay `lag` is n - lag samples. Require it to be a
    # real piece of audio, which caps how long a period may be considered.
    min_overlap = max(int(MIN_OVERLAP_S * RATE), int(MIN_OVERLAP_FRAC * n))
    min_lag = int(MIN_PERIOD * RATE)
    max_lag = n - min_overlap
    if max_lag <= min_lag:
        return 0

    # Dot product of x[0:n-lag] with x[lag:n], for every lag at once: that is
    # the autocorrelation, so take it by FFT rather than lag by lag.
    size = 1 << int(np.ceil(np.log2(2 * n)))
    spec = np.fft.rfft(x, size)
    acf = np.fft.irfft(spec * np.conjugate(spec), size)[:n]

    # Norms of the two overlapping windows at each lag, from a running total.
    cum = np.concatenate(([0.0], np.cumsum(x * x)))
    lags = np.arange(min_lag, max_lag + 1)
    head = cum[n - lags]              # sum of squares of x[0 : n-lag]
    tail = cum[n] - cum[lags]         # sum of squares of x[lag : n]

    denom = np.sqrt(head * tail)
    good = denom > 0                  # a silent window is not a match
    score = np.zeros(lags.size)
    score[good] = acf[lags][good] / denom[good]

    hit = np.flatnonzero(score >= THRESHOLD)
    if hit.size:
        # Shortest period first: audio repeated four times is also audio
        # repeated twice, and the shortest true period is the one sound.
        print("%.6f" % (lags[hit[0]] / float(RATE)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
