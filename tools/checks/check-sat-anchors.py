#!/usr/bin/env python3
# Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
# SPDX-License-Identifier: MIT OR GPL-2.0-only
"""The satellite validation anchors (sim-tools#25): run isl-grid and leo-walker cells whose
answer follows from the geometry and the link, and fail unless the harness gives
it. They validate the simulator, the image and the harness, not a protocol, so
they run stock arms.

On a point-to-point grid with one delay on every link nothing is random but the
protocol's own timers, so each expected value is derived, never taken from an
earlier run. The derivations are docs/satellite-anchors.md; in short, for an
h-hop path of links with delay d:

    delay = h * (d + s),  s = 94 B * 8 / rate   (64 B of data in UDP, IPv4, PPP)

    S1  one link: every packet arrives, after 1 hop's delay
    S2  4x4 torus, 2-hop flows: 2 hops' delay, no jitter
    S3  S2 at d = 1, 5, 20 ms: the delay grows by exactly 2 ms per ms of d
    S4  4x4, 6x6, 10x10 torus, every satellite a source: the mean delay is that
        of the mean torus distance; without the wrap it would be 1.8 to 2 times that
    S5  the same seed prints the same bytes
    S6  a Walker shell with its motion frozen: the delay is that of the same path
        laid out in isl-grid, plus the two ground links
    S8  AODV on a quiet torus: its control is its hellos, one per second and
        interface, and little more

S7 (with and without the substrate) is not here: docs/satellite-anchors.md says
why. S6 needs leo-walker, so ns-3 >= 3.48.

    check-sat-anchors.py NS3DIR [--only S1,S2]

NS3DIR is a tree with routing-bench built (ns3-build-contrib). Prints one line
per check with the expected and the measured value; exits 1 on any failure.
"""

from __future__ import annotations

import argparse
import importlib.util
import math
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "sat_anchors_bench_parse", REPO / "python" / "ns3_tool" / "bench_parse.py"
)
bench_parse = importlib.util.module_from_spec(_spec)
sys.path.insert(0, str(REPO / "python" / "ns3_tool"))
_spec.loader.exec_module(bench_parse)

# isl-grid's own ##RUN## fields (ns3/routing-bench/README.md, "Inter-satellite links").
FIELDS = ("pdr", "delay", "delay99", "kbps", "nrl", "nrl_bytes", "jitter")
RATE_BPS = 10e6
IP_BYTES = 64 + 8 + 20  # data, UDP, IPv4: what FlowMonitor counts
WIRE_BYTES = IP_BYTES + 2  # and the point-to-point (PPP) header
HOP_MS = WIRE_BYTES * 8 / RATE_BPS * 1000  # s, 0.0752 ms
# A ground link of leo-walker is CSMA at the same rate, with no propagation delay
# (its default): the frame is IPv4 plus 14 B of Ethernet header and 4 of trailer.
GROUND_MS = (IP_BYTES + 18) * 8 / RATE_BPS * 1000  # 0.088 ms

# Tolerances, each above what its derivation leaves out.
DELAY_TOL_MS = 0.05  # a data packet queued behind a control packet; output is to 0.01
SLOPE_TOL = 0.005  # two delays printed to 0.01 ms, 19 ms apart
MEAN_TOL = 0.01  # OLSR refuses sends before it converges, unequally by flow
CONTROL_LOW, CONTROL_HIGH = 0.98, 1.06  # the last hello interval; a few RREQ floods


def torus_step(a, n):
    return min(a, n - a)


def mean_hops(n, torus=True):
    """The mean distance of isl-grid's flows (i -> n*n-1-i) on an n x n grid."""
    axis = [abs(n - 1 - 2 * i) for i in range(n)]
    if torus:
        axis = [torus_step(a, n) for a in axis]
    return 2 * sum(axis) / n


def delay_ms(hops, d_ms):
    return hops * (d_ms + HOP_MS)


