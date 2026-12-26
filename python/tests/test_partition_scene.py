#!/usr/bin/env python3
# Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
# SPDX-License-Identifier: MIT OR GPL-2.0-only
"""Self-test for the partition-merge family's scene (sim-tools#415), ported from
swarm-routing/AntHocNet tools/bench/test_partition_scene.py (AntHocNet #62).

`gen --seed 1` writes exactly the committed scenarios/partition-merge/fixtures/,
and the preset's node and flow counts are the scene's.

The bounded-control check is the regression gate for the #20/#45 storm class,
so it is tested on synthetic `# series` runs where the answer is known: a
plateau passes, a growing control rate fails, a crossing flow that delivers
while the field is split fails (the scene, not the protocol, is broken), and
--strict fails a crossing flow that never rejoins. The generator is checked
for the properties the checker relies on.

Run: python3 test_partition_scene.py     (no simulator, no network)
"""

import contextlib
import io
import itertools
import os
import sys
import tempfile
import tomllib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from ns3_tool import partition_scene as ps  # noqa: E402

FAMILY = os.path.join(HERE, "..", "..", "scenarios", "partition-merge")
CASES = []


def case(name):
    def deco(fn):
        CASES.append((name, fn))
        return fn

    return deco


def expect(cond, tag, detail=""):
    if not cond:
        print(f"FAIL {tag}: {detail}")
        sys.exit(1)


def scene(d, seed=1):
    with contextlib.redirect_stdout(io.StringIO()):
        ps.main(["gen", "--out", d, "--seed", str(seed)])
    return os.path.join(d, "partition.flows")


def series(path, ctrl_rate, rx_rate, proto="olsr"):
    """Write a 900 s run: ctrl_rate(t) and rx_rate(t, flow) in per-second units."""
    _, cross = ps.read_scene(os.path.join(os.path.dirname(path), "partition.flows"))
    ctrl, rx = 0.0, [0] * 10
    with open(path, "w") as f:
        for t in range(1, 901):
            ctrl += ctrl_rate(t)
            for j in range(10):
                rx[j] += rx_rate(t, j, j in cross)
            f.write(
                f"# series {proto} seed=1 t={t} ctrl={int(ctrl)} ant=0,0,0,0,0 "
                f"rx={','.join(str(x) for x in rx)}\n"
            )


def split(t):
    return any(n == "split" and t0 < t <= t1 for n, t0, t1 in ps.phases())


def run_check(flows, res, strict=False):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = ps.check(flows, res, [], strict)
    return rc, out.getvalue()


def honest_rx(t, j, crossing):
    return 0 if crossing and split(t) else 4


@case("the generator: 43 nodes, 10 flows with distinct destinations, 5 crossing")
def _gen():
    with tempfile.TemporaryDirectory() as d:
        flows = scene(d)
        ph, cross = ps.read_scene(flows)
        expect([p[0] for p in ph] == ["merged", "split"] * 3, "phases", ph)
        with open(flows) as f:
            rows = [line.split() for line in f if line.strip() and not line.startswith("#")]
        expect(len(rows) == 10, "flows", len(rows))
        expect(len({r[1] for r in rows}) == 10, "distinct-dst", rows)
        expect(len(cross) == 5, "cross", cross)
        team = ps.TEAM
        for j, r in enumerate(rows):
            s, dd = int(r[0]), int(r[1])
            expect(((s < team) != (dd < team)) == (j in cross), "cross-flag", (j, r))
            expect(s < 2 * team and dd < 2 * team, "no-bridge-endpoints", r)
        with open(os.path.join(d, "partition.ns2")) as f:
            ns2 = f.read()
        expect("$node_(42) set X_" in ns2 and "$node_(43)" not in ns2, "nodes", "")


@case("gen --seed 1 is the committed fixture, and the preset's counts are the scene's")
def _fixtures():
    with open(os.path.join(FAMILY, "preset.toml"), "rb") as f:
        values = {k: v["value"] for k, v in tomllib.load(f)["values"].items()}
    with tempfile.TemporaryDirectory() as d:
        scene(d)
        for name in ("partition.ns2", "partition.flows"):
            with (
                open(os.path.join(d, name), "rb") as got,
                open(os.path.join(FAMILY, "fixtures", name), "rb") as want,
            ):
                expect(got.read() == want.read(), "fixture", f"{name}: regenerate it")
        expect(values["nNodes"] == 2 * ps.TEAM + len(ps.BRIDGE_MERGED), "nNodes", values["nNodes"])
        expect(values["flows"] == 10, "flows", values["flows"])
        expect(values["time"] == ps.SIM_TIME, "time", values["time"])
        with tempfile.TemporaryDirectory() as other:
            scene(other, 2)
            with (
                open(os.path.join(d, "partition.ns2")) as a,
                open(os.path.join(other, "partition.ns2")) as b,
            ):
                expect(a.read() != b.read(), "seed", "seed 2 wrote seed 1's trace")


