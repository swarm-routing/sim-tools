#!/usr/bin/env python3
# Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
# SPDX-License-Identifier: MIT OR GPL-2.0-only
"""Self-test for change_plan.py (#81), offline: AntHocNet's test_campaign.py,
ported, plus the pins.

GitHub is replaced by a fake `gh` that records dispatches, names each new run
by its run-name and reports a configurable number of active runs. dispatch
passes source_sha and the image to the reusable cell; collect rejects a cell
whose ##PROV## commit or image digest is not its arm's pin and lists it for
re-dispatch. Verdicts are checked byte for byte against AntHocNet's script's
output on the fixture cells (recorded below); NS3_TOOL_ANTHOCNET=<checkout of
AntHocNet> also runs AntHocNet's tools/bench/campaign.py verdicts on every
committed plan against its results/cells/ and compares (needs PyYAML).

Run: python3 test_change_plan.py   (no pytest dependency; exits non-zero on the
                                    first failure)
"""

import argparse
import base64
import contextlib
import datetime
import glob
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.join(HERE, "..", "ns3_tool")
CELLS = os.path.join(HERE, "fixtures", "cells")


def _load(name):
    path = os.path.join(PKG, name + ".py")
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, PKG)
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path.pop(0)
    return module


cp = _load("change_plan")
sys.path.insert(0, PKG)  # change_plan imports campaign.py (cell_key) when it needs it
cp.campaign_module().SHARED = []  # neither the committed shared store
cp.campaign_module().CACHE = tempfile.mkdtemp(prefix="ns3-change-plan-cache-")  # nor ~/.cache
os.environ.pop("NS3_CAMPAIGN_PERF", None)  # nor the developer's own store
cp.campaign_module().run_seconds = lambda _rid, _repo=None: None  # no request for a made-up run
cp.POLL = 0
cp.time.sleep = lambda _s: None
# The registry, for `plan`'s ns-3 column (#89): image -> ns-3 release, offline.
REGISTRY = {}


def fake_registry(image):
    if image not in REGISTRY:
        raise OSError(f"no such image {image}")
    return {"Labels": {cp.NS3_LABEL: f"ghcr.io/swarm-routing/ns3-dev:{REGISTRY[image]}-optimized"}}


cp.registry_config = fake_registry

CASES = []


def case(name):
    def deco(fn):
        CASES.append((name, fn))
        return fn

    return deco


def expect(cond, name, detail):
    if not cond:
        print(f"FAIL {name}: {detail}")
        sys.exit(1)


SHA = "a" * 40
SHA2 = "e" * 40
IMAGE = "ghcr.io/swarm-routing/anthocnet-ns3-campaign@sha256:" + "b" * 64
IMAGE2 = "ghcr.io/swarm-routing/anthocnet-ns3-campaign@sha256:" + "f" * 64

PLAN = {
    "generation": "vtest", "ref": "main", "cap": 2, "control": "control",
    "repo": "swarm-routing/AntHocNet", "source_sha": SHA, "image": IMAGE,
    "arms": {"control": "", "quiet": "--Quiet=true"},
    "cells": {
        "grid": {"workflow": "paper-benchmark.yml",
                 "inputs": {"scenario": "paper", "runs": 20}},
        "sat": {"workflow": "satellite-benchmark.yml",
                "inputs": {"harness": "isl-grid", "extraArgs": "--breakAt=450"},
                "armArgs": {"quiet": "--Range=5000"}},
        "vanet": {"workflow": "paper-benchmark.yml",
                  "inputs": {"scenario": "vanet", "runs": 4}, "blocks": [1, 5]},
    },
    "jobs": [
        {"arms": ["control"], "cells": "*", "inputs": {"protocols": "anthocnet,aodv"}},
        {"arms": ["quiet"], "cells": ["sat", "vanet"]},
    ],
}  # fmt: skip


def plan_of(d, **over):
    """PLAN written as JSON and loaded (defaults, pins checks), with overrides."""
    path = os.path.join(d, "plan.json")
    with open(path, "w") as f:
        json.dump(dict(PLAN, **over), f)
    return cp.load_plan(path)


CALLER = "jobs:\n  cell:\n    with:\n      image: ${{ inputs.image }}\n"


class FakeGh:
    """Stands in for change_plan.gh: the endpoints the tool calls.

    A dispatched run with a `key` succeeds at once and uploads
    benchmark-cell-<key>: a results.txt as the reusable cell writes it."""

    answers_id = True  # GitHub's answer to return_run_details (#619)
    lags = False  # its run list shows no dispatched run

    def __init__(self, active=0, caller=CALLER, modules=""):
        self.active = active
        self.caller, self.modules = caller, modules
        self.dispatched = []  # (url, body)
        self.runs = []  # {"id", "display_title"}
        self.next_id = 100
        self.cells = {}  # run id -> (artifact name, results.txt)
        self.heads = {"main": "a" * 40}  # branch -> the commit it names now
        self.tags = {}  # tag -> commit (git refs created through the API)
        self.annotated = {}  # tag -> (tag object sha, commit): an annotated tag
        self.locks = {}  # (repo, ref) -> swarm-core.lock
        self.callers = {}  # ref -> caller text, when it differs from self.caller

    def __call__(self, *args, stdin=None, binary=False):
        url = args[0] if args[0] != "-X" else args[2]
        if "/contents/.github/workflows/" in url:
            text = self.callers.get(url.split("?ref=")[1], self.caller)
            return base64.encodebytes(text.encode()).decode()
        if "/contents/swarm-core.lock?ref=" in url:
            repo, ref = url.removeprefix("repos/").split("/contents/swarm-core.lock?ref=")
            if (repo, ref) not in self.locks:
                raise RuntimeError(f"gh api {url}: HTTP 404: Not Found")
            return base64.encodebytes(self.locks[repo, ref].encode()).decode()
        if "/commits/" in url:
            return self.heads[url.split("/commits/")[1]] + "\n"
        if "/git/ref/tags/" in url:
            tag = url.split("/git/ref/tags/")[1]
            if tag in self.annotated:  # (tag object, the commit it targets)
                return json.dumps({"object": {"sha": self.annotated[tag][0], "type": "tag"}})
            if tag not in self.tags:
                raise RuntimeError(f"gh api {url}: HTTP 404: Not Found")
            return json.dumps({"object": {"sha": self.tags[tag], "type": "commit"}})
        if "/git/tags/" in url:
            obj = url.split("/git/tags/")[1]
            commit = next(c for o, c in self.annotated.values() if o == obj)
            return json.dumps({"object": {"sha": commit, "type": "commit"}})
        if url.endswith("/git/refs"):
            if getattr(self, "refuse_refs", False):
                raise RuntimeError(f"gh api -X: HTTP 403: write access not permitted ({url})")
            fields = dict(x.split("=", 1) for x in args[3:] if "=" in x)
            self.tags[fields["ref"].removeprefix("refs/tags/")] = fields["sha"]
            return ""
        if "/actions/artifacts?name=" in url:
            name = url.split("name=")[1].split("&")[0]
            arts = [{"name": n, "expired": False, "workflow_run": {"id": rid}}
                    for rid, (n, _t) in self.cells.items() if n == name]  # fmt: skip
            return json.dumps({"artifacts": arts})
        if url.endswith("/artifacts") and "/runs/" in url:
            rid = int(url.split("/runs/")[1].split("/")[0])
            arts = [{"id": rid, "name": self.cells[rid][0]}] if rid in self.cells else []
            return json.dumps({"artifacts": arts})
        if url.endswith("/zip"):
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as z:
                z.writestr("results.txt", self.cells[int(url.split("/")[-2])][1])
            return buf.getvalue()
        if "/actions/runs/" in url:
            return json.dumps({"status": "completed", "conclusion": "success"})
        if "status=" in url and "per_page=100" in url:  # active_titled's listing
            status = url.split("status=")[1].split("&")[0]
            return json.dumps(
                {"workflow_runs": [r for r in self.runs if r.get("status") == status]}
            )
        if "status=" in url:
            hit = "status=queued" in url
            return f"{self.active if hit else 0}\n"
        if url.endswith("/dispatches"):
            body = json.loads(stdin)
            self.dispatched.append((url, body))
            self.active += 1
            self.next_id += 1
            self.runs.append({"id": self.next_id, "display_title": body["inputs"]["label"],
                              "event": "workflow_dispatch"})  # fmt: skip
            i = body["inputs"]
            if "key" in i:
                self.cells[self.next_id] = (
                    f"benchmark-cell-{i['key']}",
                    (every_seed(i["args"], "") or "##RUN## 1 anthocnet 90\n")
                    + f"##ARGS## {i['harness']} {i['args']}\n"
                    f"##PROV## commit={i['source_sha']} ref=main run_id={self.next_id} attempt=1 "
                    f"image={i['image']} modules={self.modules} key={i['key']}\n",
                )
            if self.answers_id and body.get("return_run_details") is True:
                return json.dumps({"workflow_run_id": self.next_id, "run_url": "", "html_url": ""})
            return ""
        if "event=workflow_dispatch" in url or "/runs?per_page=" in url:
            return json.dumps({"workflow_runs": [] if self.lags else list(reversed(self.runs))})
        raise AssertionError(f"unexpected gh call {args}")


def ns(**kw):
    base = dict(arm=None, work=None, repo=None, workflow=None, cap=None, wait=False,
                cells=None, require_dependencies=False, brief=False, src=None, redispatch=False, dry_run=False, reuse=True)  # fmt: skip
    base.update(kw)
    return argparse.Namespace(**base)


def dispatch(plan, work, fake, code=False, **kw):
    """Its stderr; with `code`, how it exited is the last line."""
    cp.gh, end = fake, "exit 0"
    with (
        contextlib.redirect_stderr(io.StringIO()) as err,
        contextlib.redirect_stdout(io.StringIO()),
    ):
        try:
            cp.cmd_dispatch(plan, ns(work=work, **kw))
        except SystemExit as e:
            print(e, file=sys.stderr)
            end = f"exit {int(bool(e.code))}"
    return err.getvalue() + (end if code else "")


@case("jobs: labels, seed blocks, input overrides and arm attributes")
def _jobs():
    js = {label: (wf, inp) for label, _c, _a, wf, inp in cp.jobs(PLAN)}
    expect(
        list(js) == ["control/grid", "control/sat", "control/vanet-s1", "control/vanet-s5",
                     "quiet/sat", "quiet/vanet-s1", "quiet/vanet-s5"],
        "jobs-labels", list(js),
    )  # fmt: skip
    expect(
        js["control/grid"][1] == {"scenario": "paper", "runs": "20", "protocols": "anthocnet,aodv"},
        "jobs-override", js["control/grid"],
    )  # fmt: skip
    expect(js["quiet/sat"][1]["extraArgs"] == "--breakAt=450 --Quiet=true --Range=5000",
           "jobs-arm-appended", js["quiet/sat"])  # fmt: skip
    expect("--Range" not in js["control/sat"][1]["extraArgs"], "jobs-armargs-scoped",
           js["control/sat"])  # fmt: skip
    expect(js["quiet/vanet-s5"][1]["extraArgs"] == "--firstRun=5 --Quiet=true",
           "jobs-block", js["quiet/vanet-s5"])  # fmt: skip


@case("step limit (#460): plan's limit lines, the margin, dispatch's refusal")
def _step_limit():
    old = os.environ.get("NS3_CAMPAIGN_PERF")
    with tempfile.TemporaryDirectory() as d:
        store = os.environ["NS3_CAMPAIGN_PERF"] = os.path.join(d, "perf.jsonl")
        try:
            plan = plan_of(d)
            _code, _out, err = plan_out(plan, offline=True)
            expect("limit\tno ##PERF## samples" in err, "limit-no-sample", err)
            # control/grid: paper-benchmark, 20 seeds of anthocnet + aodv, 300 s each.
            harness = cp.legacy_command("paper-benchmark.yml", {}, plan["program"])[0]
            cp.campaign_module().cost.append_samples(store, [
                {"kind": "perf", "id": f"{arm}{seed}", "arm": arm, "program": harness,
                 "profile": "optimized", "scenario": "paper", "nNodes": 50, "time": 300,
                 "seed": seed, "wall_s": 300.0}
                for arm in ("anthocnet", "aodv") for seed in range(3)
            ])  # fmt: skip
            _code, _out, err = plan_out(plan, offline=True)
            expect("limit\tcontrol/grid\t~200.0 min\tok" in err
                   and "limit\tcontrol/sat\tunknown" in err, "limit-ok", err)  # fmt: skip
            # 0.5 of 340 min is 170 min: 20 seeds x 600 s is over, 17 seeds fit.
            over = (
                "OVER 170 min (50% of the 340-min step limit): 20 seed(s) in the block, "
                "blocks of at most 17 seed(s) fit"
            )
            keyed = plan_of(d, step_limit_margin=0.5)
            _code, _out, err = plan_out(keyed, offline=True)
            expect(f"limit\tcontrol/grid\t~200.0 min\t{over}" in err, "limit-plan-key", err)
            fake = FakeGh()
            err = dispatch(plan, os.path.join(d, "w1"), fake, step_limit_margin=0.5)
            expect("dispatch refused: 1 job(s) over the step-limit margin" in err and over in err
                   and not fake.dispatched, "limit-refused", err)  # fmt: skip
            err = dispatch(keyed, os.path.join(d, "w2"), fake)
            expect("dispatch refused" in err and not fake.dispatched, "limit-refused-key", err)
            err = dispatch(keyed, os.path.join(d, "w3"), fake, dry_run=True)
            expect("dispatch refused" not in err and over in err, "limit-dry-run", err)
            err = dispatch(keyed, os.path.join(d, "w4"), fake, yes_over_limit=True)
            expect(len(fake.dispatched) == 2 and over in err, "limit-yes", err)
            err = dispatch(plan, os.path.join(d, "w5"), FakeGh())
            expect("dispatch refused" not in err, "limit-under", err)
            err = dispatch(plan, os.path.join(d, "w6"), FakeGh(), dry_run=True)
            expect("limit\tcontrol/grid\t~200.0 min\tok" in err, "limit-dry-run-ok", err)
            # A benchmark-cell job without --protocols runs the harness's default
            # arms (filtered to those installed): unknown, never `ok`. Without
            # --runs, --scenario=thesis runs 20 seeds.
            bare = plan_of(d, cells={
                "c": {"workflow": "benchmark-cell.yml",
                      "inputs": {"harness": harness, "args": "--nNodes=50 --time=300"}},
                "t": {"workflow": "benchmark-cell.yml",
                      "inputs": {"harness": harness, "args": "--scenario=thesis "
                                 "--nNodes=50 --time=300 --protocols=anthocnet,aodv"}},
            }, jobs=[{"arms": ["control"], "cells": "*"}])  # fmt: skip
            _code, _out, err = plan_out(bare, offline=True)
            expect("limit\tcontrol/c\tunknown\t(no samples for its arms, no --protocols"
                   in err and "limit\tcontrol/t\t~200.0 min\tok" in err,
                   "limit-defaults", err)  # fmt: skip
        finally:
            if old is None:
                os.environ.pop("NS3_CAMPAIGN_PERF", None)
            else:
                os.environ["NS3_CAMPAIGN_PERF"] = old


@case("budget (#543): the plan's key, the flags, unknown costs, dry run, no budget")
def _budget():
    old = os.environ.get("NS3_CAMPAIGN_PERF")
    with tempfile.TemporaryDirectory() as d:
        store = os.environ["NS3_CAMPAIGN_PERF"] = os.path.join(d, "perf.jsonl")
        works = iter(range(100))

        def send(plan, **kw):
            fake, work = FakeGh(), os.path.join(d, f"w{next(works)}")
            err = dispatch(plan, work, fake, **kw)
            return err, len(fake.dispatched), os.path.exists(os.path.join(work, "state.json"))

        try:
            only = {"jobs": [{"arms": ["control"], "cells": ["grid"],
                              "inputs": {"protocols": "anthocnet,aodv"}}]}  # fmt: skip
            plain, keyed = plan_of(d, **only), plan_of(d, budget_minutes=150, **only)
            err, n, state = send(keyed)
            expect("dispatch refused: no estimate (unknown cost)" in err and "cost.py seed" in err
                   and n == 0 and not state, "budget-no-samples", err)  # fmt: skip
            logged = os.path.join(d, "logged")
            os.makedirs(logged)
            log_file(logged, "control/grid\t100\n")
            err = dispatch(keyed, logged, FakeGh(), dry_run=True)
            expect("estimate\ttotal\t0 job(s)\t~0.0 runner-min" in err and "OVER" not in err,
                   "budget-nothing-left", err)  # fmt: skip
            harness = cp.legacy_command("paper-benchmark.yml", {}, keyed["program"])[0]
            perf = [
                {"kind": "perf", "id": f"{arm}{seed}", "arm": arm, "program": harness,
                 "profile": "optimized", "scenario": "paper", "nNodes": 50, "time": 300,
                 "seed": seed, "wall_s": 300.0}
                for arm in ("anthocnet", "aodv") for seed in range(3)
            ]  # fmt: skip
            over = {"kind": "overhead", "id": "o1", "seconds": 600.0}
            cp.campaign_module().cost.append_samples(store, [*perf, over])
            # 20 seeds x 600 s = 200 min, and 10 min of overhead.
            err, n, state = send(keyed)
            expect("dispatch refused: estimated 210.0 runner-minutes, over the budget of 150"
                   in err and "estimate\tcontrol/grid\t~210.0 runner-min" in err
                   and n == 0 and not state, "budget-key", err)  # fmt: skip
            err, n, _s = send(plain, budget_minutes=150.0)
            expect("dispatch refused" in err and n == 0, "budget-flag", err)
            err, n, _s = send(keyed, budget_minutes=300.0)
            expect("dispatch refused" not in err and n == 1, "budget-flag-over-key", err)
            err, n, _s = send(keyed, yes_over_budget=True)
            expect("over budget, dispatching anyway" in err and n == 1, "budget-yes", err)
            err, n, _s = send(keyed, dry_run=True)
            expect("dispatch refused" not in err and "budget\t150 runner-min\tOVER" in err
                   and n == 0, "budget-dry-run", err)  # fmt: skip
            err, n, _s = send(plain)
            expect("estimate" not in err and "budget" not in err and n == 1, "budget-none", err)
            # One job of unknown cost makes the total unknown.
            err, n, _s = send(plan_of(d, budget_minutes=9999))
            expect("dispatch refused: no estimate" in err and n == 0
                   and "estimate\tcontrol/sat\tunknown" in err, "budget-unknown", err)  # fmt: skip
            # A logged job is not counted again; with none left there is nothing to guard.
            err = dispatch(keyed, logged, FakeGh())
            expect("refused" not in err, "budget-logged", err)
            # A label dropped from the log after the guard read it is not sent
            # unestimated, and the last line says so; without a budget it is sent.
            real = cp.read_log
            for plan, sends in ((keyed, 0), (plain, 1)):
                reads, fake = [], FakeGh()

                def dropped(work, reads=reads):
                    reads.append(work)
                    return real(work) if len(reads) == 1 else {}

                cp.read_log = dropped
                try:
                    err = dispatch(plan, logged, fake)
                finally:
                    cp.read_log = real
                last = "all 1 job(s) dispatched" if sends else "0 of 1 job(s) dispatched; dropped"
                expect(len(reads) > 1 and len(fake.dispatched) == sends and last in err,
                       f"budget-dropped-label-{sends}", err)  # fmt: skip
            # The elapsed time is at the cap in force, the total is not.
            two = {"cells": {c: PLAN["cells"]["grid"] for c in ("grid", "grid2")},
                   "jobs": [dict(only["jobs"][0], cells="*")]}  # fmt: skip
            for cap, took in ((None, "210.0 min elapsed at cap 2"),
                              (1, "420.0 min elapsed at cap 1")):  # fmt: skip
                err, _n, _s = send(plan_of(d, budget_minutes=150, **two), dry_run=True, cap=cap)
                expect(f"~420.0 runner-min\t~{took}" in err, f"budget-cap-{cap}", err)
            for bad in (0.0, -1.0, float("nan"), float("inf")):
                err, n, _s = send(plain, budget_minutes=bad)
                expect("runner-minutes > 0" in err and n == 0, f"budget-flag-{bad}", err)
            _code, _out, err = plan_out(keyed, offline=True)
            expect("estimate\ttotal\t1 job(s)\t~210.0 runner-min" in err
                   and "budget\t150 runner-min\tOVER" in err, "budget-plan", err)  # fmt: skip
            err_of_keyed = err
            _code, _out, err = plan_out(plain, offline=True)
            expect("estimate" not in err, "budget-plan-none", err)
            # The arm's own image and the plan's own repository, once they have samples
            # (#580): 20 seeds x 60 s and 5 min of overhead, not 200 and 10.
            expect("of an image not recorded" in err_of_keyed
                   and "run(s), none recorded for swarm-routing/AntHocNet" in err_of_keyed,
                   "budget-other-image", err_of_keyed)  # fmt: skip
            with open(store) as f:
                store_before = f.read()
            digest = cp.campaign_module().cost.image_digest(IMAGE)
            cp.campaign_module().cost.append_samples(store, [
                *({**s, "id": f"own-{s['id']}", "image": digest, "wall_s": 30.0} for s in perf),
                {**over, "id": "own", "seconds": 300.0, "repo": "swarm-routing/AntHocNet"},
            ])  # fmt: skip
            _code, _out, err = plan_out(keyed, offline=True)
            expect("estimate\tcontrol/grid\t~25.0 runner-min" in err and "of an" not in err
                   and "(median of 1 run(s) of swarm-routing/AntHocNet)" in err,
                   "budget-own-image", err)  # fmt: skip
            # A rolling plan's dispatch prices the digest it will send, recorded or
            # resolved now, as `plan` does; a refusal still records nothing. The other
            # image has most samples: a tag would be priced from it, at 205 min.
            cp.campaign_module().cost.append_samples(
                store, [{**s, "id": f"more-{s['id']}"} for s in perf]
            )
            TAGS[TAG] = IMAGE
            rolled = os.path.join(d, "rolled")
            os.makedirs(rolled)
            cp.save_state(rolled, {"images": {TAG: IMAGE}})
            for work in (rolled, os.path.join(d, "unrolled")):
                fake = FakeGh()
                err = dispatch(rolling_of(d, budget_minutes=24, **only), work, fake)
                expect("dispatch refused: estimated 25.0" in err and not fake.dispatched
                       and os.path.exists(os.path.join(work, "state.json")) == (work == rolled),
                       "budget-rolling-refused", err)  # fmt: skip
                err = dispatch(rolling_of(d, budget_minutes=150, **only), work, fake)
                expect("refused" not in err and [b["inputs"]["image"] for _u, b in fake.dispatched]
                       == [IMAGE], "budget-rolling", err)  # fmt: skip
            with open(store, "w") as f:
                f.write(store_before)
            # A cost only known as an upper bound says so.
            third = {"jobs": [dict(only["jobs"][0], inputs={"protocols": "olsr"})]}
            _code, _out, err = plan_out(plan_of(d, budget_minutes=1000, **third), offline=True)
            expect("<=110.0 runner-min\t(upper bound" in err and "runner-min\tok" in err,
                   "budget-bound", err)  # fmt: skip
        finally:
            if old is None:
                os.environ.pop("NS3_CAMPAIGN_PERF", None)
            else:
                os.environ["NS3_CAMPAIGN_PERF"] = old


