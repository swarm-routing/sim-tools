#!/usr/bin/env python3
# Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
# SPDX-License-Identifier: MIT OR GPL-2.0-only
"""Self-test for cost.py (ns3-tools#95), offline.

1. The fit recovers known a, b and k from synthetic samples within
   tolerance; one node count fixes k = 1; a negative intercept falls back to
   a fit through the origin.
2. The estimate: runner-minutes and the elapsed time at a cap, reusable cells
   free, an arm without samples bounded by the slowest known arm, and no
   number at all without samples.
3. The samples: ##PERF## rows joined to their ##CONFIG##, their id from
   ##PROV##; the store deduplicates and stays bounded; the seed table comes
   from a benchmarks checkout whose files match their manifest.
4. A protocol repository's cells (#460): bee-anchor-2's ##PERF## rows (an
   excerpt of two swarm-routing/BeeAdHoc cells in fixtures/perf/) fit through
   `fit DIR`, `seed DIR` (no manifest) and `seed DIR --append`.
5. The step limit (#460): each job's wall time against a margin of 340 min,
   the largest block that fits, a bound, an unknown job, no samples at all,
   and the margin's range.
6. The cost under the verdicts (#91): per arm, CPU s per simulated s and
   events/s as median [min..max]; '-' for a value a row cannot give; no line
   at all without a per-arm ##PERF## row.

Run: python3 test_cost.py   (no pytest; exits non-zero on the first failure)
"""

import contextlib
import hashlib
import io
import json
import os
import random
import re
import sys
import tempfile
import threading
import time

TESTS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(TESTS), "ns3_tool"))
import cost  # noqa: E402 (after the sys.path insert)


def check(cond, what):
    if not cond:
        sys.exit(f"FAIL: {what}")
    print(f"ok   {what}")


def close(x, y, rel):
    return abs(x - y) <= rel * abs(y)


def test_fit():
    rng = random.Random(95)
    a, b, k = 2.0, 5e-4, 1.5
    pts = []
    for n in (20, 50, 100, 150):
        for t in (100, 300, 600):
            for _seed in range(3):
                w = a + b * n**k * t
                pts.append((n, t, w * (1 + rng.uniform(-0.01, 0.01))))
    f = cost.fit(pts)
    check(abs(f["k"] - k) <= 0.05, f"fit: k {f['k']} within 0.05 of {k}")
    check(close(f["b"], b, 0.15), f"fit: b {f['b']:.3g} within 15% of {b}")
    check(abs(f["a"] - a) <= 1.5, f"fit: a {f['a']:.3g} within 1.5 s of {a}")
    check(f["n"] == len(pts) and f["rmse"] < 0.02 * (a + b * 150**k * 600), "fit: n and rmse")
    exact = cost.fit([(n, t, a + b * n**k * t) for n, t, _w in pts])
    check(exact["k"] == k and close(exact["b"], b, 1e-6), "fit: noiseless samples, exact")

    one = cost.fit([(50, t, 1.0 + 0.01 * t) for t in (100, 200, 300)])
    check(
        one["k"] == 1.0 and close(one["b"], 0.01 / 50, 1e-9) and close(one["a"], 1.0, 1e-9),
        f"fit: one node count, k = 1 ({one})",
    )
    flat = cost.fit([(50, 300, 4.0), (50, 300, 6.0)])
    check(flat["a"] == 0 and close(flat["b"] * 50 * 300, 5.0, 1e-9), "fit: one x, the mean ratio")
    neg = cost.fit([(50, 100, 0.5), (50, 200, 3.0), (50, 300, 5.5)])
    check(neg["a"] == 0 and neg["b"] > 0, f"fit: a < 0 falls back to the origin ({neg})")
    check(cost.fit([(None, 300, 1.0), (50, None, 1.0)]) is None, "fit: no usable point, None")


def samples(arm, wall, n=50, t=300, count=3, program="routing-compare"):
    return [
        {"kind": "perf", "arm": arm, "program": program, "profile": "optimized",
         "nNodes": n, "time": t, "seed": s, "wall_s": wall, "id": f"x-{arm}"}
        for s in range(1, count + 1)
    ]  # fmt: skip


def test_estimate():
    prog = "routing-compare"
    fitted = cost.fits(samples("a", 2.0) + samples("b", 1.0))
    jobs = [("j1", 50, 300, 20, False), ("j2", 50, 300, 10, False), ("j3", 50, 300, 10, True)]
    est = cost.estimate(jobs, ["a", "b"], fitted, 60.0, 2, prog)
    ra, rb, t = est["arms"]["a"], est["arms"]["b"], est["total"]
    check((ra["cells"], ra["reusable"]) == (3, 1), "estimate: cells and reusable per arm")
    check(close(ra["minutes"], 60 / 60, 1e-9), f"estimate: arm a, 30 runs x 2 s ({ra})")
    check(close(rb["minutes"], 30 / 60, 1e-9), "estimate: arm b, 30 runs x 1 s")
    jobs_s = [20 * 3 + 60, 10 * 3 + 60]
    check(close(t["minutes"], sum(jobs_s) / 60, 1e-9), f"estimate: total + overhead ({t})")
    check(close(t["elapsed"], 120 / 60, 1e-9), "estimate: elapsed at cap 2 is the longest job")
    one = cost.estimate(jobs, ["a", "b"], fitted, 60.0, 1, prog)
    check(close(one["total"]["elapsed"], 210 / 60, 1e-9), "estimate: cap 1 runs them in turn")
    check(cost.makespan([3, 5, 3, 4, 3], 2) == 10, "makespan: longest first, to the least loaded")

    bound = cost.estimate(jobs, ["a", "c"], fitted, None, 2, prog)
    rc = bound["arms"]["c"]
    check(rc["basis"] == "bound:a" and close(rc["minutes"], 1.0, 1e-9), f"unknown arm: <= a ({rc})")
    check(bound["total"]["bound"], "unknown arm: the total is an upper bound")
    lines = cost.report(bound, 2, fitted, prog)
    check(
        any(ln.startswith("estimate\tc\t") and "<=1.0 runner-min" in ln and "upper bound" in ln
            for ln in lines),
        f"report: the bound is stated ({lines})",
    )  # fmt: skip
    check(any("no samples: 0 counted" in ln for ln in lines), "report: no overhead samples")
    none = cost.estimate(jobs, ["a"], {}, None, 2, prog)
    check(
        none["total"]["minutes"] is None and none["arms"]["a"]["basis"] is None,
        "no samples: unknown, never a number",
    )
    check(
        any("unknown runner-min" in ln for ln in cost.report(none, 2, {}, prog)),
        "report: unknown",
    )
    nod = cost.estimate([("j", None, 300, 20, False)], ["a"], fitted, None, 2, prog)
    check(nod["total"]["minutes"] is None, "no --nNodes in the args: unknown")


