#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR GPL-2.0-only
# Copyright (C) 2026 Daniel Henrique Joppi
"""Validate + summarize classified campaign CSVs (run-scenarios.py schema).

The campaign CSVs (results/campaign/*.csv, or a
fresh `run-scenarios.py --out` file) are hundreds of cells wide; never load
them into LLM context to compare by eye. This script does the schema check,
the per-point AntHocNet-vs-baseline deltas, the stddev-aware noise call, and
prints a compact grid — the only thing that should reach context.

Usage:
    sweep_summary.py FILE [FILE ...]              # summarize, anthocnet vs aodv
    sweep_summary.py --baseline olsr FILE         # different baseline
    sweep_summary.py --group area FILE            # one sweep/scenario group only
    sweep_summary.py --vs BEFORE.csv AFTER.csv    # same sweep, two code
                                                  #   generations (a default
                                                  #   change): after vs before
    sweep_summary.py --export-sweeps out.csv F..  # emit the papers-repo
                                                  #   sweeps.csv schema
                                                  #   (sweep,x,proto,pdr,
                                                  #    delay_ms,delay99_ms)

Verdict per point (same materiality thresholds as bench_parse.py): PDR ±1pp,
delay99 ±10%, NRL ±10%; a material PDR delta inside 2·RSS(pdr_sd) is tagged
`~sd` (within run-to-run dispersion — treat as noise, bump --runs).

The PDR columns carry a `±95` neighbour (#293): the 95% CI half-width from
the CSV's `pdr_sd`/`runs` aggregate columns (t-distribution, n-1 df), blank
for pre-#28 CSVs or runs<2. Per-run bootstrap intervals for tail metrics need
##RUN## rows and live in bench_parse.py.

`--vs` answers "what did this code change do to the sweep?" rather than "how
does AntHocNet compare to AODV?" — the loop needed after #88 (T_hop) and #169
(reactiveMaxBroadcasts) invalidated every published number. It also prints a
**control**: the baseline protocols are untouched code on identical seeds, so
their numbers must be byte-identical across the two generations. If they moved,
the harness moved too and the AntHocNet delta is not attributable to the code
change (a #51-class finding).

When both generations carry the per-seed sibling `-runs.csv` (#319), `--vs`
additionally prints a paired-difference line per point — per-seed 95% CIs
(t for pdr/nrl, bootstrap for the delay99 tail) and a Wilcoxon signed-rank p
over the seeds common to both arms — and that PAIRED-* verdict replaces the
materiality one. Inputs without the sibling keep the old behaviour.

Strict by default (#58): a required numeric column (``runs``, ``pdr_pct``,
``delay_ms``, ``delay99_ms``, ``nrl``; ``x`` too, which is blank on a
discrete point) whose value does not parse fails, naming the file, line and
column, and so does a sibling ``-runs.csv`` value the paired verdict reads
(``pdr_pct``, ``delay99_ms``, ``nrl``) or a sibling without one of those
columns (#590). ``--lenient`` keeps the old behaviour (an unreadable value
becomes the caller's default, or is left out of the paired rows) and prints
how many values and rows it dropped; it skips a sibling without a column.

The same point and protocol in two files of one side (#594) fails ``--vs`` and
``--export-sweeps``, which would join one file's row with the other's seeds:
pool seed blocks of one point with ``pool_runs.py``. ``--lenient`` keeps the
later file's row, unpaired, and says so. The plain summary takes the later row.
"""

import argparse
import csv
import math
import os
import sys

try:  # as the ns3_tool package, or as a script beside its siblings
    from . import bench_parse
except ImportError:
    import bench_parse
try:  # as the ns3_tool package, or as a script beside its siblings
    from . import stats_util
except ImportError:
    import stats_util

REQUIRED = ["kind", "group", "x", "protocol", "runs", "pdr_pct", "delay_ms", "delay99_ms", "nrl"]
# The required columns that hold numbers; "x" may be blank (a discrete point).
NUMERIC = ["x", "runs", "pdr_pct", "delay_ms", "delay99_ms", "nrl"]
BLANK_OK = {"x"}
# Strict unless main() is given --lenient (#58); every reader made is kept for its report.
LENIENT = False
READERS = []