@case("load: a key the format does not define is refused by name (#543)")
def _unknown_keys():
    grid = PLAN["cells"]["grid"]
    cell = {"workflow": "benchmark-cell.yml", "inputs": {"args": "--runs=1"}}
    jobs = [{"arms": ["control"], "cells": "*"}]
    bad = {
        "step_limit_margn": {"step_limit_margn": 0.5},
        "block": {"cells": dict(PLAN["cells"], grid=dict(grid, block=[1]))},
        "input": {"jobs": [dict(PLAN["jobs"][0], input={})]},
        "seeds": {"cells": dict(PLAN["cells"], grid=dict(grid, inputs={"seeds": 20}))},
        "runs": {
            "cells": {"grid": grid, "unused": dict(cell, inputs={"runs": 20})},
            "jobs": [dict(jobs[0], cells="grid")],
        },
        "protocols": {"cells": {"c": cell}, "jobs": [dict(jobs[0], inputs={"protocols": "aodv"})]},
        "budget_minutes": {"budget_minutes": "600"},
    }
    with tempfile.TemporaryDirectory() as d:
        for key, over in bad.items():
            try:
                plan_of(d, **over)
            except SystemExit as e:
                expect(key in str(e), f"unknown-{key}", e)
                continue
            expect(False, f"unknown-{key}", "accepted")
        noted = {"c": dict(cell, source="c-v1.txt")}
        plan = plan_of(d, cells=noted, jobs=jobs, **{"x-anchors": {"any": 1}})
        expect("x-anchors" in plan, "known-notes", plan)


@case("jobs: an unknown arm or cell is refused")
def _jobs_unknown():
    for bad in ({"arms": ["nope"], "cells": "*"}, {"arms": ["quiet"], "cells": ["nope"]}):
        try:
            cp.jobs(dict(PLAN, jobs=[bad]))
        except SystemExit:
            continue
        expect(False, "jobs-unknown", f"{bad} was accepted")


@case("legacy cells: the retired workflows' command lines, flag for flag")
def _legacy():
    h, a, v = cp.legacy_command("paper-benchmark.yml", {
        "scenario": "paper", "version": "3.42-opt", "nNodes": "500", "time": "300",
        "runs": "2", "areaX": "4743", "areaY": "1581", "pause": "30", "speed": "20",
        "protocols": "anthocnet,aodv", "propagation": "range", "mobility": "rwp",
        "transport": "udp", "range": "300", "harness": "compare", "extraArgs": "--firstRun=3"})  # fmt: skip
    expect((h, v) == ("anthocnet-compare", "3.42-opt") and a ==
           "--scenario=paper --runs=2 --nNodes=500 --time=300 --areaX=4743 "
           "--pause=30 --speed=20 --propagation=range --range=300 --areaY=1581 "
           "--firstRun=3 --diag --mobility=rwp --transport=udp "
           "--protocols=anthocnet,aodv", "legacy-paper", a)  # fmt: skip
    h, a, v = cp.legacy_command("satellite-benchmark.yml", {
        "harness": "isl-grid", "version": "3.42-opt", "time": "900", "runs": "20",
        "cbrBps": "4096", "protocols": "anthocnet", "extraArgs": "--breakAt=450"})  # fmt: skip
    expect(h == "isl-grid" and a ==
           "--rows=4 --cols=4 --torus=true --islDelayMs=5 --islRate=10Mbps "
           "--time=900 --runs=20 --flows=8 --cbrBps=4096 --diag "
           "--protocols=anthocnet --breakAt=450", "legacy-isl", a)  # fmt: skip
    h, a, v = cp.legacy_command("satellite-benchmark.yml", {
        "harness": "leo-walker", "version": "3.48", "flows": "4", "cbrBps": "2048",
        "protocols": "anthocnet", "extraArgs": "--shell=s1"})  # fmt: skip
    expect((h, v) == ("leo-walker", "3.48") and a ==
           "--time=300 --runs=3 --flows=4 --cbrBps=2048 --islRate=10Mbps "
           "--protocols=anthocnet --shell=s1", "legacy-leo", a)  # fmt: skip
    h, a, v = cp.legacy_command("benchmark-cell.yml", {
        "harness": "isl-grid", "args": "--rows=8", "extraArgs": "--firstRun=5"})  # fmt: skip
    expect((h, a, v) == ("isl-grid", "--rows=8 --firstRun=5", "3.42-opt"), "native-cell", (h, a, v))
    for wf, inp in (("paper-benchmark.yml", {"harness": "baselines"}), ("scenario-matrix.yml", {})):
        try:
            cp.legacy_command(wf, inp)
        except SystemExit:
            continue
        expect(False, "legacy-refused", f"{wf} {inp} was accepted")


@case("dispatch: stops at the cap, resumes where the log ends; the pins reach every cell")
def _dispatch_cap():
    with tempfile.TemporaryDirectory() as d:
        plan, work = plan_of(d), os.path.join(d, "w")
        fake = FakeGh()
        err = dispatch(plan, work, fake)
        expect(len(fake.dispatched) == 2 and "cap 2 reached" in err, "dispatch-cap", err)
        fake.active = 0
        dispatch(plan, work, fake)
        log = cp.read_log(work)
        expect(list(log) == ["control/grid", "control/sat", "control/vanet-s1", "control/vanet-s5"],
               "dispatch-resume", log)  # fmt: skip
        expect(list(log.values()) == ["101", "102", "103", "104"], "dispatch-run-ids", log)
        url, body = fake.dispatched[0]
        expect(url == "repos/swarm-routing/AntHocNet/actions/workflows/benchmark-cell.yml/dispatches",
               "dispatch-target", url)  # fmt: skip
        expect(body == {"ref": "main", "return_run_details": True, "inputs": {
            "image": IMAGE, "source_sha": SHA, "harness": "anthocnet-compare",
            "args": "--scenario=paper --runs=20 --nNodes=50 --time=300 --areaX=1500 --pause=30 "
                    "--speed=20 --propagation=range --range=300 --diag --mobility=rwp "
                    "--transport=udp --protocols=anthocnet,aodv",
            "cell": "grid", "label": "vtest/control/grid"}}, "dispatch-body", body)  # fmt: skip


@case(
    "dispatch: freeze true tags ref on the first dispatch; a bump on the branch cannot reach later cells"
)
def _dispatch_frozen():
    with tempfile.TemporaryDirectory() as d:
        plan, work = plan_of(d, freeze=True), os.path.join(d, "w")
        fake = FakeGh()
        dispatch(plan, work, fake)  # cap 2: two cells, then stops
        expect(fake.tags == {"campaign/vtest": "a" * 40}, "freeze-tag", fake.tags)
        state = cp.load_state(work)
        expect(state["ref"] == {"branch": "main", "sha": "a" * 40, "tag": "campaign/vtest"},
               "freeze-state", state.get("ref"))  # fmt: skip
        # A bump merges on main: the branch moves, its caller changes.
        fake.heads["main"] = "b" * 40
        fake.callers["main"] = CALLER + "# bumped\n"
        fake.active = 0
        dispatch(plan, work, fake)
        refs = {body["ref"] for _u, body in fake.dispatched}
        expect(refs == {"campaign/vtest"} and len(fake.dispatched) == 4, "freeze-later",
               fake.dispatched)  # fmt: skip
        expect(fake.tags == {"campaign/vtest": "a" * 40}, "freeze-once", fake.tags)


@case(
    "dispatch: no freeze (the default) dispatches at ref; a tag elsewhere is refused; a dry run tags nothing"
)
def _dispatch_freeze_edges():
    with tempfile.TemporaryDirectory() as d:
        plan = plan_of(d)
        fake = FakeGh()
        dispatch(plan, os.path.join(d, "w1"), fake)
        expect({b["ref"] for _u, b in fake.dispatched} == {"main"} and not fake.tags,
               "freeze-off", (fake.dispatched, fake.tags))  # fmt: skip
        fake = FakeGh()
        fake.tags["campaign/vtest"] = "c" * 40  # an earlier campaign of the same generation
        err = dispatch(plan_of(d, freeze=True), os.path.join(d, "w2"), fake)
        expect("start a new generation" in err and not fake.dispatched, "freeze-clash", err)
        fake = FakeGh()
        fake.tags["campaign/vtest"] = "a" * 40  # the same commit: a lost state.json, resumed
        dispatch(plan_of(d, freeze=True), os.path.join(d, "w3"), fake)
        expect(len(fake.dispatched) == 2, "freeze-same-commit", fake.dispatched)
        fake = FakeGh()  # an annotated tag whose target is that commit: reused, not refused
        fake.annotated["campaign/vtest"] = ("e" * 40, "a" * 40)
        dispatch(plan_of(d, freeze=True), os.path.join(d, "w6"), fake)
        expect(len(fake.dispatched) == 2 and not fake.tags, "freeze-annotated", fake.dispatched)
        fake = FakeGh()  # an annotated tag on another commit: refused
        fake.annotated["campaign/vtest"] = ("e" * 40, "c" * 40)
        err = dispatch(plan_of(d, freeze=True), os.path.join(d, "w7"), fake)
        expect(
            "start a new generation" in err and not fake.dispatched, "freeze-annotated-clash", err
        )
        fake = FakeGh()
        fake.refuse_refs = True  # a token that may not create tags (a sandboxed proxy)
        err = dispatch(plan_of(d, freeze=True), os.path.join(d, "w5"), fake)
        expect("cannot create tag campaign/vtest" in err and "drop `freeze: true`" in err
               and not fake.dispatched, "freeze-refused", err)  # fmt: skip
        fake = FakeGh()
        err = dispatch(plan_of(d, freeze=True), os.path.join(d, "w4"), fake, dry_run=True)
        expect(not fake.tags and not fake.dispatched and "first dispatch tags it" in err,
               "freeze-dry-run", err)  # fmt: skip
        expect("ref" not in cp.load_state(os.path.join(d, "w4")), "freeze-dry-state", "")


@case("dispatch: --repo/--workflow override the plan's; no repo is refused")
def _dispatch_target():
    with tempfile.TemporaryDirectory() as d:
        fake = FakeGh()
        dispatch(plan_of(d), os.path.join(d, "w"), fake, cap=1, repo="swarm-routing/ARA",
                 workflow="bench.yml")  # fmt: skip
        expect(fake.dispatched[0][0] == "repos/swarm-routing/ARA/actions/workflows/bench.yml/dispatches",
               "dispatch-override", fake.dispatched)  # fmt: skip
        plan = plan_of(d)
        del plan["repo"]
        err = dispatch(plan, os.path.join(d, "w2"), FakeGh())
        expect("--repo owner/name" in err, "dispatch-no-repo", err)


@case("dispatch: no source_sha or image is refused; pins are checked at load")
def _dispatch_pins_required():
    with tempfile.TemporaryDirectory() as d:
        for key in ("source_sha", "image"):
            plan = plan_of(d)
            del plan[key]
            fake = FakeGh()
            err = dispatch(plan, os.path.join(d, key), fake)
            expect(f"no {key}" in err and not fake.dispatched, f"pins-{key}", err)
        for bad in ({"source_sha": "main"}, {"image": "ghcr.io/swarm-routing/x:latest"},
                    {"pins": {"nope": {"source_sha": SHA}}}):  # fmt: skip
            try:
                plan_of(d, **bad)
            except SystemExit:
                continue
            expect(False, "pins-load", f"{bad} was accepted")


@case("dispatch: per-arm pins (a PR against its base); a pin changed mid-campaign is refused")
def _dispatch_arm_pins():
    with tempfile.TemporaryDirectory() as d:
        plan, work = (
            plan_of(d, pins={"quiet": {"source_sha": SHA2, "image": IMAGE2}}),
            os.path.join(d, "w"),
        )
        fake = FakeGh()
        dispatch(plan, work, fake, cap=10)
        got = {b["inputs"]["label"]: (b["inputs"]["source_sha"], b["inputs"]["image"])
               for _u, b in fake.dispatched}  # fmt: skip
        expect(got["vtest/control/sat"] == (SHA, IMAGE) and got["vtest/quiet/sat"] == (SHA2, IMAGE2),
               "arm-pins", got)  # fmt: skip
        moved = plan_of(d, pins={"quiet": {"source_sha": SHA, "image": IMAGE2}})
        err = dispatch(moved, work, fake, cap=10)
        expect("refusing" in err, "arm-pins-moved", err)


# A caller that forwards `key` and builds its module on two pinned dependencies
# (ARA's shape, #155); a commented-out pin is not one of them.
DEP1, DEP2 = "c" * 40, "d" * 40
KEY_CALLER = f"""
# swarm-core=swarm-routing/ns3-swarm-core@{"9" * 40} in a comment is not a dependency
jobs:
  cell:
    uses: swarm-routing/.github/.github/workflows/reusable-benchmark-cell.yml@main
    with:
      image: ${{{{ inputs.image }}}}
      key: ${{{{ inputs.key }}}}
      modules: "ara=ns3"  # quoted, with a comment
      dependencies: |
        swarm-core=swarm-routing/ns3-swarm-core@{DEP1}
        routing-bench=swarm-routing/ns3-tools@{DEP2}:ns3/routing-bench
"""
KEY_MODULES = f"ara@{SHA},swarm-core@{DEP1},routing-bench@{DEP2}"


def keyed():
    return FakeGh(caller=KEY_CALLER, modules=KEY_MODULES)


@case("dispatch: with freeze true the caller, and so each cell key, is read at the tag")
def _dispatch_frozen_caller():
    camp = cp.campaign_module()
    bumped = "e" * 40
    with tempfile.TemporaryDirectory() as d:
        plan, work = plan_of(d, freeze=True), os.path.join(d, "w")
        fake = keyed()
        fake.callers["campaign/vtest"] = KEY_CALLER  # explicit: no fallback to the default caller
        dispatch(plan, work, fake, cap=2)
        # A bump merges on main: another swarm-core in the caller at the branch.
        fake.heads["main"] = "b" * 40
        fake.callers["main"] = KEY_CALLER.replace(f"@{DEP1}", f"@{bumped}")
        fake.active = 0
        dispatch(plan, work, fake, cap=10)

        def key_with(dep, body):
            i = body["inputs"]
            mods = [f"swarm-routing/AntHocNet@{SHA}", f"ara=ns3@{SHA}",
                    f"swarm-core=swarm-routing/ns3-swarm-core@{dep}",
                    f"routing-bench=swarm-routing/ns3-tools@{DEP2}:ns3/routing-bench"]  # fmt: skip
            return camp.cell_key(IMAGE, mods, i["harness"], i["args"])

        later = [b for _u, b in fake.dispatched[2:]]
        expect(later and all(b["inputs"]["key"] == key_with(DEP1, b) for b in later)
               and all(b["inputs"]["key"] != key_with(bumped, b) for b in later),
               "freeze-caller-keys", [b["inputs"].get("key") for b in later])  # fmt: skip


@case("dispatch: a caller that forwards `key` gets each job's cell key (#155)")
def _dispatch_key():
    fake = keyed()
    cp.gh = fake
    caller = cp.read_caller("swarm-routing/ARA", "benchmark-cell.yml", "main")
    want_deps = [
        (f"swarm-core=swarm-routing/ns3-swarm-core@{DEP1}", "swarm-core", DEP1),
        (f"routing-bench=swarm-routing/ns3-tools@{DEP2}:ns3/routing-bench", "routing-bench", DEP2),
    ]
    expect(caller == (["ara=ns3"], want_deps, False), "caller", caller)
    caller = cp.for_image(caller, IMAGE)  # its one job builds on any image
    expect(cp.prov_modules(SHA, caller) == set(KEY_MODULES.split(",")), "prov-modules", caller)
    # the key covers the locators: another subdir at the same commit is another cell
    other = (caller[0], [(want_deps[0][0] + ":other", *want_deps[0][1:]), want_deps[1]])
    expect(
        cp.cell_modules("o/r", SHA, other) != cp.cell_modules("o/r", SHA, caller), "subdir", other
    )
    cp.gh = FakeGh()
    expect(cp.read_caller("o/r", "w.yml", "main") is None, "caller-no-key", "")
    camp = cp.campaign_module()
    with tempfile.TemporaryDirectory() as d:
        plan = plan_of(d)
        dispatch(plan, os.path.join(d, "w"), fake, cap=10)
        i = fake.dispatched[0][1]["inputs"]
        mods = [f"swarm-routing/AntHocNet@{SHA}", f"ara=ns3@{SHA}", want_deps[0][0],
                want_deps[1][0]]  # fmt: skip
        want = camp.cell_key(IMAGE, mods, i["harness"], i["args"])
        expect(i.get("key") == want and len({b["inputs"]["key"] for _u, b in fake.dispatched}) == 7,
               "key-input", i)  # fmt: skip
        # a caller without `key`: no key input (the dispatch body of _dispatch_cap)
        plain = FakeGh()
        dispatch(plan, os.path.join(d, "w2"), plain, cap=10)
        expect(
            all("key" not in b["inputs"] for _u, b in plain.dispatched), "no-key", plain.dispatched
        )


