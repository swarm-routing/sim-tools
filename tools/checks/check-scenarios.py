#!/usr/bin/env python3
# Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
# SPDX-License-Identifier: MIT OR GPL-2.0-only
"""The network-family catalogue (scenarios/, ns3-tools#55) is complete and
agrees with the tools that read it.

For every family, scenarios/<family>/{preset,preflight,anchors}.toml:

- each file parses at schema 1 and names its family;
- every preset value (and every fixed setting) has a value, a kind
  (sourced | chosen | assumption | harness) and a source;
- the family's program is a harness program, and every cell's preflight
  names its rules (`harness`);
- every cell resolves on the preset, and cell names are unique across the
  catalogue (ns3-tool sweep --family runs them by name);
- preflight.toml has exactly the preset's cells; every knob is an
  ns3-scenario-check preflight option, and every knob that a preset value
  maps to equals the value the cell resolves to (a knob left out must have
  that value as scenario_check's default);
- every cell's preflight gives its recorded verdict line;
- every anchor has a kind (literature | analytic | regression), flags that
  resolve on the preset of the scenario they name (another family's when it
  is not this one's), the arms it judges, what it expects, a source (a
  literature anchor cites an https:// link: its DOI, or its publisher's page)
  and numeric floors, whose keys are unique across the catalogue;
- every fixture the preset lists exists;
- the family's page exists, names its catalogue directory, every cell and
  every anchor, and scenarios/README.md links it.

    check-scenarios.py [--catalogue DIR]        the checks above
    check-scenarios.py --commands               each cell's program and arguments
    check-scenarios.py --configs DIR            DIR/<cell>.txt (the output of --commands'
                                                line) prints the ##CONFIG## the preset
                                                resolves to (isl-grid, which has none:
                                                its +Grid line)

Prints one line per finding and a summary; exits 1 on any finding.
"""

from __future__ import annotations

import argparse
import importlib.util
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
TOOL = REPO / "python" / "ns3_tool"


