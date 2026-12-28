#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR GPL-2.0-only
# Copyright (C) 2026 Daniel Henrique Joppi
"""Parse anthocnet-compare output and A/B-compare cells with a noise verdict.

Scripts in this environment cannot download CI logs/artifacts (the proxy blocks
the blob hosts), so this does NOT fetch — you hand it the result text (paste the
`get_job_logs` tail into a file, or use the workflow's compact ``##BENCH##``
block). It offloads the parsing, per-metric delta, and noise call that would
otherwise cost reasoning tokens on every A/B.

Usage:
    bench_parse.py FILE [FILE ...]        # each FILE = one run's output
    bench_parse.py --all FILE ...         # show every protocol, not just anthocnet
    ... FILE ...                          # a leading '# <label>' line in a FILE
                                          #   names that cell (else the filename)

With >=2 cells it prints each cell's anthocnet row, then deltas vs the FIRST
cell (the baseline / OFF), with a per-pair verdict:
  IMPROVED / WORSE / NOISE  (NOISE = |dPDR|<1pp and |d_delay|<10% and |d_NRL|<10%).
If an even number of cells is given with --ab, they are read as (off,on) pairs
and a cross-pair inconsistency (deltas disagreeing in sign) is called out as the
signature of run-to-run noise.

Statistics (#293): a cell whose ``##RUN##`` per-seed rows are present gets a
"95% CI" line per protocol — t-distribution half-widths for pdr/delay/thrput/
nrl and a percentile-bootstrap interval for delay99 (a t-CI on a p99 is not
defensible). When both compared cells carry ``##RUN##`` rows, the delta line
gains a **paired-difference 95% CI and a Wilcoxon signed-rank p** per metric,
and the paired verdict (CI-excludes-zero significance) REPLACES the
materiality-threshold verdict for that pair — per-seed evidence beats
thresholds. The legacy sign-test line (#128) is kept: sign-consistency is
PAIRED-NOISE when neither direction reaches >2/3 of the runs.

Baseline control (#675): ``--control BEFORE AFTER`` checks that every
protocol other than ``--proto`` has identical ``##RUN##`` rows in the two
cells, seed by seed. That is the attribution rule: baselines are untouched
code on identical seeds, so if one moved, the harness moved and the --proto
delta is not attributable to the change. One difference is classified instead
of failed: stock ns-3 AODV on a satellite cell (harness isl-grid or
leo-walker). Its socket map is keyed by heap address, so on a multi-interface
node any unrelated allocation change reorders its sends (#362). Such a row is
``ORDER-ONLY`` when every paired 95% CI (PDR, delay99, NRL) straddles zero,
and FAIL otherwise. Exit 1 on any FAIL.

Protocol versus protocol: ``--proto P --vs BASE FILE...`` pairs two protocols
of the same cell seed by seed (FILES: that cell's runs, its seed blocks) and
prints the paired-difference 95% CI and Wilcoxon p of P - BASE, with the
paired verdict (PAIRED-IMPROVED / -WORSE / -MIXED / -NOISE, P's view). It is
an anchor's read, where a comparator and a baseline run in one invocation on
the same seeds; ``ns3-campaign verdicts`` gives the same read for a change plan
with ``reference:`` (#152), over every cell of the plan.

Field query (#791): ``--get FIELD --from SOURCE --proto P FILE|-`` prints one
field of one protocol's result, so the CI gates in tools/checks/ read the
harness's output through this parser instead of positional awk. SOURCE is
``run`` (a ``##RUN##`` per-seed field by RUN_METRICS name; ``--get row`` prints
each of the protocol's ``##RUN##`` rows without the protocol, one per line),
``table`` (the summary-table row, METRICS names), ``csv`` (a ``--csv`` row,
column by the header's name; pdr/delay/delay99/thrput are accepted for
pdr_pct/delay_ms/delay99_ms/throughput_kbps) or ``paths`` (a ``key=value`` on
the ``# paths <proto>`` line). The value prints exactly as the harness wrote
it. When a protocol appears more than once, the last row wins, as the awk it
replaces did. A missing value prints nothing and exits 0, so a gate under
``set -e`` still reaches its own "no result" message. ``perf`` (ns3-tools#91)
reads a ``##PERF##`` field by name (PERF_FIELDS: scenario seed cpu_s wall_s
events maxrss_kb; ``--get row`` prints each of the arm's lines without the
arm), the per-process ``all`` form included (``--proto all``). ``dropid``
(#476) reads a ``key=value`` of the arm's ``##DROPID##`` lines and, being a
per-seed source, prints ``<seed> <value>`` for every seed that carries the key,
in seed order (``--get hopsMean --from dropid``: the per-delivery hop mean of
each seed, with ``hopsN`` and ``hopsDup``); ``parse_dropid()`` returns them all.
``energy`` (#478) reads an ``##ENERGY##`` field the same per-seed way
(ENERGY_FIELDS, and ``lifetime_pct``, [SUF12]'s lifetime, on a run with a
battery); ``parse_energy()`` returns them all.

Column-mapping self-check (#293): ``##RUN##`` fields are positional, so a
mis-ordered mapping produces a plausible table with delay where jitter should
be — it cannot crash. Any cell carrying both ``##RUN##`` rows and the
harness's independent ``# stddev`` lines gets each metric's sample sd
recomputed from the columns this parser believes are that metric and compared
against the harness's own number; a disagreement prints MAPPING FAIL and the
script exits non-zero. Do not trust any number from a cell that failed.

Strict by default (#58): a ``##RUN##``, ``##BENCH##`` or ``# stddev`` line
with a field that is present but is not a number fails, naming the file, the
line and the field (``Malformed``; the CLI exits 2), instead of dropping that
field or row and computing a verdict from fewer seeds. ``inf`` and ``nan``
still parse where they do today (the offered-load percentiles print ``inf``;
non-finite ``##RUN##`` values are left out of that seed's metrics). A missing
trailing field is not malformed: older harnesses print fewer columns. A line
that starts ``##RUN##`` but is not ``<run> <arm> <fields>`` (a row cut by
interleaved output) is malformed too: it would lose a seed.
``--lenient`` restores the old behaviour for exploring partial logs and
prints to stderr how many fields and rows it dropped. ``--get`` is not a
reader of values (it prints tokens as written) and is unchanged.
"""

