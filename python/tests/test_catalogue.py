#!/usr/bin/env python3
# Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
# SPDX-License-Identifier: MIT OR GPL-2.0-only
"""Self-test for the network-family catalogue's readers (ns3-tools#55).

- catalogue.py resolves cells on their preset and reads anchors.toml;
- the manet and legacy families' cells are sweep's DISCRETE cells, flag for
  flag, every DISCRETE cell is one of them, and the catalogue's floors are
  AntHocNet's anchors.yml floors (the fixture), but for OWN_FLOORS, set here
  for a family AntHocNet never had;
- `scenario_check preflight --family F --cell C` prints byte for byte what
  the same knobs given by hand print, and an explicit knob still wins;
- `--anchors FILE.toml` gives `results` the same floors as the yml;
- `sweep --family manet --only C` prints the command line `--only C` does.

Run: python3 test_catalogue.py   (no pytest; exits non-zero on the first failure)
"""

import contextlib
import io
import os
import subprocess
import sys
import tempfile

TESTS = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(os.path.dirname(TESTS), "ns3_tool")
REPO = os.path.dirname(os.path.dirname(TESTS))
CATALOGUE = os.path.join(REPO, "scenarios")
FIXTURES = os.path.join(TESTS, "fixtures")
sys.path.insert(0, TOOL)
import catalogue  # noqa: E402 (after the sys.path insert)
import scenario_check  # noqa: E402
import sweep  # noqa: E402

# The tests read the checkout's catalogue, never one exported by the developer
# (subprocesses inherit the environment).
os.environ.pop(catalogue.ENV, None)


def check(cond, msg):
    if not cond:
        print("FAIL:", msg)
        sys.exit(1)


def run(*args):
    proc = subprocess.run(
        [sys.executable, "-I", *args], capture_output=True, text=True, check=False, cwd=REPO
    )
    return proc.returncode, proc.stdout, proc.stderr


def test_resolve():
    fam = catalogue.load(CATALOGUE, "vanet")
    preset = fam["preset"]
    v = catalogue.resolve(preset, {"scenario": "vanet", "area": 280, "nNodes": 20})
    check(v["areaX"] == v["areaY"] == 280 and v["nNodes"] == 20, f"area shorthand: {v}")
    check(v["propagation"] == "urban", "an unset flag keeps the preset's value")
    for bad in ({"scenario": "fanet"}, {"warp": 9}):
        try:
            catalogue.resolve(preset, bad)
        except catalogue.CatalogueError:
            continue
        check(False, f"resolve accepted {bad}")
    try:
        catalogue.load(CATALOGUE, "nope")
        check(False, "load accepted an unknown family")
    except catalogue.CatalogueError as e:
        check(
            "disaster, fanet, isl-grid, legacy, leo-walker, manet, partition-merge, sagin, "
            "static-mesh, vanet" in str(e),
            f"the error lists the families: {e}",
        )


def test_root():
    check(catalogue.root() == os.path.normpath(CATALOGUE), "the checkout's scenarios/ by default")
    saved = os.environ.get(catalogue.ENV)
    try:
        with tempfile.TemporaryDirectory() as tmp:
            os.environ[catalogue.ENV] = tmp
            check(catalogue.root() == os.path.normpath(tmp), "$NS3_TOOL_SCENARIOS")
            check(catalogue.root(CATALOGUE) == os.path.normpath(CATALOGUE), "--catalogue wins")
        try:
            catalogue.root(os.path.join(REPO, "no-such-dir"))
            check(False, "root accepted a missing directory")
        except catalogue.CatalogueError as e:
            check("--catalogue" in str(e), f"the error says how to fix it: {e}")
    finally:
        if saved is None:
            os.environ.pop(catalogue.ENV, None)
        else:
            os.environ[catalogue.ENV] = saved


def test_discrete_cells_are_sweeps():
    seen = set()
    for family in ("manet", "legacy"):
        for name, (klass, flags) in sweep.family_cells(family, CATALOGUE)[0].items():
            check(name in sweep.DISCRETE, f"{family} cell {name} is not a sweep DISCRETE cell")
            check(
                sweep.DISCRETE[name] == (klass, flags),
                f"{name}: {sweep.DISCRETE[name]} != {(klass, flags)}",
            )
            seen.add(name)
    missing = sorted(set(sweep.DISCRETE) - seen)
    check(not missing, f"DISCRETE cells not in the catalogue: {missing}")