# AntHocNet's shape (#559): a prebuilt job for campaign images, a build job for bases.


def no_yaml():
    """True, said on stdout, when PyYAML is missing: a caller's jobs are then unknown."""
    try:
        import yaml  # noqa: F401
    except ImportError:
        print("     (skipped: needs PyYAML)")
        return True
    return False


BOTH_CALLER = f"""
jobs:
  cell:
    uses: swarm-routing/.github/.github/workflows/reusable-benchmark-cell.yml@main
    with:
      image: ${{{{ inputs.image }}}}
      key: ${{{{ inputs.key }}}}
  cell-build:
    uses: swarm-routing/.github/.github/workflows/reusable-benchmark-cell.yml@main
    with:
      image: ${{{{ inputs.image }}}}
      key: ${{{{ inputs.key }}}}
      modules: anthocnet=ns3/anthocnet
      dependencies: |
        swarm-core=swarm-routing/swarm-adapter-ns3@{DEP1}
"""


@case("dispatch: a caller with a prebuilt and a build job reuses cells of both (#559)")
def _dispatch_both_modes():
    if no_yaml():
        return
    bumped = BOTH_CALLER.replace(DEP1, "e" * 40)
    base = "ghcr.io/swarm-routing/ns3-dev@sha256:" + "b" * 64
    built = f"anthocnet@{SHA},swarm-core@{DEP1}"
    with tempfile.TemporaryDirectory() as d:
        for name, image, modules, same_key in (
            ("prebuilt", IMAGE, f"anthocnet@{SHA},swarm-core@{SHA}", True),
            ("build", base, built, False),
        ):
            plan, fake = plan_of(d, image=image), FakeGh(caller=BOTH_CALLER, modules=modules)
            dispatch(plan, os.path.join(d, name), fake, cap=10)
            keys = [b["inputs"]["key"] for _u, b in fake.dispatched]
            err = dispatch(plan, os.path.join(d, name + "2"), fake, cap=10)
            expect(len(fake.dispatched) == 7 and "(7 reused)" in err, f"{name}-reused", err)
            other = FakeGh(caller=bumped, modules=modules)
            dispatch(plan, os.path.join(d, name + "3"), other, cap=10)
            moved = [b["inputs"]["key"] for _u, b in other.dispatched]
            expect((moved == keys) == same_key, f"{name}-key-on-bump", (keys, moved))
        # A build cell whose ##PROV## names another dependency commit is refused.
        fake = FakeGh(caller=BOTH_CALLER, modules=built.replace(DEP1, "e" * 40))
        dispatch(plan, os.path.join(d, "stale"), fake, cap=10)
        err = dispatch(plan, os.path.join(d, "stale2"), fake, cap=10)
        expect("reuse: control/grid: run 101" in err and "modules" in err, "build-stale", err)


@case("read_caller: without PyYAML a caller of several jobs is said to be unknown (#566)")
def _caller_no_yaml():
    def read(text):
        cp.gh = FakeGh(caller=text)
        with contextlib.redirect_stderr(io.StringIO()) as err:
            return cp.read_caller("o/r", "benchmark-cell.yml", "main")[2], err.getvalue()

    build_only = "jobs:\n" + BOTH_CALLER[BOTH_CALLER.index("  cell-build:") :]
    with mock.patch.dict(sys.modules, {"yaml": None}):  # its import fails
        known, err = read(BOTH_CALLER)
        expect(not known and "PyYAML is not installed" in err, "both", err)
        expect(read(build_only) == (False, ""), "one-job", "")  # nothing to tell apart


@case("read_caller: a caller's jobs, whatever their comments and indentation (#559)")
def _caller_jobs():
    def prebuilt(text):
        cp.gh = FakeGh(caller=text)
        return cp.read_caller("o/r", "benchmark-cell.yml", "main")[2]

    if no_yaml():  # unknown: every dependency stays in the key
        expect(not prebuilt(BOTH_CALLER), "no-yaml", "")
        return
    expect(prebuilt(BOTH_CALLER), "both", "")
    build_only = "jobs:\n" + BOTH_CALLER[BOTH_CALLER.index("  cell-build:") :]
    expect(not prebuilt(build_only), "build-only", "")
    # another job that only names the reusable workflow does not call it
    summary = """  summary:
    runs-on: ubuntu-latest  # mirrors /reusable-benchmark-cell.yml@main
    steps:
      - run: echo "uses: /reusable-benchmark-cell.yml@main"
"""
    expect(not prebuilt(build_only + summary), "named-in-a-comment", "")
    # a comment after a job's name, and four-space jobs, still split the jobs
    expect(prebuilt(BOTH_CALLER.replace("  cell-build:", "  cell-build:  # builds")), "comment", "")
    wide = BOTH_CALLER.replace("\n  ", "\n    ")
    expect(wide != BOTH_CALLER and prebuilt(wide), "four-spaces", "")
    quoted = re.sub(r"uses: (\S+)", r'"uses": "\1"  # the cell', BOTH_CALLER)
    expect(prebuilt(quoted), "quoted", "")
    # quoted build inputs still build; empty ones build nothing, as in the cell
    keys = re.sub(r"^( +)(modules|dependencies):", r'\1"\2":', build_only, flags=re.M)
    expect(keys != build_only and not prebuilt(keys), "quoted-inputs", keys)
    script = summary.replace('echo "uses:', "|\n          uses:").replace('main"', "main")
    expect(script != summary and not prebuilt(build_only + script), "in-a-script", script)
    empty = re.sub(r"^( +)(image: .*)$", r'\1\2\n\1modules: ""', BOTH_CALLER, count=1, flags=re.M)
    expect(empty != BOTH_CALLER and prebuilt(empty), "empty-modules", empty)
    expect(not prebuilt("jobs: [inputs.key"), "not-yaml", "")
    # a prebuilt job that never runs leaves its image to the build job (#566)
    for off in ("false", "${{ false }}", "'false'"):
        text = BOTH_CALLER.replace("  cell:\n", f"  cell:\n    if: {off}\n")
        expect(text != BOTH_CALLER and not prebuilt(text), "disabled", text)
    routed = BOTH_CALLER.replace("  cell:\n", "  cell:\n    if: ${{ !contains(inputs.image, 'ns3-dev') }}\n")  # fmt: skip
    expect(routed != BOTH_CALLER and prebuilt(routed), "routed", routed)


@case("dispatch: an unchanged plan re-dispatched reuses every cell; --dry-run shows it (#155)")
def _dispatch_reuse():
    fake = keyed()
    with tempfile.TemporaryDirectory() as d:
        plan = plan_of(d)
        dispatch(plan, os.path.join(d, "first"), fake, cap=10)
        expect(len(fake.dispatched) == 7, "first-run", fake.dispatched)
        # the same plan again, in a fresh state directory: dry run, then for real
        cp.gh = fake
        with (
            contextlib.redirect_stdout(io.StringIO()) as out,
            contextlib.redirect_stderr(io.StringIO()) as err,
        ):
            cp.cmd_dispatch(plan, ns(work=os.path.join(d, "again"), dry_run=True))
        lines = out.getvalue().splitlines()
        expect(len(lines) == 7 and all("\treuse run 10" in ln for ln in lines)
               and "7 job(s): 0 logged, 7 reusable, 0 to run" in err.getvalue()
               and not os.path.exists(os.path.join(d, "again")), "dry-reuse", out.getvalue() + err.getvalue())  # fmt: skip
        err = dispatch(plan, os.path.join(d, "again"), fake, cap=10)
        log = cp.read_log(os.path.join(d, "again"))
        expect(len(fake.dispatched) == 7 and list(log.values()) == [str(r) for r in range(101, 108)]
               and "(7 reused)" in err, "reuse", (log, err))  # fmt: skip
        with open(os.path.join(d, "again", "runs.tsv")) as f:
            expect(f.read().count("\treused\n") == 7, "reuse-log", "")
        # collect reads a reused cell's benchmark-cell-<key> artifact like any other
        code, cerr = collect(plan, os.path.join(d, "again"), None, os.path.join(d, "out"))
        expect(code == 0 and "wrote 5 file(s), skipped 0" in cerr, "reuse-collect", cerr)
        # without ##PERF## rows no cost sample, with them one per row (#467)
        expect("recorded" not in cerr, "reuse-no-samples", cerr)
        fake.cells = {
            rid: (name, "##PERF## s x 1 2 2 10 -\n" + text)
            for rid, (name, text) in fake.cells.items()
        }
        log_file(os.path.join(d, "perf"), "".join(f"{k}\t{v}\n" for k, v in log.items()))
        _code, cerr = collect(plan, os.path.join(d, "perf"), None, os.path.join(d, "out2"))
        got = cp.campaign_module().cost.read_samples(
            os.path.join(cp.campaign_module().CACHE, "perf.jsonl")
        )
        expect("recorded 7 cost sample(s)" in cerr and {s["arm"] for s in got} == {"x"},
               "collect-samples", (cerr, got))  # fmt: skip
        # one job's flags changed: a new key, so only that job runs
        moved = plan_of(d, arms={"control": "", "quiet": "--Quiet=false"})
        with (
            contextlib.redirect_stdout(io.StringIO()) as out,
            contextlib.redirect_stderr(io.StringIO()),
        ):
            cp.cmd_dispatch(moved, ns(work=os.path.join(d, "moved"), dry_run=True))
        runs = [ln.split("\t")[0] for ln in out.getvalue().splitlines() if ln.endswith("\trun")]
        expect(runs == ["quiet/sat", "quiet/vanet-s1", "quiet/vanet-s5"], "moved", out.getvalue())
        # --no-reuse dispatches everything
        n, fake.active = len(fake.dispatched), 0
        dispatch(plan, os.path.join(d, "fresh"), fake, cap=10, reuse=False)
        expect(len(fake.dispatched) == n + 7, "no-reuse", len(fake.dispatched))


@case("dispatch: a keyed run whose cell disagrees with its key is an error, not a re-run")
def _dispatch_reuse_mismatch():
    fake = keyed()
    with tempfile.TemporaryDirectory() as d:
        plan = plan_of(d, jobs=[{"arms": ["control"], "cells": ["grid"]}])
        dispatch(plan, os.path.join(d, "first"), fake)
        rid = fake.next_id
        name, text = fake.cells[rid]
        fake.cells[rid] = (name, text.replace(f"swarm-core@{DEP1}", f"swarm-core@{'0' * 40}"))
        err = dispatch(plan, os.path.join(d, "again"), fake)
        expect("reuse: control/grid: run 101" in err and "modules" in err
               and len(fake.dispatched) == 1, "mismatch", err)  # fmt: skip


@case("dispatch: a keyed run that lacks a seed is not reused again and again (#604)")
def _dispatch_reuse_short():
    fake = keyed()
    with tempfile.TemporaryDirectory() as d:
        plan = plan_of(d, jobs=[{"arms": ["quiet"], "cells": ["sat"]}])
        dispatch(plan, os.path.join(d, "first"), fake)
        rid = fake.next_id
        name, text = fake.cells[rid]
        rows = "".join(f"##RUN## {s} {p} 1\n" for s in (1, 2) for p in ("anthocnet", "aodv"))
        rest = "".join(ln for ln in text.splitlines(True) if not ln.startswith("##RUN##"))
        fake.cells[rid] = (name, rows + rest)
        err = dispatch(plan, os.path.join(d, "again"), fake)
        expect("reuse: quiet/sat: run 101" in err and "anthocnet lacks 1 of 3 seeds (3)" in err
               and "--no-reuse" in err and len(fake.dispatched) == 1
               and not cp.read_log(os.path.join(d, "again")), "short", err)  # fmt: skip


@case("dispatch: a plan with legacy_images is refused (no in-job legacy build)")
def _dispatch_legacy_images():
    with tempfile.TemporaryDirectory() as d:
        legacy = {"3.42": "ghcr.io/danieljoppi/ns3@sha256:" + "d" * 64}
        fake = FakeGh()
        err = dispatch(plan_of(d, legacy_images=legacy), os.path.join(d, "w"), fake)
        expect("legacy_images" in err and not fake.dispatched, "legacy-images", err)


def every_seed(args, text):
    """text with a ##RUN## row for each seed of the job and no other, as a finished run has."""
    p = cp.campaign_module().parameters(args)
    have = {tuple(ln.split()[1:3]) for ln in text.splitlines() if ln.startswith("##RUN##")}
    seeds = range(p.get("firstRun", 1), p.get("firstRun", 1) + p.get("runs", 0))
    if seeds:
        text = "".join(ln for ln in text.splitlines(True)
                       if not ln.startswith("##RUN##") or int(ln.split()[1]) in seeds)  # fmt: skip
    want = [(str(s), arm) for arm in p.get("protocols", "").split(",") for s in seeds]
    return "".join(f"##RUN## {s} {arm} 90\n" for s, arm in want if (s, arm) not in have) + text


def args_of(label):
    """The harness flags of one of PLAN's jobs."""
    return next(cp.legacy_command(*j[3:])[1] for j in cp.jobs(PLAN) if j[0] == label)


def write_run(src, label, text, name="results.txt", whole=True, job=None):
    if whole and "##RUN##" in text:
        text = every_seed(args_of(job or label), text)
    os.makedirs(os.path.join(src, label), exist_ok=True)
    with open(os.path.join(src, label, name), "w") as f:
        f.write(text)


def prov(sha=SHA, image=IMAGE, deps=""):
    return (
        f"##PROV## commit={sha} ref=main run_id=1 attempt=1 image={image} "
        f"modules={deps}anthocnet@{sha}\n"
    )


CORE, CORE2, BENCH = "c" * 40, "d" * 40, "9" * 40
DEPS = f"swarm-core@{CORE},routing-bench@{BENCH},"
DEPS2 = f"swarm-core@{CORE2},routing-bench@{BENCH},"


def collect(plan, work, src, out, **kw):
    a = ns(work=work, src=src, out=out, **kw)
    code = 0
    with contextlib.redirect_stderr(io.StringIO()) as err:
        try:
            cp.cmd_collect(plan, a)
        except SystemExit as e:
            code = e.code
    return code, err.getvalue()


def log_file(work, text):
    os.makedirs(work, exist_ok=True)
    with open(os.path.join(work, "runs.tsv"), "w") as f:
        f.write(text)


@case("jobs: two cell and arm pairs that would share one file are refused (#601's review)")
def _shared_file():
    with tempfile.TemporaryDirectory() as d:
        cell = PLAN["cells"]["sat"]
        plan = plan_of(d, arms={"control": "", "c": "", "b-vtest-c": ""},
                       cells={"a": cell, "a-vtest-b": cell},
                       jobs=[{"arms": ["b-vtest-c"], "cells": ["a"]}, {"arms": ["c"], "cells": ["a-vtest-b"]}])  # fmt: skip
        try:
            why = cp.jobs(plan)
        except SystemExit as e:
            why = e.code
        expect(
            why == "b-vtest-c/a and c/a-vtest-b share the file a-vtest-b-vtest-c.txt", "shared", why
        )


@case("collect: seed blocks concatenate into one file per cell and arm")
def _collect():
    with tempfile.TemporaryDirectory() as d:
        plan = plan_of(d)
        src, out, work = (os.path.join(d, x) for x in ("src", "out", "w"))
        log_file(work, "quiet/vanet-s1\t11\nquiet/vanet-s5\t12\nquiet/sat\t13\n")
        write_run(src, "quiet/vanet-s1", "##RUN## 1 anthocnet 40\n" + prov())
        write_run(src, "quiet/vanet-s5", "##RUN## 5 anthocnet 41\n" + prov())
        write_run(src, "quiet/sat", "##RUN## 1 anthocnet 99\n" + prov(), "satellite-results.txt")
        code, err = collect(plan, work, src, out)
        files = sorted(os.listdir(out))
        expect(code == 0 and files == ["sat-vtest-quiet.txt", "vanet-vtest-quiet.txt"],
               "collect-names", (code, files, err))  # fmt: skip
        with open(os.path.join(out, "vanet-vtest-quiet.txt")) as f:
            text = f.read()
        expect(text.startswith("# vtest campaign vanet-vtest-quiet: 2 run(s): "
                               "11 (quiet/vanet-s1) / 12 (quiet/vanet-s5); ref main; "
                               f"source_sha {SHA}\n"), "collect-header", text)  # fmt: skip
        expect(text.count("##PROV##") == 2 and "##RUN## 5" in text, "collect-body", text)
        expect("SKIP grid-vtest.txt: 0 of 1" in err, "collect-skip", err)


@case("collect: a cell on another commit or image is rejected and listed for re-dispatch")
def _collect_prov():
    with tempfile.TemporaryDirectory() as d:
        plan = plan_of(d)
        src, out, work = (os.path.join(d, x) for x in ("src", "out", "w"))
        log_file(work, "quiet/vanet-s1\t11\nquiet/vanet-s5\t12\nquiet/sat\t13\n")
        write_run(src, "quiet/vanet-s1", "##RUN## 1 anthocnet 40\n" + prov(sha=SHA2))
        write_run(src, "quiet/vanet-s5", "##RUN## 5 anthocnet 41\n" + prov())
        write_run(src, "quiet/sat", "##RUN## 1 anthocnet 99\n" + prov(image=IMAGE2))
        code, err = collect(plan, work, src, out)
        expect(code == 1 and os.listdir(out) == [], "prov-rejected", (code, os.listdir(out)))
        expect(f"quiet/vanet-s1\trun 11\tcommit {SHA2}, not {SHA}" in err
               and "quiet/sat\trun 13\timage digest sha256:" + "f" * 64 in err, "prov-listed", err)  # fmt: skip
        expect(cp.read_log(work) == {"quiet/vanet-s1": "11", "quiet/vanet-s5": "12", "quiet/sat": "13"},
               "prov-log-kept", cp.read_log(work))  # fmt: skip
        code, err = collect(plan, work, src, out, redispatch=True)
        expect(code == 1 and cp.read_log(work) == {"quiet/vanet-s5": "12"}, "prov-redispatch",
               (cp.read_log(work), err))  # fmt: skip
        # The next dispatch sends exactly the dropped labels (and the unsent ones).
        fake = FakeGh()
        dispatch(plan, work, fake, cap=20, arm="quiet")
        sent = [b["inputs"]["label"] for _u, b in fake.dispatched]
        expect(sent == ["vtest/quiet/sat", "vtest/quiet/vanet-s1"], "prov-resent", sent)


@case("collect: --redispatch keeps the runs a dispatch logs meanwhile (#566)")
def _collect_meanwhile():
    with tempfile.TemporaryDirectory() as d:
        plan = plan_of(d)
        src, out, work = (os.path.join(d, x) for x in ("src", "out", "w"))
        log_file(work, "quiet/vanet-s1\t11\nquiet/vanet-s5\t12\nquiet/sat\t13\n")
        write_run(src, "quiet/vanet-s1", "##RUN## 1 anthocnet 40\n" + prov(sha=SHA2))
        write_run(src, "quiet/vanet-s5", "##RUN## 5 anthocnet 41\n" + prov())
        write_run(src, "quiet/sat", "##RUN## 1 anthocnet 99\n" + prov(sha=SHA2))
        # While this collect reads, another one drops sat and a dispatch sends
        # it again, with a cell nothing had sent.
        after = {"quiet/vanet-s1": "11", "quiet/vanet-s5": "12", "quiet/sat": "99", "control/grid": "50"}  # fmt: skip
        real = cp.prov_of

        def meanwhile(text):
            cp.write_log(work, after)
            return real(text)

        cp.prov_of = meanwhile
        try:
            _code, err = collect(plan, work, src, out, redispatch=True)
        finally:
            cp.prov_of = real
        del after["quiet/vanet-s1"]
        expect("quiet/sat\trun 13" in err and cp.read_log(work) == after, "meanwhile",
               (cp.read_log(work), err))  # fmt: skip