CELL = """##CONFIG## scenario=paper nNodes=50 time=300 runs=2 firstRun=1 flows=20 cbrBps=512
##CONFIG## attr HelloInterval=+1e+09ns
##RUN## 1 aodv 80.0 1 1 1 1 1 1 1 1
##PERF## paper aodv 1 1.100 1.200 5000 -
##PERF## paper aodv 2 1.000 1.300 5000 -
##PERF## paper-mobile all 512.3 734212
##ARGS## routing-compare --nNodes=50 --time=300
##PROV## base=x image=y modules=z run_id=7 key=KEY1
##CONFIG## scenario=paper nNodes=100 time=300 runs=1 firstRun=3
##PERF## paper olsr 3 2.000 2.500 9000 81234
##PROV## base=x image=y modules=z run_id=8
"""


def test_samples():
    got = cost.samples_of_text(CELL, source="src")
    check(len(got) == 3, f"samples: the per-arm rows only ({len(got)})")
    s = got[0]
    check(
        (s["arm"], s["nNodes"], s["time"], s["flows"], s["cbrBps"], s["wall_s"], s["id"])
        == ("aodv", 50, 300, 20, 512, 1.2, "KEY1"),
        f"samples: joined to ##CONFIG##, id from ##PROV## key ({s})",
    )
    check(s["program"] == "routing-compare", "samples: the program from ##ARGS##")
    check(got[2]["nNodes"] == 100 and got[2]["id"] == "run:8", "samples: the next block's own")
    o = cost.overhead_sample(7, 600, CELL)
    check(o["seconds"] == round(600 - 5.0, 3), f"overhead: duration minus ##PERF## walls ({o})")
    check(cost.overhead_sample(7, 1, CELL) is None, "overhead: never negative")
    for why, bad in (
        ("a row without its wall time", CELL + "##PERF## paper x 1 2.0 - 10 -\n"),
        ("no ##PERF## row at all", "##CONFIG## scenario=paper nNodes=50 time=300\n"),
        ("only the per-process form", "##PERF## paper all 1 2.0 2.0 10 -\n"),
    ):
        check(cost.overhead_sample(7, 600, bad) is None, f"overhead: unknown with {why}")

    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "perf.jsonl")
        check(cost.append_samples(path, got) == 3, "store: three added")
        check(cost.append_samples(path, got) == 0, "store: a second collect adds nothing")
        more = [dict(s, seed=s["seed"] + 100) for s in got]
        cost.append_samples(path, more, limit=4)
        kept = cost.read_samples(path)
        check(len(kept) == 4 and kept[-1]["seed"] == 103, "store: bounded, the newest kept")
        with open(path, "a") as f:
            f.write("not json\n")
        check(
            len(cost.read_samples(path, os.path.join(d, "none"))) == 4, "store: bad lines skipped"
        )
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cost.main(["fit", path])
        check(
            "routing-compare\taodv\toptimized\tcpu_s/sim_s\tn=2\t" in out.getvalue()
            and "overhead\t-\t(median of 0 run(s))" in out.getvalue(),
            f"fit command: each fit and its error ({out.getvalue()!r})",
        )


def test_seed():
    with tempfile.TemporaryDirectory() as d:
        run = os.path.join(d, "runs", "2026-11-20-x")
        os.makedirs(os.path.join(run, "cells"))
        files = []
        for name, text in (("good", CELL), ("bad", CELL)):
            with open(os.path.join(run, "cells", f"{name}.txt"), "w") as f:
                f.write(f"# x {name}: header\n" + text)
            data = ("# x good: header\n" + CELL).encode()  # bad's sha is good's
            files.append({"path": f"cells/{name}.txt", "sha256": hashlib.sha256(data).hexdigest()})
        with open(os.path.join(run, "cells", "bad.txt"), "a") as f:
            f.write("tampered\n")
        with open(os.path.join(run, "manifest.json"), "w") as f:
            json.dump(
                {"base_image": {"profile": "optimized"},
                 "harness": {"program": "routing-compare"}, "files": files},
                f,
            )  # fmt: skip
        got = cost.seed_samples(d)
        check(len(got) == 3, f"seed: the matching file only ({len(got)})")
        check({s["profile"] for s in got} == {"optimized"}, "seed: the manifest's profile")
        check(cost.seed_samples(os.path.join(d, "empty")) == [], "seed: no runs/, nothing")