def cell(arm, rows, cols, **flags):
    args = {"rows": rows, "cols": cols, "torus": "true", "islRate": "10Mbps", "cbrBps": 4096}
    args |= {"protocols": arm, "runs": 1, **flags}
    return "isl-grid " + " ".join(f"--{k}={v}" for k, v in args.items())


S1 = {
    arm: cell(arm, 1, 2, torus="false", flows=1, time=30, islDelayMs=5) for arm in ("aodv", "dsdv")
}
S3 = {d: cell("olsr", 4, 4, flows=2, time=60, islDelayMs=d) for d in (1, 5, 20)}
S2 = S3[5]
S4 = {n: cell("olsr", n, n, flows=n * n, time=60, islDelayMs=5) for n in (4, 6, 10)}
S8_TIME = 100

# S6: a shell where both pairs below have one shortest path, and the pairs.
EARTH_KM, LIGHT_KM_S = 6371.0, 299792.458
SHELL = {"planes": 8, "sats": 8, "phasing": 1, "altitude": 2000, "inclination": 53}
S6_PAIRS = {  # leo-walker's flow 0 under --pairs: (lat, lon) of its two cities
    "default": ((40.7128, -74.0060), (51.5074, -0.1278)),  # New York - London
    "hypatia": ((48.8566, 2.3522), (-8.8390, 13.2894)),  # Paris - Luanda
}


def shell_positions():
    """The satellites at t = 0, km: plane p's node at p * 360 / P degrees, its
    satellites 360 / S apart from the orbit's northernmost point on, each plane
    F * 360 / (P * S) ahead of the one before (Walker delta)."""
    planes, sats = SHELL["planes"], SHELL["sats"]
    radius, tilt = EARTH_KM + SHELL["altitude"], math.radians(SHELL["inclination"])
    out = []
    for i in range(planes * sats):
        p, k = divmod(i, sats)
        lon = 2 * math.pi * p / planes
        u = 2 * math.pi * (k / sats + SHELL["phasing"] * p / (planes * sats))
        # The orbit is the circle through its top point and, a quarter on, `east`.
        top = (math.cos(tilt) * math.cos(lon), math.cos(tilt) * math.sin(lon), math.sin(tilt))
        east = (-math.sin(lon), math.cos(lon), 0.0)
        out.append(tuple(radius * (t * math.cos(u) + e * math.sin(u)) for t, e in zip(top, east)))
    return out


def shell_links(at):
    """The +grid: the next satellite in the plane, and one in the next plane, at
    the slot shift with the shortest mean link; the seam takes the nearest."""
    planes, sats = SHELL["planes"], SHELL["sats"]

    def crossing(shift):
        return [
            (p * sats + k, (p + 1) * sats + (k + shift) % sats)
            for p in range(planes - 1)
            for k in range(sats)
        ]

    links = [(p * sats + k, p * sats + (k + 1) % sats) for p in range(planes) for k in range(sats)]
    links += min(
        map(crossing, range(sats)), key=lambda c: sum(math.dist(at[a], at[b]) for a, b in c)
    )
    seam = range((planes - 1) * sats, planes * sats)
    return links + [(a, min(range(sats), key=lambda b: math.dist(at[a], at[b]))) for a in seam]


def overhead(at, place):
    """The satellite highest above a ground station."""
    lat, lon = map(math.radians, place)
    up = (math.cos(lat) * math.cos(lon), math.cos(lat) * math.sin(lon), math.sin(lat))
    ground = tuple(EARTH_KM * x for x in up)

    def sin_elevation(i):
        return sum((s - g) * u for s, g, u in zip(at[i], ground, up)) / math.dist(at[i], ground)

    return max(range(len(at)), key=sin_elevation)


