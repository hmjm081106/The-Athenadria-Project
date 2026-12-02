#!/usr/bin/env python3
"""bash-oracle harness for ash.

Runs every case in cases.py under `bash -c` and `ash -c` and compares them:
stdout and exit status must be identical, and both shells must agree on
whether anything was written to stderr. bash is the oracle; "ash is ready
for stage N" means every case at stage <= N passes -- an empty diff, not a
feeling.

    tests/ash/oracle.py                     # gate = stage 1, ash from PATH
    tests/ash/oracle.py --ash ./ash         # test a fresh build
    tests/ash/oracle.py --stage 2 -v        # gate on stage 2, show every diff
    tests/ash/oracle.py --ash bash          # CONTROL: must pass 100%

Always run the control (--ash bash) after changing this file: a checker
that fails a perfect shell is a broken checker, not a broken shell.

Exit status: 0 if every gated case passes, 1 otherwise.

Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
Originally created by The Athenadria Project.
"""
import argparse
import os
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cases import CASES  # noqa: E402

TIMEOUT = 10


def run(shell, script):
    """Run script under `shell -c` in a fresh empty directory."""
    with tempfile.TemporaryDirectory(prefix="ash-oracle-") as d:
        env = {
            "PATH": "/usr/local/bin:/usr/bin:/bin",
            "HOME": d,
            "LC_ALL": "C",
            "TERM": "dumb",
        }
        try:
            p = subprocess.run([shell, "-c", script], cwd=d, env=env,
                               stdin=subprocess.DEVNULL, capture_output=True,
                               timeout=TIMEOUT)
            return p.returncode, p.stdout, p.stderr
        except subprocess.TimeoutExpired:
            return "timeout", b"", b"(timed out)"


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--ash", default="ash", help="shell under test (default: ash on PATH)")
    ap.add_argument("--oracle", default="bash", help="reference shell (default: bash)")
    ap.add_argument("--stage", type=int, default=1, help="gate stage (default: 1)")
    ap.add_argument("-v", "--verbose", action="store_true",
                    help="also show failures above the gate stage")
    a = ap.parse_args()

    for sh in (a.ash, a.oracle):
        if shutil.which(sh) is None and not os.access(sh, os.X_OK):
            sys.exit(f"oracle: no such shell: {sh}")

    by_stage = {}       # stage -> [passed, total]
    gate_fail = []
    later_fail = []
    for stage, script in CASES:
        want = run(a.oracle, script)
        got = run(a.ash, script)
        ok = (got[0] == want[0] and got[1] == want[1]
              and bool(got[2]) == bool(want[2]))
        s = by_stage.setdefault(stage, [0, 0])
        s[1] += 1
        if ok:
            s[0] += 1
        elif stage <= a.stage:
            gate_fail.append((stage, script, want, got))
        else:
            later_fail.append((stage, script, want, got))

    def show(stage, script, want, got):
        print(f"--- stage {stage}: {script!r}")
        for label, (rc, out, err) in (("bash", want), ("ash ", got)):
            print(f"    {label} rc={rc} out={out!r} err={err.decode(errors='replace').strip()!r}")

    for f in gate_fail:
        show(*f)
    if a.verbose:
        for f in later_fail:
            show(*f)

    print()
    for stage in sorted(by_stage):
        p, t = by_stage[stage]
        mark = "GATE" if stage <= a.stage else "    "
        print(f"  {mark} stage {stage}: {p:3d}/{t:<3d} {'ok' if p == t else ''}")
    print(f"\n  {a.ash} vs {a.oracle}: {len(gate_fail)} gate failure(s), "
          f"{len(CASES)} cases, gate = stage {a.stage}")
    return 1 if gate_fail else 0


if __name__ == "__main__":
    sys.exit(main())