@case("the geometry: no team link crosses the gap, and the merged chain links it")
def _geometry():
    r = 300.0
    expect(ps.BOX_B[0] - ps.BOX_A[1] > r, "gap", "")
    chain = [ps.BOX_A[1]] + [x for x, _ in ps.BRIDGE_MERGED] + [ps.BOX_B[0]]
    expect(all(b - a < r for a, b in itertools.pairwise(chain)), "chain", chain)
    for x, _ in ps.BRIDGE_SPLIT:
        expect(x - ps.BOX_A[1] > r and ps.BOX_B[0] - x > r, "withdrawn", x)


@case("a protocol whose control plateaus while split passes")
def _plateau():
    with tempfile.TemporaryDirectory() as d:
        flows = scene(d)
        res = os.path.join(d, "r.txt")
        series(res, lambda t: 20 if split(t) else 10, honest_rx)
        rc, out = run_check(flows, res, strict=True)
        expect(rc == 0 and "PASS" in out, "plateau", out)


@case("a storm (control rate growing through the split) fails")
def _storm():
    with tempfile.TemporaryDirectory() as d:
        flows = scene(d)
        res = os.path.join(d, "r.txt")
        # The #45 shape: a flood toward unreachable destinations that feeds
        # on itself, so the rate climbs for the whole partition.
        series(res, lambda t: (10 + (t % 150)) if split(t) else 10, honest_rx)
        rc, out = run_check(flows, res)
        expect(rc == 1 and "FAIL (grows)" in out, "storm", out)


@case("a crossing flow delivering while split fails as a broken scene")
def _leak():
    with tempfile.TemporaryDirectory() as d:
        flows = scene(d)
        res = os.path.join(d, "r.txt")
        series(res, lambda t: 10, lambda t, j, c: 4)
        rc, out = run_check(flows, res)
        expect(rc == 1 and "scene geometry broken" in out, "leak", out)


@case("--strict fails a crossing flow that never rejoins; the default reports it")
def _rejoin():
    with tempfile.TemporaryDirectory() as d:
        flows = scene(d)
        res = os.path.join(d, "r.txt")
        series(res, lambda t: 10, lambda t, j, c: 0 if c and t > 150 else 4)
        rc, out = run_check(flows, res)
        expect(rc == 0 and "never" in out, "rejoin-report", out)
        rc, out = run_check(flows, res, strict=True)
        expect(rc == 1 and "not delivering within" in out, "rejoin-strict", out)


@case("re-convergence is measured from the merge to the first delivery after it")
def _rejoin_time():
    with tempfile.TemporaryDirectory() as d:
        flows = scene(d)
        res = os.path.join(d, "r.txt")

        # Crossing flows come back 20 s after each merge.
        def rx(t, j, c):
            if not c:
                return 4
            if split(t):
                return 0
            return (
                0
                if any(n == "merged" and t0 > 0 and t0 < t <= t0 + 20 for n, t0, _ in ps.phases())
                else 4
            )

        series(res, lambda t: 10, rx)
        rc, out = run_check(flows, res, strict=True)
        expect(rc == 0 and "median 21 s, max 21 s" in out, "rejoin-time", out)


@case("a run that stops early, or has a hole, fails instead of passing unjudged")
def _coverage():
    with tempfile.TemporaryDirectory() as d:
        flows = scene(d)
        res = os.path.join(d, "r.txt")
        series(res, lambda t: 10, honest_rx)
        with open(res) as f:
            lines = f.readlines()
        for kept, want in (
            (lines[:650], "samples stop at 650 s of 900 s"),
            (lines[:200] + lines[400:], "no sample from 200 to 401 s"),
            (lines[299::300], "too few samples"),
        ):
            with open(res, "w") as f:
                f.writelines(kept)
            rc, out = run_check(flows, res, strict=True)
            expect(rc == 1 and want in out, "coverage", (want, out))
        with open(res, "w") as f:
            f.writelines(lines[:-1])  # the last interval may be missing
        rc, out = run_check(flows, res, strict=True)
        expect(rc == 0, "last-interval", out)


@case("an arm named by --proto with no samples fails, beside one that passes")
def _missing_arm():
    with tempfile.TemporaryDirectory() as d:
        flows = scene(d)
        res = os.path.join(d, "r.txt")
        series(res, lambda t: 10, honest_rx)
        for protos, want in ((["olsr"], 0), (["aodv"], 1), (["olsr", "aodv"], 1)):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = ps.check(flows, res, protos, True)
            expect(rc == want, "missing-arm", (protos, out.getvalue()))
            expect(("aodv: FAIL" in out.getvalue()) == bool(want), "named", out.getvalue())


@case("--runs fails an arm with fewer seeds, as an interrupted batch leaves")
def _missing_seed():
    with tempfile.TemporaryDirectory() as d:
        flows = scene(d)
        res = os.path.join(d, "r.txt")
        series(res, lambda t: 10, honest_rx)  # one seed
        for argv, want in (([], 0), (["--runs", "1"], 0), (["--runs", "2"], 1)):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = ps.main(["check", flows, res, *argv])
            expect(rc == want, "missing-seed", (argv, out.getvalue()))
            expect(("1 of 2 seeds" in out.getvalue()) == bool(want), "seeds", out.getvalue())


def main():
    for name, fn in CASES:
        fn()
        print(f"ok   {name}")
    print(f"test_partition_scene: {len(CASES)} cases ok")


if __name__ == "__main__":
    main()