@case("collect: --redispatch drops the rejected runs whatever state the cost store is in (#575)")
def _collect_damaged_store():
    old = os.environ.get("NS3_CAMPAIGN_PERF")
    good, bad = "11", "12"
    try:
        for name, content in (("bytes", b"\xff\xfe\n"), ("nested", b"[" * 200000), ("dir", None)):
            with tempfile.TemporaryDirectory() as d:
                store = os.environ["NS3_CAMPAIGN_PERF"] = os.path.join(d, "perf.jsonl")
                if content is None:
                    os.mkdir(store)
                else:
                    with open(store, "wb") as f:
                        f.write(content)
                plan, work = plan_of(d), os.path.join(d, "w")
                log_file(work, f"quiet/sat\t{good}\nquiet/vanet-s1\t{bad}\n")
                runs = os.path.join(work, "artifacts")
                row = "##PERF## s x 1 2 2 10 -\n##RUN## 1 anthocnet 40\n"
                write_run(runs, good, row + prov(), job="quiet/sat")
                write_run(runs, bad, row + prov(sha=SHA2), whole=False)
                cp.gh = FakeGh()  # both runs succeeded
                code, err = collect(plan, work, None, os.path.join(d, "out"), redispatch=True)
                expect(code == 1 and cp.read_log(work) == {"quiet/sat": good},
                       f"damaged-store-{name}", (code, cp.read_log(work), err))  # fmt: skip
                expect(err.index("dropped 1 label") < err.index("cost sample"),
                       f"damaged-store-{name}: the samples are recorded last", err)  # fmt: skip
    finally:
        if old is None:
            os.environ.pop("NS3_CAMPAIGN_PERF", None)
        else:
            os.environ["NS3_CAMPAIGN_PERF"] = old


@case("collect: one dependency set passes and is recorded in state.json (#148)")
def _collect_deps():
    with tempfile.TemporaryDirectory() as d:
        plan = plan_of(d, pins={"quiet": {"source_sha": SHA2}})
        src, out, work = (os.path.join(d, x) for x in ("src", "out", "w"))
        log_file(work, "control/sat\t10\nquiet/vanet-s1\t11\nquiet/vanet-s5\t12\nquiet/sat\t13\n")
        write_run(src, "control/sat", "##RUN## 1 anthocnet 90\n" + prov(deps=DEPS))
        for label in ("quiet/vanet-s1", "quiet/vanet-s5", "quiet/sat"):
            write_run(src, label, "##RUN## 1 anthocnet 40\n" + prov(sha=SHA2, deps=DEPS))
        code, err = collect(plan, work, src, out)
        expect(code == 0 and len(os.listdir(out)) == 3, "deps-pass", (code, err))
        expect(cp.load_state(work).get("deps") == {"swarm-core": CORE, "routing-bench": BENCH},
               "deps-recorded", cp.load_state(work))  # fmt: skip


@case("collect: a cell built on another swarm-core is rejected, both commits named (#148)")
def _collect_deps_bumped():
    with tempfile.TemporaryDirectory() as d:
        plan = plan_of(d)
        src, out, work = (os.path.join(d, x) for x in ("src", "out", "w"))
        log_file(work, "quiet/vanet-s1\t11\nquiet/vanet-s5\t12\nquiet/sat\t13\n")
        write_run(src, "quiet/vanet-s1", "##RUN## 1 anthocnet 40\n" + prov(deps=DEPS))
        write_run(src, "quiet/vanet-s5", "##RUN## 5 anthocnet 41\n" + prov(deps=DEPS2))
        write_run(src, "quiet/sat", "##RUN## 1 anthocnet 99\n" + prov(deps=DEPS))
        code, err = collect(plan, work, src, out)
        expect(code == 1 and os.listdir(out) == ["sat-vtest-quiet.txt"], "bumped-rejected",
               (code, os.listdir(out), err))  # fmt: skip
        expect(f"quiet/vanet-s5\trun 12\tdependencies swarm-core {CORE2}, not {CORE} "
               "(state.json deps)" in err and "start a new generation" in err,
               "bumped-listed", err)  # fmt: skip
        code, err = collect(plan, work, src, out, redispatch=True)
        expect(code == 1 and "quiet/vanet-s5" not in cp.read_log(work)
               and "quiet/vanet-s1" in cp.read_log(work), "bumped-redispatch", cp.read_log(work))  # fmt: skip


@case("collect: base and head arms on different dependency sets are rejected (#148)")
def _collect_deps_arms():
    with tempfile.TemporaryDirectory() as d:
        plan = plan_of(d, pins={"quiet": {"source_sha": SHA2}})
        src, out, work = (os.path.join(d, x) for x in ("src", "out", "w"))
        log_file(work, "control/sat\t10\nquiet/sat\t13\n")
        write_run(src, "control/sat", "##RUN## 1 anthocnet 90\n" + prov(deps=DEPS))
        write_run(src, "quiet/sat", "##RUN## 1 anthocnet 99\n" + prov(sha=SHA2, deps=DEPS2))
        code, err = collect(plan, work, src, out)
        expect(code == 1 and os.listdir(out) == ["sat-vtest.txt"]
               and f"quiet/sat\trun 13\tdependencies swarm-core {CORE2}, not {CORE}" in err,
               "arms-rejected", (code, os.listdir(out), err))  # fmt: skip
        # A module only one side built is a difference too.
        write_run(src, "quiet/sat", "##RUN## 1 anthocnet 99\n"
                  + prov(sha=SHA2, deps=f"swarm-core@{CORE},"))  # fmt: skip
        code, err = collect(plan, work, src, out)
        expect(code == 1 and f"dependencies routing-bench -, not {BENCH}" in err,
               "arms-missing-module", err)  # fmt: skip


@case("collect: a resumed campaign is compared against the recorded set (#148)")
def _collect_deps_resumed():
    with tempfile.TemporaryDirectory() as d:
        plan = plan_of(d)
        src, out, work = (os.path.join(d, x) for x in ("src", "out", "w"))
        log_file(work, "quiet/sat\t13\n")
        cp.save_state(work, {"deps": {"swarm-core": CORE, "routing-bench": BENCH}})
        write_run(src, "quiet/sat", "##RUN## 1 anthocnet 99\n" + prov(deps=DEPS2))
        code, err = collect(plan, work, src, out, arm="quiet")
        expect(code == 1 and not os.listdir(out) and "quiet/sat\trun 13\tdependencies" in err,
               "resumed", (code, err))  # fmt: skip
        # modules= naming only the module under test is the empty set: compared too.
        write_run(src, "quiet/sat", "##RUN## 1 anthocnet 99\n" + prov())
        code, err = collect(plan, work, src, out, arm="quiet")
        expect(code == 1 and f"dependencies routing-bench -, not {BENCH}; swarm-core -, not {CORE}"
               in err, "empty-set", (code, err))  # fmt: skip
        # Setting deps to the commits kept, then --redispatch, drops the others.
        cp.save_state(work, {"deps": {"swarm-core": CORE2, "routing-bench": BENCH}})
        write_run(src, "quiet/sat", "##RUN## 1 anthocnet 99\n" + prov(deps=DEPS2))
        code, err = collect(plan, work, src, out, arm="quiet")
        expect(code == 0 and os.listdir(out) == ["sat-vtest-quiet.txt"], "set-deps", (code, err))
        os.remove(os.path.join(out, "sat-vtest-quiet.txt"))
        # No modules= field (AntHocNet's committed cells): nothing to check.
        write_run(src, "quiet/sat", "##RUN## 1 anthocnet 99\n"
                  f"##PROV## commit={SHA} ref=main run_id=1 attempt=1 image={IMAGE}\n")  # fmt: skip
        code, err = collect(plan, work, src, out, arm="quiet")
        expect(code == 0 and os.listdir(out) == ["sat-vtest-quiet.txt"], "no-modules", (code, err))


ADAPTER = "swarm-routing/swarm-adapter-ns3"
PIN_CALLER = f"""
jobs:
  cell:
    uses: swarm-routing/.github/.github/workflows/reusable-benchmark-cell.yml@main
    with:
      image: ${{{{ inputs.image }}}}
      key: ${{{{ inputs.key }}}}
      modules: anthocnet=ns3/anthocnet
      dependencies: |
        swarm-core={ADAPTER}@{CORE}
        routing-bench=swarm-routing/sim-tools@{BENCH}:ns3/routing-bench
"""
PINS = {"swarm-core": CORE, "routing-bench": BENCH}


def lock(repo, commit):
    return f"# a comment\nSWARM_CORE_REPO={repo}\nSWARM_CORE_COMMIT={commit}\n"


def validate(plan, fake, **kw):
    cp.gh, out = fake, io.StringIO()
    with contextlib.redirect_stdout(out):
        try:
            cp.cmd_validate(plan, ns(**kw))
        except SystemExit as e:
            return e.code, out.getvalue()
    return 0, out.getvalue()


@case("validate --cells: the stored cells against the plan alone (#454)")
def _validate_cells():
    def no_github(*_a, **_k):
        raise AssertionError("validate --cells read GitHub")

    prov = f"##PROV## commit={SHA} image={IMAGE} base={IMAGE} modules="
    mods = f"swarm-core@{CORE},routing-bench@{BENCH},anthocnet@{SHA}"
    good = f"##RUN## 1 anthocnet 1.0\n{prov}{mods}\n"
    with tempfile.TemporaryDirectory() as d:
        plan = plan_of(d, dependencies=PINS)
        cells = os.path.join(d, "cells")
        names = sorted({cp.out_name(plan, c, arm) for _l, c, arm, *_ in cp.jobs(plan)})

        def go(change=None, plan=plan, **kw):
            shutil.rmtree(cells, ignore_errors=True)
            os.mkdir(cells)
            for name in names:
                with open(os.path.join(cells, name), "w") as f:
                    f.write(good + good)  # two seed blocks in one file
            with open(os.path.join(cells, "another-campaign.txt"), "w") as f:
                f.write("no provenance\n")
            if change:
                with open(os.path.join(cells, names[0]), "w") as f:
                    f.write(change)
            return validate(plan, no_github, cells=cells, **kw)

        code, out = go()
        expect(code == 0 and f"ok, {len(names)} cell file(s), {2 * len(names)} ##PROV##" in out,
               "cells-ok", (code, out))  # fmt: skip
        for change, why in (  # each on the first of two blocks: every line is read
            (good.replace(CORE, CORE2) + good, f"dependencies swarm-core {CORE2}, not {CORE}"),
            (good.replace(f"modules={mods}", "") + good, "dependencies not named"),
            (good.replace(f"commit={SHA}", f"commit={SHA2}") + good, f"commit {SHA2}, not {SHA}"),
            (good.replace(f"image={IMAGE}", f"image={IMAGE2}") + good, "image digest"),
            ("##RUN## 1 anthocnet 1.0\n", "no ##PROV## line"),
        ):
            code, _ = go(change)
            expect(str(code).startswith(f"validate: {names[0]}: ") and why in str(code)
                   and "\n" not in str(code), "cells-bad", (why, code))  # fmt: skip
        code, out = go(
            good.replace(f"modules={mods}", "").replace(f"base={IMAGE}", f"base={IMAGE2}")
        )
        expect(code == 0, "cells-prebuilt", (code, out))
        go()
        os.remove(os.path.join(cells, names[-1]))
        code, _ = validate(plan, no_github, cells=cells)
        expect(f"{names[-1]}: not read" in str(code), "cells-missing", code)
        code, _ = go(plan=plan_of(d))
        expect("names no dependencies" in str(code), "cells-none-named", code)
        # a rolling image: held to the digest the campaign recorded, refused without it
        work = os.path.join(d, "w")
        code, _ = go(plan=rolling_of(d, dependencies=PINS), work=work)
        expect("no digest recorded" in str(code), "cells-tag-unrecorded", code)
        # an unrecorded tag of an arm that --arm leaves out does not matter (#601's review)
        pins = {"control": {"image": IMAGE}}
        for arm in ("control", "quiet"):
            code, out = go(plan=rolling_of(d, dependencies=PINS, pins=pins), work=work, arm=arm)
            expect((code == 0 and ": ok" in out) if arm == "control" else
                   "no digest recorded" in str(code), f"cells-tag-arm-{arm}", (code, out))  # fmt: skip
        cp.save_state(work, {"images": {TAG: IMAGE}})
        code, out = go(plan=rolling_of(d, dependencies=PINS), work=work)
        expect(code == 0 and ": ok" in out, "cells-tag-recorded", (code, out))
        cp.save_state(work, {"images": {TAG: IMAGE2}})
        code, _ = go(plan=rolling_of(d, dependencies=PINS), work=work)
        expect("image digest" in str(code), "cells-tag-other", code)


@case("validate: the plan's dependencies and lock against the caller's (#454)")
def _validate():
    if no_yaml():
        return
    with tempfile.TemporaryDirectory() as d:
        work = os.path.join(d, "w")
        core = "7" * 40
        locks = {
            ("swarm-routing/AntHocNet", SHA): lock("swarm-routing/swarm-core", core),
            (ADAPTER, CORE): lock("swarm-routing/swarm-core", core),
        }

        def go(plan, caller=PIN_CALLER, locks=locks, **kw):
            fake = FakeGh(caller=caller)
            fake.locks = locks
            return validate(plan, fake, work=work, **kw)

        code, out = go(plan_of(d, dependencies=PINS))
        expect(code == 0 and f"control,quiet\tswarm-core\t{CORE}" in out and ": ok" in out,
               "in-step", (code, out))  # fmt: skip
        code, out = go(plan_of(d))
        expect(code == 0 and "names no dependencies" in out, "none-named", (code, out))
        code, _ = go(plan_of(d), require_dependencies=True)
        expect("names no dependencies" in str(code), "none-required", code)
        code, out = go(plan_of(d, dependencies=PINS), require_dependencies=True)
        expect(code == 0 and ": ok" in out, "required", (code, out))
        code, _ = go(plan_of(d, dependencies=dict(PINS, **{"swarm-core": CORE2})))
        expect(f"builds swarm-core {CORE}, not {CORE2}" in str(code), "stale", code)
        code, _ = go(plan_of(d, dependencies={"swarm-core": CORE}))
        expect(f"routing-bench {BENCH}, not -" in str(code), "one-missing", code)
        # the source_sha's own lock against the swarm-core its cells would build
        old = dict(locks)
        old["swarm-routing/AntHocNet", SHA] = lock("swarm-routing/swarm-core", "8" * 40)
        code, _ = go(plan_of(d, dependencies=PINS), locks=old)
        expect(f"locks swarm-core {'8' * 40}, its cells build {core} through {ADAPTER}"
               in str(code), "stale-lock", code)  # fmt: skip
        old["swarm-routing/AntHocNet", SHA] = lock(ADAPTER, CORE)  # locks the module itself
        expect(go(plan_of(d), locks=old)[0] == 0, "same-repository", "")
        code, out = go(plan_of(d), locks={})  # a commit older than the file: said
        expect(code == 0 and "swarm-core not compared" in out, "no-lock", (code, out))
        own = {k: v for k, v in locks.items() if k[0] != ADAPTER}  # another repository's: said
        code, out = go(plan_of(d), locks=own)
        expect(code == 0 and "swarm-core not compared" in out, "adapter-unreadable", (code, out))
        # one arm of two on a stale commit: named
        both = dict(locks)
        both["swarm-routing/AntHocNet", SHA2] = lock("swarm-routing/swarm-core", "8" * 40)
        code, _ = go(plan_of(d, pins={"quiet": {"source_sha": SHA2}}), locks=both)
        expect("quiet: source_sha" in str(code) and "control:" not in str(code), "arm", code)
        if not no_yaml():  # a prebuilt image: the caller builds nothing for it
            wrong = plan_of(d, dependencies={"swarm-core": CORE2})
            code, out = go(wrong, caller=BOTH_CALLER, locks={})
            expect(code == 0 and "builds no dependency" in out, "prebuilt", (code, out))
        for bad in ({}, [], {"swarm-core": "abc"}, {"swarm-core": 1}, None):
            try:
                plan_of(d, dependencies=bad)
            except SystemExit as e:
                expect("dependencies is a mapping" in str(e), "format", e)
            else:
                expect(False, "format-accepted", bad)
        if not no_yaml():  # a module name YAML reads as a number
            path = os.path.join(d, "number.yaml")
            with open(path, "w") as f:
                f.write(
                    json.dumps(dict(PLAN, dependencies={"1": CORE})).replace('"1": "c', '1: "c')
                )
            try:
                cp.load_plan(path)
            except SystemExit as e:
                expect("dependencies is a mapping" in str(e), "number", e)
            else:
                expect(False, "number-accepted", "")
        # a build job that names no dependency is not a prebuilt one
        none = PIN_CALLER.split("      dependencies:")[0]
        code, _ = go(plan_of(d, dependencies=PINS), caller=none)
        expect(f"swarm-core -, not {CORE}" in str(code), "build-without", code)
        # a job switched off builds nothing: its other commits are not the caller's
        old_job = PIN_CALLER.split("jobs:\n")[1].replace(CORE, CORE2)
        for off in ("false", "${{ false }}", "'false'  # retired"):
            job = old_job.replace("  cell:\n", f"  # the old one\n  old:\n    if: {off}\n")
            code, out = go(plan_of(d, dependencies=PINS), caller=PIN_CALLER + job)
            expect(code == 0 and CORE2 not in out, "job-off", (off, code, out))
        # a step switched off leaves its job on
        on = old_job.replace("  cell:\n", "  b:\n    steps:\n      - run: x\n        if: false\n")
        code, _ = go(plan_of(d, dependencies=PINS), caller=PIN_CALLER + on)
        expect("different dependencies" in str(code), "job-on", code)
        # a caller that is not understood is refused, never taken as prebuilt
        two = old_job.replace("  cell:\n", "  b:\n")
        for name, text, want in (
            ("not-a-workflow", "a: b", "not a workflow"),
            ("no-active-job", PIN_CALLER.replace("  cell:\n", "  cell:\n    if: false\n"),
             "no active job"),
            ("not-a-locator", PIN_CALLER.replace(CORE, "main"), "is not name=owner/repo@<commit>"),
            ("two-sets", PIN_CALLER + two, "name different dependencies"),
        ):  # fmt: skip
            code, _ = go(plan_of(d, dependencies=PINS), caller=text)
            expect("nothing known" in str(code) and want in str(code), name, code)
        kept, sys.modules["yaml"] = sys.modules["yaml"], None
        try:
            code, _ = go(plan_of(d, dependencies=PINS))
            expect("PyYAML is not installed" in str(code), "no-yaml", code)
        finally:
            sys.modules["yaml"] = kept
        # a frozen campaign is compared at its tag, not at the branch
        cp.save_state(work, {"ref": {"tag": "campaign/vtest"}})
        fake = FakeGh(caller=PIN_CALLER.replace(CORE, CORE2))
        fake.callers["campaign/vtest"], fake.locks = PIN_CALLER, locks
        code, _ = validate(plan_of(d, freeze=True, dependencies=PINS), fake, work=work)
        expect(code == 0, "frozen", code)


