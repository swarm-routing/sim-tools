#!/usr/bin/env python3
# Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
# SPDX-License-Identifier: MIT OR GPL-2.0-only
"""What a campaign costs, from ##PERF## samples (ns3-tools#95).

A sample is one ##PERF## row of the per-arm form (docs/markers.md) joined to
the ##CONFIG## line before it: arm, harness program, profile, scenario,
nNodes, time and the traffic load (flows, cbrBps; recorded, not fitted), with
its wall seconds. An overhead sample is what one cell run cost beyond its
##PERF## wall times (image pull, setup, upload), from the run's own timings.
`ns3-campaign collect` appends both to a local store (store_path(), bounded);
`seed` writes the same JSON lines from a swarm-routing/benchmarks checkout,
and a `perf-seed.jsonl` beside this file, when present, is read with the
store (the seed table).

The shared store (#467): campaigns/perf-samples.jsonl of swarm-routing/sim-tools,
so a session with an empty ~/.cache still has samples. `ns3-campaign` reads it
from `main` through the GitHub API (--dispatcher rest included), keeps the copy
in its cache for when GitHub does not answer, and adds it to the local store.
It changes only through a pull request: `share FILE` merges the local store
into a checkout's file and `collect` names that command. The file is bounded
(thin): the newest SHARED_PER_POINT samples of each image, program, arm,
configuration, nNodes and time, and SHARED_MAX lines in all, below the 1 MB the
API serves. Every sample in it names the image digest it ran on (from
##PROV##); one without a digest is not shared.

The fit, per (program, arm, profile): the CPU seconds of one simulated second,
cpu_s/time ~ a + b * nNodes^k (#514), times the simulated time asked for. It
prices a run's wall time on a campaign runner, where the harness has a core of
its own (over the committed cells wall_s is cpu_s); wall_s on a shared machine
also counts the waiting. Where no sample of the image has cpu_s, the older
curve is kept: wall_s ~ a + b * (nNodes^k * time). `fit` and the `estimate`
and `limit` lines name the basis, cpu_s/sim_s or wall_s. Either is fitted over
the samples of one image, never of several: the image with most samples (the
newest on a tie), chosen again for each configuration below (#467).
k is a least-squares grid search over 0.50..3.00 when the samples have two
node counts or more, else 1. a and b are ordinary least squares; one distinct
x, a < 0 or b <= 0 gives a fit through the origin (a = 0, b = sum wall /
sum x). The error reported is n and the RMSE, in the basis' unit. An arm without
samples is unknown: it gets the slowest fitted arm's prediction as a stated
upper bound, and with no fitted arm at all there is no number.

Each job is priced from its own configuration (sim-tools#504): a sample
records the cost keys its ##CONFIG## names (COST_KEYS: scenario, flows,
cbrBps, areaX, areaY, speed, pause, range, propagation, mobility,
transport), and a job's curve is fitted over the samples of its arm that
agree with it on every cost key its args set (config_of). So a protocol's
heavy anchor cells (100 nodes, two-ray, 900 s) no longer price its light
smoke cells. With no sample of that configuration the job falls back to the
arm's curve over all its samples, and the `estimate` and `limit` lines say it
is an extrapolation. `fit` prints the per-arm curves.

    python3 cost.py fit [PATH...]       # every fit and its error (default: the store)
    python3 cost.py seed DIR [--append] # samples of a benchmarks checkout or a cells dir
    python3 cost.py share FILE [PATH...] # merge the store (or PATHs) into the shared file

A PATH is a JSON-line sample file, a cell's results (.txt) or a directory of
them (every .txt under it). `seed` reads a swarm-routing/benchmarks checkout
(runs/*/cells/*.txt, each checked against its manifest's sha256) or, when DIR
has no runs/, every .txt under it: a protocol repository's results/cells/,
whose cells have no manifest (the harness program comes from each block's
##ARGS##). It prints the samples as JSON lines, or with --append adds them to
the store (deduplicated and bounded as `collect` does), so `plan` uses them.
A stored row it reads again is replaced when the new one names more: a store
seeded by an older version (before #508: no propagation, pause, ...; before
#467: no image) gains the keys by seeding again, and needs no fresh start.
Before #460 a protocol repository's cells reached no fit: the ##PERF## rows
of bee-anchor-2 (swarm-routing/BeeAdHoc) parse, but `fit` read only JSON
lines and `seed` only a benchmarks checkout.

The step limit (#460): a cell runs as one job, whose run step in
swarm-routing/.github reusable-benchmark-cell.yml (and campaign-cell.yml) is
capped at STEP_LIMIT_MIN = 340 minutes; a seed block that takes longer is
cancelled. A job's wall time is its arms run one after another, each for
every seed of its block (the fit per arm, or the slowest known arm's bound).
`step_limit` gives one `limit` line per job and flags a job above the margin,
STEP_MARGIN = 0.70 of the limit unless the plan's `step_limit_margin` or
`--step-limit-margin` says otherwise, naming the largest seed block that
fits. `ns3-campaign plan` prints the lines for every plan, `dispatch` refuses
a flagged job unless `--yes-over-limit`, and with no sample the one line says
so; a job whose arms or size are unknown is reported, never refused.

Statistics stay scripted (org rule 13): this is the only place a cost is
estimated, and ##PERF## never feeds a verdict. `ns3-campaign verdicts` prints
each arm's CPU s per simulated s and events/s per cell on stderr after its
verdicts (verdict_cost_lines, ns3-tools#91): median and min..max across the
seeds, descriptive and unpaired, and nothing at all without ##PERF## rows.
"""

