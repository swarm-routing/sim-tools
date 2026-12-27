#!/usr/bin/env python3
# Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
# SPDX-License-Identifier: MIT OR GPL-2.0-only
"""check-scenarios.py's self-test: the committed catalogue passes, and each
kind of defect in a copy of it is found (ns3-tools#55). Exits non-zero on
any failure, like python/tests/."""

import contextlib
import importlib.util
import io
import shutil
import sys
import tempfile
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "check-scenarios.py"
REPO = SCRIPT.parents[2]
spec = importlib.util.spec_from_file_location("check_scenarios", SCRIPT)
cs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cs)

problems = []


def expect(name, ok):
    if not ok:
        problems.append(name)


def findings(base):
    return cs.Checker(base).run()


def main_out(argv):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = cs.main(argv)
    return code, out.getvalue()


code, out = main_out([])
expect(f"the committed catalogue fails: {out}", code == 0 and out.endswith(": ok\n"))

# Each defect, alone, in a fresh copy of the catalogue: (file, old, new, finding).
DEFECTS = [
    ("fanet/preset.toml", 'kind = "assumption"', 'kind = "guess"', "is not one of sourced"),
    ("vanet/preset.toml", 'source = "as blocksX"', 'source = ""', "values.blocksY: no source"),
    ("fanet/preset.toml", "range = 250 }", "range = 250, warp = 9 }", "'warp' is not a value"),
    ("vanet/preset.toml", "[cells.vanet-sparse]", "[cells.fanet-main]", "also in scenarios/"),
    ("manet/preflight.toml", "nodes = 100,", "nodes = 99,", "nodes = 99, but the cell resolves"),
    ("fanet/preflight.toml", "range = 250,", "", "range = 300 (scenario_check's default)"),
    ("fanet/preflight.toml", "(0 fail, 3 warn)", "(0 fail, 9 warn)", "preflight gives"),
    ("manet/preflight.toml", "pause = 900,", "pause = 900, hover = 1,", "unknown preflight knob"),
    (
        "manet/anchors.toml",
        "(https://doi.org/10.1145/288235.288256)",
        "",
        "cites its paper by an https:// link",
    ),
    ("vanet/anchors.toml", 'arms = ["aodv", "oracle"]', "arms = []", "arms: the arms it judges"),
    (
        "fanet/anchors.toml",
        "= 1.2 }",
        "= 1.2, fanet_single_hop_3d_pdr_min = 1 }",
        "floor fanet_single_hop_3d_pdr_min also in",
    ),
    (
        "fanet/anchors.toml",
        "= 1.2 }",
        '= "high" }',
        "floors.fanet_vertical_3d_oracle_hops_min is not",
    ),
    (
        "fanet/anchors.toml",
        "fanet_vertical_3d_oracle_hops_min = 1.2",
        "fanet_vertical_3d_stretch_max = 1.2",
        "floors.fanet_vertical_3d_stretch_max: results --anchor does not enforce it",
    ),
    (
        "vanet/anchors.toml",
        "{ vanet_building_pdr_min = 70.0,",
        "{",
        "exactly one *_pdr_min key",
    ),
    ("manet/preset.toml", 'page = "docs/families/manet.md"', 'page = "x.md"', "does not exist"),
    ("README.md", "](../docs/families/vanet.md)", "]", "does not link ../docs/families/vanet.md"),
    ("vanet/preset.toml", "schema = 1", "schema = 2", "this reader reads 1"),
    ("legacy/preset.toml", 'scenario = ""', "", "no scenario (a string"),
    ("legacy/preset.toml", 'scenario = ""', 'scenario = "  "', "no scenario (a string"),
    ("static-mesh/anchors.toml", "runs = 2,", "runs = 2, warp = 1,", "flags: flag 'warp'"),
    ("disaster/preflight.toml", "range = 423.3,", "range = 0,", "FAIL (1 fail"),
    ("disaster/preset.toml", '"fixtures/disaster.buildings"]', '"fixtures/gone.txt"]', "gone.txt"),
    (
        "static-mesh/preflight.toml",
        'standard = "80211a"',
        'standard = "80211b"',
        "standard = 80211b, but",
    ),
    ("legacy/preset.toml", "range = 0 }", 'range = 0, scenario = "paper" }', "on the '' preset"),
    ("fanet/anchors.toml", 'family = "fanet"', 'family = "vanet"', "family = 'vanet'"),
    ("isl-grid/preset.toml", 'program = "isl-grid"', 'program = "warp"', "program = 'warp' is not"),
    (
        "leo-walker/preflight.toml",
        'harness = "leo-walker"',
        'harness = "isl-grid"',
        "harness must be 'leo-walker'",
    ),
    ("sagin/preflight.toml", "hapsRing = 150", "hapsRing = 90", "hapsRing = 90, but the cell"),
]
for path, old, new, want in DEFECTS:
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp) / "scenarios"
        shutil.copytree(REPO / "scenarios", base)
        f = base / path
        text = f.read_text(encoding="utf-8")
        if old not in text:
            problems.append(f"{path}: the defect's text {old!r} is gone; update the test")
            continue
        f.write_text(text.replace(old, new, 1), encoding="utf-8")
        got = findings(base)
        expect(f"{path}: {new!r} not found ({want!r}; got {got})", any(want in g for g in got))