def test_verdict_cost():
    """#91: per-arm cost under the verdicts, descriptive, nothing without ##PERF##."""
    got = cost.arm_cost(CELL, ["olsr", "aodv", "dsdv"])
    check(
        list(got) == ["olsr", "aodv"], f"verdict cost: the asked arms with rows, in order ({got})"
    )
    n, cpu, eps = got["aodv"]
    # cpu_s / time: 1.0/300, 1.1/300; events / wall: 5000/1.3, 5000/1.2
    check(
        (n, cpu, eps) == (2, "0.0035 [0.003333..0.003667]", "4006 [3846..4167]"),
        f"verdict cost: median [min..max] of cpu_s/sim_s and events/s ({got['aodv']})",
    )
    check(
        got["olsr"] == (1, "0.006667 [0.006667..0.006667]", "3600 [3600..3600]"),
        "verdict cost: one seed",
    )
    noisy = "##CONFIG## scenario=paper nNodes=50 runs=1\n##PERF## paper aodv 1 - 1.000 - -\n"
    check(
        cost.arm_cost(noisy, ["aodv"]) == {"aodv": (1, "-", "-")},
        "verdict cost: no time or cpu, '-'",
    )
    lines = cost.verdict_cost_lines(["cell", "arm"], [(["c1"], CELL, ["aodv"])])
    check(
        lines
        == [
            "cost\tcell\tarm\tn\tcpu_s/sim_s median [min..max]\tevents/s median [min..max]\t"
            + cost.VERDICT_NOTE,
            "cost\tc1\taodv\t2\t0.0035 [0.003333..0.003667]\t4006 [3846..4167]",
        ],
        f"verdict cost: one header, one row per cell and arm ({lines})",
    )
    bare = "##CONFIG## scenario=paper nNodes=50 time=300\n##RUN## 1 aodv 80.0 1 1 1 1 1 1 1 1\n"
    old = "##PERF## paper-mobile all 512.3 734212\n"
    check(
        cost.verdict_cost_lines(["cell", "arm"], [(["c"], bare, ["aodv"]), (["d"], old, ["aodv"])])
        == [],
        "verdict cost: no per-arm ##PERF## row (none, or AntHocNet's 'all'), no line at all",
    )


BEE = os.path.join(TESTS, "fixtures", "perf", "bee-anchor-2")
BEE_ARMS = ["aodv", "dsdv", "beeadhoc"]