def reader(path):
    rd = bench_parse.Reader(strict=not LENIENT, where=path)
    READERS.append(rd)
    return rd


def check(rd, lineno, row, cols):
    """The names of ``cols`` whose value is not a number (strict: fail on the first)."""
    bad = []
    for c in cols:
        if c not in row:  # not a column of this file
            continue
        v = row[c]
        if v == "" and c in BLANK_OK:
            continue
        try:
            float(v)
        except (TypeError, ValueError):  # None: the row ends before this column
            rd.bad(lineno, "column", c, v)
            bad.append(c)
    return bad


def pdr_hw(row):
    """95% CI half-width for a row's PDR from pdr_sd/runs (t, n-1 df; #293).

    Blank string when the CSV predates #28 stddev columns or runs < 2.
    Campaign CSVs carry aggregates only (mean + sd), so this is a t-CI;
    per-run bootstrap intervals for tail metrics need ##RUN## rows and live
    in bench_parse.py.
    """
    sd, runs = f(row, "pdr_sd"), f(row, "runs")
    if sd is None or runs is None or runs < 2:
        return ""
    return f"{stats_util.t_halfwidth(sd, int(runs)):.1f}"


def load(path):
    with open(path, newline="") as fh:
        rdr = csv.DictReader(fh)
        rows, lines = [], []
        for row in rdr:
            rows.append(row)
            lines.append(rdr.line_num)
    if not rows:
        sys.exit(f"FAIL {path}: empty CSV")
    missing = [c for c in REQUIRED if c not in rows[0]]
    if missing:
        sys.exit(f"FAIL {path}: missing columns {missing} — not a run-scenarios.py classified CSV")
    rd = reader(path)
    for lineno, row in zip(lines, rows):
        check(rd, lineno, row, NUMERIC)
    return rows


def f(row, col, default=None):
    v = row.get(col, "")
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def key(row):
    return (row["kind"], row["group"], f(row, "x", 0.0))


def verdict(a, b):
    """AntHocNet row a vs baseline row b -> (tag, dPDR, d99%, dNRL%)."""
    dp = f(a, "pdr_pct", 0) - f(b, "pdr_pct", 0)
    d99 = (
        (f(a, "delay99_ms", 0) - f(b, "delay99_ms", 0)) / f(b, "delay99_ms", 1) * 100
        if f(b, "delay99_ms")
        else 0.0
    )
    dn = (f(a, "nrl", 0) - f(b, "nrl", 0)) / f(b, "nrl", 1) * 100 if f(b, "nrl") else 0.0
    sig = []
    if abs(dp) >= 1.0:
        sig.append(1 if dp > 0 else -1)
    if abs(d99) >= 10:
        sig.append(1 if d99 < 0 else -1)
    if abs(dn) >= 10:
        sig.append(1 if dn < 0 else -1)
    if not sig:
        tag = "NOISE"
    elif all(s > 0 for s in sig):
        tag = "BETTER"
    elif all(s < 0 for s in sig):
        tag = "WORSE"
    else:
        tag = "MIXED"
    # stddev gate on the PDR delta: material but within joint dispersion?
    sda, sdb = f(a, "pdr_sd"), f(b, "pdr_sd")
    if (
        abs(dp) >= 1.0
        and sda is not None
        and sdb is not None
        and abs(dp) < 2 * math.hypot(sda, sdb)
    ):
        tag += " ~sd"
    return tag, dp, d99, dn


def collect(paths, group=None, repeats=None):
    """paths -> {(kind, group, x): {protocol: row}}, a later file's row winning.

    ``repeats``, when given, collects the points more than one file has:
    {(kind, group, x, protocol): [path, ...]}."""
    cells, seen = {}, {}
    for path in paths:
        here = set()
        for row in load(path):
            if group and row["group"] != group:
                continue
            cells.setdefault(key(row), {})[row["protocol"]] = row
            here.add((*key(row), row["protocol"]))
        for k in here:
            seen.setdefault(k, []).append(path)
    if repeats is not None:
        repeats.update((k, v) for k, v in seen.items() if len(v) > 1)
    return cells


