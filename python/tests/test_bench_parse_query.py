#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR GPL-2.0-only
# Copyright (C) 2026 Daniel Henrique Joppi
"""Self-test for bench_parse.py's --get field query (#791).

The CI gates in tools/checks/ used to read marker fields by position with awk.
They now call ``bench_parse.py --get``, so this checks two things:

1. Equivalence: on every committed cell in results/cells/, the query returns
   exactly what the awk it replaced printed (##RUN## pdr, summary-table pdr,
   '# paths' hopsMean). A gate converted to the query gives the same verdict.
2. Behaviour the awk could not offer: --csv columns are read by the header's
   name (a reordered header still yields the right column), and a missing
   protocol yields nothing with exit 0, so a gate under `set -e` still prints
   its own "no result" message.

Run: python3 test_bench_parse_query.py   (no pytest; exits non-zero on the
                                          first failure)

NS3_TOOL_INSTALLED=1: test the installed package (a wheel in a venv, #3)
instead of the source tree: ``ns3_tool.bench_parse`` is imported, its CLI run
as ``python -m ns3_tool.bench_parse``, and the test fails unless the module
comes from outside this checkout's python/.
"""

import glob
import importlib
import importlib.util
import os
import subprocess
import sys

TESTS = os.path.dirname(os.path.abspath(__file__))
HERE = os.path.join(os.path.dirname(TESTS), "ns3_tool")
# NS3_TOOL_CELLS: a full corpus (CI points it at AntHocNet's results/cells,
# 435 cells); otherwise the 14 fixture cells (one per scenario family, plus a control).
CELLS = os.environ.get("NS3_TOOL_CELLS") or os.path.join(TESTS, "fixtures", "cells")
MIN_CELLS = 100 if os.environ.get("NS3_TOOL_CELLS") else 13
# Comparisons that must be non-empty (run, table, paths): AntHocNet's floors on
# the full corpus; on the fixtures, a floor below what they hold (40/28/28).
MIN_CMP = (100, 100, 10) if os.environ.get("NS3_TOOL_CELLS") else (20, 20, 10)


def _load(name):
    """Load a sibling module from source (same pattern as test_stats.py)."""
    path = os.path.join(HERE, name + ".py")
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, HERE)
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path.pop(0)
    return module


INSTALLED = os.environ.get("NS3_TOOL_INSTALLED") == "1"
if INSTALLED:
    bp = importlib.import_module("ns3_tool.bench_parse")
    _src = os.path.dirname(TESTS) + os.sep
    if os.path.abspath(bp.__file__).startswith(_src):
        print(f"FAIL: NS3_TOOL_INSTALLED=1 but ns3_tool comes from the source tree: {bp.__file__}")
        sys.exit(1)
    print(f"ok: the installed package, {bp.__file__}")
    BP_CLI = [sys.executable, "-m", "ns3_tool.bench_parse"]
else:
    bp = _load("bench_parse")
    BP_CLI = [sys.executable, os.path.join(HERE, "bench_parse.py")]


def awk(prog, text, **var):
    args = ["awk"]
    for k, v in var.items():
        args += ["-v", f"{k}={v}"]
    out = subprocess.run(
        args + [prog], input=text, capture_output=True, text=True, check=True
    ).stdout
    return [ln for ln in out.splitlines() if ln != ""]


def check(cond, msg):
    if not cond:
        print("FAIL:", msg)
        sys.exit(1)


# check-stock-arms.sh before ns3-tools#6, verbatim: the arm's rows, then
# "delivers" if any has $4 (pdr) > 0.
AWK_STOCK_ROW = '$1 == "##RUN##" && $3 == a'
AWK_STOCK_DELIVERS = "$4 > 0 {f = 1} END {exit !f}"
DELIVERS = os.path.join(
    os.path.dirname(os.path.dirname(TESTS)), "tools", "checks", "arm-delivers.sh"
)