@case("dispatch, collect: a plan's dependencies are held (#454)")
def _held_dependencies():
    if no_yaml():
        return
    with tempfile.TemporaryDirectory() as d:
        stale = plan_of(d, freeze=True, dependencies=dict(PINS, **{"swarm-core": CORE2}))
        for kw in ({}, {"dry_run": True}):
            fake, work = FakeGh(caller=PIN_CALLER), os.path.join(d, "w")
            err = dispatch(stale, work, fake, **kw)
            expect("dispatch refused: the plan's dependencies" in err and not fake.dispatched
                   and not fake.tags and not os.path.exists(work), "refused", err)  # fmt: skip
        plan = plan_of(d, dependencies=PINS)
        fake = FakeGh(caller=PIN_CALLER, modules=f"anthocnet@{SHA},{DEPS.rstrip(',')}")
        err = dispatch(plan, os.path.join(d, "ok"), fake)
        expect(len(fake.dispatched) == 2, "sent", err)
        # the commit the tag will name is the one checked, not the branch's file
        fake = FakeGh(caller=PIN_CALLER)
        fake.callers[fake.heads["main"]] = PIN_CALLER.replace(CORE, CORE2)
        err = dispatch(plan_of(d, freeze=True, dependencies=PINS), os.path.join(d, "mv"), fake)
        expect("dispatch refused" in err and not fake.tags and not fake.dispatched, "moved", err)
        fake = FakeGh(caller=PIN_CALLER, modules=f"anthocnet@{SHA},{DEPS.rstrip(',')}")
        real, seen = fake, []

        def moving(*args, **kw):
            out = real(*args, **kw)
            if "/commits/" in args[0]:  # a push lands right after the commit is read
                seen.append(out.strip())
                fake.heads["main"] = "b" * 40
            return out

        err = dispatch(plan_of(d, freeze=True, dependencies=PINS), os.path.join(d, "mv2"), moving)
        expect(seen == ["a" * 40] and list(fake.tags.values()) == seen, "one-commit", (seen, err))
        # freeze switched off mid-campaign: checked at the ref the cells are sent to
        work = os.path.join(d, "thaw")
        os.makedirs(work)
        cp.save_state(work, {"ref": {"branch": "main", "sha": "a" * 40, "tag": "campaign/vtest"}})
        fake = FakeGh(caller=PIN_CALLER.replace(CORE, CORE2))
        fake.callers["campaign/vtest"] = PIN_CALLER
        err = dispatch(plan, work, fake)
        expect("dispatch refused" in err and "at main" in err and not fake.dispatched, "thaw", err)
        # a declared dependency at the commit under test (a monorepo) is kept
        got = cp.deps_of({"modules": f"anthocnet@{SHA},swarm-core@{SHA}"}, SHA, PINS)
        expect(got == {"swarm-core": SHA}, "same-commit", got)
        # the first collected cell does not decide: the plan does
        src, out, work = (os.path.join(d, x) for x in ("src", "out", "c"))
        log_file(work, "quiet/sat\t13\n")
        write_run(src, "quiet/sat", "##RUN## 1 anthocnet 99\n" + prov(deps=DEPS2))
        code, err = collect(plan, work, src, out, arm="quiet")
        expect(code == 1 and f"swarm-core {CORE2}, not {CORE} (the plan)" in err
               and "state.json" not in err and not os.listdir(out), "collect", err)  # fmt: skip
        write_run(src, "quiet/sat", "##RUN## 1 anthocnet 99\n" + prov(deps=DEPS))
        code, err = collect(plan, work, src, out, arm="quiet")
        expect(code == 0 and len(os.listdir(out)) == 1, "collect-ok", err)
        # no modules=: a build cell is not shown to hold the plan's set
        bare = f"##PROV## commit={SHA} ref=main run_id=1 attempt=1 image={IMAGE}"
        write_run(src, "quiet/sat", f"##RUN## 1 anthocnet 99\n{bare}\n")
        code, err = collect(plan, work, src, out, arm="quiet")
        expect(code == 1 and "dependencies not named" in err and "renamed sat-vtest-quiet.txt.rejected" in err,
               "collect-unnamed", (code, err))  # fmt: skip
        # its image is not its base: prebuilt, exempt whatever its image was built from
        base = "ghcr.io/swarm-routing/ns3-dev:t@sha256:" + "e" * 64
        write_run(
            src, "quiet/sat", f"##RUN## 1 anthocnet 99\n{bare} base={base} modules={DEPS2}x@{SHA}\n"
        )
        code, err = collect(plan, work, src, out, arm="quiet")
        expect(code == 0, "collect-prebuilt", (code, err))
        same = f"ghcr.io/swarm-routing/ns3-dev:t@{IMAGE.rpartition('@')[2]}"  # build mode
        write_run(
            src, "quiet/sat", f"##RUN## 1 anthocnet 99\n{bare} base={same} modules={DEPS2}x@{SHA}\n"
        )
        code, err = collect(plan, work, src, out, arm="quiet")
        expect(code == 1 and f"swarm-core {CORE2}" in err, "collect-build-mode", (code, err))


@case("runs.tsv: rows appended while a collect --redispatch rewrites it survive (#574)")
def _log_lock():
    import threading

    with tempfile.TemporaryDirectory() as d:
        log_file(d, "gone\t1\n")
        with cp.log_lock(d):
            t = threading.Thread(target=cp.append_log, args=(d, "new", 2))
            t.start()
            t.join(0.3)
            expect(t.is_alive(), "append-waits", "the append did not wait for the lock")
            cp.write_log(d, {k: v for k, v in cp.read_log(d).items() if k != "gone"})
        t.join()
        expect(cp.read_log(d) == {"new": "2"}, "append-kept", cp.read_log(d))


@case("collect: a timed-out run's stub, or no ##PROV##, is not a result")
def _collect_stub():
    with tempfile.TemporaryDirectory() as d:
        plan = plan_of(d)
        src, out, work = (os.path.join(d, x) for x in ("src", "out", "w"))
        log_file(work, "quiet/vanet-s1\t11\nquiet/vanet-s5\t12\nquiet/sat\t13\n")
        write_run(src, "quiet/vanet-s1", "##RUN## 1 anthocnet 40\n" + prov())
        write_run(src, "quiet/vanet-s5", prov())
        write_run(src, "quiet/sat", "##RUN## 1 anthocnet 99\n")
        old = os.path.join(out, "vanet-vtest-quiet.txt")
        os.makedirs(out)
        open(old, "w").close()  # an earlier collect's
        code, err = collect(plan, work, src, out)
        expect(code == 1 and os.listdir(out) == ["vanet-vtest-quiet.txt.rejected"], "stub",
               os.listdir(out))  # fmt: skip
        expect("quiet/vanet-s5\trun 12\tno result rows" in err and "quiet/sat\trun 13\tno ##PROV## line" in err
               and "SKIP vanet-vtest-quiet.txt: 1 of 2" in err, "stub-listed", err)  # fmt: skip


@case("collect: a cell with a block still running is skipped, not rejected")
def _collect_partial():
    with tempfile.TemporaryDirectory() as d:
        plan = plan_of(d)
        src, out, work = (os.path.join(d, x) for x in ("src", "out", "w"))
        log_file(work, "quiet/vanet-s1\t11\nquiet/vanet-s5\t12\n")
        write_run(src, "quiet/vanet-s1", "##RUN## 1 anthocnet 40\n" + prov())
        code, err = collect(plan, work, src, out, arm="quiet")
        expect(code == 0 and "SKIP vanet-vtest-quiet.txt: 1 of 2" in err, "partial", (code, err))
        expect("not checked now" not in err, "partial-no-file", err)
        # what an earlier collect wrote stays, and is said to be unchecked
        old = os.path.join(out, "vanet-vtest-quiet.txt")
        open(old, "w").close()
        code, err = collect(plan, work, src, out, arm="quiet")
        expect(code == 0 and os.path.exists(old) and f"{old} is an earlier collect's, not checked "
               "now" in err, "partial-old-file", (code, err))  # fmt: skip


@case("collect: a run without every seed of every protocol is rejected, its seeds named (#604)")
def _collect_whole():
    with tempfile.TemporaryDirectory() as d:
        plan = plan_of(d)
        src, out, work = (os.path.join(d, x) for x in ("src", "out", "w"))
        log = {"control/sat": "10", "control/vanet-s1": "11", "control/vanet-s5": "12", "quiet/sat": "13"}  # fmt: skip
        log_file(work, "".join(f"{k}\t{v}\n" for k, v in log.items()))
        for label in log:
            write_run(src, label, "##RUN## 0 x 1\n" + prov())
        code, err = collect(plan, work, src, out)
        expect(code == 0 and "warning" not in err, "whole", (code, err))
        # Cut off after seed 6 of the first protocol; the satellite job (its
        # program has no --firstRun) after the first protocol.
        write_run(src, "control/vanet-s5", "##RUN## 5 anthocnet 1\n##RUN## 6 anthocnet 1\n" + prov(),
                  whole=False)  # fmt: skip
        write_run(src, "control/sat", "".join(f"##RUN## {s} anthocnet 1\n" for s in (1, 2, 3)) + prov(),
                  whole=False)  # fmt: skip
        write_run(src, "quiet/sat", "##RUN## 1 anthocnet x\n" + prov(), whole=False)
        code, err = collect(plan, work, src, out)
        expect(code == 1 and "control/vanet-s5\trun 12\tanthocnet lacks 2 of 4 seeds (7, 8); "
               "aodv lacks 4 of 4 seeds (5, 6, 7, 8)\n" in err
               and "control/sat\trun 10\taodv lacks 3 of 3 seeds (1, 2, 3)\n" in err
               and "quiet/sat\trun 13\ta damaged result row: " in err, "short", (code, err))  # fmt: skip
        # verdicts must not read what an earlier collect wrote for these cells
        expect(sorted(os.listdir(out)) == [f"{n}.txt.rejected" for n in
               ("sat-vtest-quiet", "sat-vtest", "vanet-vtest")], "short-old", os.listdir(out))  # fmt: skip
        collect(plan, work, src, out, redispatch=True)
        expect(cp.read_log(work) == {"control/vanet-s1": "11"}, "short-drop", cp.read_log(work))


@case("collect: seeds come from ##CONFIG## when the flags name none, else a warning (#604)")
def _collect_undeclared():
    config = "##CONFIG## harness=leo-walker runs=2 firstRun=3 protocols=aodv,olsr sagin=1\n"
    rows = "".join(f"##RUN## {s} {p} 1\n" for s in (3, 4) for p in ("aodv", "olsr"))
    # A flag of the job's own wins over the ##CONFIG## line, one by one: the old
    # run of a block cut anew must not vouch for its old seeds.
    for args, block, protos in (("", {3, 4}, ("aodv", "olsr")), ("--runs=2", {1, 2}, ("aodv", "olsr")),
                                ("--runs=1 --firstRun=3", {3}, ("aodv", "olsr")),
                                ("--protocols=aodv", {3, 4}, ("aodv",)),
                                ("--runs=0 --protocols=aodv", {3, 4}, ("aodv",))):  # fmt: skip
        got = cp.declared_seeds(args, config + rows)
        expect(got == dict.fromkeys(protos, block), "config-seeds", (args, got))
        expect(cp.declared_seeds(args, rows) is None, "no-seeds", args)
    # In plain numbers, not from the function every_seed() also uses; the harness
    # skips an empty name.
    flags = "--runs=4 --firstRun=5 --protocols=anthocnet,,aodv,"
    want = cp.declared_seeds(flags, "")
    expect(want == {"anthocnet": {5, 6, 7, 8}, "aodv": {5, 6, 7, 8}}, "seeds", want)
    ran = "".join(f"##RUN## {s} {p} 1\n" for s in (5, 6, 7, 8) for p in ("anthocnet", "aodv"))
    expect(cp.seeds_problem(want, ran) == "", "seeds-whole", ran)
    expect(cp.declared_seeds("--runs=1 --protocols=,", "") is None, "no-names", "")
    expect(cp.declared_seeds("--runs=1 --protocols=dsdv", config) == {"dsdv": {1}}, "flags-win", "")
    cells = {"old": {"workflow": "benchmark-cell.yml", "inputs": {"args": "--time=9"}}}
    for text, problem in ((rows, "warning"), (config + rows + "##RUN## 5 olsr 1\n", "olsr has seeds that are not the job's (5)"), (config + rows, ""), ("##BENCH## aodv 1\n", "warning"),
                          (config + rows[:rows.rindex("##RUN##")], "olsr lacks 1 of 2 seeds (4)")):  # fmt: skip
        with tempfile.TemporaryDirectory() as d:
            plan = plan_of(d, cells=cells, jobs=[{"arms": ["control"], "cells": "*"}])
            src, out, work = (os.path.join(d, x) for x in ("src", "out", "w"))
            log_file(work, "control/old\t11\n")
            write_run(src, "control/old", text + prov(), whole=False)
            code, err = collect(plan, work, src, out)
            expect(problem in err and (problem != "" or "warning" not in err)
                   and code == ("olsr" in problem), "undeclared", (code, err))  # fmt: skip


def gh_runs(states, texts):
    """A gh whose runs have these (status, conclusion) and result files; both are read at each call."""

    def fake(*args, **_k):
        rid, _, what = args[0].split("/actions/")[1].split("/", 1)[1].partition("/")
        if args[0].endswith("/zip"):
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as z:
                z.writestr("results.txt", texts[rid])
            return buf.getvalue()
        if what == "artifacts":
            found = [{"id": int(rid), "name": "benchmark-cell"}] if rid in texts else []
            return json.dumps({"artifacts": found})
        return json.dumps(dict(zip(("status", "conclusion"), states[rid])))

    return fake


@case("collect: a run that did not succeed is rejected, one still running is kept (#604)")
def _collect_conclusion():
    states = {"11": ("completed", "failure"), "12": ("in_progress", None), "13": ("completed", "timed_out")}  # fmt: skip

    texts = {}
    cp.gh = gh_runs(states, texts)
    with tempfile.TemporaryDirectory() as d:
        plan, out, work = plan_of(d), os.path.join(d, "out"), os.path.join(d, "w")
        log_file(work, "quiet/vanet-s1\t11\nquiet/vanet-s5\t12\nquiet/sat\t13\n")
        # Every seed is there, and the run failed all the same.
        texts["11"] = every_seed(args_of("quiet/vanet-s1"), prov())
        code, err = collect(plan, work, None, out, redispatch=True)
        expect(code == 1 and os.listdir(out) == [], "conclusion", (code, err))
        expect("quiet/vanet-s1\trun 11\tthe run is failure, not success\n" in err
               and "quiet/sat\trun 13\tthe run is timed_out, not success; no results to "
               "read for its seeds 1 to 3\n" in err
               and "smaller seed blocks" in err
               and "quiet/vanet-s5: run 12 is in_progress\n" in err, "conclusion-why", err)  # fmt: skip
        expect(cp.read_log(work) == {"quiet/vanet-s5": "12"}, "conclusion-log", cp.read_log(work))
        # A block that is not ready does not hide the next one, nor keep the
        # file an earlier collect wrote for the cell.
        states.update({"11": ("in_progress", None), "12": ("completed", "failure")})
        texts["12"] = "##RUN## 5 anthocnet 1\n##RUN## 6 anthocnet 1\n" + prov()
        old = os.path.join(out, "vanet-vtest-quiet.txt")
        for first in ("quiet/vanet-s1\t11\n", ""):  # still running; not sent
            log_file(work, first + "quiet/vanet-s5\t12\n")
            open(old, "w").close()
            code, err = collect(plan, work, None, out, redispatch=True)
            expect("run 12\tthe run is failure, not success; anthocnet lacks 2 of 4 seeds (7, 8)" in err
                   and not os.path.exists(old) and "quiet/vanet-s5" not in cp.read_log(work),
                   "conclusion-next", (first, err))  # fmt: skip
        # Re-run on GitHub under the same id: its new results are read, not the failed ones.
        log_file(work, "quiet/vanet-s1\t11\nquiet/vanet-s5\t12\n")
        states.update({"11": ("completed", "success"), "12": ("completed", "success")})
        texts["12"] = every_seed(args_of("quiet/vanet-s5"), prov())
        code, err = collect(plan, work, None, out, arm="quiet")
        expect("run 12" not in err and os.path.exists(old), "conclusion-rerun", (code, err))


@case(
    "collect: a successful run without its artifact is dropped, a silent GitHub drops none (#603)"
)
def _collect_lost():
    states = {"11": ("completed", "success"), "12": ("completed", "success")}
    with tempfile.TemporaryDirectory() as d:
        plan, out, work = plan_of(d), os.path.join(d, "out"), os.path.join(d, "w")
        plan["dependencies"] = {"swarm-core": CORE}
        log_file(work, "quiet/vanet-s1\t11\nquiet/vanet-s5\t12\n")
        os.makedirs(out)
        old = os.path.join(out, "vanet-vtest-quiet.txt")
        open(old, "w").close()

        def silent(*args, **_k):
            if args[0].endswith("/artifacts"):
                raise RuntimeError("gh api: HTTP 502")
            return json.dumps({"status": "completed", "conclusion": "success"})

        cp.gh = silent
        code, err = collect(plan, work, None, out, arm="quiet", redispatch=True)
        expect(len(cp.read_log(work)) == 2 and "HTTP 502" in err and code == 0, "lost-502", err)
        whole = gh_runs(states, {})
        listed = {"id": 12, "name": "benchmark-cell", "expired": True}

        def gone(*args, **k):  # 11 has no artifact, 12 an expired one
            if args[0].endswith("/runs/12/artifacts"):
                return json.dumps({"artifacts": [listed]})
            return whole(*args, **k)

        cp.gh = gone
        code, err = collect(plan, work, None, out, arm="quiet", redispatch=True)
        expect(code == 1 and "run 11 has no artifact" in err and "run 12 has no artifact" in err
               and cp.read_log(work) == {}, "lost", (code, err))  # fmt: skip
        # Nothing says that what was collected from them then was wrong.
        expect(os.path.exists(old) and "smaller seed blocks" not in err, "lost-kept", err)
        got = cp.read_dropped(work)
        expect(got == {"11": "lost", "12": "lost"}, "lost-recorded", got)


@case(
    "dispatch: a run that a killed dispatch left is not sent twice, nor a foreign one taken (#603)"
)
def _dispatch_killed():
    with tempfile.TemporaryDirectory() as d:
        plan, title = plan_of(d), "vtest/control/grid"
        for caller in (CALLER, KEY_CALLER):
            work = os.path.join(d, "keyed" if caller == KEY_CALLER else "plain")
            fake = FakeGh(caller=caller, modules=KEY_MODULES if caller == KEY_CALLER else "")
            dispatch(plan, work, fake, arm="control", cap=99)
            total, log = len(fake.dispatched), cp.read_log(work)
            rid = int(log["control/grid"])
            run = next(r for r in fake.runs if r["id"] == rid)
            expect(run["display_title"] == title, "killed-title", run)
            lines = [
                f"{k}\t{v}\n" for k, v in log.items() if k not in ("control/grid", "control/sat")
            ]
            log_file(work, "".join(lines))  # neither line was written; grid's run is active
            sat = next(r for r in fake.runs if r["id"] == int(log["control/sat"]))
            sat.update(status="completed", conclusion="failure")
            fake.cells.pop(sat["id"], None)
            for status in ("queued", "requested", "in_progress"):
                run["status"] = status
                err = dispatch(plan, work, fake, arm="control", cap=99, dry_run=True)
                expect(f"control/grid (run {rid})" in err, "killed-dry-run", err)
                # Stopped at the cap, it still names the cell it held back.
                if status == "queued":  # later, the other cell is sent
                    err = dispatch(plan, work, fake, arm="control", cap=1, code=True)
                    expect(err.endswith("exit 1"), "killed-cap-exit", err)
                    expect("cap 1 reached" in err and f"control/grid (run {rid})" in err
                           and len(fake.dispatched) == total, "killed-cap", err)  # fmt: skip
                err = dispatch(plan, work, fake, arm="control", cap=99)
                # The other job, whose run failed, is sent; this one waits.
                expect(f"1 job(s) not sent: control/grid (run {rid})" in err
                       and "control/grid" not in cp.read_log(work)
                       and "control/sat" in cp.read_log(work)
                       and len(fake.dispatched) == total + 1, "killed-active", err)  # fmt: skip
            # Finished: the very cell is taken, whatever its caller forwards.
            job = next(j for j in cp.jobs(plan) if j[0] == "control/grid")
            harness, args, _v = cp.legacy_command(job[3], job[4], plan["program"])
            sha, image = cp.pin(plan, "control")
            if caller == CALLER:
                good = every_seed(
                    args, f"##ARGS## {harness} {args}\n" + prov(sha, image, deps=DEPS)
                )
                fake.cells[rid] = ("benchmark-cell", good)
            run.update(status="completed", conclusion="success")
            if caller == CALLER:
                for bad in (good.replace(sha, "9" * 40), good.replace("##ARGS## ", "##ARGS## x"),
                            good.replace("##RUN## 1 ", "##RUN## 999 ")):  # fmt: skip
                    fake.cells[rid] = ("benchmark-cell", bad)
                    shutil.rmtree(os.path.join(work, "artifacts"), ignore_errors=True)
                    other = os.path.join(d, "other")
                    shutil.rmtree(other, ignore_errors=True)
                    shutil.copytree(work, other)
                    dispatch(plan, other, fake, arm="control", cap=99)
                    sent = cp.read_log(other)["control/grid"]
                    expect(sent != str(rid), "killed-foreign", sent)
                    fake.runs.pop()
                # Another dependency set than the campaign's: `collect` would drop it again.
                fake.cells[rid] = ("benchmark-cell", good)
                shutil.rmtree(other)
                shutil.copytree(work, other)
                state = cp.load_state(other)
                cp.save_state(other, {**state, "deps": {"swarm-core": "e" * 40}})
                dispatch(plan, other, fake, arm="control", cap=99)
                expect(cp.read_log(other)["control/grid"] != str(rid), "killed-deps", "")
                fake.runs.pop()
            total = len(fake.dispatched)
            err = dispatch(plan, work, fake, arm="control", cap=99)
            expect(cp.read_log(work)["control/grid"] == str(rid) and len(fake.dispatched) == total,
                   "killed-finished", (cp.read_log(work), rid, err))  # fmt: skip


