#!/usr/bin/env python3
# Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
# SPDX-License-Identifier: MIT OR GPL-2.0-only
"""check-sat-anchors.py's self-test (sim-tools#25), with no simulator: a model
of a right harness passes every anchor, and each defect an anchor exists for
fails that anchor and says so. Exits non-zero on any failure."""

import contextlib
import importlib.util
import io
import itertools
import math
import re
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "check-sat-anchors.py"
spec = importlib.util.spec_from_file_location("check_sat_anchors", SCRIPT)
sat = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sat)

problems = []


def expect(name, ok):
    if not ok:
        problems.append(name)


def harness(
    pdr=100.0,
    torus=True,
    applied=1.0,
    extra_ms=0.0,
    reflood=1.0,
    jitter=0.0,
    noise=None,
    frozen=True,
):
    """isl-grid and leo-walker as the derivations say it is, with one thing wrong if asked."""

    def run(command):
        flags = dict(re.findall(r"--(\w+)=(\S+)", command))
        if command.startswith("leo-walker"):
            hops, ms = sat.s6_path(flags.get("pairs", "default"))
            delay = sat.delay_ms(hops, applied * ms / hops) + 2 * sat.GROUND_MS + extra_ms
            delay += 0 if frozen else 1.0
            return f"##RUN## 1 olsr 88.00 {delay:.2f} {delay:.2f} 2.40 0 0 0.02\n"
        rows, cols, time = int(flags["rows"]), int(flags["cols"]), float(flags["time"])
        arm, flows = flags["protocols"], int(flags["flows"])
        if rows == 1:
            hops, links = cols - 1, 2 * (cols - 1)
        else:
            hops = 2 if flows < rows * cols else sat.mean_hops(rows)
            if not torus:
                hops = 2 * (rows - 1) if flows < rows * cols else sat.mean_hops(rows, False)
            links = 4 * rows * cols
        delay = sat.delay_ms(hops, applied * float(flags["islDelayMs"])) + extra_ms
        delivered = 8 * flows * time * pdr / 100
        kbps = delivered * sat.IP_BYTES * 8 / 1000 / time
        nrl = reflood * links * time / delivered
        tail = f" {next(noise)}" if noise else ""
        return (
            f"##RUN## 1 {arm} {pdr:.2f} {delay:.2f} {delay:.2f} {kbps:.2f} {nrl:.2f} 1.00 "
            f"{jitter:.2f}{tail}\n"
        )

    return run


def verdict(runner, *argv):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = sat.main(["/nowhere", *argv], runner=runner)
    return code, {ln.split()[1] for ln in out.getvalue().splitlines() if ln.startswith("FAIL")}


expect("mean hops: 4x4, 6x6, 10x10 torus", [sat.mean_hops(n) for n in (4, 10)] == [2.0, 5.2])
expect("mean hops: an open 4x4 grid", sat.mean_hops(4, False) == 4.0)
expect("S6: one shortest path each", [sat.s6_path(p)[0] for p in sat.S6_PAIRS] == [1, 3])
at = sat.shell_positions()
in_plane = 2 * (sat.EARTH_KM + sat.SHELL["altitude"]) * math.sin(math.pi / sat.SHELL["sats"])
expect("S6: every satellite at its altitude", all(abs(math.hypot(*x) - 8371) < 1e-6 for x in at))
expect("S6: the in-plane link is the chord", abs(math.dist(at[0], at[1]) - in_plane) < 1e-6)
expect("one hop of 94 B at 10 Mbit/s", abs(sat.HOP_MS - 0.0752) < 1e-9)

expect("a right harness passes", verdict(harness()) == (0, set()))
for name, broken, want in (
    ("a lossy link", harness(pdr=99.0), {"S1"}),
    ("a delay that is not applied", harness(applied=0.0), {"S1", "S2", "S3", "S4", "S6"}),
    ("a delay applied by half", harness(applied=0.5), {"S1", "S2", "S3", "S4", "S6"}),
    ("a torus that does not wrap", harness(torus=False), {"S2", "S3", "S4"}),
    ("2 ms of queueing", harness(extra_ms=2.0), {"S1", "S2", "S4", "S6"}),
    ("a shell whose path is not the geometry's", harness(frozen=False), {"S6"}),
    ("a flooding control plane", harness(reflood=3.0), {"S8"}),
    ("missing hellos", harness(reflood=0.5), {"S8"}),
    ("jitter on a fixed path", harness(jitter=1.0), {"S2"}),
    ("a seed that does not repeat", harness(noise=itertools.count()), {"S5"}),
):
    code, failed = verdict(broken)
    expect(f"{name}: failed {sorted(failed)}, want {sorted(want)}", code == 1 and failed == want)

code, failed = verdict(lambda _command: "")
expect(f"a harness that prints nothing fails every anchor ({failed})", failed == set(sat.ANCHORS))
expect("--only runs the anchors named", verdict(harness(pdr=99.0), "--only", "S2,S3") == (0, set()))
expect(
    "S5 alone needs a result row",
    verdict(lambda _c: "##CONFIG## x\n", "--only", "S5") == (1, {"S5"}),
)
for bad in ("S9", ""):
    try:
        with contextlib.redirect_stderr(io.StringIO()):
            sat.main(["/nowhere", "--only", bad], runner=harness())
        expect(f"--only {bad!r} is refused", False)
    except SystemExit as e:
        expect(f"--only {bad!r} exits 2", e.code == 2)

if problems:
    print("\n".join(f"FAIL: {p}" for p in problems))
    sys.exit(1)
print("test_check_sat_anchors: ok")