def old_stock_verdict(text, arm):
    row = "\n".join(awk(AWK_STOCK_ROW, text, a=arm)) + "\n"
    return subprocess.run(["awk", AWK_STOCK_DELIVERS], input=row, text=True).returncode == 0


def delivers(text, arm):
    """(verdict, printed rows) of tools/checks/arm-delivers.sh, as the gate calls it."""
    proc = subprocess.run(["bash", DELIVERS, arm], input=text, capture_output=True, text=True)
    check(proc.returncode in (0, 1), f"arm-delivers.sh crashed: {proc}")
    return proc.returncode == 0, proc.stdout


def one_run(text, proto):
    """The cell cut to one run, as the gate runs it (--runs=1): the proto's first seed."""
    seeds = [m.group(1) for m in map(bp.RUN.search, text.splitlines()) if m and m.group(2) == proto]
    keep = [ln for ln in text.splitlines() if not bp.RUN.search(ln)]
    keep += [ln for ln in text.splitlines() if (m := bp.RUN.search(ln)) and m.group(1) == seeds[0]]
    return "\n".join(keep) + "\n"


# The awk expressions the gates used before #791, verbatim.
AWK_RUN_PDR = '$1 == "##RUN##" && $3 == p { v = $4 } END { print v }'
AWK_TABLE_PDR = "$1 == p && $2 ~ /^[0-9.]+$/ { v = $2 } END { print v }"
AWK_PATHS_HOPS = (
    '$1 == "#" && $2 == "paths" && $3 == p { for (i = 4; i <= NF; i++) '
    'if ($i ~ /^hopsMean=/) { sub(/^hopsMean=/, "", $i); v = $i } } '
    "END { print v }"
)


def test_equivalence_on_committed_cells():
    cells = sorted(glob.glob(os.path.join(CELLS, "*.txt")))
    check(len(cells) >= MIN_CELLS, f"expected >= {MIN_CELLS} cells in {CELLS}, found {len(cells)}")
    n_run = n_table = n_paths = 0
    for path in cells:
        with open(path) as fh:
            text = fh.read()
        # lenient (#58): some corpus cells carry interleaved monitor output; this
        # only lists the protocols, and the query reads tokens as printed.
        rd = bp.Reader(strict=False, where=path)
        protos = set(bp.parse_runs(text, rd)) | set(bp.parse_cell(text, rd))
        for p in sorted(protos):
            want = awk(AWK_RUN_PDR, text, p=p)
            got = bp.query(text, p, "pdr", "run")
            check(got == want, f"{path} {p} ##RUN## pdr: query {got} != awk {want}")
            n_run += bool(want)
            want = awk(AWK_TABLE_PDR, text, p=p)
            got = bp.query(text, p, "pdr", "table")
            check(got == want, f"{path} {p} table pdr: query {got} != awk {want}")
            n_table += bool(want)
            want = awk(AWK_PATHS_HOPS, text, p=p)
            got = bp.query(text, p, "hopsMean", "paths")
            check(got == want, f"{path} {p} paths hopsMean: query {got} != awk {want}")
            n_paths += bool(want)
    # The comparison must have compared something in each source.
    check(
        n_run > MIN_CMP[0] and n_table > MIN_CMP[1] and n_paths > MIN_CMP[2],
        f"too few non-empty comparisons: run={n_run} table={n_table} paths={n_paths}",
    )
    print(
        f"ok: query == awk on {len(cells)} committed cells "
        f"({n_run} run, {n_table} table, {n_paths} paths values)"
    )