@case("dispatch: GitHub's run list lags behind a dispatch (#619)")
def _run_id():
    slept, sleep = [], cp.time.sleep
    cp.time.sleep = slept.append
    try:
        with tempfile.TemporaryDirectory() as d:
            plan = plan_of(d)
            fake, work = FakeGh(caller=KEY_CALLER, modules=KEY_MODULES), os.path.join(d, "id")
            fake.lags = True
            dispatch(plan, work, fake, arm="control", cap=99)
            log = cp.read_log(work)
            titles = {str(r["id"]): r["display_title"] for r in fake.runs}
            expect(len(log) == len(fake.dispatched) > 1 and not slept
                   and all(titles[r] == f"vtest/{k}" for k, r in log.items()),
                   "run-id", (log, titles, slept))  # fmt: skip

            fake, work = FakeGh(caller=KEY_CALLER, modules=KEY_MODULES), os.path.join(d, "name")
            fake.answers_id = False
            dispatch(plan, work, fake, arm="control", cap=99)
            expect(cp.read_log(work).keys() == log.keys(), "run-id-by-name", cp.read_log(work))

            # No id, and a list that lags for longer than dispatch waits: held, then taken.
            fake, work = FakeGh(caller=KEY_CALLER, modules=KEY_MODULES), os.path.join(d, "lag")
            fake.answers_id, fake.lags = False, True
            try:
                dispatch(plan, work, fake, arm="control", cap=99)
                expect(False, "run-id-none", "no error")
            except RuntimeError as e:
                expect("no new run appeared" in str(e), "run-id-none", e)
            run = fake.runs[-1]
            label = run["display_title"].removeprefix("vtest/")
            expect(cp.read_log(work) == {}, "run-id-unlogged", cp.read_log(work))
            fake.answers_id, fake.lags, run["status"] = True, False, "queued"
            err = dispatch(plan, work, fake, arm="control", cap=99)
            expect(f"{label} (run {run['id']})" in err and len(fake.dispatched) == len(log),
                   "run-id-held", err)  # fmt: skip
            run.update(status="completed", conclusion="success")
            dispatch(plan, work, fake, arm="control", cap=99)
            expect(cp.read_log(work)[label] == str(run["id"]) and len(fake.dispatched) == len(log),
                   "run-id-taken", cp.read_log(work))  # fmt: skip

            # The cap counts what this call sent and the list does not show.
            fake, work = FakeGh(caller=KEY_CALLER, modules=KEY_MODULES), os.path.join(d, "cap")

            def queued(*args, **k):
                if "status=" in args[0] and "per_page=1" in args[0].split("&"):
                    return "0\n"
                if re.search(r"/actions/runs/\d+$", args[0]):
                    return json.dumps({"status": "queued", "conclusion": None})
                return fake(*args, **k)

            err = dispatch(plan, work, queued, arm="control", cap=1)
            expect("cap 1 reached" in err and len(cp.read_log(work)) == 1, "run-id-cap", err)
    finally:
        cp.time.sleep = sleep


@case("dispatch: which run of a cell's name may be taken, and which holds it back (#603)")
def _own_runs():
    def check(rid):
        if rid == 5:
            raise cp.Unusable("run 5 has no artifact")
        return "another commit" if rid == 4 else ""

    runs = [{"id": i, "display_title": "t", "conclusion": "success"} for i in range(1, 7)]
    runs[1]["conclusion"] = "failure"
    # 6 is logged, 5 lost its artifact, 4 is another version's: the newest left is 3.
    got = cp.unkeyed_run(runs, "t", {"a/b": "6"}, check)
    expect(got == 3, "own-newest", got)
    expect(cp.unkeyed_run(runs[1:2] + runs[3:], "t", {"a/b": "6"}, check) is None, "own-none", "")
    got = cp.unkeyed_run(runs, "t", {"a/b": "6"}, check, {"3": "rejected"})
    expect(got == 1, "own-dropped", got)

    pages = {("requested", "1"): [],
             ("queued", "1"): [{"id": i, "display_title": "x"} for i in range(100)],
             ("queued", "2"): [{"id": 200, "display_title": "t"}],
             ("in_progress", "1"): [{"id": 150, "display_title": "t"}]}  # fmt: skip

    def listing(url, **_k):
        q = dict(x.split("=") for x in url.split("?")[1].split("&"))
        return json.dumps({"workflow_runs": pages[q["status"], q["page"]]})

    cp.gh = listing
    active = cp.active_titled("o/r", "w.yml")
    expect(active["t"] == [200, 150], "active-pages", active["t"])
    expect(cp.unlogged(active, "t", {"a/b": "200"}) == 150, "active-logged", "")

    cp.gh = lambda url, *_a: "1\n" if "status=requested" in url else "0\n"
    expect(cp.active_runs("o/r", "w.yml") == 1, "active-requested", "")

    # The dependencies the plan names decide, whatever state.json recorded.
    with tempfile.TemporaryDirectory() as d:
        write_run(os.path.join(d, "artifacts"), "7", prov(deps=f"swarm-core@{CORE},"), whole=False)
        for commit, why in ((CORE, ""), (CORE2, "(the plan)")):
            plan = {"dependencies": {"swarm-core": commit}}
            got = cp.own_deps_problem(plan, {"deps": {"swarm-core": CORE2}}, d, 7, SHA)
            expect(why in got and bool(got) == bool(why), "own-deps", got)


@case("dispatch: a run that collect --redispatch dropped is not taken for its cell again (#603)")
def _dropped_runs():
    with tempfile.TemporaryDirectory() as d:
        plan = plan_of(d)
        for caller in (CALLER, KEY_CALLER):
            work = os.path.join(d, "keyed" if caller == KEY_CALLER else "plain")
            fake = FakeGh(caller=caller, modules=KEY_MODULES if caller == KEY_CALLER else "")
            dispatch(plan, work, fake, arm="control", cap=99)
            log = cp.read_log(work)
            rid = log["control/grid"]
            for r in fake.runs:
                r.update(status="completed", conclusion="success")
            # Its results stay on GitHub, and lack a seed: dispatch must not find them again.
            name, text = fake.cells.get(int(rid), ("benchmark-cell", ""))
            text = text.replace("##RUN## 1 ", "##RUN## 999 ") or "##RUN## 1 anthocnet 1\n"
            fake.cells[int(rid)] = (name, text)
            cp.drop_runs(work, {("control/grid", rid): "rejected"})
            expect(cp.read_log(work) == {k: v for k, v in log.items() if k != "control/grid"}
                   and cp.read_dropped(work) == {rid: "rejected"}, "dropped-row", "")  # fmt: skip
            total = len(fake.dispatched)
            err = dispatch(plan, work, fake, arm="control", cap=99)
            expect(len(fake.dispatched) == total + 1
                   and cp.read_log(work)["control/grid"] not in ("", rid), "dropped", err)  # fmt: skip


@case("dispatch: the first run it finds sets the campaign's dependencies (#603)")
def _found_deps():
    with tempfile.TemporaryDirectory() as d:
        plan, work, fake = plan_of(d), os.path.join(d, "w"), FakeGh()
        sha, image = cp.pin(plan, "control")
        dispatch(plan, work, fake, arm="control", cap=99)
        log = cp.read_log(work)
        log_file(work, "")
        for (label, *_x, wf, inp), deps in zip(
            [j for j in cp.jobs(plan) if j[2] == "control"], (DEPS, DEPS2, DEPS, DEPS)
        ):
            harness, args, _v = cp.legacy_command(wf, inp, plan["program"])
            text = f"##ARGS## {harness} {args}\n" + prov(sha, image, deps=deps)
            text += "" if "--runs" in args else "##BENCH## anthocnet 1\n"
            fake.cells[int(log[label])] = ("benchmark-cell", every_seed(args, text) or text)
        for r in fake.runs:
            r.update(status="completed", conclusion="success")
        total = len(fake.dispatched)
        err = dispatch(plan, work, fake, arm="control", cap=99)
        now = cp.read_log(work)
        expect(cp.load_state(work)["deps"]["swarm-core"] == CORE, "found-deps", err)
        expect([k for k in log if now[k] != log[k]] == [list(log)[1]]
               and len(fake.dispatched) == total + 1, "found-deps-other", (log, now))  # fmt: skip


@case("collect: a failed run that declares no seeds says so (#604)")
def _collect_failed_undeclared():
    with tempfile.TemporaryDirectory() as d:
        plan = plan_of(
            d,
            cells={"old": {"workflow": "benchmark-cell.yml", "inputs": {"args": "--time=9"}}},
            jobs=[{"arms": ["control"], "cells": "*"}],
        )
        work = os.path.join(d, "w")
        log_file(work, "control/old\t11\n")
        cp.gh = gh_runs({"11": ("completed", "failure")}, {"11": prov()})
        code, err = collect(plan, work, None, os.path.join(d, "out"))
        expect(code == 1 and "run is failure, not success; seeds unknown\n" in err, "unknown", err)


@case("collect: a run rejected for its seeds sets no dependency commits (#606's review)")
def _collect_partial_deps():
    with tempfile.TemporaryDirectory() as d:
        plan = plan_of(d)
        src, out, work = (os.path.join(d, x) for x in ("src", "out", "w"))
        log_file(work, "quiet/vanet-s1\t11\nquiet/vanet-s5\t12\n")
        write_run(src, "quiet/vanet-s1", "##RUN## 1 anthocnet 1\n" + prov(deps=DEPS2), whole=False)
        write_run(src, "quiet/vanet-s5", "##RUN## 5 anthocnet 1\n" + prov(deps=DEPS))
        code, err = collect(plan, work, src, out)
        expect("vanet-s1\trun 11\tanthocnet lacks" in err and "vanet-s5" not in err
               and cp.load_state(work)["deps"]["swarm-core"] == CORE, "partial-deps", err)  # fmt: skip


@case("collect: downloads each run's benchmark-cell artifact by run id")
def _collect_fetch():
    def fake(*args, **_k):
        url = args[0]
        if url.endswith("/runs/21/artifacts"):
            return json.dumps(
                {"artifacts": [{"id": 5, "name": "other"}, {"id": 7, "name": "benchmark-cell"}]}
            )
        if url.endswith("/artifacts/7/zip"):
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as z:
                z.writestr("results.txt", every_seed(args_of("quiet/sat"), prov()))
            return buf.getvalue()
        if url.endswith("/runs/21"):
            return json.dumps({"status": "completed", "conclusion": "success"})
        raise AssertionError(url)

    cp.gh = fake
    with tempfile.TemporaryDirectory() as d:
        plan = plan_of(
            d, cells={"sat": PLAN["cells"]["sat"]}, jobs=[{"arms": ["quiet"], "cells": "*"}]
        )
        out, work = os.path.join(d, "out"), os.path.join(d, "w")
        log_file(work, "quiet/sat\t21\n")
        code, err = collect(plan, work, None, out)
        expect(code == 0 and os.path.exists(os.path.join(work, "artifacts", "21", "results.txt"))
               and os.listdir(out) == ["sat-vtest-quiet.txt"], "fetch", (code, err))  # fmt: skip


@case("status --brief: only the labels not yet successful, counts on stderr")
def _status_brief():
    def fake(*args, **_k):
        rid = args[0].rsplit("/", 1)[1]
        done = rid == "11"
        return json.dumps({"conclusion": "success" if done else None,
                           "status": "completed" if done else "in_progress"})  # fmt: skip

    cp.gh = fake
    with tempfile.TemporaryDirectory() as d:
        plan, work = plan_of(d), os.path.join(d, "w")
        log_file(work, "quiet/vanet-s1\t11\nquiet/vanet-s5\t12\n")
        with (
            contextlib.redirect_stderr(io.StringIO()) as err,
            contextlib.redirect_stdout(io.StringIO()) as out,
        ):
            cp.cmd_status(plan, ns(work=work, brief=True))
    lines = out.getvalue().splitlines()
    expect("quiet/vanet-s1\t11\tsuccess" not in lines and "quiet/vanet-s5\t12\tin_progress" in lines
           and "control/grid\t-\tnot-dispatched" in lines, "status-brief", lines)  # fmt: skip
    expect("1 success" in err.getvalue(), "status-counts", err.getvalue())


# AntHocNet's tools/bench/campaign.py verdicts on this plan and the fixture
# cells, recorded at AntHocNet e93e91a6e6b2f4edb1da8083f0d65025683aa1c1.
VERDICT_PLAN = """
generation = "v270a"
program = "routing-compare"
jobs = [{arms = ["control", "ringoff"], cells = "*"}]
[arms]
control = ""
ringoff = "--protocols=beeadhoc --X=10"
[cells.anchor-bee-p1]
workflow = "benchmark-cell.yml"
inputs = {harness = "routing-compare", args = "--runs=5 --protocols=aodv,dsdv,beeadhoc"}
blocks = [1, 6]
[cells.vanet-main]
workflow = "benchmark-cell.yml"
inputs = {args = "--runs=20 --protocols=anthocnet,aodv"}
"""
VERDICTS = (
    "ringoff\tanchor-bee-p1\tbeeadhoc\tpaired 95% CI (n=10): dPDR -0.65 [-1.14,-0.16]pp p=0.0318  "
    "d_d99 -1380.70 [-1605.90,-1179.20]ms p=0.00195  d_NRL +4.37 [+4.03,+4.71] p=0.00195 -> PAIRED-MIXED\n"
    "ringoff\tvanet-main\t-\t(missing vanet-main-v270a.txt or vanet-main-v270a-ringoff.txt)\n"
)


@case("verdicts: byte for byte AntHocNet's on the fixture cells, through ns3-campaign")
def _verdicts():
    campaign = os.path.join(PKG, "campaign.py")
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "v270a.toml")
        with open(path, "w") as f:
            f.write(VERDICT_PLAN)
        out = subprocess.run([sys.executable, campaign, "verdicts", path, "--dir", CELLS],
                             capture_output=True, text=True, check=False)  # fmt: skip
    expect(out.stdout == VERDICTS, "verdicts-bytes", out.stdout + out.stderr)


# An anchor (#152): two protocols of one cell, paired by seed, against a
# reference. ARA's shape (one arm, ara,aodv) and BeeAdHoc's bee-anchor-1 shape
# (beeadhoc against aodv and dsdv), on the recorded anchor cells.
ARA_PLAN = """
generation = "pc769"
program = "routing-compare"
control = "ara"
reference = "aodv"
jobs = [{arms = ["ara"], cells = "*"}]
[arms]
ara = ""
[cells.anchor-ara-p0]
workflow = "benchmark-cell.yml"
inputs = {harness = "routing-compare", args = "--runs=2 --pause=0 --protocols=ara,aodv"}
[cells.anchor-ara-p30]
workflow = "benchmark-cell.yml"
inputs = {harness = "routing-compare", args = "--runs=2 --pause=30 --protocols=ara,aodv"}
"""
ARA_VERDICTS = (
    "ara\tanchor-ara-p0\tara - aodv\tpaired 95% CI (n=2): dPDR +10.20 [+5.12,+15.28]pp p=0.5  "
    "d_d99 +596.50 [+593.00,+600.00]ms p=0.5  d_NRL -52.23 [-69.58,-34.89] p=0.5 -> PAIRED-MIXED\n"
    "ara\tanchor-ara-p30\t-\t(missing anchor-ara-p30-pc769.txt)\n"
)
BEE_VERDICTS = (
    "control\tanchor-bee-p1\tbeeadhoc - aodv\tpaired 95% CI (n=10): dPDR +21.93 [+19.52,+24.34]pp "
    "p=0.00589  d_d99 +1424.40 [+1224.50,+1643.00]ms p=0.00195  d_NRL -18.58 [-20.45,-16.71] "
    "p=0.00195 -> PAIRED-MIXED\n"
    "control\tanchor-bee-p1\tbeeadhoc - dsdv\tpaired 95% CI (n=10): dPDR +14.06 [+12.86,+15.26]pp "
    "p=0.00195  d_d99 +1260.10 [+1033.00,+1511.50]ms p=0.00195  d_NRL -2.65 [-3.39,-1.92] "
    "p=0.00195 -> PAIRED-MIXED\n"
    "ringoff\tanchor-bee-p1\tbeeadhoc - aodv\t(no paired ##RUN## rows)\n"
    "ringoff\tanchor-bee-p1\tbeeadhoc - dsdv\t(no paired ##RUN## rows)\n"
)


def verdicts_of(text, name="plan.toml"):
    campaign = os.path.join(PKG, "campaign.py")
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, name)
        with open(path, "w") as f:
            f.write(text)
        return subprocess.run([sys.executable, campaign, "verdicts", path, "--dir", CELLS],
                              capture_output=True, text=True, check=False)  # fmt: skip


@case("verdicts: reference pairs a one-arm cell's protocols by seed (ARA's anchor)")
def _verdicts_reference():
    out = verdicts_of(ARA_PLAN)
    expect(
        out.returncode == 0 and out.stdout == ARA_VERDICTS, "reference-ara", out.stdout + out.stderr
    )
    # the same numbers as bench_parse's own anchor read, --vs (#154)
    bp = cp.bench_parse
    with open(os.path.join(CELLS, "anchor-ara-p0-pc769.txt")) as f:
        vs = bp.versus([f.read()], "ara", "aodv")
    expect(vs.split(": ", 1)[1] == out.stdout.splitlines()[0].split("\t")[3], "reference-vs", vs)


@case("verdicts: per-protocol cost on stderr only with ##PERF##, stdout unchanged (#91)")
def _verdicts_cost():
    bare = verdicts_of(ARA_PLAN)
    expect(bare.stdout == ARA_VERDICTS and bare.stderr == "", "cost-none", bare.stderr)
    campaign = os.path.join(PKG, "campaign.py")
    with tempfile.TemporaryDirectory() as d:
        name = "anchor-ara-p0-pc769.txt"
        with open(os.path.join(CELLS, name)) as f:
            text = f.read()
        perf = (  # the cell's ##CONFIG## time=900
            "##PERF## paper ara 1 9.000 10.000 20000 -\n##PERF## paper ara 2 18.000 20.000 60000 -\n"
            "##PERF## paper aodv 1 4.500 5.000 10000 -\n##PERF## paper aodv 2 4.500 5.000 10000 -\n"
        )
        with open(os.path.join(d, name), "w") as f:
            f.write(text + perf)
        path = os.path.join(d, "plan.toml")
        with open(path, "w") as f:
            f.write(ARA_PLAN)
        out = subprocess.run([sys.executable, campaign, "verdicts", path, "--dir", d],
                             capture_output=True, text=True, check=False)  # fmt: skip
    expect(out.returncode == 0 and out.stdout == ARA_VERDICTS, "cost-stdout", out.stdout)
    expect(
        out.stderr.splitlines()
        == [
            "cost\tarm\tcell\tprotocol\tn\tcpu_s/sim_s median [min..max]\t"
            "events/s median [min..max]\t" + cp.cost.VERDICT_NOTE,
            "cost\tara\tanchor-ara-p0\tara\t2\t0.015 [0.01..0.02]\t2500 [2000..3000]",
            "cost\tara\tanchor-ara-p0\taodv\t2\t0.005 [0.005..0.005]\t2000 [2000..2000]",
        ],
        "cost-stderr",
        out.stderr,
    )