import argparse
import math
import re
import sys

try:  # as the ns3_tool package, or as a script beside its siblings
    from . import stats_util
except ImportError:
    import stats_util

# A results row: "anthocnet   50.2   1108.3   10656.8   2.57   83.30"
# (trailing columns — #57 jitter / offered-load percentiles, possibly "inf" —
# are tolerated and ignored; the first six fields are position-stable).
ROW = re.compile(
    r"^\s*([A-Za-z][\w-]*)\s+"
    r"([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)(?:\s+\S+)*\s*$"
)
METRICS = ["pdr", "delay", "delay99", "thrput", "nrl"]
# Compact single-line form the workflow can emit: "##BENCH## anthocnet 50.2 ..."
BENCH = re.compile(r"##BENCH##\s+(.+)$")
# Per-run row (#128): "##RUN## <run> <proto> <fields...>". Fields are
# POSITIONAL, in the ##BENCH## order (routing-bench-harness.cc keeps them
# field-aligned): pdr delay delay99 thrput nrl jitter off50 off90 nrl_bytes;
# off50/off90 may print "inf".
RUN = re.compile(r"##RUN##\s+(\d+)\s+([A-Za-z][\w-]*)\s+(.+?)\s*$")
RUN_METRICS = ["pdr", "delay", "delay99", "thrput", "nrl", "jitter", "off50", "off90", "nrl_bytes"]
# The harness's independent dispersion line (#28):
# "# stddev <proto> pdr=.. delay=.. delay99=.. nrl=.. nrl_bytes=.."
STDDEV = re.compile(r"^#\s+stddev\s+([A-Za-z][\w-]*)\s+(.+)$")
# Sim-cost line, passed through verbatim so cost shows up next to the quality
# rows. Two forms (docs/markers.md):
#   routing-bench (ns3-tools#91), one per arm and seed:
#     "##PERF## <scenario> <arm> <seed> <cpu_s> <wall_s> <events> <maxrss_kb>"
#     (maxrss_kb is "-" when the process ran more than one arm: --isolateArms=0)
#   AntHocNet's run-scenarios.py (AntHocNet#131), one per process:
#     "##PERF## <scenario> all <wall_s> <maxrss_kb>"
# Cost, never a result: it is wall-clock-dependent, so no comparison of
# results reads it.
PERF = re.compile(r"##PERF##.*")
PERF_FIELDS = ["scenario", "arm", "seed", "cpu_s", "wall_s", "events", "maxrss_kb"]
PERF_FIELDS_PROCESS = ["scenario", "arm", "wall_s", "maxrss_kb"]
PERF_FORMS = {len(PERF_FIELDS): PERF_FIELDS, len(PERF_FIELDS_PROCESS): PERF_FIELDS_PROCESS}
PERF_LINE = re.compile(r"^\s*##PERF##\s+(.+?)\s*$")
# The drop book per seed and arm, key=value (docs/markers.md): since #476 it
# ends in the seed's per-delivery hop mean, "hopsMean=<4dp> hopsN=<n>
# [hopsDup=<n>]", written for every arm of a UDP run.
DROPID_LINE = re.compile(r"^\s*##DROPID##\s+(\d+)\s+([A-Za-z][\w-]*)\s+(.+?)\s*$")
# The energy family per seed and arm, positional (docs/markers.md): joules
# consumed, per delivered packet, per delivered bit, the residual spread across
# nodes, and, with a battery (--energySource, #478), the residual mean.
ENERGY_FIELDS = ["energy_j", "energy_per_pkt_j", "energy_per_bit_j", "res_sd_j", "res_mean_j"]
ENERGY_LINE = re.compile(r"^\s*##ENERGY##\s+(\d+)\s+([A-Za-z][\w-]*)\s+(.+?)\s*$")
CONFIG_ENERGY_J = re.compile(r"^##CONFIG## scenario=.*\benergyJ=(\S+)")

# Printed-precision half-ulps for the mapping check tolerance: the ##RUN##
# rows and the '# stddev' line round differently (routing-bench-harness.cc
# setprecision), so a recomputed sd can differ from the reported one by the
# rounding alone. run-row: pdr/delay/delay99 .1f, nrl .2f, nrl_bytes .4f;
# stddev line: pdr .2f, delay/delay99 .1f, nrl/nrl_bytes .3f.
ULP_RUN = {"pdr": 0.05, "delay": 0.05, "delay99": 0.05, "nrl": 0.005, "nrl_bytes": 0.00005}
ULP_SD = {"pdr": 0.005, "delay": 0.05, "delay99": 0.05, "nrl": 0.0005, "nrl_bytes": 0.0005}