# Floors this catalogue set itself, for a family AntHocNet never had (#478) or
# gated without a PDR floor of this kind (partition-merge, satellite, #415).
OWN_FLOORS = {
    "wsn_single_hop_pdr_min",
    "partition_merge_arm_pdr_min",
    "isl_single_link_pdr_min",
    "leo_frozen_shell_pdr_min",
    "sagin_frozen_shell_pdr_min",
}


def test_floors_are_anthocnets():
    yml = scenario_check.load_anchors(os.path.join(FIXTURES, "anchors.yml"))
    for family in catalogue.families(CATALOGUE):
        path = os.path.join(CATALOGUE, family, "anchors.toml")
        floors = scenario_check.load_anchors(path)
        check(floors == catalogue.anchor_floors(path), "load_anchors reads the toml's floors")
        for key, value in floors.items():
            if key in OWN_FLOORS:
                check(key not in yml, f"{family}: {key} is AntHocNet's, not this catalogue's")
                continue
            check(yml.get(key) == value, f"{family}: {key} = {value}, AntHocNet's {yml.get(key)}")
    with tempfile.TemporaryDirectory() as tmp:
        bad = os.path.join(tmp, "anchors.toml")
        with open(bad, "w") as fh:
            fh.write('schema = 1\n[anchors.a]\nfloors = { x_pdr_min = "high" }\n')
        try:
            catalogue.anchor_floors(bad)
            check(False, "a non-numeric floor was accepted")
        except catalogue.CatalogueError:
            pass


def preflight_args(knobs):
    out = []
    for k, v in knobs.items():
        out += [f"--{k}", str(v)]
    return out


def test_preflight_family():
    sc = os.path.join(TOOL, "scenario_check.py")
    for family in catalogue.families(CATALOGUE):
        for cell in catalogue.cells(catalogue.load(CATALOGUE, family)):
            knobs = catalogue.preflight_knobs(CATALOGUE, family, cell)
            by_hand = run(sc, "preflight", *preflight_args(knobs))
            by_family = run(sc, "preflight", "--family", family, "--cell", cell)
            check(by_family == by_hand, f"{family}/{cell}: --family differs from its knobs")
    # The first cell is the default, and an explicit knob still wins.
    check(
        run(sc, "preflight", "--family", "fanet")
        == run(sc, "preflight", "--family", "fanet", "--cell", "fanet-main"),
        "--family without --cell is the family's first cell",
    )
    rc, out, _err = run(sc, "preflight", "--family", "fanet", "--pause", "5")
    check(rc == 1 and "FAIL: --pause=5.0s with --mobility=gaussmarkov" in out, out)
    rc, out, _err = run(sc, "preflight", "--family", "nope")
    check(rc == 1 and "no family 'nope'" in _err, _err)
    rc, _out, err = run(sc, "preflight", "--family", "fanet", "--cell", "nope")
    check(rc == 1 and "no preflight cell 'nope'" in err, err)
    rc, _out, err = run(sc, "preflight", "--cell", "fanet-main")
    check(rc == 2 and "--cell needs --family" in err, err)
    # Without --family, preflight's own defaults are untouched.
    rc, out, _err = run(sc, "preflight")
    check(rc == 0 and out.startswith("field 1500x300 m, 50 nodes, range 300 m"), out)


def test_program():
    """sim-tools#415: a family's program, and its preflight rules."""
    presets = {f: catalogue.load(CATALOGUE, f)["preset"] for f in catalogue.families(CATALOGUE)}
    got = {f: catalogue.program(p) for f, p in presets.items()}
    want = {"isl-grid": "isl-grid", "leo-walker": "leo-walker", "sagin": "leo-walker"}
    check(got == {f: want.get(f, "routing-compare") for f in presets}, f"programs: {got}")
    try:
        catalogue.program({"program": "warp"})
        check(False, "an unknown program was accepted")
    except catalogue.CatalogueError as e:
        check("not one of routing-compare, isl-grid, leo-walker" in str(e), str(e))