def _load(name):
    spec = importlib.util.spec_from_file_location(f"check_scenarios_{name}", TOOL / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


catalogue = _load("catalogue")
scenario_check = _load("scenario_check")

# The ##CONFIG## fields a resolved preset is compared on, with the value the
# harness leaves out of the line (#480/#482: areaZ and speedMin only when not
# the default). time, runs and firstRun are what the evidence run overrides.
CONFIG_KEYS = {
    "nNodes": None,
    "areaX": None,
    "areaY": None,
    "areaZ": 0,
    "speed": None,
    "speedMin": 1,
    "pause": None,
    "range": None,
    "propagation": None,
    "mobility": None,
    "blocksX": None,
    "blocksY": None,
    "streetWidth": None,
    "transport": None,
    "flows": None,
    "cbrBps": None,
    "rateManager": None,
    "standard": "80211b",
    "buildings": None,
    "traceFile": None,
    "flowsFile": None,
    # #453: the battery, on the line only with --energySource.
    "energySource": None,
    "energyJ": None,
    "voltageV": None,
    "txCurrentA": None,
    "rxCurrentA": None,
    "idleCurrentA": None,
}
# leo-walker's (sim-tools#415): all on its ##CONFIG## line, the air layer's only
# with --sagin.
LEO_CONFIG_KEYS = {
    **dict.fromkeys(("planes", "sats", "phasing", "altitude", "inclination", "flows", "cbrBps")),
    **dict.fromkeys(("minElevation", "clock", "clockOffset", "islDown", "islMeanDown")),
    **dict.fromkeys(("massFailAt", "massFailFrac", "delayUpdate", "oracleInterval")),
    **{"pairs": "default", "sagin": 0},
    **dict.fromkeys(("haps", "hapsAltitude", "hapsRing")),
}
# isl-grid prints no ##CONFIG## of its own; its summary line names the grid. The
# number of links also shows what --removeLinks took out.
ISL_GRID = re.compile(
    r"^\+Grid (?P<torus>torus|\w+) (?P<rows>\d+)x(?P<cols>\d+) = \d+ satellites, (?P<links>\d+) ISLs "
    r".*@ (?P<islDelayMs>[\d.]+) ms (?P<islRate>\S+), (?P<flows>\d+) flows"
)
# The evidence run: one short seed of one arm every build has, enough to print
# the line.
EVIDENCE_ARM = {"routing-compare": "dsdv", "isl-grid": "aodv", "leo-walker": "geo-greedy"}


def evidence_time(values):
    """The evidence run's --time: 1 s, or 2 s past the last flow start of a
    --flowsFile (the harness refuses a flow that starts after --time, and
    stops every flow 1 s before it). isl-grid's flows start within 11 s, and
    its scripted break and corridor load must fall inside the run."""
    if "islDelayMs" in values:
        load = values["corridorLoadAt"] if values["corridorLoad"] else 0
        return int(max(11, values["breakAt"], load)) + 2
    path = values.get("flowsFile")
    if not path:
        return 1
    starts = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        fields = line.split("#", 1)[0].split()
        if len(fields) == 5:
            starts.append(float(fields[2]))
    return int(max(starts, default=0)) + 2


def same(a, b):
    """A catalogue value and a knob or ##CONFIG## field: numbers by value."""
    try:
        return float(a) == float(b)
    except (TypeError, ValueError):
        return str(a) == str(b)


def flag_args(flags):
    return " ".join(f"--{k}={v}" for k, v in flags.items())


class Checker:
    def __init__(self, base):
        self.base = Path(base)
        self.findings = []
        self.counts = {"families": 0, "cells": 0, "anchors": 0}
        _ap, pre = scenario_check.build_parser()
        self.preflight_defaults = vars(pre.parse_args([]))

    def bad(self, where, msg):
        self.findings.append(f"{where}: {msg}")

    def sourced(self, where, entry, kinds):
        if not isinstance(entry, dict):
            self.bad(where, "not a table")
            return False
        if "value" not in entry and kinds is catalogue.VALUE_KINDS:
            self.bad(where, "no value")
        if entry.get("kind") not in kinds:
            self.bad(where, f"kind {entry.get('kind')!r} is not one of {', '.join(kinds)}")
        if not str(entry.get("source", "")).strip():
            self.bad(where, "no source")
        return True

    def run(self):
        try:
            names = catalogue.families(self.base)
        except OSError as e:
            self.bad(self.base, e.strerror)
            return self.findings
        if not names:
            self.bad(self.base, "no family (no <family>/preset.toml)")
        seen_cells, seen_floors = {}, {}
        # An anchor's flags resolve on the preset of the scenario they name
        # ("" when none), which may be another family's (the first one wins).
        self.presets = {}
        for family in names:
            try:
                preset = catalogue.load(self.base, family)["preset"]
            except catalogue.CatalogueError:
                continue
            key = (preset.get("program", "routing-compare"), preset.get("scenario"))
            self.presets.setdefault(key, preset)
        for family in names:
            self.family(family, seen_cells, seen_floors)
        return self.findings

    def family(self, family, seen_cells, seen_floors):
        where = f"scenarios/{family}"
        try:
            fam = catalogue.load(self.base, family)
        except catalogue.CatalogueError as e:
            self.bad(where, str(e))
            return
        self.counts["families"] += 1
        for stem, data in fam.items():
            if data.get("family") != family:
                self.bad(f"{where}/{stem}.toml", f"family = {data.get('family')!r}")
        preset = fam["preset"]
        try:
            catalogue.program(preset)
        except catalogue.CatalogueError as e:
            self.bad(f"{where}/preset.toml", str(e))
            return
        # scenario = "" is the harness without a preset (its built-in defaults);
        # a whitespace-only name is neither a preset nor "".
        scenario = preset.get("scenario")
        if not isinstance(scenario, str) or (scenario and not scenario.strip()):
            self.bad(f"{where}/preset.toml", 'no scenario (a string; "" for no preset)')
        for key in ("title", "page"):
            if not str(preset.get(key, "")).strip():
                self.bad(f"{where}/preset.toml", f"no {key}")
        values = preset.get("values", {})
        if not values:
            self.bad(f"{where}/preset.toml", "no [values]")
        for table in ("values", "fixed"):
            for k, entry in preset.get(table, {}).items():
                self.sourced(f"{where}/preset.toml {table}.{k}", entry, catalogue.VALUE_KINDS)
        for fixture in preset.get("fixtures", []):
            if not (self.base / family / fixture).is_file():
                self.bad(f"{where}/preset.toml", f"fixture {fixture} does not exist")
        cells = catalogue.cells(fam)
        if not cells:
            self.bad(f"{where}/preset.toml", "no [cells]")
        resolved = {}
        for name, cell in cells.items():
            cw = f"{where}/preset.toml cells.{name}"
            self.counts["cells"] += 1
            if name in seen_cells:
                self.bad(cw, f"cell name also in scenarios/{seen_cells[name]}")
            seen_cells[name] = family
            if not str(cell.get("class", "")).strip():
                self.bad(cw, "no class")
            try:
                resolved[name] = catalogue.resolve(preset, cell.get("flags", {}))
            except (catalogue.CatalogueError, KeyError) as e:
                self.bad(cw, str(e))
        self.preflight(family, fam, resolved)
        anchors = self.anchors(family, fam, seen_floors)
        self.page(family, preset, list(cells), anchors)

    def preflight(self, family, fam, resolved):
        where = f"scenarios/{family}/preflight.toml"
        rows = fam["preflight"].get("cells", {})
        if set(rows) != set(catalogue.cells(fam)):
            self.bad(
                where,
                f"cells {sorted(rows)} are not the preset's {sorted(catalogue.cells(fam))}",
            )
        for name, row in rows.items():
            cw = f"{where} cells.{name}"
            knobs = row.get("knobs", {})
            for key in ("verdict", "why"):
                if not str(row.get(key, "")).strip():
                    self.bad(cw, f"no {key}")
            unknown = sorted(set(knobs) - set(self.preflight_defaults))
            if unknown:
                self.bad(cw, f"unknown preflight knob(s): {', '.join(unknown)}")
            harness = catalogue.PROGRAMS[catalogue.program(fam["preset"])]
            if knobs.get("harness", "compare") != harness:
                self.bad(cw, f"harness must be {harness!r}, the rules of the family's program")
            values = resolved.get(name)
            if values is None:
                continue
            for knob, flag in catalogue.PREFLIGHT_FROM_PRESET.items():
                if flag not in values:
                    continue
                got = knobs.get(knob, self.preflight_defaults.get(knob))
                if got is None:
                    self.bad(cw, f"{knob} must be given (the preset resolves it to {values[flag]})")
                elif not same(got, values[flag]):
                    how = "" if knob in knobs else " (scenario_check's default)"
                    self.bad(
                        cw, f"{knob} = {got}{how}, but the cell resolves {flag} = {values[flag]}"
                    )
            self.verdict(family, name, row.get("verdict"), cw)

    def verdict(self, family, cell, want, where):
        cmd = [sys.executable, "-I", str(TOOL / "scenario_check.py"), "preflight"]
        cmd += ["--family", family, "--cell", cell, "--catalogue", str(self.base)]
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        lines = proc.stdout.strip().splitlines() or proc.stderr.strip().splitlines() or [""]
        got = lines[-1].removeprefix("verdict: ")
        if got != want:
            self.bad(where, f"preflight gives {got!r}, the catalogue records {want!r}")

    def anchors(self, family, fam, seen_floors):
        where = f"scenarios/{family}/anchors.toml"
        table = fam["anchors"].get("anchors", {})
        if not table:
            self.bad(where, "no [anchors]")
        for name, anchor in table.items():
            aw = f"{where} anchors.{name}"
            self.counts["anchors"] += 1
            if not self.sourced(aw, anchor, catalogue.ANCHOR_KINDS):
                continue
            if anchor.get("kind") == "literature" and "https://" not in anchor.get("source", ""):
                self.bad(aw, "a literature anchor cites its paper by an https:// link")
            if not str(anchor.get("expected", "")).strip():
                self.bad(aw, "no expected")
            arms = anchor.get("arms")
            if not arms or not all(isinstance(a, str) and a for a in arms):
                self.bad(aw, "arms: the arms it judges, a list of names")
            scenario = anchor.get("flags", {}).get("scenario", "")
            preset = fam["preset"]
            if preset.get("scenario") != scenario:
                preset = self.presets.get((catalogue.program(preset), scenario))
            if preset is None:
                self.bad(aw, f"flags: no family's preset has scenario = {scenario!r}")
            else:
                try:
                    catalogue.resolve(preset, anchor.get("flags", {}))
                except catalogue.CatalogueError as e:
                    self.bad(aw, f"flags: {e}")
            floors = anchor.get("floors", {})
            if not floors:
                self.bad(aw, "no floors")
            # Every floor is one `results --anchor` enforces: one <stem>_pdr_min
            # and, beside it, <stem>_oracle_hops_min / _max (none ignored).
            pdr = [k for k in floors if k.endswith(scenario_check.ANCHOR_SUFFIX)]
            if len(pdr) != 1:
                self.bad(aw, f"floors: exactly one *{scenario_check.ANCHOR_SUFFIX} key, got {pdr}")
            else:
                stem = pdr[0][: -len(scenario_check.ANCHOR_SUFFIX)]
                hops = {stem + s for s in scenario_check.ORACLE_HOPS_SUFFIXES}
                for key in sorted(set(floors) - {pdr[0]} - hops):
                    self.bad(aw, f"floors.{key}: results --anchor does not enforce it")
            for key, value in floors.items():
                if isinstance(value, bool) or not isinstance(value, (int, float)):
                    self.bad(aw, f"floors.{key} is not a number")
                if key in seen_floors:
                    self.bad(aw, f"floor {key} also in {seen_floors[key]}")
                seen_floors[key] = aw
        return list(table)

    def page(self, family, preset, cells, anchors):
        page = REPO / str(preset.get("page", ""))
        where = f"scenarios/{family}/preset.toml page"
        if not preset.get("page") or not page.is_file():
            self.bad(where, f"{preset.get('page')!r} does not exist")
            return
        text = page.read_text(encoding="utf-8")
        for name in [f"scenarios/{family}/", *cells, *anchors]:
            if name not in text:
                self.bad(str(preset["page"]), f"does not name {name}")
        index = self.base / "README.md"
        link = f"../{preset['page']}"
        if not index.is_file() or link not in index.read_text(encoding="utf-8"):
            self.bad("scenarios/README.md", f"does not link {link}")


def all_cells(base):
    """(program, cell, resolved values, the program's arguments) of every cell."""
    for family in catalogue.families(base):
        fam = catalogue.load(base, family)
        for name, cell in catalogue.cells(fam).items():
            values = catalogue.resolve(fam["preset"], cell["flags"])
            # A fixture runs from wherever routing-compare does: absolute paths.
            values = catalogue.with_fixtures(base, family, values)
            flags = catalogue.with_fixtures(base, family, cell["flags"])
            yield catalogue.program(fam["preset"]), name, values, flag_args(flags)


def config_line(program, text):
    """({field: value} of the line that names the cell's configuration, the keys
    to compare on it); (None, None) when TEXT has no such line."""
    if program == "isl-grid":
        for ln in text.splitlines():
            m = ISL_GRID.match(ln)
            if m:
                fields = m.groupdict()
                fields["torus"] = "true" if fields["torus"] == "torus" else "false"
                return fields, dict.fromkeys(set(fields) - {"links"})
        return None, None
    start, keys = "##CONFIG## scenario=", CONFIG_KEYS
    if program == "leo-walker":
        start, keys = "##CONFIG## harness=leo-walker ", LEO_CONFIG_KEYS
    for ln in text.splitlines():
        if ln.startswith(start):
            return dict(t.split("=", 1) for t in ln.split()[1:] if "=" in t), keys
    return None, None


def isl_links(values):
    """The ISLs of an isl-grid cell: the +Grid's, less the removed ones."""
    rows, cols = values["rows"], values["cols"]
    links = scenario_check.sat_grid_links(rows, cols, values["torus"] == "true")
    removed = [q for q in str(values["removeLinks"]).split(";") if q]
    return len(links) - len(removed)


def check_configs(base, configs):
    """Each cell's ##CONFIG## line in CONFIGS/<cell>.txt against its resolved values."""
    findings = []
    for program, name, values, _args in all_cells(base):
        path = Path(configs) / f"{name}.txt"
        text = path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""
        fields, keys = config_line(program, text)
        if fields is None:
            findings.append(f"{path}: no line with {program}'s configuration")
            continue
        if program == "isl-grid" and int(fields["links"]) != isl_links(values):
            findings.append(
                f"{path}: {fields['links']} ISLs, the catalogue's grid has {isl_links(values)}"
            )
        for key, omitted in keys.items():
            if key not in values:
                continue
            got = fields.get(key, omitted)
            if got is None:
                findings.append(f"{path}: ##CONFIG## has no {key}")
            elif not same(got, values[key]):
                findings.append(f"{path}: ##CONFIG## {key}={got}, the catalogue says {values[key]}")
    return findings


def main(argv=None):
    ap = argparse.ArgumentParser(prog="check-scenarios.py", description=__doc__.split("\n")[0])
    ap.add_argument("--catalogue", default=str(REPO / "scenarios"))
    ap.add_argument("--commands", action="store_true", help="print each cell's harness arguments")
    ap.add_argument("--configs", metavar="DIR", help="check routing-compare's ##CONFIG## lines")
    args = ap.parse_args(argv)
    if args.commands:
        for program, name, values, flags in all_cells(args.catalogue):
            tail = f"--time={evidence_time(values)} --runs=1 --protocols={EVIDENCE_ARM[program]}"
            print(f"{name}\t{flags} {tail}\t{program}")
        return 0
    if args.configs:
        findings = check_configs(args.catalogue, args.configs)
        summary = f"check-scenarios: ##CONFIG## of {len(list(all_cells(args.catalogue)))} cells"
    else:
        checker = Checker(args.catalogue)
        findings = checker.run()
        c = checker.counts
        summary = (
            f"check-scenarios: {c['families']} families, {c['cells']} cells, {c['anchors']} anchors"
        )
    for f in findings:
        print(f)
    print(f"{summary}: {len(findings)} finding(s)" if findings else f"{summary}: ok")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