class Malformed(ValueError):
    """A marker line with a field that is present but not a number (#58)."""


class Reader:
    """Strict or lenient handling of malformed fields, for one input (#58).

    ``where`` names the input in messages (a path, or ``<text>``). Strict
    raises ``Malformed``; lenient counts what it drops in ``fields`` and
    ``rows``.
    """

    def __init__(self, strict=True, where="<text>"):
        self.strict, self.where = strict, where
        self.fields = self.rows = 0

    def bad(self, lineno, marker, field, tok):
        """A malformed field: raise when strict, else count it."""
        if self.strict:
            raise Malformed(
                f"{self.where}:{lineno}: {marker} field {field}={tok!r} is not a number"
                " (pass --lenient to skip it)"
            )
        self.fields += 1

    def report(self):
        """The lenient summary line, or '' when nothing was dropped."""
        if not (self.fields or self.rows):
            return ""
        return (
            f"lenient: {self.where}: dropped {self.fields} malformed field(s), {self.rows} row(s)"
        )


def _reader(reader):
    return reader if reader is not None else Reader()


def parse_cell(text, reader=None):
    """Return {proto: {metric: float}} from one run's output text.

    isl-grid's human table and ##RUN## rows (#259) already parse via ROW/RUN
    (the first six fields are position-identical to anthocnet-compare's);
    its --csv rows are mapped by header name below, so a satellite cell A/Bs
    exactly like a MANET one (#244 directed arm, #250 discriminator).
    """
    rd = _reader(reader)
    rows = {}
    isl_cols = None
    for lineno, line in enumerate(text.splitlines(), 1):
        s = line.strip()
        if s.startswith("protocol,runs,rows,cols,"):  # isl-grid --csv header
            isl_cols = s.split(",")
            continue
        if isl_cols and "," in s:
            d = dict(zip(isl_cols, s.split(",")))
            try:
                rows[d["protocol"]] = {
                    "pdr": float(d["pdr_pct"]),
                    "delay": float(d["delay_ms"]),
                    "delay99": float(d["delay99_ms"]),
                    "thrput": float(d["throughput_kbps"]),
                    "nrl": float(d["nrl"]),
                }
            except (KeyError, ValueError):
                pass
            continue
        m = BENCH.search(line) or ROW.match(line)
        parts = m.group(1).split() if m and m.re is BENCH else (m.groups() if m else None)
        if not parts:
            continue
        proto = parts[0]
        if proto.lower() in ("protocol", "pdr"):  # header
            continue
        try:
            vals = [float(x) for x in parts[1:6]]
        except (ValueError, IndexError):
            if m.re is BENCH:  # a marker line (#58); a human table row stays tolerant
                for name, tok in zip(METRICS, parts[1:6]):
                    try:
                        float(tok)
                    except ValueError:
                        rd.bad(lineno, "##BENCH##", f"{proto} {name}", tok)
                rd.rows += 1
            continue
        if len(vals) == 5:
            rows[proto] = dict(zip(METRICS, vals))
    return rows


def _perf_value(field, tok):
    """A ##PERF## token as a number ("-", or a token that is not one, -> None)."""
    if field in ("scenario", "arm"):
        return tok
    try:
        return int(tok) if field in ("seed", "events", "maxrss_kb") else float(tok)
    except ValueError:
        return None


def parse_perf(text):
    """Return the ##PERF## lines as dicts, in order (ns3-tools#91).

    Every dict has all of PERF_FIELDS plus ``events_per_s`` (events / wall_s);
    a field the line's form does not carry, or prints as "-", is None. The
    per-process form (AntHocNet's ``all``, four fields) has no seed, CPU or
    events. A line of any other length is skipped.
    """
    rows = []
    for line in text.splitlines():
        m = PERF_LINE.match(line)
        if not m:
            continue
        toks = m.group(1).split()
        names = PERF_FORMS.get(len(toks))
        if not names:
            continue
        row = dict.fromkeys(PERF_FIELDS)
        row.update({k: _perf_value(k, t) for k, t in zip(names, toks)})
        wall, events = row["wall_s"], row["events"]
        row["events_per_s"] = events / wall if events is not None and wall else None
        rows.append(row)
    return rows


def parse_dropid(text):
    """Return {arm: {seed: {key: token}}} from the ##DROPID## lines (#476).

    Tokens are kept as printed (a reader converts the keys it needs). A key a
    line does not carry is absent, never zero: hopsDup, for instance, is
    written only when every delivery of the seed was keyed by (flow, seq). A
    repeated (arm, seed) keeps its last line.
    """
    out = {}
    for line in text.splitlines():
        m = DROPID_LINE.match(line)
        if not m:
            continue
        fields = {}
        for tok in m.group(3).split():
            key, eq, val = tok.partition("=")
            if eq:
                fields[key] = val
        out.setdefault(m.group(2), {})[int(m.group(1))] = fields
    return out