def test_preflight_leo():
    """--harness leo-walker: what a clean cell prints, and each rule alone."""
    sc = os.path.join(TOOL, "scenario_check.py")
    base = ("--harness", "leo-walker", "--planes", "16", "--sats", "16", "--altitude", "1150")
    rc, out, _err = run(sc, "preflight", *base)
    check(rc == 0 and out.endswith("verdict: OK (0 fail, 0 warn)\n"), out)
    # leo-walker prints chordKm=1969.922 for Starlink's shell.
    starlink = ("--planes", "72", "--sats", "22", "--phasing", "39", "--altitude", "550")
    _rc, out, _err = run(sc, "preflight", *base[:2], *starlink)
    check("in-plane ISL 1970 km (6.57 ms)" in out and "20 tick(s)" in out, out)
    for argv, level, msg in (
        (("--planes", "1"), "FAIL", "need >= 2 planes"),
        (("--phasing", "16"), "FAIL", "--phasing=16 must be in [0, 15]"),
        (("--altitude", "0"), "FAIL", "must be above 0 km"),
        (("--sats", "4"), "FAIL", "passes through the Earth"),
        (("--planes", "3", "--sats", "9"), "WARN", "satellites in view on average"),
        (("--flows", "5"), "WARN", "4 city pairs"),
        (("--flows", "0"), "FAIL", "not a single data flow"),
        (("--time", "6"), "FAIL", "ends before every flow"),
        (("--clock", "0"), "FAIL", "--clock=0 must be above 0"),
        (("--clock", "1000", "--clockOffset", "1000"), "WARN", "no handover clock tick"),
        (("--clockOffset", "-1", "--time", "14.5"), "WARN", "no handover clock tick"),
        (("--massFailAt", "299"), "FAIL", "not inside the traffic"),
        (("--massFailAt", "0"), "FAIL", "schedules no mass failure"),
        (("--massFailAt", "150", "--massFailFrac", "0"), "FAIL", "fails no satellite"),
        (("--massFailAt", "150", "--massFailFrac", "0.001"), "WARN", "less than one satellite"),
        (("--planes", "2000", "--sats", "1000"), "FAIL", "only 1638344 have ISL addresses"),
        (("--planes", "3", "--sats", "546115"), "FAIL", "only 1638344 have ISL addresses"),
        (("--islDown", "1"), "FAIL", "fraction of the time"),
        (("--sagin", "1", "--haps", "0"), "FAIL", "--sagin needs --haps >= 1"),
        (("--sagin", "1", "--haps", "10"), "FAIL", "60 access segments"),
        (("--sagin", "1", "--hapsAltitude", "1"), "FAIL", "beyond the limb"),
    ):
        rc, out, _err = run(sc, "preflight", *base, *argv)
        found = [ln for ln in out.splitlines() if ln.startswith(f"{level}: ") and msg in ln]
        check(len(found) == 1 and rc == (level == "FAIL"), f"{argv}: {rc} {out}")
    # exactly the satellites that have addresses: no FAIL about them
    rc, out, _err = run(sc, "preflight", *base, "--planes", "2", "--sats", "819172")
    check(rc == 0 and "have ISL addresses" not in out, f"{rc} {out}")


def test_results_toml_anchors():
    sc = os.path.join(TOOL, "scenario_check.py")
    cell = os.path.join(FIXTURES, "cells", "fanet-main-6arm.txt")
    yml = os.path.join(FIXTURES, "anchors.yml")
    toml = os.path.join(CATALOGUE, "fanet", "anchors.toml")
    for anchor in ("fanet-single-hop-3d", "fanet-vertical-3d"):
        want = run(sc, "results", cell, "--anchors", yml, "--anchor", anchor)
        got = run(sc, "results", cell, "--anchors", toml, "--anchor", anchor)
        check(got == want, f"{anchor}: the toml's verdict differs from the yml's")
    rc, _out, err = run(
        sc, "results", cell, "--anchors", toml, "--anchor", "broch-low-mobility-aodv"
    )
    check(rc == 1 and "it offers: fanet-single-hop-3d, fanet-vertical-3d" in err, err)