def test_stock_arms_verdict():
    """check-stock-arms.sh's delivery verdict, before (awk) and after (the reader).

    On every cell cut to one run: the reader's pdr > 0 is the old verdict for
    every protocol; on the 14 fixtures the gate's own helper is run as well.
    Then broken inputs, which must still fail, and a changed row the old awk
    would misread."""
    cells = sorted(glob.glob(os.path.join(CELLS, "*.txt")))
    fixtures = os.path.join(TESTS, "fixtures", "cells")
    n = n_pass = n_script = 0
    for path in cells:
        with open(path) as fh:
            text = fh.read()
        for p in sorted(bp.parse_runs(text, bp.Reader(strict=False, where=path))):
            one = one_run(text, p)
            want = old_stock_verdict(one, p)
            pdr = bp.query(one, p, "pdr", "run")
            got = bool(pdr) and float(pdr[0]) > 0
            check(got == want, f"{path} {p}: reader verdict {got} != awk verdict {want}")
            if path.startswith(fixtures):
                got, rows = delivers(one, p)
                check(got == want, f"{path} {p}: arm-delivers.sh {got} != awk {want}")
                check(rows == "\n".join(bp.query(one, p, "row", "run")) + "\n", rows)
                n_script += 1
            n += 1
            n_pass += want
    check(n > MIN_CMP[0] and n_pass > 0, f"verdicts: {n_pass}/{n} deliver")
    if not os.environ.get("NS3_TOOL_CELLS"):
        check(n_script == n, "every fixture verdict ran through the script")
    # Broken inputs still fail: no delivery, no row, only another arm's row.
    run = "##RUN## 1 olsr {} 10.0 20.0 30.0 1.00\n"
    noise = "  [diag olsr seed=1] flow 10.1.0.1:49153 -> 10.1.0.2:9 tx=10 rx=0\n"
    for text, verdict in (
        (run.format("98.5"), True),
        (noise + run.format("0.0"), False),
        (noise, False),
        (run.format("98.5").replace("olsr", "dsdv"), False),
    ):
        got, _ = delivers(text, "olsr")
        check(got == verdict == old_stock_verdict(text, "olsr"), f"{text!r}: {got}")
    # A prefix the reader absorbs (a job log's timestamp) moves the awk's
    # $1/$3/$4; the reader still finds the row and its pdr.
    moved = "2026-11-10T03:00:00.0Z ##RUN## 1 olsr 98.5 10.0 20.0 30.0 1.00\n"
    check(delivers(moved, "olsr")[0], "reader reads a timestamped ##RUN## row")
    check(
        not old_stock_verdict(moved, "olsr"),
        "the positional read misses it (else this proves nothing)",
    )
    print(
        f"ok: stock-arms verdict, reader == awk on {n} one-run cells ({n_pass} deliver, {n_script} by the script)"
    )


def test_run_rows():
    text = (
        "##RUN## 1 oracle 99.0 10.0 20.0 30.0 1.00 2.0 inf inf 0.1\n"
        "##RUN## 1 opspf 99.0 10.0 20.0 30.0 1.00 2.0 inf inf 0.1\n"
        "##RUN## 2 oracle 98.0 11.0 21.0 31.0 1.10 2.1 inf inf 0.2\n"
        "##RUN## 2 opspf 97.0 11.0 21.0 31.0 1.10 2.1 inf inf 0.2\n"
    )
    o = bp.query(text, "oracle", "row", "run")
    s = bp.query(text, "opspf", "row", "run")
    check(
        o
        == [
            "1 99.0 10.0 20.0 30.0 1.00 2.0 inf inf 0.1",
            "2 98.0 11.0 21.0 31.0 1.10 2.1 inf inf 0.2",
        ],
        f"oracle rows {o}",
    )
    check(o[0] == s[0] and o[1] != s[1], "row comparison must see seed 2 differ")
    check(bp.query(text, "oracle", "delay99", "run") == ["21.0"], "last row wins")
    print("ok: --get row prints each ##RUN## row without the protocol")