def parse_energy(text):
    """Return {arm: {seed: {field: token}}} from the ##ENERGY## lines (#478).

    Fields are ENERGY_FIELDS by position, kept as printed; ``res_mean_j``
    exists only on a line that carries it (a run with --energySource). With
    it, and the battery's initial energy on the first ##CONFIG## line
    (``energyJ=``, written with --energySource), ``lifetime_pct`` is [SUF12]'s
    lifetime: (residual mean - residual sd) / initial energy, in % (4 dp).
    A repeated (arm, seed) keeps its last line.
    """
    init = None
    out = {}
    for line in text.splitlines():
        c = CONFIG_ENERGY_J.match(line)
        if c and init is None:
            init = float(c.group(1))
        m = ENERGY_LINE.match(line)
        if not m:
            continue
        fields = dict(zip(ENERGY_FIELDS, m.group(3).split()))
        if init and "res_mean_j" in fields and "res_sd_j" in fields:
            mean, sd = float(fields["res_mean_j"]), float(fields["res_sd_j"])
            fields["lifetime_pct"] = f"{100.0 * (mean - sd) / init:.4f}"
        out.setdefault(m.group(2), {})[int(m.group(1))] = fields
    return out


def parse_runs(text, reader=None):
    """Return {proto: {run: {metric: float}}} from ##RUN## per-seed rows.

    All positional fields are kept (RUN_METRICS order); "inf" fields are
    dropped from that run's dict. #128 pairing and the #293 CI/paired stats
    both read from this. A field that is not a number raises ``Malformed``
    (strict, the default) or is dropped and counted (a lenient ``reader``,
    #58); so is the row, when its PDR is the field.
    """
    rd = _reader(reader)
    runs = {}
    for lineno, line in enumerate(text.splitlines(), 1):
        m = RUN.search(line)
        if not m:
            if line.lstrip().startswith("##RUN##"):  # not <run> <arm> <fields>: a lost row
                rd.bad(lineno, "##RUN##", "row", line.strip()[:60])
                rd.rows += 1
            continue
        vals, bad = {}, set()
        for name, tok in zip(RUN_METRICS, m.group(3).split()):
            try:
                v = float(tok)
            except ValueError:
                rd.bad(lineno, "##RUN##", f"{m.group(2)} run {m.group(1)} {name}", tok)
                bad.add(name)
                continue
            if math.isfinite(v):  # "inf" offered-load percentiles: drop
                vals[name] = v
        if "pdr" in vals:
            runs.setdefault(m.group(2), {})[int(m.group(1))] = vals
        elif "pdr" in bad:
            rd.rows += 1
    return runs


def parse_stddev(text, blocks=False, reader=None):
    """Return {proto: {metric: float}} from the harness's '# stddev' lines.

    With blocks=True, return a list of (proto, {metric: float}, runs) instead,
    one entry per '# stddev' line, where runs is the set of that protocol's
    ##RUN## numbers printed since its previous '# stddev' line. A campaign cell
    collected from seed blocks (campaign.py) carries one '# stddev' per block,
    over that block's seeds only, so the mapping check must recompute over the
    same seeds (#740: the v2.4.0 scale cells read FAILED on every block but
    the last). A protocol with a single '# stddev' line keeps the whole-cell
    recompute (runs None): compose_cell.py appends a replacement seed's
    ##RUN## row after that line, and it belongs to the same population.
    """
    rd = _reader(reader)
    sds, out, pending = {}, [], {}
    for lineno, line in enumerate(text.splitlines(), 1):
        r = RUN.search(line)
        if r:
            pending.setdefault(r.group(2), set()).add(int(r.group(1)))
            continue
        m = STDDEV.match(line.strip())
        if not m:
            continue
        vals, bad = {}, False
        for tok in m.group(2).split():
            if "=" not in tok:
                continue
            k, _, v = tok.partition("=")
            try:
                vals[k] = float(v)
            except ValueError:
                rd.bad(lineno, "# stddev", f"{m.group(1)} {k}", v)
                bad = True
        if not vals and bad:
            rd.rows += 1
        if vals:
            sds[m.group(1)] = vals
            out.append((m.group(1), vals, pending.pop(m.group(1), set())))
    if not blocks:
        return sds
    lines = {}
    for proto, _vals, _runs in out:
        lines[proto] = lines.get(proto, 0) + 1
    return [(p, v, r if lines[p] > 1 else None) for p, v, r in out]


def mapping_check(runs, sds):
    """Recompute each metric's sample sd from the ##RUN## columns and compare
    with the harness's '# stddev' line. Returns (n_checks, failures) where a
    failure is (proto, metric, recomputed, reported). A failure means the
    positional column mapping is wrong — no number from the cell is safe.

    sds is parse_stddev's dict (one line per protocol, over all its runs) or
    its blocks=True list (each line over its own block's runs).
    """
    if isinstance(sds, dict):
        sds = [(p, v, None) for p, v in sorted(sds.items())]
    checks, fails = 0, []
    for proto, reported, block in sds:
        per_run = runs.get(proto, {})
        if block:
            per_run = {k: v for k, v in per_run.items() if k in block}
        for metric in ("pdr", "delay", "delay99", "nrl", "nrl_bytes"):
            if metric not in reported:
                continue
            vals = [r[metric] for r in per_run.values() if metric in r]
            if len(vals) < 2:
                continue
            sd = stats_util.sample_sd(vals)
            tol = ULP_RUN[metric] + ULP_SD[metric] + 0.01 * max(sd, reported[metric])
            checks += 1
            if abs(sd - reported[metric]) > tol:
                fails.append((proto, metric, sd, reported[metric]))
    return checks, fails