def run_main(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        cost.main(argv)
    return out.getvalue(), err.getvalue()


def test_older_rows():
    got = cost.cells_samples(BEE)
    check(
        len(got) == 2 * 3 * 20
        and {s["program"] for s in got} == {"routing-compare"}
        and {(s["nNodes"], s["time"]) for s in got} == {(100, 900)},
        f"bee-anchor-2: every ##PERF## row, its program from ##ARGS## ({len(got)})",
    )
    out, _e = run_main(["fit", BEE])
    fitted = [ln.split("\t")[1] for ln in out.splitlines() if ln.startswith("routing-compare")]
    check(sorted(fitted) == sorted(BEE_ARMS), f"fit DIR: one fit per arm of the cells ({out})")
    one = os.path.join(BEE, "bee-anchor-p30-bee-anchor-2.txt")
    out1, _e = run_main(["fit", one])
    check("\tn=20\t" in out1, "fit FILE: a single cell")
    out, _e = run_main(["seed", BEE])
    check(len(out.splitlines()) == 120, "seed DIR without runs/: a protocol's results/cells/")
    with tempfile.TemporaryDirectory() as d:
        os.mkdir(os.path.join(d, "cells"))
        os.symlink(one, os.path.join(d, "cells", "outside.txt"))
        check(cost.cells_samples(os.path.join(d, "cells")) == [],
              "cells DIR: a .txt whose real path leaves DIR is not read")  # fmt: skip
    with tempfile.TemporaryDirectory() as d:
        old = os.environ.get("NS3_CAMPAIGN_PERF")
        os.environ["NS3_CAMPAIGN_PERF"] = os.path.join(d, "perf.jsonl")
        try:
            _o, err = run_main(["seed", BEE, "--append"])
            _o, err2 = run_main(["seed", BEE, "--append"])
            n = len(cost.read_samples(os.environ["NS3_CAMPAIGN_PERF"]))
        finally:
            if old is None:
                os.environ.pop("NS3_CAMPAIGN_PERF")
            else:
                os.environ["NS3_CAMPAIGN_PERF"] = old
    check(
        n == 120 and "120 added" in err and "0 added" in err2,
        f"seed --append: into the store, once ({err}{err2})",
    )


def test_step_limit():
    bee = cost.cells_samples(BEE)
    rows = [("s4", "routing-compare", BEE_ARMS, 100, 900, 4),
            ("s8", "routing-compare", BEE_ARMS, 100, 900, 8)]  # fmt: skip
    lines, flagged = cost.step_limit(rows, bee, 0.7)
    per = sum(cost.arm_wall(cost.fits(bee), "routing-compare", a, "optimized", 100, 900)[0]
              for a in BEE_ARMS)  # fmt: skip
    most = int(0.7 * 340 * 60 // per)
    check(
        flagged == ["s8"]
        and lines[0] == f"limit\ts4\t~{per * 4 / 60:.1f} min\tok\t(cpu_s/sim_s)"
        and lines[1].startswith(f"limit\ts8\t~{per * 8 / 60:.1f} min\tOVER 238 min (70% of")
        and lines[1].endswith(
            f"8 seed(s) in the block, blocks of at most {most} seed(s) fit\t(cpu_s/sim_s)"
        )
        and lines[-1] == "limit\t1 of 2 job(s) over 238 min (70% of the 340-min step limit)",
        f"step limit: a block over the margin, the largest that fits ({lines})",
    )
    check(cost.step_limit(rows, bee, 1.0)[1] == [], "step limit: the margin moves the line")
    lines, flagged = cost.step_limit(
        [("x", "routing-compare", ["aodv", "olsr"], 100, 900, 9),
         ("y", "routing-compare", ["aodv"], None, 900, 5)], bee, 0.7)  # fmt: skip
    check(
        flagged == ["x"] and "<=" in lines[0] and "slowest known arm, aodv" in lines[0]
        and lines[1] == "limit\ty\tunknown\t(no samples for its arms, no --protocols, or no --nNodes/--time)",
        f"step limit: an unsampled arm is bounded; a job without a size unknown ({lines})",
    )  # fmt: skip
    lines, flagged = cost.step_limit(rows, [], 0.7)
    check(
        flagged == [] and len(lines) == 1 and lines[0].startswith("limit\tno ##PERF## samples"),
        "step limit: no sample says so",
    )
    check(cost.step_margin() == 0.7 and cost.step_margin(None, 0.5) == 0.5
          and cost.step_margin(0.9, 0.5) == 0.9, "step margin: flag, plan, default")  # fmt: skip
    for bad in (0, 1.5, True, "0.7"):
        try:
            cost.step_margin(bad)
            check(False, f"step margin {bad!r} refused")
        except SystemExit as e:
            check("0 < margin <= 1" in str(e.code), f"step margin {bad!r} refused")


SMOKE = os.path.join(TESTS, "fixtures", "perf", "smoke-cost-seed-1")
SMOKE_ARGS = (
    "--scenario=paper --nNodes=50 --time=300 --areaX=1500 --areaY=300 --speed=20 "
    "--pause={pause} --range=300 --propagation=range --transport=udp --runs=20 "
    "--protocols=beeadhoc --diag"
)


def config_of_args(args):
    """cost.config_of of `--k=v` args, parsed as campaign.parameters does."""
    p = {}
    for tok in args.split():
        k, eq, v = tok[2:].partition("=")
        p[k] = (cost._num(v) if cost._num(v) is not None else v) if eq else True
    return cost.config_of(p)


def test_config_fit():
    """#504: a job is priced from the samples of its own configuration."""
    prog, rng = "routing-compare", random.Random(504)
    light = {"propagation": "range", "flows": 10}
    heavy = {"propagation": "tworay", "flows": 25}
    rows = []
    for conf, a, b in ((light, 1.0, 1e-3), (heavy, 10.0, 1e-2)):
        for n in (20, 50, 100):
            for t in (100, 300, 900):
                w = (a + b * n * t) * (1 + rng.uniform(-0.01, 0.01))
                rows.append({"kind": "perf", "id": f"{conf['flows']}-{n}-{t}", "arm": "x",
                             "program": prog, "profile": "optimized", "scenario": "paper",
                             "nNodes": n, "time": t, "seed": 1, "wall_s": w, **conf})  # fmt: skip
    fitted = cost.fits(rows)
    for conf, a, b in ((light, 1.0, 1e-3), (heavy, 10.0, 1e-2)):
        w, basis = cost.arm_wall(fitted, prog, "x", "optimized", 50, 300, conf)
        check(
            basis == "fit" and close(w, a + b * 50 * 300, 0.05),
            f"config fit: {conf} priced from its own samples ({w:.1f} s, {basis})",
        )
    curve = cost.predict(fitted[(prog, "x", "optimized")], 50, 300)
    w, basis = cost.arm_wall(fitted, prog, "x", "optimized", 50, 300, {"propagation": "log"})
    check(
        basis == "extrapolated" and w == curve,
        "config fit: no sample of the configuration, the old curve, said so",
    )
    w, basis = cost.arm_wall(fitted, prog, "x", "optimized", 50, 300)
    check(basis == "fit" and w == curve, "config fit: no configuration given, the old curve")
    old = {k: v for k, v in rows[0].items() if k != "propagation"}  # a sample without the key
    w, basis = cost.arm_wall(cost.fits([old]), prog, "x", "optimized", 50, 300, light)
    check(basis == "extrapolated", "config fit: a sample that does not record a key never agrees")
    check(
        config_of_args("--scenario=paper --nNodes=50 --time=300 --flows=10 --diag --pause=30")
        == {"scenario": "paper", "flows": 10, "pause": 30},
        "config_of: the cost keys the args set, not nNodes, time or a bare flag",
    )
    check(
        config_of_args("--flows=1 --pause=1.0 --diag") == {"flows": 1, "pause": 1.0},
        "config_of: a value of 1 (int or float) is a constraint, not a bare flag",
    )
    check(
        config_of_args("--area=1500") == {"areaX": 1500, "areaY": 1500}
        and config_of_args("--area=1500 --areaY=300") == {"areaX": 1500, "areaY": 300},
        "config_of: --area sets areaX and areaY, an explicit one wins",
    )
    check(
        cost._same(30.8, 30.8) and not cost._same(30.8, 30.2) and not cost._same(30.2, 30)
        and cost._same(30, 30.0) and cost._same("30", 30) and not cost._same("range", "tworay"),
        "_same: numbers compared as floats, a fraction never truncated",
    )  # fmt: skip
    # One size (50 nodes, 300 s) per configuration: the fit predicts its mean there.
    one = [dict(rows[0], flows=f, id=f"one-{f}-{s}", nNodes=50, time=300, seed=s, wall_s=w)
           for f, w in ((1, 5.0), (2, 50.0)) for s in (1, 2)]  # fmt: skip
    w, basis = cost.arm_wall(cost.fits(one), prog, "x", "optimized", 50, 300, {"flows": 1})
    check(
        basis == "fit" and close(w, 5.0, 1e-6), f"config fit: --flows=1 prices from flows=1 ({w})"
    )
    frac = [dict(rows[0], pause=p, id=f"p-{p}-{s}", nNodes=50, time=300, seed=s, wall_s=w)
            for p, w in ((30.8, 5.0), (30.2, 50.0)) for s in (1, 2)]  # fmt: skip
    w, basis = cost.arm_wall(cost.fits(frac), prog, "x", "optimized", 50, 300, {"pause": 30.8})
    check(basis == "fit" and close(w, 5.0, 1e-6), f"config fit: pause 30.8 is not 30.2 ({w})")
    jobs = [("l", 50, 300, 2, False, light), ("u", 50, 300, 2, False, {"mobility": "gauss"})]
    est = cost.estimate(jobs, ["x"], fitted, None, 1, prog)
    lines = cost.report(est, 1, fitted, prog)
    check(
        est["arms"]["x"]["extrapolated"] == 1
        and any("extrapolated for 1 of 2 job(s)" in ln for ln in lines)
        and est["total"]["bound"] is False,
        f"estimate: an extrapolated job is counted and said so ({lines})",
    )
    s = cost.cells_samples(SMOKE)
    check(
        len(s) == 40 and all(x["propagation"] == "range" and x["pause"] in (30, 300)
                             and x["areaX"] == 1500 for x in s),
        "samples: a cell's cost keys are recorded",
    )  # fmt: skip

    # The BeeAdHoc smoke (#504): 4 jobs of 20 seeds, measured ~35 runner-min,
    # priced among the anchor cells (bee-anchor-2: 100 nodes, 900 s, tworay).
    both = cost.cells_samples(BEE) + s
    rows = [("p%d" % p, prog, ["beeadhoc"], 50, 300, 20, config_of_args(SMOKE_ARGS.format(pause=p)))
            for p in (30, 300, 30, 300)]  # fmt: skip
    total = 0.0
    lines, _flagged = cost.step_limit(rows, both, 0.7)
    for ln in lines[:-1]:
        total += float(ln.split("\t")[2].lstrip("~").split()[0])
    check(35 / 2 <= total <= 35 * 2, f"smoke: {total:.1f} runner-min, within 2x of 35 ({lines})")
    alone = cost.step_limit(rows, s, 0.7)[0]
    check(lines == alone, "smoke: the anchor cells do not move its price")


def test_shared():
    """#467: the image of each sample, one image per fit, the bounded shared file."""
    one, two = ("sha256:" + c * 64 for c in "12")
    text = (
        "##CONFIG## scenario=paper nNodes=50 time=300\n"
        "##PERF## paper x 1 2.0 2.0 10 -\n"
        f"##PROV## commit=c run_id=7 image=ghcr.io/o/i:tag@{one} key=k\n"
    )
    s = cost.samples_of_text(text)
    over = cost.overhead_sample(7, 60, text)
    check(len(s) == 1 and s[0]["image"] == one and over["image"] == one,
          f"samples and overhead name their image digest ({s}, {over})")  # fmt: skip
    bare = cost.samples_of_text(text.replace("@" + one, ""))
    check(bare[0]["image"] is None, "an image named by tag only has no digest")

    def rows(image, n, wall, time=300):
        return [{"kind": "perf", "id": f"{image}-{time}-{i}", "arm": "x", "program": "p",
                 "profile": "optimized", "image": image, "nNodes": 50, "time": time,
                 "seed": i, "wall_s": wall} for i in range(n)]  # fmt: skip

    def wall(samples):
        return cost.arm_wall(cost.fits(samples), "p", "x", "optimized", 50, 300)[0]

    check(wall(rows(one, 3, 10.0) + rows(two, 4, 30.0)) == 30.0, "fit: the image with most samples")
    check(wall(rows(two, 3, 30.0) + rows(one, 3, 10.0)) == 10.0, "fit: the newest on a tie")
    zero = [{**r, "nNodes": n} for n in (0, -1) for r in rows(two, 9, 30.0)]
    check(wall(rows(one, 3, 10.0) + zero) == 10.0, "fit: a sample fit() drops does not count")
    alike = [
        {**r, "id": f"{p}-{r['id']}", "pause": p} for p in (30, 30.0) for r in rows(one, 5, 1.0)
    ]
    check(len(cost.thin(alike)) == cost.SHARED_PER_POINT, "share: 30 and 30.0 are one point")
    huge = {**alike[0], "scenario": "x" * cost.SHARED_BYTES}
    check(len(cost.thin([*alike, huge])) == cost.SHARED_PER_POINT, "share: a row over the budget")
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "shared.jsonl")
        long = [
            {**r, "id": f"{t:0600d}{r['seed']}"}
            for t in range(1, 1001)
            for r in rows(two, 2, 1.0, t)
        ]
        total, *_ = cost.share(path, long)
        check(0 < total < cost.SHARED_MAX and os.path.getsize(path) < 1e6
              and cost.read_samples(path)[-1] == long[-1],
              f"share: bounded in bytes, the newest kept ({total}, {os.path.getsize(path)})")  # fmt: skip
        with open(path, "w") as f:
            for bad in (
                {"nNodes": "50"},
                {"time": "x"},
                {"wall_s": "1"},
                {"cpu_s": [1]},
                {"program": []},
                {"profile": {}},
                {"image": [1]},
                {"cpu_s": float("nan")},
                {"wall_s": float("inf")},
                {"time": 10**400},
                {"nNodes": -1},
                {"wall_s": -1.0},
                {"time": True},
                {"arm": None},
            ):
                f.write(json.dumps({**rows(one, 1, 1.0)[0], **bad}) + "\n")
            for bad in (
                {},
                {"seconds": -1},
                {"seconds": float("nan")},
                {"seconds": 1, "image": [1]},
            ):
                f.write(json.dumps({"kind": "overhead", "id": "run:1", **bad}) + "\n")
        check(cost.read_samples(path) == [], "read: a row the estimate cannot use is skipped")
        os.remove(path)
        check(
            cost.share(path, rows(one, 9, 10.0) + bare) == (5, 5, 0), "share: 5 a point, none bare"
        )
        check([x["seed"] for x in cost.read_samples(path)] == [4, 5, 6, 7, 8], "share: the newest")
        tag = rows("ghcr.io/o/i:latest", 3, 1.0)
        check(cost.share(path, tag) == (5, 0, 0), "share: a tag is no image digest")
        with open(path, "ab") as f:
            f.write(b"\xff\xfe\n")
        check(len(cost.read_samples(path)) == 5, "read: a line that is not UTF-8 is skipped")
        check(cost.share(path, rows(one, 9, 10.0)[4:]) == (5, 0, 0), "share: again, nothing new")
        many = [r for t in range(1, cost.SHARED_MAX) for r in rows(two, 2, 1.0, t)]
        total, *_ = cost.share(path, many)
        check(total == cost.SHARED_MAX and os.path.getsize(path) < 1e6,
              f"share: bounded ({total} lines, {os.path.getsize(path)} bytes)")  # fmt: skip
    committed = os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "..", "..", cost.SHARED_FILE
    )
    kept = cost.read_samples(committed)
    check(
        kept
        and all(re.fullmatch("sha256:[0-9a-f]{64}", x["image"]) for x in kept)
        and not any(map(cost.unlisted, kept))
        and cost.thin(kept) == kept
        and len({cost._sample_id(x) for x in kept}) == len(kept)
        and os.path.getsize(committed) < 1_000_000,
        f"{cost.SHARED_FILE}: bounded, no duplicate, every sample with its image ({len(kept)})",
    )