# An anchor that names no scenario resolves on the preset with scenario = "";
# with no family left on that preset it is a finding. Three families have it
# (legacy, wsn-convergecast, #478, partition-merge, #415): all are renamed.
with tempfile.TemporaryDirectory() as tmp:
    base = Path(tmp) / "scenarios"
    shutil.copytree(REPO / "scenarios", base)
    for fam in ("legacy", "partition-merge", "wsn-convergecast"):
        f = base / fam / "preset.toml"
        f.write_text(
            f.read_text(encoding="utf-8").replace('\nscenario = ""\n', '\nscenario = "none"\n', 1),
            encoding="utf-8",
        )
    want = "no family's preset has scenario = ''"
    got = findings(base)
    expect(f"no '' preset: {want!r} not found (got {got})", any(want in g for g in got))

# A missing fixture is a finding.
with tempfile.TemporaryDirectory() as tmp:
    base = Path(tmp) / "scenarios"
    shutil.copytree(REPO / "scenarios", base)
    preset = base / "vanet" / "preset.toml"
    preset.write_text(
        preset.read_text(encoding="utf-8").replace(
            'page = "docs/families/vanet.md"',
            'page = "docs/families/vanet.md"\nfixtures = ["fixtures/none.ns2"]',
        ),
        encoding="utf-8",
    )
    expect("a missing fixture", any("fixtures/none.ns2" in g for g in findings(base)))