def paired(base_runs, cur_runs):
    """Paired per-seed dPDR line (#128), or None without common runs.

    Pairs the two cells' ##RUN## PDR values by run number and reports the
    delta signs: sign-consistent when one direction reaches >2/3 of the runs,
    else PAIRED-NOISE (the split-signs signature of run-to-run noise).
    """
    common = sorted(set(base_runs) & set(cur_runs))
    if not common:
        return None
    signs = [
        "+"
        if cur_runs[r]["pdr"] > base_runs[r]["pdr"]
        else "-"
        if cur_runs[r]["pdr"] < base_runs[r]["pdr"]
        else "0"
        for r in common
    ]
    pos, neg, n = signs.count("+"), signs.count("-"), len(signs)
    if pos * 3 > n * 2:
        call = f"{pos}/{n} positive (sign-consistent)"
    elif neg * 3 > n * 2:
        call = f"{neg}/{n} negative (sign-consistent)"
    else:
        call = f"{pos}/{n} positive, {neg}/{n} negative -> PAIRED-NOISE"
    return f"paired dPDR by run: {','.join(signs)} -> {call}"


# (metric, good-when, absolute-or-none) — the same three signals as verdict().
PAIRED_METRICS = [("pdr", +1), ("delay99", -1), ("nrl", -1)]


def paired_stats(base_runs, cur_runs):
    """Paired-difference stats over common runs (#293 item 3), or None.

    Returns (n, {metric: (dmean, lo, hi, p)}, verdict). Intervals are 95%:
    t-CI for pdr/nrl, percentile bootstrap for delay99 (skewed tail metric).
    p is the two-sided Wilcoxon signed-rank p. The verdict counts a metric
    only when its interval excludes zero — significance, not materiality —
    with the same good-directions as verdict(): pdr up, delay99/NRL down.
    """
    common = sorted(set(base_runs) & set(cur_runs))
    if len(common) < 2:
        return None
    stats, sig = {}, []
    for metric, good in PAIRED_METRICS:
        diffs = [
            cur_runs[r][metric] - base_runs[r][metric]
            for r in common
            if metric in cur_runs[r] and metric in base_runs[r]
        ]
        if len(diffs) < 2:
            continue
        dmean = sum(diffs) / len(diffs)
        if metric == "delay99":
            lo, hi = stats_util.bootstrap_ci_mean(diffs)
        else:
            hw = stats_util.t_halfwidth(stats_util.sample_sd(diffs), len(diffs))
            lo, hi = dmean - hw, dmean + hw
        _, _, p, _ = stats_util.wilcoxon(diffs)
        stats[metric] = (dmean, lo, hi, p)
        if lo > 0 or hi < 0:  # CI excludes zero
            sig.append(1 if dmean * good > 0 else -1)
    if not sig:
        v = "PAIRED-NOISE"
    elif all(s > 0 for s in sig):
        v = "PAIRED-IMPROVED"
    elif all(s < 0 for s in sig):
        v = "PAIRED-WORSE"
    else:
        v = "PAIRED-MIXED"
    return len(common), stats, v


def fmt_paired(pstats):
    """One line: paired (n=20): dPDR +1.2 [0.8,1.6]pp p=0.001 ... -> VERDICT"""
    n, stats, v = pstats
    bits = []
    for metric, _ in PAIRED_METRICS:
        if metric not in stats:
            continue
        dmean, lo, hi, p = stats[metric]
        unit = "pp" if metric == "pdr" else ("ms" if metric == "delay99" else "")
        pstr = "p=n/a" if p is None else f"p={p:.3g}"
        label = {"pdr": "dPDR", "delay99": "d_d99", "nrl": "d_NRL"}[metric]
        bits.append(f"{label} {dmean:+.2f} [{lo:+.2f},{hi:+.2f}]{unit} {pstr}")
    return f"paired 95% CI (n={n}): " + "  ".join(bits) + f" -> {v}"


def versus(texts, proto, base, reader=None):
    """--vs (an anchor's read): `proto` minus `base`, paired seed by seed in the
    same runs, over every ##RUN## row of `texts` (one cell's files, e.g. its
    seed blocks), read with `reader` as parse_runs() does (#157). Returns the
    fmt_paired() line, or raises ValueError."""
    runs = parse_runs("\n".join(texts), reader)
    missing = [p for p in (proto, base) if p not in runs]
    if missing:
        raise ValueError(f"no ##RUN## rows for {', '.join(missing)}")
    pstats = paired_stats(runs[base], runs[proto])
    if pstats is None:
        raise ValueError(f"fewer than 2 seeds where both {proto} and {base} ran")
    return f"{proto} - {base}, by seed: " + fmt_paired(pstats)


def label_of(path, text):
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("#") and not s.startswith("##"):  # '# label', not '##BENCH##'
            if s.lstrip("# ").startswith("stddev "):
                continue
            return s.lstrip("# ").strip()[:32]
        if s:
            break
    return path.rsplit("/", 1)[-1]


def fmt(v):
    return f"{v:>9.2f}"


def verdict(base, cur):
    dp = cur["pdr"] - base["pdr"]

    def pct(k):
        return (cur[k] - base[k]) / base[k] * 100 if base.get(k) else 0.0

    dd = pct("delay")
    dd99 = pct("delay99")  # the paper's QoS/jitter metric — often the real signal
    dn = pct("nrl")
    # Per-metric "good" direction, only counted past a materiality threshold:
    # PDR up is good; delay99 and NRL down are good. A flat-PDR run whose tail and
    # overhead both drop is an IMPROVEMENT, not "MIXED" (the A2 hotspot case).
    sig = []
    if abs(dp) >= 1.0:
        sig.append(1 if dp > 0 else -1)
    if abs(dd99) >= 10:
        sig.append(1 if dd99 < 0 else -1)
    if abs(dn) >= 10:
        sig.append(1 if dn < 0 else -1)
    if not sig:
        v = "NOISE"
    elif all(s > 0 for s in sig):
        v = "IMPROVED"
    elif all(s < 0 for s in sig):
        v = "WORSE"
    else:
        v = "MIXED"
    return v, dp, dd, dd99, dn