import argparse
import hashlib
import json
import math
import os
import re
import statistics
import sys

try:
    import fcntl
except ImportError:  # not a POSIX system: the store is not locked
    fcntl = None

try:  # as the ns3_tool package, or as a script beside its siblings
    from . import bench_parse
except ImportError:
    import bench_parse

SEED_TABLE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "perf-seed.jsonl")
STORE_MAX = int(os.environ.get("NS3_CAMPAIGN_PERF_MAX", "20000"))  # lines kept, newest
SHARED_FILE = "campaigns/perf-samples.jsonl"  # in swarm-routing/sim-tools (#467)
SHARED_PER_POINT = 5  # samples kept per image, arm, configuration, nNodes and time
SHARED_MAX = 2000  # lines
SHARED_BYTES = 990_000  # and bytes: the contents API serves no file above 1 MB
STEP_LIMIT_MIN = 340  # reusable-benchmark-cell.yml's run step, timeout-minutes (#460)
STEP_MARGIN = 0.70  # flag a job above this share of the step limit
K_GRID = [round(0.5 + 0.05 * i, 2) for i in range(51)]  # 0.50 .. 3.00
CONFIG = re.compile(r"^\s*##CONFIG##\s+(\S+=.*)$")
# #504: the configuration keys that change a run's cost beside nNodes and time
# (which the curve fits). A sample records those its ##CONFIG## names; a job
# is priced from the samples that agree with it on every one its args set.
COST_KEYS = (
    "scenario",
    "flows",
    "cbrBps",
    "areaX",
    "areaY",
    "speed",
    "pause",
    "range",
    "propagation",
    "mobility",
    "transport",
)
# Recorded on every sample since ns3-tools#95 (None when absent); the others
# only when the ##CONFIG## names them, so older samples keep their shape.
ALWAYS_KEYS = ("scenario", "flows", "cbrBps")


def store_path(cache):
    """The sample store: NS3_CAMPAIGN_PERF, else <cache>/perf.jsonl."""
    return os.environ.get("NS3_CAMPAIGN_PERF") or os.path.join(cache, "perf.jsonl")


# --- samples ------------------------------------------------------------------


def shared_copy(cache):
    """Where ns3-campaign keeps the shared file it last read (#467)."""
    return os.path.join(cache, "perf-shared.jsonl")


def _num(v):
    for conv in (int, float):
        try:
            return conv(v)
        except (TypeError, ValueError):
            pass
    return None


def image_digest(ref):
    """The sha256:... of an image reference, None without one."""
    m = re.search(r"@(sha256:[0-9a-f]{64})$", ref or "")
    return m[1] if m else None


def samples_of_text(text, profile="optimized", program=None, source=None):
    """The per-arm ##PERF## rows of a cell's text as sample dicts.

    Each row takes nNodes, time, flows and cbrBps from the last ##CONFIG##
    key=value line before it, and its id and image digest from the ##PROV##
    line closing its block (id: key=, else run_id=, else `source`). Rows without a seed, an arm
    or a wall time (AntHocNet's per-process 'all' form) are skipped."""
    out, block, config, prog = [], [], {}, program
    for line in text.splitlines() + ["##PROV## (end)"]:
        m = CONFIG.match(line)
        if m:  # the scenario's key=value line, not a '##CONFIG## attr ...' one
            config = dict(t.split("=", 1) for t in m[1].split() if "=" in t)
            continue
        if line.startswith("##ARGS## "):
            prog = line.split()[1] if len(line.split()) > 1 else prog
            continue
        if line.startswith("##PROV##"):
            prov = dict(t.split("=", 1) for t in line.split()[1:] if "=" in t)
            sid = prov.get("key") or (f"run:{prov['run_id']}" if "run_id" in prov else source)
            for row in block:
                row["id"] = sid
                row["image"] = image_digest(prov.get("image"))
                row["program"] = row["program"] or prog
                out.append(row)
            block = []
            continue
        for p in bench_parse.parse_perf(line):
            if p["seed"] is None or p["wall_s"] is None or p["arm"] in (None, "all"):
                continue
            row = {
                "kind": "perf",
                "arm": p["arm"],
                "program": prog,
                "profile": profile,
                "scenario": config.get("scenario", p["scenario"]),
                "nNodes": _num(config.get("nNodes")),
                "time": _num(config.get("time")),
                "flows": _num(config.get("flows")),
                "cbrBps": _num(config.get("cbrBps")),
                "seed": p["seed"],
                "wall_s": p["wall_s"],
                "cpu_s": p["cpu_s"],
                "events": p["events"],
            }
            for k in COST_KEYS:  # #504
                if k not in ALWAYS_KEYS and k in config:
                    v = _num(config[k])
                    row[k] = config[k] if v is None else v
            block.append(row)
    return out