def refuse_repeats(repeats):
    """#594: a repeated point prints one file's row, and its seeds would come
    from every file. Strict: fail. Lenient: say so; the caller drops the seeds."""
    if not repeats:
        return
    k = min(repeats)
    msg = f"{k[1]} x={k[2]:g} {k[3]} is in more than one file: {', '.join(repeats[k])}"
    if len(repeats) > 1:
        msg += f" (and {len(repeats) - 1} more repeated point(s))"
    if not LENIENT:
        raise bench_parse.Malformed(f"{msg}; pool seed blocks of one point with pool_runs.py first")
    print(f"lenient: {msg}; the last file's row is used, without per-seed values", file=sys.stderr)


def collect_runs(paths, metric="delay99_ms"):
    """#319: per-run values from the sibling <file minus .csv>-runs.csv files
    (written by run-scenarios.py, rescued alongside the aggregate CSV).
    Returns {(kind, group, x, protocol): [values]}; empty for inputs whose
    producing run predates the sibling."""
    vals = {}
    for path in paths:
        sib = path.removesuffix(".csv") + "-runs.csv"
        if not os.path.exists(sib):
            continue
        rd = reader(sib)
        with open(sib, newline="") as fh:
            rdr = csv.DictReader(fh)
            for row in rdr:
                bad = check(rd, rdr.line_num, row, [metric])
                v = f(row, metric)
                if v is None or v < 0:
                    rd.rows += bool(bad)
                    continue
                vals.setdefault(
                    (row["kind"], row["group"], f(row, "x", 0.0), row["protocol"]), []
                ).append(v)
    return vals


def without(vals, repeats):
    """``vals`` less the points of ``repeats``."""
    return {k: v for k, v in vals.items() if k not in repeats}


CONTROL_COLS = ["pdr_pct", "delay_ms", "delay99_ms", "nrl"]

# Campaign-CSV column -> the metric name bench_parse.paired_stats expects.
PAIRED_COLS = {"pdr_pct": "pdr", "delay99_ms": "delay99", "nrl": "nrl"}


def collect_paired_runs(paths):
    """#319: per-seed rows from the sibling -runs.csv files, shaped for
    bench_parse.paired_stats -> {(kind, group, x, protocol): {run: {metric: v}}}.

    Empty for inputs whose producing run predates the sibling, which is what
    makes the paired branch degrade to the materiality verdict rather than
    fail on older campaigns.
    """
    out = {}
    for path in paths:
        sib = path.removesuffix(".csv") + "-runs.csv"
        if not os.path.exists(sib):
            continue
        rd = reader(sib)
        with open(sib, newline="") as fh:
            rdr = csv.DictReader(fh)
            # #590: a verdict over the columns that are left would hide the one
            # that is not (a lost PDR reads PAIRED-NOISE).
            missing = [c for c in PAIRED_COLS if c not in (rdr.fieldnames or [])]
            if missing and rd.strict:
                sys.exit(f"FAIL {sib}: missing columns {missing} (pass --lenient to skip the file)")
            if missing:
                print(
                    f"lenient: {sib}: no column {missing}, so no paired verdict from it",
                    file=sys.stderr,
                )
                continue
            for row in rdr:
                bad = check(rd, rdr.line_num, row, PAIRED_COLS)
                vals = {}
                for col, metric in PAIRED_COLS.items():
                    v = f(row, col)
                    if v is not None and v >= 0:
                        vals[metric] = v
                if not vals:
                    rd.rows += bool(bad)
                    continue
                k = (row["kind"], row["group"], f(row, "x", 0.0), row["protocol"])
                out.setdefault(k, {})[row["run"]] = vals
    return out