def ci_line(proto, per_run):
    """95% CI line for one protocol's per-run rows: t half-widths, except a
    bootstrap interval for delay99 (#293 item 1), fed in seed order so that it
    does not depend on the order of the rows (#157). None when n < 2."""
    n = len(per_run)
    if n < 2:
        return None
    bits = []
    for metric in METRICS:
        vals = [per_run[s][metric] for s in sorted(per_run) if metric in per_run[s]]
        if len(vals) < 2:
            bits.append(f"{metric} n/a")
            continue
        mean = sum(vals) / len(vals)
        if metric == "delay99":
            lo, hi = stats_util.bootstrap_ci_mean(vals)
            bits.append(f"delay99 {mean:.1f} boot[{lo:.1f},{hi:.1f}]")
        else:
            hw = stats_util.t_halfwidth(stats_util.sample_sd(vals), len(vals))
            bits.append(f"{metric} {mean:.2f} ±{hw:.2f}")
    return f"  n={n}: " + "  ".join(bits)


# Harnesses whose nodes all have several interfaces, where stock AODV's
# pointer-keyed socket map makes its send order heap-dependent (#362, #675).
MULTI_IFACE = re.compile(r"\bharness=(isl-grid|leo-walker)\b")


def control(before_text, after_text, proto, readers=(None, None)):
    """Baseline control over two cells (#675). Returns (lines, failed)."""
    before, after = parse_runs(before_text, readers[0]), parse_runs(after_text, readers[1])
    multi = bool(MULTI_IFACE.search(before_text + after_text))
    lines, failed = [], False
    for p in sorted((set(before) | set(after)) - {proto}):
        b, a = before.get(p), after.get(p)
        if not b or not a:
            lines.append(f"  {p}: only in {'after' if a else 'before'} — not compared")
            continue
        common = sorted(set(b) & set(a))
        if not common:  # a truncated cell: "identical on 0 seeds" would pass vacuously (#14)
            failed = True
            lines.append(f"  {p}: FAIL (no common seeds: {len(b)} before, {len(a)} after)")
            continue
        moved = [r for r in common if b[r] != a[r]]
        if not moved:
            lines.append(f"  {p}: identical on {len(common)} seed(s)")
            continue
        ps = paired_stats(b, a)
        detail = f"{len(moved)}/{len(common)} seed(s) differ"
        if ps:
            detail += f"; {fmt_paired(ps)}"
        if p == "aodv" and multi and ps and ps[2] == "PAIRED-NOISE":
            lines.append(
                f"  {p}: ORDER-ONLY ({detail}) — stock AODV's "
                "pointer-keyed sockets on a multi-interface cell "
                "(#362, #675)"
            )
        else:
            failed = True
            lines.append(f"  {p}: FAIL ({detail})")
    return lines, failed


# --csv column names the gates ask for by their METRICS name (#791).
CSV_ALIAS = {
    "pdr": "pdr_pct",
    "delay": "delay_ms",
    "delay99": "delay99_ms",
    "thrput": "throughput_kbps",
}
TABLE_PDR = re.compile(r"^[0-9.]+$")
# "# paths <proto> divUsed=.. hopsMean=.. ..." (routing-bench-harness.cc)
PATHS = re.compile(r"^#\s+paths\s+([A-Za-z][\w-]*)\s+(.+)$")