def overhead_sample(run_id, seconds, text):
    """One run's overhead: its duration minus its ##PERF## wall times. None if
    < 0, or without a wall time for every arm: the simulation would count too."""
    walls = [r["wall_s"] for r in bench_parse.parse_perf(text) if r["arm"] != "all"]
    if not walls or None in walls:
        return None
    over = seconds - sum(walls)
    if over < 0:
        return None
    image = re.search(r"^##PROV## .*\bimage=(\S+)", text, re.M)
    return {
        "kind": "overhead",
        "id": f"run:{run_id}",
        "seconds": round(over, 3),
        "image": image_digest(image[1]) if image else None,
    }


# --- per-arm cost under the verdicts (ns3-tools#91) ---------------------------

VERDICT_NOTE = "(##PERF##: descriptive, unpaired, noisy; never a verdict or a gate)"


def _spread(xs):
    """'median [min..max]' of the values, '-' with none."""
    xs = sorted(xs)
    if not xs:
        return "-"
    return f"{statistics.median(xs):.4g} [{xs[0]:.4g}..{xs[-1]:.4g}]"


def arm_cost(text, arms):
    """{arm: (n, cpu_s/sim_s spread, events/s spread)} of a cell's per-arm
    ##PERF## rows, for the arms in `arms` that have one, in that order. Simulated
    seconds are the `time=` of the ##CONFIG## before each row; a value the row
    cannot give (no CPU, events or time) is left out, '-' when none is left."""
    by = {}
    for s in samples_of_text(text):
        by.setdefault(s["arm"], []).append(s)
    out = {}
    for arm in arms:
        rows = by.get(arm)
        if not rows:
            continue
        cpu = [s["cpu_s"] / s["time"] for s in rows if s["cpu_s"] is not None and s["time"]]
        eps = [s["events"] / s["wall_s"] for s in rows if s["events"] is not None and s["wall_s"]]
        out[arm] = (len(rows), _spread(cpu), _spread(eps))
    return out


def verdict_cost_lines(head, cells):
    """The cost lines `ns3-campaign verdicts` prints on stderr after its verdicts.

    `head` names every label column, the arm's last (["cell", "arm"]); `cells`
    is [(labels, text, arms)], labels the columns before the arm. One row per (labels, arm) with ##PERF## rows, under
    one header; no row at all gives [] (nothing printed). Descriptive only:
    median and min..max across the cell's seeds, never paired, never a gate."""
    rows = []
    for labels, text, arms in cells:
        for arm, (n, cpu, eps) in arm_cost(text, arms).items():
            rows.append("\t".join(["cost", *labels, arm, str(n), cpu, eps]))
    if not rows:
        return []
    cols = ["cost", *head, "n", "cpu_s/sim_s median [min..max]", "events/s median [min..max]"]
    return ["\t".join([*cols, VERDICT_NOTE]), *rows]


def _sample_id(s):
    return json.dumps([s.get("kind"), s.get("id"), s.get("scenario"), s.get("arm"), s.get("seed")])


def read_samples(*paths):
    """Every usable sample of the JSON-line files that exist, in order (bad lines skipped)."""
    out = []
    for path in paths:
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                lines = f.readlines()
        except OSError:
            continue
        for line in lines:
            try:
                s = json.loads(line)
            except (ValueError, RecursionError):
                continue
            if usable(s):
                out.append(s)
    return out


def usable(s):
    """Whether an estimate can read `s`: its numbers are finite, none negative, and its
    names strings (or absent), a perf sample names its arm and an overhead
    sample has its seconds."""
    if not isinstance(s, dict):
        return False

    def number(v):
        return isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v < 1e15

    if not all(isinstance(s.get(k), (str, type(None))) for k in ("program", "profile", "image")):
        return False

    if s.get("kind") == "overhead":
        return number(s.get("seconds"))
    keys = ("nNodes", "time", "wall_s", "cpu_s")
    return isinstance(s.get("arm"), str) and all(s.get(k) is None or number(s[k]) for k in keys)


def append_samples(path, new, limit=None):
    """Add the samples not yet stored (same kind, id, scenario, arm, seed), replace
    a stored one by a fuller reading of it (merge), then keep the newest `limit`
    lines (STORE_MAX). Returns how many were added."""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path + ".lock", "w") as lock:  # two collects at once lose no sample
        if fcntl:
            fcntl.flock(lock, fcntl.LOCK_EX)  # released when it closes
        return _append(path, new, STORE_MAX if limit is None else limit)


def _append(path, new, limit):
    old = read_samples(path)
    kept = merge(old, [s for s in new if s.get("id") is not None])
    added = len(kept) - len(merge(old))
    if kept == old and len(old) <= limit:
        return 0
    kept = kept[-limit:] if limit > 0 else []
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        for s in kept:
            f.write(json.dumps(s, sort_keys=True) + "\n")
    os.replace(tmp, path)
    return added


def merge(*groups):
    """The samples of every group, one of each (_sample_id): the first, or a
    later one that names every key the first does and more (#514), in its place."""
    out = {}
    for group in groups:
        for s in group:
            sid = _sample_id(s) if s.get("id") is not None else id(s)
            if sid not in out or _keys(out[sid]) < _keys(s):
                out[sid] = s
    return list(out.values())