def generation_diff(before, after, proto, baseline, before_runs=None, after_runs=None):
    """Print after-vs-before for `proto`, plus the untouched-baseline control.

    When both generations carry per-seed sibling rows (#319), each point also
    gets a paired-difference line — per-seed CIs and a Wilcoxon p over the
    seeds common to both arms — and that PAIRED-* verdict *replaces* the
    materiality one, exactly as in bench_parse's `--ab`: per-seed evidence
    beats a fixed threshold, and the pairing removes the between-seed variance
    that makes a real effect read as `~sd`.

    Returns the exit status: non-zero if the control failed.
    """
    print(
        f"{'group':<10}{'x':>8}  {'runs':>4}  "
        f"{'after':>6}{'±95':>5}{'before':>7}{'±95':>5}  "
        f"{'dPDR':>7}{'d99%':>8}{'dNRL%':>8}  verdict"
    )
    shared = sorted(k for k in after if k in before)
    for k in shared:
        kind, group, x = k
        a, b = after[k].get(proto), before[k].get(proto)
        if a is None or b is None:
            print(f"{group:<10}{x:>8g}  -- {proto} missing in {'after' if a is None else 'before'}")
            continue
        tag, dp, d99, dn = verdict(a, b)
        pstats = None
        if before_runs and after_runs:
            pstats = bench_parse.paired_stats(
                before_runs.get((kind, group, x, proto), {}),
                after_runs.get((kind, group, x, proto), {}),
            )
        if pstats:
            tag = pstats[2]
        print(
            f"{group:<10}{x:>8g}  {f(a, 'runs', 0):>4.0f}  "
            f"{f(a, 'pdr_pct', 0):>6.1f}{pdr_hw(a):>5}"
            f"{f(b, 'pdr_pct', 0):>7.1f}{pdr_hw(b):>5}  "
            f"{dp:>+7.1f}{d99:>+8.1f}{dn:>+8.1f}  {tag}"
        )
        if pstats:
            print(f"{'':<19} {bench_parse.fmt_paired(pstats)}")

    only_a = len(after) - len(shared)
    only_b = len(before) - len(shared)
    if only_a or only_b:
        print(
            f"note: {only_a} point(s) only in after, {only_b} only in before "
            f"— compared the {len(shared)} shared point(s)"
        )

    # Control: baselines are untouched code on identical seeds.
    protos = {p for cell in after.values() for p in cell} - {proto}
    moved = []
    for k in shared:
        for p in sorted(protos):
            a, b = after[k].get(p), before[k].get(p)
            if a is None or b is None:
                continue
            for col in CONTROL_COLS:
                va, vb = f(a, col), f(b, col)
                if va is None or vb is None or va == vb:
                    continue
                moved.append((k[1], k[2], p, col, vb, va))
    if not protos:
        print("control: no baseline protocols in these CSVs — not checked")
        return 0
    if not moved:
        print(
            f"control: {', '.join(sorted(protos))} identical across "
            f"generations on {len(shared)} point(s) x {len(CONTROL_COLS)} "
            f"metrics — delta is attributable to the {proto} change"
        )
        return 0
    print(
        f"control: FAIL — {len(moved)} baseline metric(s) moved; the "
        f"harness is not held constant, so the {proto} delta is NOT "
        f"attributable to the code change (#51-class). First few:"
    )
    for group, x, p, col, vb, va in moved[:6]:
        print(f"  {group} x={x:g} {p}.{col}: {vb:g} -> {va:g}")
    return 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="+")
    ap.add_argument("--baseline", default="aodv")
    ap.add_argument("--proto", default="anthocnet")
    ap.add_argument("--group", help="only this group (e.g. area, pause, scale)")
    ap.add_argument(
        "--vs",
        metavar="BEFORE",
        nargs="+",
        help="compare the same sweep across two code generations: "
        "these are the BEFORE CSVs, the positional files are "
        "AFTER. Prints per-point deltas for --proto plus a "
        "control that the baselines did not move.",
    )
    ap.add_argument(
        "--export-sweeps",
        metavar="OUT",
        help="write the papers-repo sweeps.csv schema (sweep rows, anthocnet+baseline only)",
    )
    ap.add_argument(
        "--lenient",
        action="store_true",
        help="treat an unreadable numeric value as missing instead of failing, "
        "and report how many were dropped (#58)",
    )
    args = ap.parse_args()
    global LENIENT
    LENIENT = args.lenient
    try:
        _run(args)
    except bench_parse.Malformed as e:
        print(f"FAIL {e}", file=sys.stderr)
        sys.exit(2)
    finally:
        for rd in READERS:
            if rd.report():
                print(rd.report(), file=sys.stderr)