def query(text, proto, field, source):
    """Return [value, ...] for one protocol's FIELD in one SOURCE (#791).

    Values are the tokens as printed. Every source but ``row`` returns at most
    one value: the last matching line, as ``awk '... { v = $n } END'`` did.
    """
    found = []
    if source == "run":
        for line in text.splitlines():
            m = RUN.search(line)
            if not m or m.group(2) != proto:
                continue
            toks = m.group(3).split()
            if field == "row":
                found.append(" ".join([m.group(1)] + toks))
            elif field in RUN_METRICS:
                i = RUN_METRICS.index(field)
                found = [toks[i]] if i < len(toks) else []
        return found
    if source == "table":
        # PDR is the first number after the arm on every harness's table
        # (manet-baselines prints four numbers, the others five or more), so
        # it is matched as the awk did: first token the arm, second numeric.
        # The other metrics need the full five-number ROW.
        for line in text.splitlines():
            if field == "pdr":
                toks = line.split()
                if len(toks) > 1 and toks[0] == proto and TABLE_PDR.match(toks[1]):
                    found = [toks[1]]
            elif field in METRICS:
                m = ROW.match(line)
                if m and m.group(1) == proto:
                    found = [m.group(2 + METRICS.index(field))]
        return found
    if source == "csv":
        cols = None
        for line in text.splitlines():
            s = line.strip()
            if s.startswith("protocol,"):
                cols = s.split(",")
                continue
            if cols is None or "," not in s:
                continue
            d = dict(zip(cols, s.split(",")))
            name = CSV_ALIAS.get(field, field)
            if d.get("protocol") == proto:
                value = d.get(name, "")
                found = [value] if value != "" else []
        return found
    if source == "perf":
        for line in text.splitlines():
            m = PERF_LINE.match(line)
            if not m:
                continue
            toks = m.group(1).split()
            names = PERF_FORMS.get(len(toks))
            if not names or toks[1] != proto:
                continue
            if field == "row":
                found.append(" ".join([toks[0]] + toks[2:]))
            else:
                found = [toks[names.index(field)]] if field in names else []
        return found
    if source == "dropid":
        # One "<seed> <value>" per seed that carries FIELD, in seed order: a
        # per-seed source, read per seed (#476: hopsMean, hopsN, hopsDup).
        for seed, fields in sorted(parse_dropid(text).get(proto, {}).items()):
            if fields.get(field, "") != "":
                found.append(f"{seed} {fields[field]}")
        return found
    if source == "energy":
        # The same per-seed form (#478): ENERGY_FIELDS, and lifetime_pct.
        for seed, fields in sorted(parse_energy(text).get(proto, {}).items()):
            if fields.get(field, "") != "":
                found.append(f"{seed} {fields[field]}")
        return found
    if source == "paths":
        for line in text.splitlines():
            m = PATHS.match(line.strip())
            if not m or m.group(1) != proto:
                continue
            for kv in m.group(2).split():
                k, _, v = kv.partition("=")
                if k == field:
                    found = [v] if v else []
        return found
    raise ValueError(f"unknown source {source!r}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="+")
    ap.add_argument("--all", action="store_true", help="show every protocol")
    ap.add_argument("--proto", default="anthocnet", help="protocol to compare")
    ap.add_argument(
        "--ab", action="store_true", help="read files as (off,on) pairs; flag cross-pair sign flips"
    )
    ap.add_argument(
        "--vs",
        metavar="BASE",
        help="pair --proto against protocol BASE in the same cell, seed by seed "
        "(FILES: one cell's runs, e.g. its seed blocks): the paired 95%% CI and "
        "Wilcoxon p of PROTO - BASE, an anchor's protocol-vs-protocol read",
    )
    ap.add_argument(
        "--control",
        action="store_true",
        help="BEFORE AFTER: every other protocol's ##RUN## rows must be identical (#675)",
    )
    ap.add_argument(
        "--get",
        metavar="FIELD",
        help="print one field of --proto's result (#791): a "
        "##RUN## / table / csv metric, a '# paths' key, or "
        "'row' (whole ##RUN## or ##PERF## rows), a ##PERF## field, or a "
        "##DROPID## key (--from dropid: '<seed> <value>' per seed), or an "
        "##ENERGY## field (--from energy, likewise: energy_j, energy_per_pkt_j, "
        "energy_per_bit_j, res_sd_j, res_mean_j, lifetime_pct)",
    )
    ap.add_argument(
        "--from",
        dest="source",
        default="run",
        choices=["run", "table", "csv", "paths", "perf", "dropid", "energy"],
        help="where --get reads from (default: run)",
    )
    ap.add_argument(
        "--lenient",
        action="store_true",
        help="skip malformed ##RUN##/##BENCH##/'# stddev' fields instead of failing, "
        "and report how many were dropped (#58)",
    )
    args = ap.parse_args()
    try:
        _main(args)
    except Malformed as e:
        print(f"bench_parse: {e}", file=sys.stderr)
        sys.exit(2)


def _main(args):
    readers = []

    def reader(path):
        rd = Reader(strict=not args.lenient, where="<stdin>" if path == "-" else path)
        readers.append(rd)
        return rd

    def report():
        for rd in readers:
            if rd.report():
                print(rd.report(), file=sys.stderr)

    if args.vs:
        texts = []
        for path in args.files:
            with sys.stdin if path == "-" else open(path) as fh:
                texts.append(fh.read())
        # #293's column-mapping check, per file, each '# stddev' line over its
        # own seed block (a collected campaign cell carries one per block, #740):
        # numbers from a cell whose mapping is wrong are not compared.
        mapping_failed = False
        for path, text in zip(args.files, texts):
            rd = reader(path)
            runs, sds = parse_runs(text, rd), parse_stddev(text, blocks=True, reader=rd)
            if runs and sds:
                checks, fails = mapping_check(runs, sds)
                if fails:
                    mapping_failed = True
                    print(f"{path}: ##RUN## column-mapping check FAILED ({len(fails)}/{checks}):")
                    for proto, metric, sd, rep in fails:
                        print(
                            f"  ! {proto} {metric}: recomputed sd {sd:.4g} != '# stddev' {rep:.4g}"
                        )
        report()
        if mapping_failed:
            sys.exit(1)
        try:
            # What this second read drops is what report() just counted per file.
            print(versus(texts, args.proto, args.vs, Reader(strict=not args.lenient)))
        except ValueError as e:
            sys.exit(f"bench_parse --vs: {e}")
        sys.exit(0)

    if args.get:
        if len(args.files) != 1:
            sys.exit("--get reads exactly one FILE (or - for stdin)")
        with sys.stdin if args.files[0] == "-" else open(args.files[0]) as fh:
            text = fh.read()
        for v in query(text, args.proto, args.get, args.source):
            print(v)
        sys.exit(0)

    if args.control:
        if len(args.files) != 2:
            sys.exit("--control takes exactly two files: BEFORE AFTER")
        texts = []
        for path in args.files:
            with open(path) as fh:
                texts.append(fh.read())
        lines, failed = control(
            texts[0], texts[1], args.proto, (reader(args.files[0]), reader(args.files[1]))
        )
        report()
        print(
            f"control (baselines vs {args.proto}): "
            f"{label_of(args.files[0], texts[0])} -> "
            f"{label_of(args.files[1], texts[1])}"
        )
        print("\n".join(lines))
        print(
            "control: FAIL — a baseline moved; the delta is NOT attributable (#51-class)"
            if failed
            else "control: OK — the delta is attributable to the change"
        )
        sys.exit(1 if failed else 0)

    cells = []
    for path in args.files:
        with sys.stdin if path == "-" else open(path) as fh:
            text = fh.read()
        perf = [m.group(0) for m in map(PERF.search, text.splitlines()) if m]
        rd = reader(path)
        cells.append(
            (
                label_of(path, text),
                parse_cell(text, rd),
                parse_runs(text, rd),
                perf,
                parse_stddev(text, blocks=True, reader=rd),
            )
        )
    report()

    protos = [args.proto] if not args.all else sorted({p for _, r, _, _, _ in cells for p in r})

    hdr = f"{'cell':<28}{'proto':<11}" + "".join(f"{m:>9}" for m in METRICS)
    print(hdr)
    print("-" * len(hdr))
    mapping_failed = False
    for lbl, rows, runs, perf, sds in cells:
        for p in protos:
            if p in rows:
                print(f"{lbl:<28}{p:<11}" + "".join(fmt(rows[p][m]) for m in METRICS))
            cl = ci_line(p, runs.get(p, {}))
            if cl:
                print(f"{'':<28}95% CI{cl}")
        for ln in perf:
            print(ln)
        # #293 column-mapping self-check: runs automatically on any cell that
        # carries both ##RUN## rows and '# stddev' lines (all protocols, not
        # just the compared one — the extra checks are free).
        if runs and sds:
            checks, fails = mapping_check(runs, sds)
            if fails:
                mapping_failed = True
                print(f"{lbl}: ##RUN## column-mapping check FAILED ({len(fails)}/{checks}):")
                for proto, metric, sd, rep in fails:
                    print(
                        f"  ! {proto} {metric}: recomputed sd {sd:.4g} != "
                        f"harness '# stddev' {rep:.4g} — positional mapping "
                        f"is wrong, numbers from this cell are unsafe"
                    )
            elif checks:
                print(f"{lbl}: column mapping vs '# stddev' OK ({checks} checks)")

    if len(cells) < 2:
        sys.exit(1 if mapping_failed else 0)
    p = args.proto

    if args.ab:
        # (off, on) pairs: delta is on-vs-off within each pair.
        print("\nA/B deltas (on vs off, anthocnet):")
        signs = []
        npairs = 0
        for i in range(0, len(cells) - 1, 2):
            off_lbl, off = cells[i][0], cells[i][1].get(p)
            on_lbl, on = cells[i + 1][0], cells[i + 1][1].get(p)
            if not off or not on:
                continue
            npairs += 1
            v, dp, dd, dd99, dn = verdict(off, on)
            signs.append((dp > 0) - (dp < 0))
            ps = paired_stats(cells[i][2].get(p, {}), cells[i + 1][2].get(p, {}))
            shown = ps[2] if ps else v
            print(
                f"  {off_lbl} -> {on_lbl:<20} dPDR={dp:+5.1f}pp  "
                f"d_delay={dd:+6.1f}%  d_d99={dd99:+6.1f}%  d_NRL={dn:+6.1f}%   {shown}"
            )
            if ps:
                print(f"    {fmt_paired(ps)}")
            pline = paired(cells[i][2].get(p, {}), cells[i + 1][2].get(p, {}))
            if pline:
                print(f"    {pline}")
        if len({s for s in signs if s}) > 1:
            print(
                "\n  ! cross-pair PDR deltas disagree in sign -> run-to-run "
                "NOISE, not a real effect (cf. issue #47). Bump --runs."
            )
        if npairs >= 5:
            print(
                f"\n  note: {npairs} comparisons at alpha=0.05 — expect "
                f"~{npairs / 20:.1f} false positives; treat isolated "
                f"marginal p-values accordingly (#293)."
            )
        sys.exit(1 if mapping_failed else 0)

    print(f"\ndeltas vs first cell ({p}):")
    base = cells[0][1].get(p)
    ncmp = 0
    if base:
        for lbl, rows, runs, _, _ in cells[1:]:
            cur = rows.get(p)
            if not cur:
                continue
            ncmp += 1
            v, dp, dd, dd99, dn = verdict(base, cur)
            ps = paired_stats(cells[0][2].get(p, {}), runs.get(p, {}))
            shown = ps[2] if ps else v
            print(
                f"  {lbl:<26} dPDR={dp:+5.1f}pp  d_delay={dd:+6.1f}%  "
                f"d_d99={dd99:+6.1f}%  d_NRL={dn:+6.1f}%   {shown}"
            )
            if ps:
                print(f"    {fmt_paired(ps)}")
            pline = paired(cells[0][2].get(p, {}), runs.get(p, {}))
            if pline:
                print(f"    {pline}")
        if ncmp >= 5:
            print(
                f"\n  note: {ncmp} comparisons at alpha=0.05 — expect "
                f"~{ncmp / 20:.1f} false positives; treat isolated "
                f"marginal p-values accordingly (#293)."
            )
    sys.exit(1 if mapping_failed else 0)


if __name__ == "__main__":
    main()