# --commands and --configs: a ##CONFIG## line that matches, and one that does not.
code, out = main_out(["--commands"])
lines = out.splitlines()
expect(
    f"--commands: {lines[:2]}",
    code == 0
    and lines[0].startswith("disaster-main\t--scenario=disaster --traceFile=/")
    and " --time=30 " in lines[0],
)
SCENE = REPO / "scenarios" / "disaster" / "fixtures"
SPLIT = REPO / "scenarios" / "partition-merge" / "fixtures"
GOOD = {
    "disaster-main": "scenario=disaster nNodes=47 time=1 runs=1 firstRun=1 areaX=1000 areaY=500 "
    "speed=5 pause=1 range=0 propagation=urban mobility=trace "
    "buildings=120,170,320,330;680,170,880,330 "
    f"traceFile={SCENE / 'disaster.ns2'} flowsFile={SCENE / 'disaster.flows'} "
    "transport=udp flows=20 cbrBps=8000 offTime=0 rateManager=constant2",
    "partition-merge": "scenario= nNodes=43 time=11 runs=1 firstRun=1 areaX=2000 areaY=300 speed=5 "
    f"pause=1 range=300 propagation=range mobility=trace traceFile={SPLIT / 'partition.ns2'} "
    f"flowsFile={SPLIT / 'partition.flows'} transport=udp flows=10 cbrBps=8000 offTime=0 "
    "rateManager=constant2",
    "fanet-main": "scenario=fanet nNodes=30 time=1 runs=1 firstRun=1 areaX=1000 areaY=1000 "
    "areaZ=300 speed=30 speedMin=10 pause=0 range=350 propagation=range mobility=gaussmarkov "
    "transport=udp flows=10 cbrBps=2048",
    "fanet-sparse": "scenario=fanet nNodes=30 areaX=1000 areaY=1000 areaZ=300 speed=30 "
    "speedMin=10 pause=0 range=250 propagation=range mobility=gaussmarkov transport=udp "
    "flows=10 cbrBps=2048",
    "dense-small": "scenario= nNodes=16 time=1 runs=1 firstRun=1 areaX=250 areaY=250 speed=5 "
    "pause=1 range=0 propagation=range mobility=rwp transport=udp flows=4 cbrBps=8000 "
    "rateManager=constant2",
    "heavy-load": "scenario= nNodes=50 areaX=1500 areaY=300 speed=20 pause=30 range=300 "
    "propagation=range mobility=rwp transport=udp flows=40 cbrBps=4096 rateManager=constant2",
    "static-mesh": "scenario=paper nNodes=50 areaX=1500 areaY=300 speed=20 pause=900 range=300 "
    "propagation=range mobility=rwp transport=udp flows=20 cbrBps=512 offTime=0 "
    "rateManager=constant6 standard=80211a protocols=dsdv",
    "paper-base": "scenario=paper nNodes=50 areaX=1500 areaY=300 speed=20 pause=30 range=300 "
    "propagation=range mobility=rwp transport=udp flows=20 cbrBps=512",
    "sparse-static": "scenario=paper nNodes=50 areaX=1500 areaY=300 speed=20 pause=900 "
    "range=300 propagation=range mobility=rwp transport=udp flows=20 cbrBps=512",
    "high-mobility": "scenario=paper nNodes=50 areaX=1500 areaY=300 speed=20 pause=0 range=300 "
    "propagation=range mobility=rwp transport=udp flows=20 cbrBps=512",
    "large-scale": "scenario=paper nNodes=100 areaX=2100 areaY=700 speed=20 pause=30 range=300 "
    "propagation=range mobility=rwp transport=udp flows=20 cbrBps=512",
    "vanet-main": "scenario=vanet nNodes=100 areaX=800 areaY=800 speed=20 speedMin=10 pause=0 "
    "range=0 propagation=urban mobility=manhattan blocksX=4 blocksY=4 streetWidth=20 "
    "transport=udp flows=20 cbrBps=2048",
    "vanet-sparse": "scenario=vanet nNodes=40 areaX=800 areaY=800 speed=20 speedMin=10 pause=0 "
    "range=0 propagation=urban mobility=manhattan blocksX=4 blocksY=4 streetWidth=20 "
    "transport=udp flows=20 cbrBps=2048",
}
# #415: the satellite cells, each on its own program's line.
for cell, grid in (
    ("sat-base", "4x4 = 16 satellites, 32 ISLs (mean degree 4.00) @ 5.00 ms 10Mbps, 8 flows"),
    ("sat-failcell", "4x4 = 16 satellites, 32 ISLs (mean degree 4.00) @ 5.00 ms 10Mbps, 8 flows"),
    ("sat-corridor", "6x6 = 36 satellites, 72 ISLs (mean degree 4.00) @ 5.00 ms 10Mbps, 0 flows"),
    ("sat-seam", "6x6 = 36 satellites, 67 ISLs (mean degree 3.72) @ 5.00 ms 10Mbps, 8 flows"),
):
    GOOD[cell] = f"+Grid torus {grid}, 13.00 s, mean of 1 run(s)"
for family in ("leo", "sagin"):
    for cell, shell, fail, every in (
        ("walker16", "planes=16 sats=16 phasing=1 altitude=1150", -1, 0),
        ("starlink1", "planes=72 sats=22 phasing=39 altitude=550", -1, 1),
        ("starlink1-storm", "planes=72 sats=22 phasing=39 altitude=550", 150, 1),
    ):
        GOOD[f"{family}-{cell}"] = (
            f"harness=leo-walker {shell} inclination=53 time=1 runs=1 firstRun=1 flows=4 "
            "cbrBps=2048 minElevation=25 clock=15 clockOffset=12 islDown=0.01 islMeanDown=2 "
            f"massFailAt={fail} massFailFrac=0.1 delayUpdate=0.1 oracleInterval={every} "
            "protocols=geo-greedy"
            + (" sagin=1 haps=3 hapsAltitude=20 hapsRing=150" if family == "sagin" else "")
        )