def _run(args):
    repeats = {}  # only a reading that adds per-seed values refuses them
    cells = collect(args.files, args.group, repeats)  # (kind, group, x) -> {proto: row}
    if args.vs or args.export_sweeps:
        refuse_repeats(repeats)
    # Read (and, strict, check) every per-run sibling before printing anything,
    # so a malformed one cannot leave a partial summary on stdout (#58).
    run_vals = without(collect_runs(args.files), repeats) if args.export_sweeps else {}
    if not cells:
        sys.exit("FAIL: no rows matched")

    if args.vs:
        before_repeats = {}
        before = collect(args.vs, args.group, before_repeats)
        refuse_repeats(before_repeats)
        if not before:
            sys.exit("FAIL: no rows matched in the --vs (before) files")
        sys.exit(
            generation_diff(
                before,
                cells,
                args.proto,
                args.baseline,
                without(collect_paired_runs(args.vs), before_repeats),
                without(collect_paired_runs(args.files), repeats),
            )
        )

    print(
        f"{'group':<10}{'x':>8}  {'runs':>4}  "
        f"{'PDR':>6}{'±95':>5}{'vs':>7}{'±95':>5}  "
        f"{'dPDR':>7}{'d99%':>8}{'dNRL%':>8}  verdict"
    )
    for k in sorted(cells):
        kind, group, x = k
        a = cells[k].get(args.proto)
        b = cells[k].get(args.baseline)
        if a is None or b is None:
            have = ",".join(sorted(cells[k]))
            print(f"{group:<10}{x:>8g}  -- missing {args.proto}/{args.baseline} (have: {have})")
            continue
        tag, dp, d99, dn = verdict(a, b)
        print(
            f"{group:<10}{x:>8g}  {f(a, 'runs', 0):>4.0f}  "
            f"{f(a, 'pdr_pct', 0):>6.1f}{pdr_hw(a):>5}"
            f"{f(b, 'pdr_pct', 0):>7.1f}{pdr_hw(b):>5}  "
            f"{dp:>+7.1f}{d99:>+8.1f}{dn:>+8.1f}  {tag}"
        )

    if args.export_sweeps:
        # #293: the papers schema's optional *_ci columns are 95% CI
        # half-widths — plot_sweeps.py draws them as yerr. pdr/delay use the
        # t-CI from the aggregate *_sd/runs columns; blank for pre-#28 CSVs.
        def hw(row, sd_col):
            sd, runs = f(row, sd_col), f(row, "runs")
            if sd is None or runs is None or runs < 2:
                return ""
            return f"{stats_util.t_halfwidth(sd, int(runs)):.3g}"

        # #319: delay99 is a per-run p99, so when the sibling -runs.csv is
        # present its interval is the percentile BOOTSTRAP over the per-run
        # values (methodology: a t-CI on a p99 is not defensible), collapsed
        # to the conservative symmetric envelope max(mean-lo, hi-mean) since
        # the schema carries one half-width. t-CI remains the fallback for
        # aggregate-only inputs. run_vals was read before anything printed.

        def hw99(row, k, proto):
            vals = run_vals.get((k[0], k[1], k[2], proto), ())
            if len(vals) >= 2:
                lo, hi = stats_util.bootstrap_ci_mean(list(vals))
                mean = sum(vals) / len(vals)
                return f"{max(mean - lo, hi - mean):.3g}"
            return hw(row, "delay99_sd")

        with open(args.export_sweeps, "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(
                [
                    "sweep",
                    "x",
                    "proto",
                    "pdr",
                    "delay_ms",
                    "delay99_ms",
                    "pdr_ci",
                    "delay_ci",
                    "delay99_ci",
                ]
            )
            n = 0
            boot = 0
            for k in sorted(cells):
                kind, group, x = k
                if kind != "sweep":
                    continue
                for proto in (args.proto, args.baseline):
                    row = cells[k].get(proto)
                    if row is None:
                        continue
                    if (kind, group, x, proto) in run_vals:
                        boot += 1
                    w.writerow(
                        [
                            group,
                            f"{x:g}",
                            proto,
                            row["pdr_pct"],
                            row["delay_ms"],
                            row["delay99_ms"],
                            hw(row, "pdr_sd"),
                            hw(row, "delay_sd"),
                            hw99(row, k, proto),
                        ]
                    )
                    n += 1
        print(
            f"exported {n} sweep rows -> {args.export_sweeps} "
            f"({boot} with bootstrap delay99_ci, {n - boot} t-fallback)"
        )


if __name__ == "__main__":
    main()