# Header lines as the harnesses print them (routing-bench-harness.cc, isl-grid.cc).
ROUTING_CSV = (
    "protocol,runs,nNodes,area,speed,flows,pdr_pct,delay_ms,throughput_kbps,"
    "delay99_ms,nrl,jitter_ms\n"
    "anthocnet,2,50,1500x300,20.0,10,91.3,45.2,120.4,300.1,3.21,12.0\n"
    "aodv,2,50,1500x300,20.0,10,88.0,30.1,118.0,250.0,4.10,9.5\n"
)
ISL_CSV = (
    "protocol,runs,rows,cols,nodes,links,isl_delay_ms,flows,pdr_pct,delay_ms,"
    "delay99_ms,throughput_kbps,nrl,nrl_bytes,jitter_ms\n"
    "dsdv,1,4,4,16,32,2.0,4,100.0,8.1,9.0,40.0,0.5,0.01,0.1\n"
)


def test_csv_by_name():
    check(bp.query(ROUTING_CSV, "aodv", "pdr", "csv") == ["88.0"], "routing csv pdr")
    check(
        awk('BEGIN { FS = "," } $1 == a { print $7 }', ROUTING_CSV, a="aodv") == ["88.0"],
        "fixture must match the gates' old $7",
    )
    check(bp.query(ISL_CSV, "dsdv", "pdr", "csv") == ["100.0"], "isl csv pdr")
    check(bp.query(ISL_CSV, "dsdv", "delay", "csv") == ["8.1"], "isl csv delay")
    check(bp.query(ISL_CSV, "dsdv", "pdr_pct", "csv") == ["100.0"], "raw column name")
    # A reordered header: named lookup still finds PDR; the old $7 would not.
    cols = ROUTING_CSV.splitlines()[0].split(",")
    order = [0, 6] + [i for i in range(1, len(cols)) if i != 6]
    moved = (
        "\n".join(",".join(line.split(",")[i] for i in order) for line in ROUTING_CSV.splitlines())
        + "\n"
    )
    check(bp.query(moved, "aodv", "pdr", "csv") == ["88.0"], "reordered header")
    check(
        awk('BEGIN { FS = "," } $1 == a { print $7 }', moved, a="aodv") != ["88.0"],
        "the positional read must break on the reordered header (else this proves nothing)",
    )
    print("ok: --from csv reads columns by header name, aliases included")


# manet-baselines' table prints four numbers per arm (no throughput column):
# the #829 CI failure. The single-hop anchor reads its PDR.
BASELINES_TABLE = (
    "protocol        PDR%  delay(ms)  delay99(ms)     NRL\n"
    "--------------------------------------------------------\n"
    "  [diag aodv seed=1] flow 10.1.0.1:49153 -> 10.1.0.2:9 tx=862 rx=862 lost=0\n"
    "aodv            100.0        0.8          0.5     1.14\n"
    "dsdv            100.0        0.8          0.5     1.02\n"
)


def test_four_column_table():
    for p in ("aodv", "dsdv"):
        want = awk(AWK_TABLE_PDR, BASELINES_TABLE, p=p)
        got = bp.query(BASELINES_TABLE, p, "pdr", "table")
        check(got == want == ["100.0"], f"manet-baselines {p}: query {got}, awk {want}")
    print("ok: --from table reads PDR from manet-baselines' four-number rows")


def test_last_empty_clears():
    # awk's `{ v = $n } END { print v }` takes the LAST matching line even when
    # its field is empty; a stale earlier value must not leak through.
    csv = ROUTING_CSV + "aodv,2,50,1500x300,20.0,10,,,,,,\n"
    check(bp.query(csv, "aodv", "pdr", "csv") == [], "csv: empty last row clears")
    paths = "# paths x hopsMean=2.0\n# paths x hopsMean=\n"
    check(bp.query(paths, "x", "hopsMean", "paths") == [], "paths: empty last value clears")
    check(awk(AWK_PATHS_HOPS, paths, p="x") == [], "awk agrees on paths")
    run = "##RUN## 1 x 50.0 1 2 3 4\n##RUN## 2 x 49.0\n"
    check(bp.query(run, "x", "delay99", "run") == [], "run: short last row clears")
    check(bp.query(run, "x", "pdr", "run") == ["49.0"], "run: present field still read")
    print("ok: an empty or missing field in the last matching row clears the value")