# #478: the WSN cells, one per size at constant density, with the battery's keys.
for n, side in ((49, 140), (64, 160), (81, 180), (100, 200), (121, 220), (144, 240)):
    GOOD[f"wsn-{n}"] = (
        f"scenario= nNodes={n} time=1 runs=1 firstRun=1 areaX={side} areaY={side} speed=5 "
        f"pause=300 range=35 propagation=range mobility=rwp transport=udp flows={n} cbrBps=512 "
        "offTime=0 rateManager=constant2 protocols=dsdv isolateArms=1 energySource=1 energyJ=20 "
        "voltageV=3 txCurrentA=0.0165 rxCurrentA=0.0096 idleCurrentA=0.0096"
    )
with tempfile.TemporaryDirectory() as tmp:
    for cell, fields in GOOD.items():
        line = fields if fields.startswith("+Grid") else f"##CONFIG## {fields}"
        (Path(tmp) / f"{cell}.txt").write_text(f"noise\n{line}\n", encoding="utf-8")
    code, out = main_out(["--configs", tmp])
    expect(f"--configs on matching lines: {out}", code == 0 and out.endswith(": ok\n"))
    bad = GOOD["vanet-sparse"].replace("nNodes=40", "nNodes=41").replace(" speedMin=10", "")
    (Path(tmp) / "vanet-sparse.txt").write_text(f"##CONFIG## {bad}\n", encoding="utf-8")
    (Path(tmp) / "paper-base.txt").unlink()
    scene = GOOD["disaster-main"].replace("disaster.flows", "other.flows")
    (Path(tmp) / "disaster-main.txt").write_text(f"##CONFIG## {scene}\n", encoding="utf-8")
    mesh = GOOD["static-mesh"].replace(" standard=80211a", "")
    (Path(tmp) / "static-mesh.txt").write_text(f"##CONFIG## {mesh}\n", encoding="utf-8")
    wsn = GOOD["wsn-49"].replace("idleCurrentA=0.0096", "idleCurrentA=0.273")
    (Path(tmp) / "wsn-49.txt").write_text(f"##CONFIG## {wsn}\n", encoding="utf-8")
    nobat = GOOD["wsn-64"].split(" energySource=")[0]
    (Path(tmp) / "wsn-64.txt").write_text(f"##CONFIG## {nobat}\n", encoding="utf-8")
    seam = GOOD["sat-seam"].replace("67 ISLs", "72 ISLs").replace("5.00 ms", "6.00 ms")
    (Path(tmp) / "sat-seam.txt").write_text(f"{seam}\n", encoding="utf-8")
    storm = GOOD["leo-starlink1-storm"].replace("massFailAt=150", "massFailAt=-1")
    (Path(tmp) / "leo-starlink1-storm.txt").write_text(f"##CONFIG## {storm}\n", encoding="utf-8")
    ground = GOOD["sagin-walker16"].split(" sagin=1")[0]
    (Path(tmp) / "sagin-walker16.txt").write_text(f"##CONFIG## {ground}\n", encoding="utf-8")
    code, out = main_out(["--configs", tmp])
    for want in (
        "sat-seam.txt: 72 ISLs, the catalogue's grid has 67",
        "islDelayMs=6.00, the catalogue says 5.0",
        "massFailAt=-1, the catalogue says 150",
        "sagin=0, the catalogue says 1",
        "sagin-walker16.txt: ##CONFIG## has no haps",
        "idleCurrentA=0.273, the catalogue says 0.0096",
        "wsn-64.txt: ##CONFIG## has no energySource",
        "nNodes=41, the catalogue says 40",
        "speedMin=1, the catalogue says 10",
        "paper-base.txt: no line with routing-compare's configuration",
        "standard=80211b, the catalogue says 80211a",
        "other.flows, the catalogue says",
    ):
        expect(f"--configs: {want!r} not in {out}", code == 1 and want in out)

sys.exit("FAIL: " + "; ".join(problems) if problems else 0)