def both_stores(local, shared):
    """The samples of the local store and the shared one (#467), the local ones last
    (newest). Of a sample both have, the local reading, unless the shared says more."""
    local = merge(local)
    both = merge(local, shared)
    return both[len(local) :] + both[: len(local)]


def _keys(s):
    return {k for k, v in s.items() if v is not None}


def thin(samples):
    """`samples` that name an image, bounded: the newest (last) SHARED_PER_POINT
    of each point of a curve, then the newest SHARED_MAX lines in SHARED_BYTES."""

    def same(v):  # as _same compares: 30 is 30.0
        n = _float(v)
        return str(v) if n is None else n

    kept, count, size = [], {}, 0
    for s in reversed(samples):
        if not re.fullmatch("sha256:[0-9a-f]{64}", s.get("image") or ""):
            continue
        line = len(_shared_line(s))
        if line > SHARED_BYTES:  # it would end the walk before anything is kept
            continue
        keys = ("kind", "image", "program", "arm", "profile", "nNodes", "time", *COST_KEYS)
        point = tuple(same(s.get(k)) for k in keys)
        count[point] = count.get(point, 0) + 1
        if count[point] <= SHARED_PER_POINT:
            size += line
            if len(kept) == SHARED_MAX or size > SHARED_BYTES:
                break
            kept.append(s)
    return kept[::-1]


def _shared_line(s):
    return json.dumps(s, sort_keys=True, separators=(",", ":")) + "\n"  # ASCII: a byte each


def share(path, new):
    """Merge `new` into the shared file at `path`; (samples now, how many new)."""
    old = read_samples(path)
    kept = thin(merge(old, new))
    known = {_sample_id(s) for s in old}
    with open(path, "w") as f:
        for s in kept:
            f.write(_shared_line(s))
    return len(kept), sum(_sample_id(s) not in known for s in kept)


# --- the fit ------------------------------------------------------------------

RATE, WALL = "cpu_s/sim_s", "wall_s"  # what a fit is of (#514)


def _ols(xs, ys):
    """(a, b) of y = a + b x, or a fit through the origin when OLS cannot hold."""
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx > 0:
        b = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx
        a = my - b * mx
        if a >= 0 and b > 0:
            return a, b
    sx = sum(xs)
    return 0.0, (sum(ys) / sx if sx > 0 else 0.0)


def _sse(a, b, xs, ys):
    return sum((y - a - b * x) ** 2 for x, y in zip(xs, ys))


def fit(points):
    """{a, b, k, n, rmse} of wall ~ a + b * (nNodes^k * time) over
    [(nNodes, time, wall)]; None without a usable point."""
    pts = [(n, t, w) for n, t, w in points if n and t and n > 0 and t > 0 and w is not None]
    if not pts:
        return None
    grid = K_GRID if len({n for n, _t, _w in pts}) > 1 else [1.0]
    best = None
    ys = [w for _n, _t, w in pts]
    for k in grid:
        xs = [n**k * t for n, t, _w in pts]
        a, b = _ols(xs, ys)
        sse = _sse(a, b, xs, ys)
        if best is None or sse < best[0] - 1e-12:
            best = (sse, a, b, k)
    sse, a, b, k = best
    return {"a": a, "b": b, "k": k, "n": len(pts), "rmse": math.sqrt(sse / len(pts))}


def predict(f, nodes, time):
    """Seconds of one run of `time` simulated seconds on `nodes` nodes."""
    if f.get("of") == RATE:
        return time * predict({**f, "of": None}, nodes, 1)
    return max(0.0, f["a"] + f["b"] * nodes ** f["k"] * time)


class Fits(dict):
    """{(program, arm, profile): fit}, the arm's curve over all its samples,
    keeping the samples so a job can be priced from its own configuration
    (#504, config_fit)."""

    def __init__(self, curves, samples):
        super().__init__(curves)
        self.samples = samples
        self.by_config = {}


def image_fit(samples):
    """fit() over the samples of one image, the one with most usable samples
    (the newest, last recorded, on a tie), with its digest as `image` (#467) and
    `of`: RATE over its samples with cpu_s, WALL when it has none (#514)."""
    by = {}
    for s in samples:
        if (s.get("nNodes") or 0) > 0 and (s.get("time") or 0) > 0 and s.get("wall_s") is not None:
            mine = by.pop(s.get("image"), [])  # re-inserted: the last key is the newest
            by[s.get("image")] = [*mine, s]
    if not by:
        return None
    image = max(reversed(by), key=lambda i: len(by[i]))
    # A CPU time of 0 is no reading: fitted, it would price a job at nothing.
    rates = [(s["nNodes"], 1, s["cpu_s"] / s["time"]) for s in by[image] if s.get("cpu_s")]
    f = fit(rates or [(s["nNodes"], s["time"], s["wall_s"]) for s in by[image]])
    return f and {**f, "image": image, "of": RATE if rates else WALL}


def fits(samples):
    """{(program, arm, profile): fit} of the perf samples (a Fits)."""
    perf = [s for s in samples if s.get("kind", "perf") == "perf"]
    groups = {}
    for s in perf:
        groups.setdefault((s.get("program"), s.get("arm"), s.get("profile")), []).append(s)
    out = {key: f for key, group in groups.items() if (f := image_fit(group))}
    return Fits(out, perf)