def test_own_first():
    """#580: a job is priced from its own image, a campaign from its own runs."""
    mine, other = ("ghcr.io/o/i:t@sha256:" + c * 64 for c in "12")

    def rows(image, wall, count, **keys):
        return [{**s, "image": cost.image_digest(image), "id": f"{image}{keys}", **keys}
                for s in samples("a", wall, count=count)]  # fmt: skip

    def wall(stored, image, config=None):
        fitted = cost.fits(stored, image)
        secs = cost.arm_wall(fitted, "routing-compare", "a", "optimized", 50, 300, config)[0]
        return round(secs, 6), cost.priced_by(fitted, "routing-compare", "a", "optimized", config)

    both = rows(mine, 2.0, 3) + rows(other, 8.0, 9)
    check(wall(both, mine) == (2.0, "wall_s"), "own image: its samples, though fewer")
    check(
        wall(both, None) == (8.0, "wall_s"),
        "no image known: the most sampled, as before",
    )
    new = "ghcr.io/o/i:t@sha256:" + "3" * 64
    for image in (new, "ghcr.io/o/i:t-optimized"):
        check(
            wall(both, image) == (8.0, "wall_s, of another image"),
            f"another image: {image}",
        )
    check(wall(rows(None, 5.0, 2), mine) == (5.0, "wall_s, of an image not recorded"),
          "older samples without an image still count, and the line says so")  # fmt: skip
    # The configuration first: the job's cell on another image, not a heavier one on its own.
    cells = rows(mine, 90.0, 5, flows=50) + rows(other, 8.0, 2, flows=10)
    check(wall(cells, mine, {"flows": 10}) == (8.0, "wall_s, of another image"),
          "the job's configuration comes before its image")  # fmt: skip

    # Its own image only as far as its samples reach: from 20 and 50 nodes alone, 100
    # would be priced on a line, below what the other image measured there.
    def sized(image, *points):
        return [{**s, "image": cost.image_digest(image), "id": f"{image}{n}"}
                for n, w in points for s in samples("a", w, n=n)]  # fmt: skip

    grown = sized(mine, (20, 1.0), (50, 2.5)) + sized(other, (50, 9.0), (100, 36.0), (200, 144.0))
    for n, secs, of in ((50, 2.5, "wall_s"), (100, 36.0, "wall_s, of another image")):
        for config, basis in ((None, "fit"), ({"flows": 7}, "extrapolated")):
            fitted, job = cost.fits(grown, mine), ("routing-compare", "a", "optimized")
            w, b = cost.arm_wall(fitted, *job, n, 300, config)
            says = cost.priced_by(fitted, "routing-compare", ["a"], "optimized", config, n)
            check(close(w, secs, 1e-3) and b == basis and says == of, f"reach {n}: {w} {b} {says}")
    # Its own image has most samples and does not reach the job: an image that does.
    most = grown + [{**s, "id": f"again{i}{s['id']}"} for i in range(4) for s in grown[:6]]
    for arm, basis in (("a", "fit"), ("none", "bound:a")):
        w, b = cost.arm_wall(
            cost.fits(most, mine), "routing-compare", arm, "optimized", 100, 300, None
        )
        check(close(w, 36.0, 1e-3) and b == basis, f"most samples, no reach: {w} {b}")
    alone = cost.arm_wall(cost.fits(grown[:6], mine), "routing-compare", "a", "optimized", 100, 300)
    check(close(alone[0], 5.0, 1e-3), f"no other image: its own, beyond its reach ({alone})")

    # Its reach is that of the samples the fit uses: a larger one without a CPU
    # time is not among them once others have one. (The other image has most samples.)
    grown += [{**s, "id": f"more{s['id']}"} for s in grown[-6:]]
    cpu = [{**s, "cpu_s": s["wall_s"]} for s in grown]
    blind = [{**s, "id": f"blind{s['id']}"} for s in sized(mine, (100, 36.0))]
    fitted = cost.fits(cpu + blind, mine)
    w = cost.arm_wall(fitted, "routing-compare", "a", "optimized", 100, 300)[0]
    says = cost.priced_by(fitted, "routing-compare", ["a"], "optimized", None, 100)
    check(close(w, 36.0, 1e-3) and says == "cpu_s/sim_s, of another image", f"fit's: {w} {says}")
    # The bound of an arm without samples follows the same rule.
    for n, secs in ((50, 2.5), (100, 36.0)):
        fitted = cost.fits(grown, mine)
        w, b = cost.arm_wall(fitted, "routing-compare", "none", "optimized", n, 300)
        check(close(w, secs, 1e-3) and b == "bound:a", f"bound's reach {n}: {w} {b}")

    # Jobs of one plan on two images are priced apart, and every line says whose.
    jobs = [(name, "routing-compare", ["a"], 50, 300, 60, None, image)
            for name, image in (("j1", mine), ("j2", other), ("j3", new))]  # fmt: skip
    lines = cost.job_estimates(jobs, both, 2)[0]
    check(lines[:3] == ["estimate\tj1\t~2.0 runner-min\t(wall_s)",
                        "estimate\tj2\t~8.0 runner-min\t(wall_s)",
                        "estimate\tj3\t~8.0 runner-min\t(wall_s, of another image)"],
          f"estimate per image ({lines})")  # fmt: skip
    lines = cost.step_limit(jobs, both, 0.7)[0]
    check([ln.split("\t")[2:] for ln in lines[:3]]
          == [["~2.0 min", "ok", "(wall_s)"], ["~8.0 min", "ok", "(wall_s)"],
              ["~8.0 min", "ok", "(wall_s, of another image)"]],
          f"limit per image ({lines})")  # fmt: skip
    est = cost.estimate([("j", 50, 300, 60, False)], ["a"], cost.fits(both, new), None, 1,
                        "routing-compare")  # fmt: skip
    lines = cost.report(est, 1, {}, "routing-compare")
    check(
        "(fit: wall_s, of another image, n=9," in lines[0],
        f"report: whose image ({lines[0]})",
    )

    # The overhead: the campaign's own repository, else every run, older ones included.
    def runs(repo, *seconds):
        return [{"kind": "overhead", "id": f"{repo}{x}", "seconds": x, "repo": repo}
                for x in seconds]  # fmt: skip

    old = [{"kind": "overhead", "id": "old", "seconds": 90.0}]
    stored = runs("o/one", 10.0, 20.0, 30.0) + runs("o/two", 600.0) + old
    check(
        cost.overhead(stored, "o/one") == (20.0, "median of 3 run(s) of o/one"),
        "own runs",
    )
    check(
        cost.overhead(stored, "O/Two") == (600.0, "median of 1 run(s) of O/Two"),
        "own runs: 2",
    )
    check(cost.overhead(stored, "o/new") == (30.0, "median of 5 run(s), none recorded for o/new"),
          f"no own runs: all, the older sample too ({cost.overhead(stored, 'o/new')})")  # fmt: skip
    check(cost.overhead(old, "o/one")[0] == 90.0, "only older samples: they count")
    check(
        cost.overhead(stored) == (30.0, "median of 5 run(s)"),
        "no repository asked: all",
    )
    check(cost.overhead([], "o/one") == (None, None), "no run")
    # The shared file keeps the newest of each repository, not of all together.
    shared = [{**s, "image": cost.image_digest(mine)}
              for s in runs("o/one", 10.0) + old + runs("o/two", *range(1, 9))]  # fmt: skip
    kept = cost.thin(shared)
    check(cost.overhead(kept, "o/one")[0] == 10.0 and len(kept) == 2 + cost.SHARED_PER_POINT,
          f"share: each repository's own runs ({kept})")  # fmt: skip
    # The shared file is public: only a listed repository is named in it.
    named = [{**s, "image": cost.image_digest(mine)}
             for s in runs("swarm-routing/AntHocNet", 10.0) + runs("o/secret", 20.0)]  # fmt: skip
    with tempfile.TemporaryDirectory() as d:
        local, shared = os.path.join(d, "perf.jsonl"), os.path.join(d, "shared.jsonl")
        named[1]["id"] = "run:2"
        cost.append_samples(local, named)
        for _again in range(2):
            with contextlib.redirect_stderr(io.StringIO()) as err:
                cost.main(["share", shared, local])
            with open(shared) as f:
                text = f.read()
            check("secret" not in text and "secret" not in err.getvalue()
                  and [s["repo"] for s in cost.read_samples(shared)]
                  == ["swarm-routing/AntHocNet", None]
                  and "; 1 without their repository's name" in err.getvalue(),
                  f"share: an unlisted repository is not named ({text}, {err.getvalue()})")  # fmt: skip
        check(cost.read_samples(local) == named, "share: the local store keeps the name")
        many = [{**s, "image": cost.image_digest(mine), "id": f"run:{n}"}
                for n, s in enumerate(runs("o/secret", *range(9)))]  # fmt: skip
        check(cost.share(os.path.join(d, "x"), many + runs("o/secret", 1.0)) == (5, 5, 5),
              "share: counts the unnamed rows it writes, not those it reads")  # fmt: skip
    total = cost.job_estimates(jobs[:1], both + stored, 2, repo="o/two")[1]
    check(
        close(total, 12.0, 1e-9),
        f"a job: its own image's 2 min and its own 10 ({total})",
    )
    check(
        cost.overhead_sample(7, 600, CELL, "o/one")["repo"] == "o/one",
        "a sample names its repo",
    )
    check(
        not cost.usable({**old[0], "repo": 3}),
        "a repository that is no name is not usable",
    )