def test_results_oracle_hops():
    """An anchor's <stem>_oracle_hops_min/_max are enforced on the oracle
    arm's rows (fanet-main-6arm: oracle hopsMean 2.4), never ignored."""
    sc = os.path.join(TOOL, "scenario_check.py")
    cell = os.path.join(FIXTURES, "cells", "fanet-main-6arm.txt")
    no_oracle = os.path.join(FIXTURES, "cells", "paper-mobile-jitter-cap1s.txt")
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "anchors.toml")
        with open(path, "w") as fh:
            fh.write(
                "schema = 1\n"
                "[anchors.a]\nfloors = { a_pdr_min = 0.0, a_oracle_hops_min = 1.2 }\n"
                "[anchors.b]\nfloors = { b_pdr_min = 0.0, b_oracle_hops_min = 3.0 }\n"
                "[anchors.c]\nfloors = { c_pdr_min = 0.0, c_oracle_hops_max = 1.0 }\n"
                "[anchors.d]\nfloors = { d_pdr_min = 0.0 }\n"
            )
        _rc, out, _err = run(sc, "results", cell, "--anchors", path, "--anchor", "a")
        check("oracle hops floor 1.2 met (hopsMean 2.4)" in out, out)
        rc, out, _err = run(sc, "results", cell, "--anchors", path, "--anchor", "b")
        check(rc == 1 and "oracle hops floor 3.0 violated (hopsMean 2.4)" in out, out)
        rc, out, _err = run(sc, "results", cell, "--anchors", path, "--anchor", "c")
        check(rc == 1 and "oracle hops ceiling 1.0 violated (hopsMean 2.4)" in out, out)
        _rc, out, _err = run(sc, "results", cell, "--anchors", path, "--anchor", "d")
        check("oracle hops" not in out, f"a PDR-only anchor judged hops: {out}")
        _rc, out, _err = run(sc, "results", no_oracle, "--anchors", path, "--anchor", "a")
        check("WARN: anchor 'a' declares oracle hop bound(s) (a_oracle_hops_min)" in out, out)


def dry_run(argv):
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        sweep.main(["/opt/ns-3", "--dry-run", *argv])
    return err.getvalue()


def test_sweep_family():
    for cell in ("paper-base", "large-scale"):
        check(
            dry_run(["--family", "manet", "--only", cell, "--catalogue", CATALOGUE])
            == dry_run(["--only", cell]),
            f"sweep --family manet --only {cell} differs from --only {cell}",
        )
    out = dry_run(["--family", "fanet", "--runs", "20", "--catalogue", CATALOGUE])
    want = [
        '[dry-run] cd "/opt/ns-3" && ./ns3 run "routing-compare --csv --scenario=fanet '
        '--runs=20 --protocols=aodv,olsr,dsdv"',
        '[dry-run] cd "/opt/ns-3" && ./ns3 run "routing-compare --csv --scenario=fanet '
        '--range=250 --runs=20 --protocols=aodv,olsr,dsdv"',
    ]
    check(out.splitlines() == want, f"sweep --family fanet: {out}")
    # sim-tools#415: a satellite family's lines name its program; the sweep
    # does not run them (its columns are routing-compare's).
    out = dry_run(["--family", "leo-walker", "--only", "leo-walker16", "--catalogue", CATALOGUE])
    check('./ns3 run "leo-walker --csv --planes=16 --sats=16 ' in out, out)
    # Its arms and options are ones the program takes.
    check("--protocols=aodv,olsr --" in out.replace('"', " --"), out)
    leo = ["--family", "leo-walker", "--catalogue", CATALOGUE]
    check("--firstRun=11 " in dry_run([*leo, "--run-first", "11"]), "leo-walker has --firstRun")
    grid = ["--family", "isl-grid", "--catalogue", CATALOGUE]
    check("--protocols=aodv " in dry_run([*grid, "--protocols", "aodv"]).replace('"', " "), "arms")
    for argv, option in (
        ([*grid, "--run-first", "11"], "isl-grid, which has no --run-first"),
        ([*grid, "--propagation", "range"], "isl-grid, which has no --propagation"),
        ([*leo, "--propagation", "range"], "leo-walker, which has no --propagation"),
    ):
        try:
            dry_run(argv)
            check(False, f"sweep accepted {argv}")
        except SystemExit as e:
            check(option in str(e), f"{argv}: {e}")
    try:
        sweep.main(["/opt/ns-3", "--family", "isl-grid", "--catalogue", CATALOGUE])
        check(False, "sweep ran a satellite family")
    except SystemExit as e:
        check("runs on isl-grid" in str(e) and "--dry-run" in str(e), str(e))
    for argv, msg in (
        (["--family", "vanet", "--only", "paper-base"], "is not one of: all, discrete, vanet-main"),
        (["--family", "vanet", "--point", "1"], "--family runs no sweep"),
        (["--catalogue", CATALOGUE], "--catalogue needs --family"),
        (["--family", "nope", "--catalogue", CATALOGUE], "no family 'nope'"),
    ):
        try:
            dry_run(argv)
            check(False, f"sweep accepted {argv}")
        except SystemExit as e:
            check(msg in str(e), f"{argv}: {e}")


for t in (
    test_resolve,
    test_root,
    test_discrete_cells_are_sweeps,
    test_floors_are_anthocnets,
    test_program,
    test_preflight_family,
    test_preflight_leo,
    test_results_toml_anchors,
    test_results_oracle_hops,
    test_sweep_family,
):
    t()
print("test_catalogue: ok")