def config_of(params):
    """The cost keys a job's parsed args set ({key: value}), for config_fit.
    `--area` is the harness's shorthand for areaX = areaY (its ##CONFIG## names
    those), so it sets either one its args leave out. A bare flag (True) sets
    nothing; a value of 1 is a value."""
    params = dict(params)
    area = params.get("area")
    if area is not None and area is not True:
        for k in ("areaX", "areaY"):
            if params.get(k) is None:
                params[k] = area
    return {
        k: params[k] for k in COST_KEYS if params.get(k) is not None and params.get(k) is not True
    }


def _float(v):
    """`v` as a float, without truncating a fraction; None if it is not a number."""
    if isinstance(v, bool):
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _same(a, b):
    na, nb = _float(a), _float(b)
    if na is not None and nb is not None:
        return na == nb
    return str(a) == str(b)


def config_fit(fitted, program, arm, profile, config):
    """The fit over the samples of (program, arm, profile) that agree with
    `config` on every key it sets (#504); a sample that does not record a key
    does not agree. None when no such sample fits (or `fitted` holds no
    samples: a plain dict)."""
    samples = getattr(fitted, "samples", None)
    if samples is None or not config:
        return None
    ck = (program, arm, profile, tuple(sorted((k, str(v)) for k, v in config.items())))
    if ck not in fitted.by_config:
        mine = [
            s
            for s in samples
            if (s.get("program"), s.get("arm"), s.get("profile")) == (program, arm, profile)
            and all(s.get(k) is not None and _same(s.get(k), v) for k, v in config.items())
        ]
        fitted.by_config[ck] = image_fit(mine)
    return fitted.by_config[ck]


def arm_fit(fitted, program, arm, profile, config=None):
    """(fit, basis) of an arm: 'fit' (the cell's configuration, or no
    configuration given: the arm's curve), 'extrapolated' (a configuration
    with no sample: the arm's curve over all its samples), or (None, None)."""
    if config:
        f = config_fit(fitted, program, arm, profile, config)
        if f:
            return f, "fit"
    f = fitted.get((program, arm, profile))
    if f:
        return f, ("extrapolated" if config else "fit")
    return None, None


def priced_by(fitted, program, arms, profile, config=None):
    """What the arms' fits are of: 'cpu_s/sim_s', 'wall_s' or both (#514)."""
    of = [arm_fit(fitted, program, arm, profile, config)[0] for arm in arms]
    return ", ".join(sorted({f.get("of", WALL) for f in of if f}))


def overhead(samples):
    """(median overhead seconds per run, how many runs), or (None, 0)."""
    xs = sorted(s["seconds"] for s in samples if s.get("kind") == "overhead")
    if not xs:
        return None, 0
    mid = len(xs) // 2
    return (xs[mid] if len(xs) % 2 else (xs[mid - 1] + xs[mid]) / 2), len(xs)


def arm_wall(fitted, program, arm, profile, nodes, time, config=None):
    """(seconds per run, basis): basis is 'fit' (from the samples of the
    cell's `config` when given, #504), 'extrapolated' (no sample of that
    configuration: the arm's curve over all its samples), 'bound:<arm>' (the
    slowest fitted arm, an upper bound) or None with seconds None (unknown)."""
    if not nodes or not time:
        return None, None
    f, basis = arm_fit(fitted, program, arm, profile, config)
    if f:
        return predict(f, nodes, time), basis
    for same in (True, False):  # the slowest fitted arm, same program and profile first
        cands = [
            (predict(g, nodes, time), a)
            for (p, a, pr), g in fitted.items()
            if not same or (p == program and pr == profile)
        ]
        if cands:
            secs, slow = max(cands)
            return secs, f"bound:{slow}"
    return None, None


def makespan(durations, slots):
    """Longest-processing-time-first schedule of `durations` on `slots` runners."""
    loads = [0.0] * max(1, slots)
    for d in sorted(durations, reverse=True):
        i = loads.index(min(loads))
        loads[i] += d
    return max(loads) if durations else 0.0