def test_bases():
    """An arm priced from both kinds of fit names both, whatever the job order."""
    base = {"kind": "perf", "arm": "x", "program": "p", "profile": "optimized", "nNodes": 50,
            "time": 300, "wall_s": 9.0}  # fmt: skip
    fitted = cost.fits(
        [{**base, "id": "a", "flows": 1, "cpu_s": 3.0}, {**base, "id": "b", "flows": 2}]
    )
    todo = [("a", 50, 300, 1, False, {"flows": 1}), ("b", 50, 300, 1, False, {"flows": 2})]
    for order in (todo, todo[::-1]):
        line = cost.report(cost.estimate(order, ["x"], fitted, None, 1, "p"), 1, fitted, "p")[0]
        check("fit: cpu_s/sim_s, wall_s" in line, f"estimate: every basis named ({line})")
    est = cost.estimate([("a", 50, 300, 1, True, {})], ["x", "new"], fitted, None, 1, "p")
    line = cost.report(est, 1, fitted, "p")[1]
    check("1 reusable\t~0.0" in line and "nothing to run" in line,
          f"estimate: an arm without samples, its jobs all reusable ({line})")  # fmt: skip


def test_guard():
    """A total that is not a finite number is unknown: refused."""
    for total in (float("nan"), float("inf"), None):
        why = cost.over_budget(total, 100)
        check(why and "unknown" in why, f"budget: a total of {total} is refused ({why})")
    check(cost.over_budget(99.0, 100) is None, "budget: a known total within it passes")