@case("verdicts: a list of references, every arm, after the unchanged arm lines (bee-anchor-1)")
def _verdicts_references():
    plan = VERDICT_PLAN.replace('program = "routing-compare"',
                                'program = "routing-compare"\nreference = ["aodv", "dsdv"]')  # fmt: skip
    # the ringoff arm's --protocols=beeadhoc would not run the references: give
    # it the cell's three protocols, so the plan loads, and its file has none
    plan = plan.replace('"--protocols=beeadhoc --X=10"', '"--X=10"')
    plan = plan.replace('cells = "*"}]', 'cells = ["anchor-bee-p1"]}]')
    out = verdicts_of(plan)
    lines = out.stdout.splitlines()
    # the arm lines first (one per protocol now), then the reference lines
    expect(out.returncode == 0 and len(lines) == 7 and VERDICTS.splitlines()[0] == lines[2]
           and "\n".join(lines[3:]) + "\n" == BEE_VERDICTS, "references-bee", out.stdout + out.stderr)  # fmt: skip


@case("verdicts: a plan without reference is unchanged; an unknown reference is refused")
def _verdicts_reference_refused():
    out = verdicts_of(VERDICT_PLAN)
    expect(out.stdout == VERDICTS and " - " not in out.stdout, "no-reference", out.stdout)
    out = verdicts_of(ARA_PLAN.replace('reference = "aodv"', 'reference = "olsr"'))
    expect(out.returncode == 1 and not out.stdout
           and "reference olsr: cell anchor-ara-p0 (arm ara) runs ara, aodv" in out.stderr,
           "reference-unknown", out.stdout + out.stderr)  # fmt: skip
    out = verdicts_of(ARA_PLAN.replace('reference = "aodv"', 'reference = ["ara", "aodv"]'))
    expect(out.returncode == 1 and "runs only the reference(s) ara, aodv" in out.stderr,
           "reference-only", out.stderr)  # fmt: skip
    out = verdicts_of(ARA_PLAN.replace('reference = "aodv"', "reference = 3"))
    expect(out.returncode == 1 and "reference is a protocol, or a list" in out.stderr,
           "reference-type", out.stderr)  # fmt: skip


@case("verdicts: one bench_parse --ab per protocol the cell runs")
def _verdicts_protos():
    calls = []

    def run(cmd, **_k):
        calls.append(cmd[cmd.index("--proto") + 1])
        return argparse.Namespace(stdout=f"    paired 95% CI (n=2): dPDR {calls[-1]}\n")

    plan = dict(PLAN, program=cp.PROGRAM, jobs=[
        {"arms": ["control", "quiet"], "cells": "*", "inputs": {"protocols": "anthocnet,aodv,oracle"}}])  # fmt: skip
    real = cp.subprocess.run
    cp.subprocess.run = run
    try:
        with tempfile.TemporaryDirectory() as d:
            for cell in ("grid", "vanet"):
                for arm in ("control", "quiet"):
                    open(os.path.join(d, cp.out_name(plan, cell, arm)), "w").close()
            with contextlib.redirect_stdout(io.StringIO()) as out:
                cp.cmd_verdicts(plan, ns(dir=d))
    finally:
        cp.subprocess.run = real
    lines = out.getvalue().splitlines()
    expect(calls == ["anthocnet", "aodv", "oracle"] * 2, "verdicts-protos", calls)
    expect(lines[1] == "quiet\tgrid\taodv\tpaired 95% CI (n=2): dPDR aodv"
           and "quiet\tsat\t-\t(missing" in lines[3], "verdicts-lines", lines)  # fmt: skip


@case("verdicts --control: every other arm against the named one, by seed (#371)")
def _verdicts_control():
    def text(pdr):  # five seeds, each with its own level: only the pairing removes it
        return (
            "".join(
                f"##RUN## {seed} aodv {pdr + 3 * seed + 0.1 * (seed % 2):.1f} "
                "35.5 1072.5 6.43 2.17 44.38 1.5 5.5 1.2244\n"
                for seed in range(1, 6)
            )
            + "aodv 60.0 35.5 1072.5 6.43 2.17 44.38 1.5 5.5 1.2244\n"
        )

    with tempfile.TemporaryDirectory() as d:
        arms = {"default": {}, "buf": {}, "stat_buf": {}}
        plan = plan_of(d, control="default", arms=arms, pins={}, cells={"grid": PLAN["cells"]["grid"]},
                       jobs=[{"arms": list(arms), "cells": "*",
                              "inputs": {"protocols": "aodv"}}])  # fmt: skip
        for arm, pdr in (("default", 50.0), ("buf", 60.0), ("stat_buf", 64.0)):
            with open(os.path.join(d, cp.out_name(plan, "grid", arm)), "w") as f:
                f.write(text(pdr))

        def lines(*extra):
            with contextlib.redirect_stdout(io.StringIO()) as out:
                cp.main(["verdicts", os.path.join(d, "plan.json"), "--dir", d, *extra])
            return out.getvalue().splitlines()

        def shifts(got):
            return [(ln.split("\t")[0], re.search(r"dPDR ([+-][\d.]+)", ln)[1]) for ln in got]

        plain = lines()
        expect(shifts(plain) == [("buf", "+10.00"), ("stat_buf", "+14.00")], "control-plan", plain)
        expect(lines("--control", "default") == plain, "control-same", plain)
        got = lines("--control", "buf")
        expect(got[0] == "# control buf (the plan's is default)"
               and shifts(got[1:]) == [("default", "-10.00"), ("stat_buf", "+4.00")],
               "control-buf", got)  # fmt: skip
        got = lines("--control", "buf", "--arm", "stat_buf")
        expect(shifts(got[1:]) == [("stat_buf", "+4.00")], "control-arm", got)
        # The plan's own control has no pair, but its reference verdicts are still printed.
        with open(os.path.join(d, "plan.json")) as f:
            plan = json.load(f)
        jobs = {**plan["jobs"][0], "inputs": {"protocols": "aodv,olsr"}}
        with open(os.path.join(d, "plan.json"), "w") as f:
            json.dump(
                {**plan, "jobs": [jobs], "reference": "aodv", "rolling_image": True, "image": TAG},
                f,
            )
        for extra in ((), ("--control", "default")):
            got = lines("--arm", "default", "--work", d, *extra)
            expect(got[0].startswith("# image ") and got[1].startswith("default\tgrid\tolsr - aodv\t"),
                   "control-own-arm", got)  # fmt: skip
        got = lines("--control", "buf", "--work", d)
        expect(got[0].startswith("# control buf") and got[1].startswith("# image "),
               "control-first", got)  # fmt: skip
        for extra, why in (
            (["--control", "nope"], "the plan's arms are default, buf, stat_buf"),
            (["--control", "buf", "--arm", "buf"], "no pair to read"),
        ):
            try:
                refused = f"not refused: {lines(*extra)}"
            except SystemExit as e:
                refused = str(e)
            expect(why in refused, "control-refused", refused)


@case("ns3-campaign routes a change plan here, a release plan to campaign.py")
def _routing():
    campaign = os.path.join(PKG, "campaign.py")
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "p.json")
        with open(path, "w") as f:
            json.dump(PLAN, f)
        out = subprocess.run(
            [sys.executable, campaign, "plan", path], capture_output=True, text=True, check=False,
            env=dict(os.environ, NS3_TOOL_OFFLINE="1"),
        )  # fmt: skip
        expect(out.returncode == 0 and out.stdout.startswith(f"control/grid\tns-3 ?\t{IMAGE}\t{SHA}\tanthocnet-compare ")
               and f"source_sha {SHA}" in out.stderr, "route-change", out.stdout + out.stderr)  # fmt: skip
    example = os.path.join(HERE, "..", "..", "campaigns", "anthocnet-aodv-smoke.toml")
    out = subprocess.run(
        [sys.executable, campaign, "validate", example], capture_output=True, text=True, check=False
    )
    expect(out.returncode == 0 and "valid" in out.stdout, "route-release", out.stdout + out.stderr)


@case("main, plan files and load errors, in process")
def _main_and_load():
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "p.json")
        with open(path, "w") as f:
            json.dump(PLAN, f)
        with (
            contextlib.redirect_stdout(io.StringIO()) as out,
            contextlib.redirect_stderr(io.StringIO()),
        ):
            cp.main(["plan", path])
        expect(out.getvalue().count("\n") == 7, "main-plan", out.getvalue())
        toml = os.path.join(d, "v270a.toml")
        with open(toml, "w") as f:
            f.write(VERDICT_PLAN)
        expect(cp.is_change_plan(toml) and cp.is_change_plan(path), "is-change", toml)
        with contextlib.redirect_stdout(io.StringIO()) as out:
            cp.main(["verdicts", toml, "--dir", CELLS])
        expect(out.getvalue() == VERDICTS, "main-verdicts", out.getvalue())
        yml = os.path.join(d, "p.yaml")
        with open(yml, "w") as f:
            f.write("generation: g\narms: {a: ''}\ncells: {}\njobs: []\n")
        try:
            import yaml  # noqa: F401

            expect(cp.load_plan(yml)["generation"] == "g", "yaml", yml)
        except ImportError:
            pass
        bad = {
            "list": "[]",
            "no jobs": '{"generation": "g", "arms": {}, "cells": {}}',
            "legacy tag": '{"generation": "g", "arms": {}, "cells": {}, "jobs": [], '
            '"legacy_images": {"3.42": "ghcr.io/x/ns3:3.42"}}',
            "pins list": '{"generation": "g", "arms": {}, "cells": {}, "jobs": [], "pins": "x"}',
            "pins key": '{"generation": "g", "arms": {"a": ""}, "cells": {}, "jobs": [], '
            '"pins": {"a": {"ref": "main"}}}',
            "not json": "{",
        }
        for name, text in bad.items():
            with open(path, "w") as f:
                f.write(text)
            try:
                cp.load_plan(path)
            except SystemExit:
                continue
            expect(False, f"load-{name}", text)
        try:
            cp.load_plan(os.path.join(d, "missing.json"))
            expect(False, "load-missing", "a missing plan was read")
        except SystemExit:
            pass
        try:
            cp.selected(PLAN, ns(arm="nope"))
            expect(False, "selected-arm", "an unknown --arm was accepted")
        except SystemExit:
            pass


@case("gh: a failing call raises with its stderr")
def _gh_fails():
    real = cp.subprocess.run
    cp.subprocess.run = lambda *a, **k: argparse.Namespace(
        returncode=1, stdout="", stderr="HTTP 404"
    )
    try:
        raised = False
        try:
            _load("change_plan").gh("repos/x")  # a fresh copy: cp.gh is a fake by now
        except RuntimeError as e:
            raised = "HTTP 404" in str(e)
    finally:
        cp.subprocess.run = real
    expect(raised, "gh-fails", "no RuntimeError")


@case("--dispatcher rest, change_plan.py run directly: campaign.py's calls use it too (#575)")
def _dispatcher_shared():
    before = cp.DISPATCHER
    try:
        for name in ("rest", "gh"):
            cp.set_dispatcher(name)
            got = cp.campaign_module().change_plan.DISPATCHER
            expect(got == name, "dispatcher-shared", got)
    finally:
        cp.set_dispatcher(before)
        cp.campaign_module()


def plan_out(plan, offline=False):
    """(exit code, stdout, stderr) of cmd_plan."""
    code = 0
    with (
        contextlib.redirect_stdout(io.StringIO()) as out,
        contextlib.redirect_stderr(io.StringIO()) as err,
    ):
        try:
            cp.cmd_plan(plan, argparse.Namespace(offline=offline))
        except SystemExit as e:
            code = e.code
    return code, out.getvalue(), err.getvalue()


OLD = "ghcr.io/danieljoppi/ns3@sha256:" + "1" * 64
OLD48 = "ghcr.io/danieljoppi/ns3@sha256:" + "2" * 64
CONTROL = {
    "generation": "ctl", "ref": "main", "repo": "swarm-routing/AntHocNet",
    "source_sha": SHA, "control": "old", "arms": {"old": "", "dev": ""},
    "pins": {"dev": {"image": IMAGE}},
    "legacy_arms": {"old": {"3.42-opt": OLD, "3.48": OLD48}},
    "cells": {
        "grid": {"workflow": "paper-benchmark.yml", "inputs": {"version": "3.42-opt"}},
        "leo": {"workflow": "satellite-benchmark.yml",
                "inputs": {"harness": "leo-walker", "version": "3.48"}},
    },
    "jobs": [{"arms": ["old", "dev"], "cells": "*"}],
}  # fmt: skip


def control_of(d, **over):
    path = os.path.join(d, "ctl.json")
    with open(path, "w") as f:
        json.dump(dict(CONTROL, **over), f)
    return cp.load_plan(path)


@case("plan: each arm's ns-3 release, image and commit; a release difference is flagged (#89)")
def _plan_arms():
    REGISTRY[IMAGE] = "3.48"
    cp._NS3.clear()
    with tempfile.TemporaryDirectory() as d:
        code, out, err = plan_out(control_of(d))
    rows = {ln.split("\t")[0]: ln.split("\t")[1:4] for ln in out.splitlines()}
    expect(rows["old/grid"] == ["ns-3 3.42", OLD, SHA] and rows["old/leo"] == ["ns-3 3.48", OLD48, SHA]
           and rows["dev/grid"] == ["ns-3 3.48", IMAGE, SHA], "plan-columns", out)  # fmt: skip
    expect(code == 0 and "warning: grid: the arms run different ns-3 releases (old 3.42, dev 3.48)" in err
           and "leo:" not in err, "plan-release-warning", err)  # fmt: skip
    # The same plan with the old arm on 3.48 everywhere: nothing to flag.
    with tempfile.TemporaryDirectory() as d:
        same = control_of(d, cells={"grid": {"workflow": "paper-benchmark.yml",
                                             "inputs": {"version": "3.48"}}})  # fmt: skip
        code, _out, err = plan_out(same)
    expect(code == 0 and "warning" not in err, "plan-same-release", err)
    # Offline (or an unreadable image): the release prints ?, and is flagged as unknown.
    with tempfile.TemporaryDirectory() as d:
        code, out, err = plan_out(control_of(d), offline=True)
    expect(
        "dev/grid\tns-3 ?\t" in out and "(old 3.42, dev ?) (? = not read)" in err and code == 0,
        "plan-offline",
        err,
    )


@case("plan: a malformed registry answer is a warning and ?, never a crash (#89)")
def _plan_registry_malformed():
    answers = [
        ["not", "a", "config"],  # a list where the config belongs
        {"Labels": ["x"]},  # labels that are not a mapping
        {"Labels": {cp.NS3_LABEL: ["3.48"]}},  # a label that is a list, not text
        {"Env": [1, 2]},  # env entries that are not strings
    ]
    real = cp.registry_config
    try:
        for answer in answers:
            cp.registry_config = lambda _image, answer=answer: answer
            cp._NS3.clear()
            with tempfile.TemporaryDirectory() as d:
                code, out, err = plan_out(control_of(d))
            expect(code == 0 and "dev/grid\tns-3 ?\t" in out and "cannot read" in err,
                   "registry-malformed", (answer, out, err))  # fmt: skip

        # a label that is not a string is read as its text, not a crash
        cp.registry_config = lambda _image: {"Labels": {cp.NS3_LABEL: 3.48}}
        cp._NS3.clear()
        with tempfile.TemporaryDirectory() as d:
            code, out, err = plan_out(control_of(d))
        expect(code == 0 and "dev/grid\tns-3 3.48\t" in out, "registry-number", (out, err))

        def token_null(_image):  # the token endpoint answers JSON null: None["token"]
            raise TypeError("'NoneType' object is not subscriptable")

        cp.registry_config = token_null
        cp._NS3.clear()
        with tempfile.TemporaryDirectory() as d:
            code, out, err = plan_out(control_of(d))
        expect(code == 0 and "dev/grid\tns-3 ?\t" in out, "registry-token-null", err)
    finally:
        cp.registry_config = real
        cp._NS3.clear()


@case("plan/dispatch: a declared isolation is refused when the arms differ in more (#89)")
def _plan_isolates():
    REGISTRY[IMAGE] = "3.48"
    cp._NS3.clear()
    with tempfile.TemporaryDirectory() as d:
        code, _out, err = plan_out(control_of(d, isolates="image"))
        expect(code == 1 and "CONFOUND grid: isolates image, but the arms also differ in ns-3 "
               "release (old 3.42, dev 3.48)" in err and "CONFOUND leo" not in err,
               "isolates-refused", err)  # fmt: skip
        code, _out, err = plan_out(control_of(d, isolates="image", allow_confounds=True))
        expect(code == 0 and "allowed by allow_confounds" in err, "isolates-allowed", err)
        # isolating ns3: the image may differ with it; the commit may not.
        code, _out, err = plan_out(
            control_of(d, isolates="ns3", pins={"dev": {"image": IMAGE, "source_sha": SHA2}})
        )
        expect(code == 1 and "differ in source_sha" in err and "differ in image" not in err,
               "isolates-ns3", err)  # fmt: skip
        fake = FakeGh()
        err = dispatch(control_of(d, isolates="image"), os.path.join(d, "w"), fake, arm="dev")
        expect("CONFOUND grid" in err and not fake.dispatched, "isolates-dispatch", err)
        err = dispatch(control_of(d), os.path.join(d, "w2"), fake, arm="old")
        expect("legacy_arms old" in err and not fake.dispatched, "legacy-arm-dispatch", err)
        # The workload: a job entry that gives one arm other inputs is a confound too.
        uneven = [{"arms": ["old"], "cells": "*", "inputs": {"speed": 1}},
                  {"arms": ["dev"], "cells": "*", "inputs": {"speed": 20}}]  # fmt: skip
        same = {"grid": {"workflow": "paper-benchmark.yml", "inputs": {"version": "3.48"}}}
        code, _out, err = plan_out(control_of(d, isolates="image", jobs=uneven, cells=same))
        expect(code == 1 and "differ in workload (the command lines of old, dev differ" in err,
               "isolates-workload", err)  # fmt: skip
        code, _out, err = plan_out(control_of(d, isolates="image", cells=same))
        expect(code == 0 and "CONFOUND" not in err, "isolates-clean", err)
        try:
            control_of(d, isolates="weather")
        except SystemExit as e:
            expect("isolates" in str(e), "isolates-unknown", e)
        else:
            expect(False, "isolates-unknown", "accepted")


# A rolling image: a tag the fake registry resolves to whatever TAGS says now.
TAG = "ghcr.io/swarm-routing/ns3-dev:latest-optimized"
ROLL1 = "ghcr.io/swarm-routing/ns3-dev@sha256:" + "3" * 64
ROLL2 = "ghcr.io/swarm-routing/ns3-dev@sha256:" + "4" * 64
TAGS = {}
RESOLVED = []  # every tag the fake registry was asked for


def fake_resolve(image):
    RESOLVED.append(image)
    if image not in TAGS:
        raise OSError(f"no such tag {image}")
    return TAGS[image]


cp.resolve_tag = fake_resolve


def rolling_of(d, **over):
    return plan_of(d, rolling_image=True, image=TAG, **over)


@case("rolling image: a tag is refused without rolling_image, accepted with it")
def _rolling_load():
    with tempfile.TemporaryDirectory() as d:
        for bad in ({"image": TAG}, {"pins": {"quiet": {"image": TAG}}},
                    {"rolling_image": "yes", "image": TAG},
                    {"rolling_image": True, "image": "ghcr.io/swarm-routing/ns3-dev"}):  # fmt: skip
            with contextlib.redirect_stderr(io.StringIO()):
                try:
                    plan_of(d, **bad)
                except SystemExit as e:
                    if "image" in bad and bad.get("rolling_image") is None:
                        expect("rolling_image: true" in str(e), "rolling-hint", e)
                    continue
            expect(False, "rolling-refused", f"{bad} was accepted")
        plan = rolling_of(d, pins={"quiet": {"image": TAG}})
        expect(cp.rolling_tags(plan) == [TAG], "rolling-tags", cp.rolling_tags(plan))
        expect(cp.rolling_tags(plan_of(d)) == [], "rolling-none", "a digest plan has tags")