def estimate(jobs, arms, fitted, over, cap, program, profile="optimized"):
    """The cost of `jobs` [(label, nNodes, time, seeds_in_block, reusable[,
    config])], `config` the cost keys the job's args set (config_of, #504).

    Returns {arms: {arm: {cells, reusable, minutes, elapsed, basis,
    extrapolated}}, total: {...}, overhead: seconds or None}; minutes/elapsed
    are None when unknown, and `extrapolated` counts the jobs priced from the
    arm's curve for want of samples of their configuration. A job runs its
    arms and seeds one after another; reusable jobs are free; elapsed is the
    makespan at `cap` with the runners free."""
    per_arm, durations, unknown = {}, [], False
    run = [j for j in jobs if not j[4]]
    for arm in arms:
        row = {"cells": len(jobs), "reusable": len(jobs) - len(run), "basis": "fit"}
        row["extrapolated"], row["fit"], row["of"] = 0, None, []
        secs = []
        for label, nodes, time, n, *rest in run:
            config = rest[1] if len(rest) > 1 else None
            w, basis = arm_wall(fitted, program, arm, profile, nodes, time, config)
            if w is None:
                row["basis"] = None
                break
            if basis == "extrapolated":
                row["extrapolated"] += 1
            elif basis != "fit":
                row["basis"] = basis
            if basis in ("fit", "extrapolated"):
                f = arm_fit(fitted, program, arm, profile, config)[0]
                row["fit"] = row["fit"] or f
                row["of"] = sorted({*row["of"], f.get("of", WALL)})
            secs.append(w * n)
        if row["basis"] is None:
            row.update(minutes=None, elapsed=None)
            unknown = True
        else:
            row.update(minutes=sum(secs) / 60, elapsed=makespan(secs, cap) / 60)
        per_arm[arm] = row
        durations.append(secs)
    total = {"cells": len(jobs), "reusable": len(jobs) - len(run)}
    if unknown:
        total.update(minutes=None, elapsed=None)
    else:
        jobs_s = [sum(d[i] for d in durations) + (over or 0) for i in range(len(run))]
        total.update(minutes=sum(jobs_s) / 60, elapsed=makespan(jobs_s, cap) / 60)
    total["bound"] = any(r["basis"] not in ("fit", None) for r in per_arm.values())
    return {"arms": per_arm, "total": total, "overhead": over}


def _mins(x, bound):
    if x is None:
        return "unknown"
    return f"{'<=' if bound else '~'}{x:.1f}"


def _overhead_line(over, nover):
    return "estimate\toverhead\t" + (
        f"{over / 60:.1f} min per run (median of {nover} run(s))"
        if over is not None
        else "no samples: 0 counted"
    )


def report(est, cap, fitted, program, profile="optimized", nover=0):
    """The estimate as tab-separated `estimate` lines."""
    lines = []
    for arm, r in est["arms"].items():
        if r["basis"] == "fit":
            f = r.get("fit") or fitted.get((program, arm, profile))
        if r["basis"] == "fit" and not f:
            why = "nothing to run"
        elif r["basis"] == "fit":
            of = ", ".join(r.get("of") or [f.get("of", WALL)])
            why = f"fit: {of}, n={f['n']}, k={f['k']:.2f}, rmse {f['rmse']:.2g}"
            if r.get("extrapolated"):  # #504
                why += (
                    f"; extrapolated for {r['extrapolated']} of {r['cells'] - r['reusable']} "
                    "job(s): no samples of their configuration, the arm's curve over all its samples"
                )
        elif r["basis"]:
            why = f"no samples: upper bound from the slowest known arm, {r['basis'][6:]}"
        else:
            why = "unknown: no samples (or no --nNodes/--time in the cell args)"
        b = r["basis"] not in ("fit", None)
        lines.append(
            f"estimate\t{arm}\t{r['cells']} cells, {r['reusable']} reusable\t"
            f"{_mins(r['minutes'], b)} runner-min\t{_mins(r['elapsed'], b)} min elapsed "
            f"at cap {cap}\t({why})"
        )
    lines.append(_overhead_line(est["overhead"], nover))
    t = est["total"]
    lines.append(
        f"estimate\ttotal\t{t['cells']} cells, {t['reusable']} reusable\t"
        f"{_mins(t['minutes'], t['bound'])} runner-min\t"
        f"{_mins(t['elapsed'], t['bound'])} min elapsed at cap {cap}"
    )
    return lines


# --- the budget guard (#95, #543) ----------------------------------------------


def valid_budget(v):
    """A budget in runner-minutes: a finite number above 0."""
    return isinstance(v, (int, float)) and not isinstance(v, bool) and 0 < v < math.inf


def add_budget_args(s):
    """dispatch's --budget-minutes and --yes-over-budget, for both kinds of plan."""
    s.add_argument(
        "--budget-minutes",
        type=float,
        metavar="N",
        help="refuse an estimate over N runner-minutes, or an unknown one "
        "(default: the plan's budget_minutes, else no guard; #95)",
    )
    s.add_argument(
        "--yes-over-budget",
        action="store_true",
        help="dispatch even when the estimate is over the budget or unknown",
    )


def budget_of(a, plan):
    """The budget in force: --budget-minutes, else the plan's, else None (no guard)."""
    flag = getattr(a, "budget_minutes", None)
    budget = flag if flag is not None else plan.get("budget_minutes")
    if budget is not None and not valid_budget(budget):
        sys.exit(f"--budget-minutes {budget}: runner-minutes > 0")
    return budget


def over_budget(total, budget):
    """Why an estimate of `total` runner-minutes (None: unknown) breaks `budget`, or None."""
    if total is None or not math.isfinite(total):
        return f"no estimate (unknown cost) against the budget of {budget}"
    if total > budget:
        return f"estimated {total:.1f} runner-minutes, over the budget of {budget}"
    return None


def budget_guard(budget, lines, total, n, yes):
    """Exit when the estimate (`lines`, `total` or None) of the `n` cells still
    to send is over `budget` or unknown, unless `yes`, which prints it."""
    why = over_budget(total, budget)
    if why is None:
        return
    breakdown = "\n".join(lines or ["estimate\t(no ##PERF## samples yet)"])
    if not yes:
        sys.exit(
            f"dispatch refused: {why} runner-minutes for {n} cell(s) "
            f"not yet dispatched or reused\n{breakdown}\n"
            "(--yes-over-budget dispatches anyway; reusable cells are not subtracted)"
        )
    print(f"over budget, dispatching anyway: {why}\n{breakdown}", file=sys.stderr)