def test_appends():
    """Collects at once: each keeps the others' samples."""
    with tempfile.TemporaryDirectory() as d:
        path, real = os.path.join(d, "perf.jsonl"), cost.read_samples

        def slow(*paths):  # without a lock, all would read the same old file
            got = real(*paths)
            time.sleep(0.2)
            return got

        cost.read_samples = slow
        try:
            threads = [
                threading.Thread(
                    target=cost.append_samples,
                    args=(path, [{"kind": "overhead", "id": f"run:{i}", "seconds": 1}]),
                )
                for i in range(3)
            ]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
        finally:
            cost.read_samples = real
        ids = sorted(s["id"] for s in real(path))
        check(ids == ["run:0", "run:1", "run:2"], f"append: nothing lost to another ({ids})")


def test_rate():
    """#514: the price is CPU seconds per simulated second."""
    base = {"kind": "perf", "program": "p", "arm": "x", "profile": "optimized", "flows": 10,
            "nNodes": 50}  # fmt: skip
    # Two cells of one configuration at 0.1 CPU s per simulated second (within
    # 2 %); the 300 s one shared its machine, so its wall time is doubled.
    rows = [{**base, "id": f"{t}", "seed": s, "time": t, "cpu_s": (c := 0.1 * t * e),
             "wall_s": c * busy}
            for t, busy in ((300, 2.0), (900, 1.0)) for s, e in enumerate((0.98, 1.0, 1.02))]  # fmt: skip
    truth = 0.1 * 600
    fitted = cost.fits(rows)
    w, basis = cost.arm_wall(fitted, "p", "x", "optimized", 50, 600, {"flows": 10})
    bare = [{k: v for k, v in s.items() if k != "cpu_s"} for s in rows]
    wall = cost.arm_wall(cost.fits(bare), "p", "x", "optimized", 50, 600, {"flows": 10})[0]
    check(
        basis == "fit" and close(w, truth, 0.1) and abs(wall - truth) > 3 * abs(w - truth)
        and not close(wall, truth, 0.1),
        f"rate: 600 s from 300 s and 900 s: {w:.1f} s by CPU, {wall:.1f} s by wall, truth {truth}",
    )  # fmt: skip
    zero = cost.fits([{**s, "cpu_s": 0.0} for s in rows])
    got = cost.arm_wall(zero, "p", "x", "optimized", 50, 600, {"flows": 10})[0]
    check(got == wall > 0, f"rate: CPU readings of 0 are none, the wall time prices it ({got:.1f})")
    job = [("j", "p", ["x"], 50, 600, 1, {"flows": 10})]
    for samples, of in ((rows, "cpu_s/sim_s"), (bare, "wall_s")):
        for lines in (
            cost.step_limit(job, samples, 0.7)[0],
            cost.job_estimates(job, samples, 1)[0],
        ):
            check(lines[0].endswith(f"\t({of})"), f"rate: the line names its basis ({lines[0]})")
        far = cost.step_limit([(*job[0][:6], {"flows": 3})], samples, 0.7)[0][0]
        check(f"\t({of}, extrapolated: no samples" in far, f"rate: beside extrapolated ({far})")
    sizes = [{**base, "id": f"n{n}", "seed": 1, "time": t, "nNodes": n, "wall_s": 9.0,
              "cpu_s": 2e-4 * n**1.5 * t} for n in (25, 50, 100) for t in (60, 900)]  # fmt: skip
    w = cost.arm_wall(cost.fits(sizes), "p", "x", "optimized", 200, 300)[0]
    check(close(w, 2e-4 * 200**1.5 * 300, 0.02), f"rate: a function of nNodes ({w:.1f} s)")