def test_missing_is_empty_exit_0():
    for src, field in (("run", "pdr"), ("table", "pdr"), ("csv", "pdr"), ("paths", "hopsMean")):
        check(bp.query(ROUTING_CSV, "nosuch", field, src) == [], f"{src} missing proto")
    proc = subprocess.run(
        [
            *BP_CLI,
            "--get",
            "pdr",
            "--from",
            "csv",
            "--proto",
            "nosuch",
            "-",
        ],
        input=ROUTING_CSV,
        capture_output=True,
        text=True,
        check=False,
    )
    check(proc.returncode == 0 and proc.stdout == "", f"CLI missing: {proc}")
    proc = subprocess.run(
        [
            *BP_CLI,
            "--get",
            "pdr",
            "--from",
            "csv",
            "--proto",
            "aodv",
            "-",
        ],
        input=ROUTING_CSV,
        capture_output=True,
        text=True,
        check=False,
    )
    check(proc.returncode == 0 and proc.stdout == "88.0\n", f"CLI value: {proc}")
    print("ok: a missing value prints nothing and exits 0; the CLI prints the raw token")


# #476: ##DROPID## lines as routing-bench writes them (prefix cut at
# unackedRx=; aodv's and olsr's hop fields and '# paths' lines from one
# routing-compare --nNodes=20 --time=30 --runs=2 run), plus an arm whose
# seed 2 delivers four packets at 2 hops and one of them again as a copy at
# 6 (5 deliveries averaging 2.8 hops, one duplicate) and a seed whose
# deliveries were not all keyed (no hopsDup: absent, not zero).
DROPID_CELL = """\
##DROPID## 1 aodv hopTx=10 unackedRx=0 pqSilent=245 pqEcb=1657 hopsMean=1.0000 hopsN=135 hopsDup=0
##DROPID## 2 aodv hopTx=10 unackedRx=0 pqSilent=75 pqEcb=1201 hopsMean=1.5392 hopsN=612 hopsDup=0
##DROPID## 1 olsr hopTx=10 unackedRx=0 hopsMean=1.0000 hopsN=54 hopsDup=0
##DROPID## 2 olsr hopTx=10 unackedRx=0 hopsMean=1.1971 hopsN=279 hopsDup=0
##DROPID## 1 twice hopTx=10 unackedRx=0 hopsMean=2.0000 hopsN=4
##DROPID## 2 twice hopTx=10 unackedRx=0 hopsMean=2.8000 hopsN=5 hopsDup=1
##DROPID## 1 old hopTx=10 unackedRx=0
# paths aodv divUsed=1.167 divMax=1.5 entropyBits=0.106 windowS=10.0 hopsMean=1.27 hopsMax=2.0
# paths olsr divUsed=1.083 divMax=1.5 entropyBits=0.080 windowS=10.0 hopsMean=1.10 hopsMax=2.0
"""