def job_estimates(rows, samples, cap, profile="optimized"):
    """(estimate lines, total runner-minutes or None) of step_limit's `rows`,
    whose jobs may differ in program and arms (a change-test plan's). One
    unknown job makes the total unknown; no job costs 0, samples or not."""
    if rows and not samples:
        return [
            "estimate\tno ##PERF## samples: no job's cost is known; seed the store "
            "with cost.py seed DIR --append"
        ], None
    fitted = fits(samples)
    over, nover = overhead(samples)
    lines, secs, bound, unknown = [], [], False, 0
    for label, program, arms, nodes, time, seeds, *rest in rows:
        per, basis = job_wall(
            fitted, program, arms, nodes, time, profile, rest[0] if rest else None
        )
        if per is None:
            unknown += 1
            lines.append(
                f"estimate\t{label}\tunknown\t(no samples for its arms, no --protocols, "
                "or no --nNodes/--time)"
            )
            continue
        b = basis not in ("fit", "extrapolated")
        bound = bound or b
        secs.append(per * seeds + (over or 0))
        of = priced_by(fitted, program, arms, profile, rest[0] if rest else None)
        why = f"\t(upper bound from the slowest known arm, {basis[6:]})" if b else f"\t({of})"
        if basis == "extrapolated":
            why = f"\t({of}, extrapolated: no samples of its configuration)"
        lines.append(f"estimate\t{label}\t{_mins(secs[-1] / 60, b)} runner-min{why}")
    lines.append(_overhead_line(over, nover))
    total = None if unknown else sum(secs) / 60
    elapsed = None if unknown else makespan(secs, cap) / 60
    lines.append(
        f"estimate\ttotal\t{len(rows)} job(s)\t{_mins(total, bound)} runner-min\t"
        f"{_mins(elapsed, bound)} min elapsed at cap {cap}"
    )
    return lines, total


# --- the step limit (#460) -----------------------------------------------------


def step_margin(flag=None, plan_value=None):
    """The margin in force: --step-limit-margin, else the plan's, else STEP_MARGIN."""
    m = flag if flag is not None else plan_value if plan_value is not None else STEP_MARGIN
    if isinstance(m, bool) or not isinstance(m, (int, float)) or not 0 < m <= 1:
        sys.exit(f"step_limit_margin {m!r}: a share of the step limit, 0 < margin <= 1")
    return float(m)


def job_wall(fitted, program, arms, nodes, time, profile="optimized", config=None):
    """(seconds per seed, basis) of one job: its arms one after another; basis
    'fit', 'extrapolated' (an arm with no sample of `config`, #504),
    'bound:<arm>' (an upper bound) or None with seconds None (unknown)."""
    if not arms:
        return None, None
    total, basis = 0.0, "fit"
    for arm in arms:
        w, b = arm_wall(fitted, program, arm, profile, nodes, time, config)
        if w is None:
            return None, None
        if b == "extrapolated":
            basis = b if basis == "fit" else basis
        elif b != "fit":
            basis = b
        total += w
    return total, basis