def test_fit_both_stores():
    """Plain `fit` reads both stores as plan does: the local reading wins."""
    keep = {k: os.environ.pop(k, None) for k in ("NS3_CAMPAIGN_PERF", "NS3_CAMPAIGN_CACHE")}
    try:
        with tempfile.TemporaryDirectory() as d:
            os.environ["NS3_CAMPAIGN_CACHE"] = d
            row = {"kind": "perf", "id": "1", "arm": "x", "program": "p", "nNodes": 50, "time": 100}
            for path, wall in ((cost.store_path(d), 9.0), (cost.shared_copy(d), 3.0)):
                with open(path, "w") as f:
                    f.write(json.dumps({**row, "wall_s": wall}) + "\n")
            both, _e = run_main(["fit"])
            local, _e = run_main(["fit", cost.store_path(d)])
            mine = [ln for ln in both.splitlines() if ln.startswith("p\tx")]
            check(mine and mine[0] in local, f"fit: the local reading wins ({both} / {local})")
    finally:
        os.environ.pop("NS3_CAMPAIGN_CACHE", None)
        os.environ.update({k: v for k, v in keep.items() if v is not None})


def test_refresh():
    """#514: seeding again gives an old store's rows the keys they lack."""
    new = cost.cells_samples(SMOKE)
    since = ("propagation", "pause", "areaX", "areaY", "speed", "range", "mobility", "transport")
    stale = [{k: v for k, v in s.items() if k not in (*since, "image")} for s in new]
    arm, prog = new[0]["arm"], new[0]["program"]
    config = {"propagation": new[0]["propagation"], "pause": new[0]["pause"]}

    def basis(samples):
        return cost.arm_wall(cost.fits(samples), prog, arm, "optimized", 50, 300, config)[1]

    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "perf.jsonl")
        other = {"kind": "overhead", "id": "run:1", "seconds": 5.0}
        cost.append_samples(path, [*stale, other])
        check(
            basis(cost.read_samples(path)) == "extrapolated", "refresh: an old store extrapolates"
        )
        n = cost.append_samples(path, new)
        got = cost.read_samples(path)
        check(n == 0 and got == [*new, other], f"refresh: rows replaced in place, none added ({n})")
        check(basis(got) == "fit", "refresh: the seeded configuration is fitted")
        cost.append_samples(path, stale)
        check(cost.read_samples(path) == got, "refresh: a poorer reading replaces nothing")


if __name__ == "__main__":
    test_own_first()
    test_bases()
    test_guard()
    test_appends()
    test_rate()
    test_refresh()
    test_fit_both_stores()
    test_shared()
    test_fit()
    test_config_fit()
    test_estimate()
    test_samples()
    test_seed()
    test_older_rows()
    test_step_limit()
    test_verdict_cost()
    print("test_cost: all ok")