def shortest_paths(at, src, dst):
    """(hops, [km of each path with the fewest hops])."""
    near = {i: set() for i in range(len(at))}
    for a, b in shell_links(at):
        near[a].add(b)
        near[b].add(a)
    hops, front, seen = 0, {src: [0.0]}, {src}
    while dst not in front:
        nxt = {}
        for a, lengths in front.items():
            for b in near[a] - seen:
                nxt.setdefault(b, []).extend(x + math.dist(at[a], at[b]) for x in lengths)
        hops, front, seen = hops + 1, nxt, seen | set(nxt)
    return hops, front[dst]


def s6_path(pairs):
    at = shell_positions()
    hops, lengths = shortest_paths(at, *(overhead(at, place) for place in S6_PAIRS[pairs]))
    if len(lengths) != 1:
        raise ValueError(f"S6 {pairs}: {len(lengths)} shortest paths; the anchor needs one")
    return hops, lengths[0] / LIGHT_KM_S * 1000


def s6_cells(pairs):
    """(the frozen shell, the same path as an isl-grid row)."""
    hops, ms = s6_path(pairs)
    frozen = {"minElevation": 10, "delayUpdate": 1000, "clock": 1000, "clockOffset": 1000}
    common = {"flows": 1, "time": 40, "cbrBps": 4096, "protocols": "olsr", "runs": 1}
    flags = SHELL | frozen | ({} if pairs == "default" else {"pairs": pairs}) | common
    row = {**common, "torus": "false", "islDelayMs": f"{ms / hops:.6f}"}
    del row["protocols"], row["runs"]
    return (
        "leo-walker " + " ".join(f"--{k}={v}" for k, v in flags.items()),
        cell("olsr", 1, hops + 1, **row),
    )


S6 = {pairs: s6_cells(pairs) for pairs in S6_PAIRS}
S8 = {n: cell("aodv", n, n, flows=1, time=S8_TIME, islDelayMs=5) for n in (4, 6)}


class Results:
    """The anchors' cells run once each, and the checks on them."""

    def __init__(self, run):
        self.run = run  # command -> stdout
        self.cache = {}
        self.lines = []
        self.failures = 0

    def output(self, command):
        if command not in self.cache:
            self.cache[command] = self.run(command)
        return self.cache[command]

    def row(self, command):
        """The cell's one ##RUN## row, by name; {} when it printed none."""
        for line in self.output(command).splitlines():
            m = bench_parse.RUN.search(line)
            if m:
                return dict(zip(FIELDS, map(float, m.group(3).split())))
        return {}

    def check(self, anchor, what, ok, detail):
        self.failures += not ok
        self.lines.append(f"{'ok  ' if ok else 'FAIL'} {anchor}  {what}: {detail}")

    def near(self, anchor, what, got, want, tol, unit=""):
        ok = got is not None and abs(got - want) <= tol
        shown = "no row" if got is None else f"{got:.4g}{unit}"
        self.check(anchor, what, ok, f"{shown}, expected {want:.4g}{unit} +/- {tol:.2g}")


def s1(res):
    for arm, command in S1.items():
        row = res.row(command)
        res.near("S1", f"{arm} PDR on one link", row.get("pdr"), 100.0, 0.0, " %")
        res.near("S1", f"{arm} delay", row.get("delay"), delay_ms(1, 5), DELAY_TOL_MS, " ms")


def s2(res):
    row = res.row(S2)
    res.near("S2", "2-hop delay at d = 5 ms", row.get("delay"), delay_ms(2, 5), DELAY_TOL_MS, " ms")
    res.near("S2", "jitter", row.get("jitter"), 0.0, DELAY_TOL_MS, " ms")


def s3(res):
    delays = {d: res.row(command).get("delay") for d, command in S3.items()}
    for low, high in ((1, 5), (5, 20)):
        a, b = delays[low], delays[high]
        slope = None if a is None or b is None else (b - a) / (high - low)
        res.near("S3", f"delay per ms of d, {low} to {high} ms", slope, 2.0, SLOPE_TOL)