def test_dropid_hops_per_seed():
    d = bp.parse_dropid(DROPID_CELL)
    want = {"hopTx": "10", "unackedRx": "0", "hopsMean": "2.8000", "hopsN": "5", "hopsDup": "1"}
    check(d["twice"][2] == want, f"parse_dropid: {d['twice']}")
    check("hopsDup" not in d["twice"][1], "hopsDup absent stays absent")
    check("hopsMean" not in d["old"][1], "a line from before #476 has no hops")
    check(
        bp.query(DROPID_CELL, "aodv", "hopsMean", "dropid") == ["1 1.0000", "2 1.5392"],
        "--from dropid: one '<seed> <value>' per seed",
    )
    check(bp.query(DROPID_CELL, "twice", "hopsDup", "dropid") == ["2 1"], "only seeds with it")
    check(bp.query(DROPID_CELL, "old", "hopsMean", "dropid") == [], "missing: nothing")
    # The duplicate: hopsMean averages every delivery, the copy included
    # (4 x 2 + 6 hops over 5), not the per-packet 2.0.
    sum_hops = float(d["twice"][2]["hopsMean"]) * int(d["twice"][2]["hopsN"])
    check(abs(sum_hops - (4 * 2 + 6)) < 1e-9, f"5 deliveries, 14 hops: {sum_hops}")
    # The seeds average to the job mean '# paths ... hopsMean=' (2 decimals).
    for arm in ("aodv", "olsr"):
        seeds = [float(f["hopsMean"]) for f in d[arm].values()]
        job = float(bp.query(DROPID_CELL, arm, "hopsMean", "paths")[0])
        check(
            abs(sum(seeds) / len(seeds) - job) <= 0.005 + 0.00005,
            f"{arm}: seeds {seeds} average to '# paths' {job}",
        )
    proc = subprocess.run(
        [*BP_CLI, "--get", "hopsN", "--from", "dropid", "--proto", "olsr", "-"],
        input=DROPID_CELL,
        capture_output=True,
        text=True,
        check=False,
    )
    check(proc.returncode == 0 and proc.stdout == "1 54\n2 279\n", f"CLI dropid: {proc}")
    print("ok: ##DROPID## hopsMean/hopsN/hopsDup per seed (#476)")


# sim-tools#475: the terminal-fate partition on every UDP arm's ##DROPID##.
# The stock arms' lines from one routing-compare --nNodes=20 --time=20
# --runs=2 --protocols=aodv,olsr run (prefix cut at unackedRx=): appended
# after hopsDup. An arm that asks for the book (#761) keeps it before
# pqSilent/hopsMean, with recovered= (anchor-ara-p0-pc769.txt seed 1's tail).
FATE_CELL = """\
##DROPID## 1 aodv hopTx=10 unackedRx=0 pqSilent=251 pqEcb=883 hopsMean=1.0000 hopsN=123 hopsDup=0 delivered=123 termMac=0 termRoute=883 termTtl=0 termOther=0 termTx=0 termAtNode=251 unseen=0
##DROPID## 2 aodv hopTx=10 unackedRx=0 pqSilent=192 pqEcb=778 hopsMean=1.2831 hopsN=219 hopsDup=0 delivered=219 termMac=0 termRoute=778 termTtl=0 termOther=0 termTx=61 termAtNode=192 unseen=0
##DROPID## 1 olsr hopTx=10 unackedRx=0 hopsMean=1.0000 hopsN=42 hopsDup=0 delivered=42 termMac=0 termRoute=1215 termTtl=0 termOther=0 termTx=0 termAtNode=0 unseen=0
##DROPID## 1 ara hopTx=10 unackedRx=1 recovered=316 recoveredPkts=307 delivered=7860 termMac=2 termRoute=20 termTtl=113 termOther=0 termTx=0 termAtNode=0 unseen=0
"""

FATE_KEYS = (
    "delivered",
    "termMac",
    "termRoute",
    "termTtl",
    "termOther",
    "termTx",
    "termAtNode",
    "unseen",
)


def test_dropid_fate_every_arm():
    d = bp.parse_dropid(FATE_CELL)
    for arm, seed in (("aodv", 1), ("aodv", 2), ("olsr", 1), ("ara", 1)):
        missing = [k for k in FATE_KEYS if k not in d[arm][seed]]
        check(not missing, f"{arm} seed {seed}: every fate key read, missing {missing}")
    check("recovered" not in d["aodv"][1], "no recovered= on an arm that did not ask")
    check(d["ara"][1]["recovered"] == "316", "an arm that asked keeps recovered=")
    check(
        bp.query(FATE_CELL, "aodv", "termTx", "dropid") == ["1 0", "2 61"],
        "--from dropid reads a fate key per seed on a stock arm",
    )
    check(bp.query(FATE_CELL, "ara", "termTtl", "dropid") == ["1 113"], "and on an adaptive arm")
    proc = subprocess.run(
        [*BP_CLI, "--get", "termRoute", "--from", "dropid", "--proto", "olsr", "-"],
        input=FATE_CELL,
        capture_output=True,
        text=True,
        check=False,
    )
    check(proc.returncode == 0 and proc.stdout == "1 1215\n", f"CLI dropid fate: {proc}")
    print("ok: ##DROPID## terminal fates per seed on every arm (sim-tools#475)")