def step_limit(rows, samples, margin, limit=STEP_LIMIT_MIN, profile="optimized"):
    """(lines, flagged labels) of the jobs `rows` [(label, program, arms, nNodes,
    time, seeds[, config])] against `margin` of the step limit, as `limit`
    lines; `config` the cost keys the job's args set (config_of, #504)."""
    cap = margin * limit
    over = f"{round(cap, 1):g} min ({round(margin * 100, 1):g}% of the {limit}-min step limit"
    fitted = fits(samples)
    if not fitted:
        return [
            f"limit\tno ##PERF## samples: no job's wall time is known, none is checked "
            f"against {over}; seed the store with cost.py seed DIR --append)"
        ], []
    lines, flagged = [], []
    for label, program, arms, nodes, time, seeds, *rest in rows:
        config = rest[0] if rest else None
        per, basis = job_wall(fitted, program, arms, nodes, time, profile, config)
        if per is None:
            lines.append(
                f"limit\t{label}\tunknown\t(no samples for its arms, no --protocols, "
                "or no --nNodes/--time)"
            )
            continue
        bound = basis not in ("fit", "extrapolated")
        minutes = per * seeds / 60
        est = f"{'<=' if bound else '~'}{minutes:.1f} min"
        of = priced_by(fitted, program, arms, profile, config)
        why = f"\t(upper bound from the slowest known arm, {basis[6:]})" if bound else f"\t({of})"
        if basis == "extrapolated":  # #504
            why = f"\t({of}, extrapolated: no samples of its configuration, the arm's curve over all its samples)"
        if minutes <= cap:
            lines.append(f"limit\t{label}\t{est}\tok{why}")
            continue
        flagged.append(label)
        fit_n = int(cap * 60 // per) if per > 0 else seeds
        hint = (
            f"blocks of at most {fit_n} seed(s) fit"
            if fit_n
            else "not even one seed fits: split the cell"
        )
        lines.append(
            f"limit\t{label}\t{est}\tOVER {over}): {seeds} seed(s) in the block, {hint}{why}"
        )
    lines.append(f"limit\t{len(flagged)} of {len(rows)} job(s) over {over})")
    return lines, flagged


# --- the seed table -----------------------------------------------------------


def cell_files(root):
    """(base, [real path of every .txt under `root`]), sorted; a file is itself.
    A file whose real path (symlinks resolved) leaves `root` is skipped."""
    base = os.path.realpath(root)
    if os.path.isfile(base):
        return os.path.dirname(base), [base]
    out = []
    for d, _ds, fs in os.walk(base):
        for name in fs:
            real = os.path.realpath(os.path.join(d, name))
            if name.endswith(".txt") and os.path.commonpath([real, base]) == base:
                out.append(real)
    return base, sorted(out)


def cells_samples(root, profile="optimized"):
    """Samples of every .txt under `root`: a protocol repository's results/cells/
    (no manifest; each block's program from its ##ARGS##)."""
    out = []
    base, paths = cell_files(root)
    for path in paths:
        with open(path, encoding="utf-8", errors="replace") as f:
            out += samples_of_text(f.read(), profile, None, os.path.relpath(path, base))
    return out


def path_samples(*paths):
    """Samples of JSON-line files, cell .txt files and directories of cells."""
    out = []
    for path in paths:
        if os.path.isdir(path) or path.endswith(".txt"):
            out += cells_samples(path)
        else:
            out += read_samples(path)
    return out


def seed_samples(root):
    """Samples of every runs/*/cells/*.txt of a benchmarks checkout whose
    sha256 matches its manifest entry (others are skipped, on stderr)."""
    out, runs = [], os.path.join(root, "runs")
    for run in sorted(os.listdir(runs)) if os.path.isdir(runs) else []:
        mpath = os.path.join(runs, run, "manifest.json")
        if not os.path.isfile(mpath):
            continue
        with open(mpath) as f:
            man = json.load(f)
        profile = (man.get("base_image") or {}).get("profile", "optimized")
        program = (man.get("harness") or {}).get("program")
        for entry in man.get("files", []):
            rel = entry.get("path", "")
            path = os.path.join(runs, run, rel)
            if not rel.startswith("cells/") or not os.path.isfile(path):
                continue
            with open(path, "rb") as f:
                data = f.read()
            if hashlib.sha256(data).hexdigest() != entry.get("sha256"):
                print(f"{path}: sha256 is not its manifest entry's; skipped", file=sys.stderr)
                continue
            out += samples_of_text(data.decode(), profile, program, f"{run}/{rel}")
    return out


def main(argv=None):
    p = argparse.ArgumentParser(prog="cost.py", description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("fit", help="every fit and its error")
    s.add_argument("files", nargs="*", help="sample files (default: the store and seed table)")
    s = sub.add_parser(
        "seed", help="samples of a benchmarks checkout or a cells directory, as JSON lines"
    )
    s.add_argument("benchmarks", help="a benchmarks checkout, or a protocol's results/cells/")
    s.add_argument("--append", action="store_true", help="add them to the store instead")
    s = sub.add_parser("share", help="merge samples into the shared file, to commit in a PR")
    s.add_argument("file", help=f"a sim-tools checkout's {SHARED_FILE}")
    s.add_argument("paths", nargs="*", help="sample files or cells (default: the local store)")
    a = p.parse_args(argv)
    cache = os.environ.get("NS3_CAMPAIGN_CACHE") or os.path.join(
        os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "ns3-campaign"
    )
    if a.cmd == "seed":
        root = a.benchmarks
        if os.path.isdir(os.path.join(root, "runs")):
            new = seed_samples(root)
        else:
            new = cells_samples(root)
        if a.append:
            n = append_samples(store_path(cache), new)
            print(f"{len(new)} sample(s) read, {n} added to {store_path(cache)}", file=sys.stderr)
            return
        for s in new:
            print(json.dumps(s, sort_keys=True))
        return
    if a.cmd == "share":
        new = path_samples(*(a.paths or [store_path(cache)]))
        total, added = share(a.file, new)
        bare = sum(not s.get("image") for s in new)
        print(
            f"{len(new)} sample(s) read, {added} added, {total} in {a.file}"
            + (f"; {bare} without an image digest not shared" if bare else ""),
            file=sys.stderr,
        )
        return
    if a.files:
        samples = path_samples(*a.files)
    else:
        samples = both_stores(
            read_samples(store_path(cache), SEED_TABLE), read_samples(shared_copy(cache))
        )
    for (program, arm, profile), f in sorted(fits(samples).items(), key=str):
        print(
            f"{program}\t{arm}\t{profile}\t{f['of']}\tn={f['n']}\ta={f['a']:.4g}\tb={f['b']:.4g}\t"
            f"k={f['k']:.2f}\trmse={f['rmse']:.3g}\timage={f['image'] or '-'}"
        )
    over, n = overhead(samples)
    print(f"overhead\t{'-' if over is None else f'{over:.1f} s'}\t(median of {n} run(s))")


if __name__ == "__main__":
    main()