def s4(res):
    for n, command in S4.items():
        want = delay_ms(mean_hops(n), 5)
        what = f"{n}x{n} torus, mean {mean_hops(n):.3g} hops (open grid {mean_hops(n, False):.3g})"
        res.near("S4", what, res.row(command).get("delay"), want, MEAN_TOL * want, " ms")


def s5(res):
    first, again = res.output(S2), res.run(S2)
    ok, detail = first == again, "stdout compared"
    if not res.row(S2):
        ok, detail = False, "no row"
    res.check("S5", "the same seed twice", ok, detail)


def s6(res):
    for pairs, (shell, grid) in S6.items():
        hops, ms = s6_path(pairs)
        want = delay_ms(hops, ms / hops)
        got, on_grid = res.row(shell).get("delay"), res.row(grid).get("delay")
        name = f"{pairs} pair, {hops} hop(s)"
        res.near("S6", f"{name} in isl-grid", on_grid, want, DELAY_TOL_MS, " ms")
        extra = None if got is None or on_grid is None else got - on_grid
        what = f"{name}: frozen shell less isl-grid"
        res.near("S6", what, extra, 2 * GROUND_MS, DELAY_TOL_MS, " ms")


def s8(res):
    for n, command in S8.items():
        row = res.row(command)
        hellos = n * n * 4 * S8_TIME  # nodes x interfaces x seconds x 1 per second
        # NRL is control packets per delivered data packet; the delivered count
        # follows from the throughput (FlowMonitor bytes over the whole run).
        delivered = row.get("kbps", 0.0) * 1000 * S8_TIME / 8 / IP_BYTES
        ratio = row.get("nrl", 0.0) * delivered / hellos
        res.check(
            "S8",
            f"{n}x{n} AODV control",
            CONTROL_LOW <= ratio <= CONTROL_HIGH,
            f"{ratio:.3f} of its {hellos} hellos, expected {CONTROL_LOW} to {CONTROL_HIGH}",
        )


ANCHORS = {"S1": s1, "S2": s2, "S3": s3, "S4": s4, "S5": s5, "S6": s6, "S8": s8}
COMMANDS = {
    "S1": list(S1.values()),
    "S2": [S2],
    "S3": list(S3.values()),
    "S4": list(S4.values()),
    "S5": [S2],
    "S6": [command for both in S6.values() for command in both],
    "S8": list(S8.values()),
}


def ns3_runner(ns3dir, timeout=600):
    def run(command):
        done = subprocess.run(
            ["./ns3", "run", "--no-build", command],
            cwd=ns3dir,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        if done.returncode:
            sys.stderr.write(f"{command}: exit {done.returncode}\n{done.stderr[-2000:]}\n")
            return ""
        return done.stdout

    return run


def main(argv=None, runner=None):
    ap = argparse.ArgumentParser(description="the satellite validation anchors (sim-tools#25)")
    ap.add_argument("ns3dir", help="an ns-3 tree with routing-bench built")
    ap.add_argument("--only", default=",".join(ANCHORS), help="anchors to run, comma-separated")
    ap.add_argument("--jobs", type=int, default=2, help="cells to run at once (default 2)")
    args = ap.parse_args(argv)
    names = [n for n in args.only.split(",") if n]
    unknown = sorted(set(names) - set(ANCHORS))
    if unknown or not names:
        ap.error(f"--only: unknown anchor {', '.join(unknown) or '(none)'}; {', '.join(ANCHORS)}")
    res = Results(runner or ns3_runner(args.ns3dir))
    commands = list(dict.fromkeys(c for n in names for c in COMMANDS[n]))
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        res.cache = dict(zip(commands, pool.map(res.run, commands)))
    for name in names:
        ANCHORS[name](res)
    print("\n".join(res.lines))
    print(f"check-sat-anchors: {res.failures or 'no'} failure(s) in {', '.join(names)}")
    return 1 if res.failures else 0


if __name__ == "__main__":
    sys.exit(main())