# #478: ##ENERGY## lines as routing-bench writes them: with a battery
# (--energySource, the wsn-single-hop anchor's aodv seeds 1-2) they end in the
# residual mean; without one (routing-compare --time=20 --runs=1
# --protocols=aodv) they do not.
ENERGY_CELL = """\
##CONFIG## scenario= nNodes=9 time=300 runs=3 firstRun=1 areaX=24 areaY=24 speed=5 pause=300 range=35 propagation=range mobility=rwp transport=udp flows=9 cbrBps=512 offTime=0 rateManager=constant2 protocols=aodv,olsr,dsdv isolateArms=1 energySource=1 energyJ=20 voltageV=3 txCurrentA=0.0165 rxCurrentA=0.0096 idleCurrentA=0.0096
##ENERGY## 1 aodv 77.857 0.032907 6.4271e-05 0.003 11.349
##ENERGY## 2 aodv 77.620 0.032876 6.4211e-05 0.003 11.376
"""
ENERGY_CELL_NO_BATTERY = """\
##CONFIG## scenario= nNodes=20 time=20 runs=1 firstRun=1 areaX=300 areaY=300 speed=5 pause=1 range=0 propagation=range mobility=rwp transport=udp flows=5 cbrBps=8000 offTime=0 rateManager=constant2 protocols=aodv isolateArms=1
##ENERGY## 1 aodv 316.004 2.569135 5.0178e-03 0.186
"""


def test_energy_per_seed():
    d = bp.parse_energy(ENERGY_CELL)
    check(d["aodv"][1]["res_mean_j"] == "11.349", f"parse_energy: {d['aodv'][1]}")
    check(d["aodv"][1]["lifetime_pct"] == "56.7300", f"lifetime: {d['aodv'][1]}")
    check(
        bp.query(ENERGY_CELL, "aodv", "lifetime_pct", "energy") == ["1 56.7300", "2 56.8650"],
        "--from energy: one '<seed> <value>' per seed",
    )
    check(bp.query(ENERGY_CELL, "aodv", "energy_j", "energy") == ["1 77.857", "2 77.620"], "J")
    old = bp.parse_energy(ENERGY_CELL_NO_BATTERY)["aodv"][1]
    check("res_mean_j" not in old and "lifetime_pct" not in old, f"no battery: {old}")
    check(old["res_sd_j"] == "0.186", "the four fields before #478 keep their places")
    proc = subprocess.run(
        [*BP_CLI, "--get", "res_mean_j", "--from", "energy", "--proto", "aodv", "-"],
        input=ENERGY_CELL,
        capture_output=True,
        text=True,
        check=False,
    )
    check(proc.returncode == 0 and proc.stdout == "1 11.349\n2 11.376\n", f"CLI energy: {proc}")
    print("ok: ##ENERGY## per seed, the residual mean and lifetime with a battery (#478)")


if __name__ == "__main__":
    test_energy_per_seed()
    test_dropid_hops_per_seed()
    test_dropid_fate_every_arm()
    test_equivalence_on_committed_cells()
    test_stock_arms_verdict()
    test_run_rows()
    test_csv_by_name()
    test_four_column_table()
    test_last_empty_clears()
    test_missing_is_empty_exit_0()
    print("all bench_parse --get tests passed")