@case("rolling image: resolved once at the first dispatch, recorded, kept after the tag moves")
def _rolling_dispatch():
    TAGS[TAG] = ROLL1
    RESOLVED.clear()
    with tempfile.TemporaryDirectory() as d:
        work = os.path.join(d, "w")
        fake = FakeGh()
        err = dispatch(rolling_of(d), work, fake, cap=10, arm="control")
        images = {b["inputs"]["image"] for _u, b in fake.dispatched}
        expect(images == {ROLL1} and RESOLVED == [TAG], "rolling-first", (images, RESOLVED))
        expect(f"image {TAG} = {ROLL1} (resolved now" in err, "rolling-print", err)
        state = cp.load_state(work)
        expect(state["images"] == {TAG: ROLL1} and state["pins"]["control"] == [SHA, ROLL1],
               "rolling-state", state)  # fmt: skip
        TAGS[TAG] = ROLL2  # the tag moves mid-campaign
        err = dispatch(rolling_of(d), work, fake, cap=10)
        images = {b["inputs"]["image"] for _u, b in fake.dispatched}
        expect(images == {ROLL1} and len(fake.dispatched) == 7 and RESOLVED == [TAG],
               "rolling-kept", (images, RESOLVED, err))  # fmt: skip
        expect(f"image {TAG} = {ROLL1} (recorded in" in err, "rolling-kept-print", err)
        # --no-reuse once cells are logged keeps the digest too
        err = dispatch(rolling_of(d), work, fake, cap=10, reuse=False)
        expect(cp.load_state(work)["images"] == {TAG: ROLL1} and "digest stays" in err,
               "rolling-no-reuse-logged", err)  # fmt: skip
        # plan prints the recorded digest, not the tag's now
        code, out, err = plan_out_work(rolling_of(d), work)
        expect(code == 0 and f"\t{ROLL1}\t{SHA}\t" in out and ROLL2 not in out + err
               and RESOLVED == [TAG], "rolling-plan-recorded", out + err)  # fmt: skip
        # collect checks ##PROV## against the recorded digest
        src, out_dir = os.path.join(d, "src"), os.path.join(d, "out")
        for label in ("control/grid", "control/sat"):
            write_run(src, label, "##RUN## 1 anthocnet 90\n" + prov(image=ROLL1))
        write_run(src, "control/vanet-s1", "##RUN## 1 anthocnet 90\n" + prov(image=ROLL2))
        code, err = collect(rolling_of(d), work, src, out_dir, arm="control")
        expect(code == 1 and "control/vanet-s1" in err and f"not {ROLL1.split('@')[1]}" in err
               and os.path.exists(os.path.join(out_dir, "grid-vtest.txt")),
               "rolling-collect", err)  # fmt: skip
        # verdicts name the digest first
        with (
            contextlib.redirect_stdout(io.StringIO()) as out,
            contextlib.redirect_stderr(io.StringIO()),
        ):
            cp.cmd_verdicts(rolling_of(d), ns(work=work, dir=out_dir))
        expect(out.getvalue().startswith(f"# image {TAG} = {ROLL1}\n"), "rolling-verdicts",
               out.getvalue())  # fmt: skip
        # a new generation resolves afresh
        fresh = dispatch(rolling_of(d), os.path.join(d, "w2"), FakeGh(), cap=10, dry_run=True)
        expect(f"image {TAG} = {ROLL2} (what the tag names now" in fresh
               and not os.path.exists(os.path.join(d, "w2", "state.json")),
               "rolling-dry-run", fresh)  # fmt: skip
        # collect with no recorded digest is refused
        code, err = collect(rolling_of(d), os.path.join(d, "w3"), src, out_dir)
        expect(code and "no digest recorded" in str(code) + err, "rolling-collect-unrecorded",
               (code, err))  # fmt: skip


@case("rolling image: --no-reuse with nothing logged re-resolves; a registry error stops dispatch")
def _rolling_refresh():
    TAGS[TAG] = ROLL1
    with tempfile.TemporaryDirectory() as d:
        work = os.path.join(d, "w")
        os.makedirs(work)
        cp.save_state(work, {"images": {TAG: ROLL2}, "pins": {"control": [SHA, ROLL2]}})
        # the dry run previews the digest the real --no-reuse dispatch will use
        err = dispatch(rolling_of(d), work, FakeGh(), cap=10, reuse=False, dry_run=True)
        expect(f"image {TAG} = {ROLL1} (what the tag names now" in err
               and cp.load_state(work)["images"] == {TAG: ROLL2}, "rolling-refresh-dry-run",
               err)  # fmt: skip
        # A parallel dispatch logs a cell on the old digest while the guard runs.
        race, fake, real = os.path.join(d, "race"), FakeGh(), cp.budget_lines
        shutil.copytree(work, race)

        def slow(*args):
            log_file(race, "control/grid\t7\n")
            return ["estimate"], 1.0

        def collected(*args):
            cp.save_state(race, {**cp.load_state(race), "deps": {"swarm-core": CORE}})
            return ["estimate"], 1.0

        try:
            cp.budget_lines = slow
            err = dispatch(rolling_of(d, budget_minutes=5), race, fake, cap=10, reuse=False)
            expect("the recorded digest stays, run again" in err and not fake.dispatched
                   and cp.load_state(race)["images"] == {TAG: ROLL2}, "rolling-race", err)  # fmt: skip
            # A parallel collect records the campaign's dependency set meanwhile: kept.
            cp.budget_lines = collected
            for plan in (rolling_of(d, budget_minutes=5), plan_of(d, budget_minutes=5)):
                shutil.rmtree(race)
                shutil.copytree(work, race)
                if not plan.get("rolling_image"):
                    cp.save_state(race, {})
                log_file(race, "control/grid\t7\n")
                fake = FakeGh()
                err = dispatch(plan, race, fake, cap=10)
                state = cp.load_state(race)
                expect(fake.dispatched and state.get("deps") == {"swarm-core": CORE}
                       and state["pins"], "deps-kept", err)  # fmt: skip
        finally:
            cp.budget_lines = real
        # A cell collected on the recorded digest whose artifact is gone: its file stays.
        lost = os.path.join(d, "lost")
        shutil.copytree(work, lost)
        cp.drop_runs(lost, {("control/grid", "7"): "lost"})
        err = dispatch(rolling_of(d), lost, FakeGh(), cap=10, reuse=False)
        expect("so the recorded digest stays" in err
               and cp.load_state(lost)["images"] == {TAG: ROLL2}, "rolling-lost", err)  # fmt: skip
        cp.drop_runs(work, {("control/grid", "7"): "rejected"})
        fake = FakeGh()
        dispatch(rolling_of(d), work, fake, cap=10, reuse=False)
        expect({b["inputs"]["image"] for _u, b in fake.dispatched} == {ROLL1}
               and cp.load_state(work)["images"] == {TAG: ROLL1}, "rolling-refresh",
               fake.dispatched)  # fmt: skip
        del TAGS[TAG]
        fake = FakeGh()
        err = dispatch(rolling_of(d), os.path.join(d, "w2"), fake, cap=10)
        expect("cannot resolve" in err and not fake.dispatched, "rolling-unresolved", err)


@case("rolling image: a digest-pinned plan's `plan` output is unchanged, no registry lookup")
def _rolling_digest_unchanged():
    RESOLVED.clear()
    REGISTRY[IMAGE] = "3.48"
    cp._NS3.clear()
    with tempfile.TemporaryDirectory() as d:
        before = plan_out(plan_of(d))
        after = plan_out(plan_of(d, rolling_image=True))
        offline = plan_out_work(rolling_of(d), os.path.join(d, "none"), offline=True)
    expect(before == after and "image" not in before[2] and not RESOLVED, "rolling-digest",
           (before, after))  # fmt: skip
    expect(f"\t{TAG}\t" in offline[1] and "no digest recorded" in offline[2] and not RESOLVED,
           "rolling-offline", offline)  # fmt: skip


def plan_out_work(plan, work, offline=False):
    """plan_out with a --work directory."""
    code = 0
    with (
        contextlib.redirect_stdout(io.StringIO()) as out,
        contextlib.redirect_stderr(io.StringIO()) as err,
    ):
        try:
            cp.cmd_plan(plan, argparse.Namespace(offline=offline, work=work))
        except SystemExit as e:
            code = e.code
    return code, out.getvalue(), err.getvalue()


def recover(plan, work, fake, **kw):
    """cmd_recover into `work`: (exit code, stdout, stderr)."""
    cp.gh = fake
    code = 0
    with (
        contextlib.redirect_stdout(io.StringIO()) as out,
        contextlib.redirect_stderr(io.StringIO()) as err,
    ):
        try:
            cp.cmd_recover(plan, ns(work=work, **kw))
        except SystemExit as e:
            code = e.code
    return code, out.getvalue(), err.getvalue()


def finish(fake, first_day="2026-12-08"):
    """Every fake run a completed dispatch, the first created on first_day, the others a day later."""
    later = (datetime.date.fromisoformat(first_day) + datetime.timedelta(days=1)).isoformat()
    for i, r in enumerate(sorted(fake.runs, key=lambda r: r["id"])):
        r.setdefault("status", "completed")
        r.setdefault("event", "workflow_dispatch")
        r.setdefault("created_at", f"{first_day if i == 0 else later}T10:00:00Z")


def read_tsv(work):
    with open(os.path.join(work, "runs.tsv")) as f:
        return f.read()


@case("recover: a change-test plan's runs.tsv and state.json rebuilt from its keyed runs (#497)")
def _recover():
    fake = keyed()
    with tempfile.TemporaryDirectory() as d:
        plan, first = plan_of(d), os.path.join(d, "first")
        dispatch(plan, first, fake, cap=10)
        expect(len(fake.dispatched) == 7, "recover-dispatched", fake.dispatched)
        # Same run-name, another plan's key (a re-used generation): never taken.
        fake.runs.append({"id": 500, "display_title": "vtest/control/grid"})
        fake.cells[500] = ("benchmark-cell-" + "0" * 64, "##RUN## 1 anthocnet 1\n")
        finish(fake)
        work = os.path.join(d, "second")
        code, out, err = recover(plan, work, fake)
        expect(code == 0 and read_tsv(work) == read_tsv(first), "recover-log",
               (code, err, read_tsv(work)))  # fmt: skip
        state, orig = cp.load_state(work), cp.load_state(first)
        expect(state == dict(orig, date="2026-12-08"), "recover-state", (state, orig))
        expect("recovered 7 of 7" in err and "\t500" not in out, "recover-print", out + err)
        # collect and verdicts run on the recovered state as in the first session
        out_dir = os.path.join(d, "out")
        code, cerr = collect(plan, work, None, out_dir)
        expect(code == 0 and "wrote 5 file(s), skipped 0" in cerr, "recover-collect", cerr)
        real = cp.subprocess.run
        cp.subprocess.run = lambda cmd, **_k: argparse.Namespace(
            stdout="    paired 95% CI (n=1): dPDR 0\n"
        )
        try:
            with contextlib.redirect_stdout(io.StringIO()) as vout:
                cp.cmd_verdicts(plan, ns(dir=out_dir))
        finally:
            cp.subprocess.run = real
        lines = vout.getvalue().splitlines()
        expect(len(lines) == 8 and all("\tpaired 95% CI (n=1)" in ln for ln in lines),
               "recover-verdicts", lines)  # fmt: skip
        # a --work that holds a campaign is never overwritten
        code, _o, err = recover(plan, work, fake)
        expect(code and "is not empty" in str(code), "recover-not-empty", (code, err))
        stray = os.path.join(d, "stray", "artifacts")  # no state, but not empty: refused too
        os.makedirs(stray)
        code, _o, err = recover(plan, os.path.dirname(stray), fake)
        expect(code and "is not empty" in str(code), "recover-not-empty-artifacts", (code, err))
        # a push-triggered run of the same name is not a dispatch: never listed
        fake.runs.append({"id": 550, "display_title": "vtest/control/sat", "event": "push"})
        # a run of a label queued after its keyed run: nothing written
        fake.runs.append({"id": 600, "display_title": "vtest/quiet/sat", "status": "queued",
                          "event": "workflow_dispatch",
                          "created_at": "2026-12-09T11:00:00Z"})  # fmt: skip
        busy = os.path.join(d, "busy")
        code, _o, err = recover(plan, busy, fake)
        expect(code and "quiet/sat (run 600)" in str(code) and not os.path.exists(busy),
               "recover-pending", (code, err))  # fmt: skip
        # ns3-campaign routes `recover` on a change-test plan here, with --dispatcher rest
        fake.runs.pop()
        via = os.path.join(d, "via")
        routed = cp.campaign_module().change_plan  # campaign.py's own import of this module
        real_gh, routed.gh = routed.gh, fake
        try:
            with (
                contextlib.redirect_stdout(io.StringIO()),
                contextlib.redirect_stderr(io.StringIO()),
            ):
                cp.campaign_module().main(
                    ["recover", plan["_path"], "--work", via, "--dispatcher", "rest"]
                )
            expect(routed.DISPATCHER == "rest" and read_tsv(via) == read_tsv(first),
                   "recover-cli", routed.DISPATCHER)  # fmt: skip
        finally:
            routed.gh = real_gh
            routed.set_dispatcher("gh")


@case("recover: frozen ref and caller read at the tag; a rolling image's digest from ##PROV##")
def _recover_frozen_rolling():
    TAGS[TAG] = ROLL1
    with tempfile.TemporaryDirectory() as d:
        plan, first = rolling_of(d, freeze=True), os.path.join(d, "first")
        fake = keyed()
        dispatch(plan, first, fake, cap=10)
        expect(len(fake.dispatched) == 7, "recover-frozen-dispatched", fake.dispatched)
        # A newer run of the same name on another digest, under another key: its
        # digest is never recorded.
        fake.runs.append({"id": 700, "display_title": "vtest/control/grid"})
        fake.cells[700] = ("benchmark-cell-" + "1" * 64,
                           "##RUN## 1 anthocnet 1\n" + prov(image=ROLL2))  # fmt: skip
        finish(fake, cp.load_state(first)["date"])
        # After the dispatch: the tag moves, a bump lands in the caller on main.
        TAGS[TAG] = ROLL2
        fake.heads["main"] = "b" * 40
        fake.callers["main"] = KEY_CALLER.replace(f"@{DEP1}", f"@{'e' * 40}")
        fake.callers["campaign/vtest"] = KEY_CALLER
        work = os.path.join(d, "second")
        code, _out, err = recover(rolling_of(d, freeze=True), work, fake)
        state, orig = cp.load_state(work), cp.load_state(first)
        expect(code == 0 and read_tsv(work) == read_tsv(first) and state == orig,
               "recover-frozen", (code, err, state, orig))  # fmt: skip
        expect(state["images"] == {TAG: ROLL1} and state["ref"]["tag"] == "campaign/vtest",
               "recover-frozen-state", state)  # fmt: skip
        # a dispatch on the recovered state keeps the digest and sends nothing again
        n = len(fake.dispatched)
        err = dispatch(rolling_of(d, freeze=True), work, fake, cap=10)
        expect(len(fake.dispatched) == n and "all 7 job(s) dispatched" in err,
               "recover-frozen-dispatch", err)  # fmt: skip


@case("recover: --arm on a rolling plan that pins only that arm skips the other arms' runs")
def _recover_rolling_one_arm():
    TAGS[TAG] = ROLL1
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "plan.json")
        body = {k: v for k, v in PLAN.items() if k != "source_sha"}
        body.update(rolling_image=True, image=TAG, pins={"control": {"source_sha": SHA}})
        with open(path, "w") as f:
            json.dump(body, f)
        plan = cp.load_plan(path)
        first, fake = os.path.join(d, "first"), keyed()
        dispatch(plan, first, fake, cap=10, arm="control")
        # A newer finished run titled for the unpinned arm's label.
        fake.runs.append({"id": 800, "display_title": "vtest/quiet/sat"})
        fake.cells[800] = ("benchmark-cell-" + "2" * 64,
                           "##RUN## 1 anthocnet 1\n" + prov(image=ROLL2))  # fmt: skip
        finish(fake, cp.load_state(first)["date"])
        work = os.path.join(d, "second")
        code, _out, err = recover(cp.load_plan(path), work, fake, arm="control")
        state = cp.load_state(work) if code == 0 else {}
        expect(code == 0 and read_tsv(work) == read_tsv(first)
               and state.get("images") == {TAG: ROLL1},
               "recover-rolling-one-arm", (code, err, state))  # fmt: skip


@case("recover: a caller without `key` matches by run-name; unsent labels are listed")
def _recover_unkeyed():
    with tempfile.TemporaryDirectory() as d:
        plan, first = plan_of(d), os.path.join(d, "first")
        fake = FakeGh()
        dispatch(plan, first, fake, cap=2)  # cap 2: two of seven sent
        finish(fake)
        work = os.path.join(d, "second")
        code, _out, err = recover(plan, work, fake)
        expect(code == 0 and read_tsv(work) == read_tsv(first) and len(cp.read_log(work)) == 2,
               "recover-unkeyed", (code, err))  # fmt: skip
        expect("recovered 2 of 7" in err and "no run found for control/vanet-s1, " in err
               and "run-name only" in err,
               "recover-unkeyed-missing", err)  # fmt: skip


@case("NS3_TOOL_ANTHOCNET: plan flags v2.7.x-image-control's 3.42-vs-3.48 MANET and ISL cells")
def _corpus_control():
    root = os.environ.get("NS3_TOOL_ANTHOCNET")
    if not root:
        print("     (skipped: set NS3_TOOL_ANTHOCNET=<AntHocNet checkout>)")
        return
    try:
        import yaml  # noqa: F401
    except ImportError:
        print("     (skipped: needs PyYAML)")
        return
    plan = cp.load_plan(
        os.path.join(root, "tools", "bench", "campaigns", "v2.7.x-image-control.yaml")
    )
    # ctl867, the dev arm's image: its label names ns3-dev:3.48-optimized.
    REGISTRY[plan["pins"]["dev"]["image"]] = "3.48"
    cp._NS3.clear()
    code, _out, err = plan_out(plan)
    flagged = sorted(ln.removeprefix("warning: ").split(":")[0] for ln in err.splitlines()
                     if "different ns-3 releases (old 3.42, dev 3.48)" in ln)  # fmt: skip
    want = sorted(["grid-rwp-tworay", "static-mesh", "fanet-main", "vanet-sparse", "disaster-main",
                   "sat-failcell"])  # fmt: skip
    expect(code == 0 and flagged == want and "leo-" not in err and "sagin-" not in err,
           "corpus-control", err)  # fmt: skip


@case("NS3_TOOL_ANTHOCNET: verdicts equal AntHocNet's script on every committed plan")
def _corpus():
    root = os.environ.get("NS3_TOOL_ANTHOCNET")
    if not root:
        print("     (skipped: set NS3_TOOL_ANTHOCNET=<AntHocNet checkout>)")
        return
    plans = sorted(glob.glob(os.path.join(root, "tools", "bench", "campaigns", "*.yaml")))
    expect(plans, "corpus-plans", root)
    cells = os.path.join(root, "results", "cells")
    lines = 0
    for path in plans:
        theirs = subprocess.run([sys.executable, os.path.join(root, "tools", "bench", "campaign.py"),
                                 "verdicts", path, "--dir", cells], capture_output=True, text=True, check=False)  # fmt: skip
        ours = subprocess.run([sys.executable, os.path.join(PKG, "campaign.py"), "verdicts", path, "--dir", cells],
                              capture_output=True, text=True, check=False)  # fmt: skip
        expect(theirs.returncode == 0, "corpus-theirs", theirs.stderr)
        expect(ours.stdout == theirs.stdout and ours.returncode == 0, f"corpus {os.path.basename(path)}",
               ours.stdout + ours.stderr)  # fmt: skip
        lines += len(theirs.stdout.splitlines())
    print(f"     {len(plans)} plans, {lines} verdict lines identical")


def main():
    for name, fn in CASES:
        fn()
        print(f"ok   {name}")
    print(f"\n{len(CASES)} cases passed")


if __name__ == "__main__":
    main()
