#!/usr/bin/env python3
# Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
# SPDX-License-Identifier: MIT OR GPL-2.0-only
"""Self-test for campaign.py (#66), offline.

The plan validator gets a passing plan and one failing mutation per rule.
`stage` installs a module from a local git repository. build -> dispatch ->
status -> collect -> verdicts run against a fake GitHub (campaign.gh replaced
by a stub that keeps workflow runs and artifacts in memory and writes each
cell's results the way campaign-cell.yml does), including the throttle and a
cell that ran another image. The collected run is checked by
swarm-routing/benchmarks' tools/validate_run.py: the copy vendored in
benchmarks/ (provenance in its README), or NS3_TOOL_BENCHMARKS=<checkout>.

Run: python3 test_campaign.py     (no pytest dependency; exits non-zero on the
                                   first failure)
"""

import base64
import contextlib
import copy
import datetime
import hashlib
import importlib.util
import io
import json
import os
import random
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import tomllib
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.join(HERE, "..", "ns3_tool")
EXAMPLE = os.path.join(HERE, "..", "..", "campaigns", "anthocnet-aodv-smoke.toml")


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


cp = _load("campaign")
cp.POLL = 0
cp.SHARED = []  # never the committed shared store; test_shared_store covers it
cp.CACHE = tempfile.mkdtemp(prefix="ns3-campaign-cache-")  # never the user's ~/.cache
REAL_IMAGE_GONE = cp.image_gone
cp.image_gone = lambda image: False  # no registry here; test_image_gone covers it

BASE = "sha256:" + "b" * 64
IMAGE = cp.IMAGE + "@sha256:" + "c" * 64
OTHER = cp.IMAGE + "@sha256:" + "d" * 64
LEAD7 = "4fe1400"  # the example plan's first module (anthocnet) commit
TODAY = datetime.datetime.now(datetime.timezone.utc).date().isoformat()


def check(cond, what):
    if not cond:
        sys.exit(f"FAIL: {what}")
    print(f"ok   {what}")


def run(argv):
    """main(argv) -> (exit message or None, stdout, stderr)."""
    out, err = io.StringIO(), io.StringIO()
    code = None
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            cp.main(argv)
        except SystemExit as e:
            code = str(e.code)
    return code, out.getvalue(), err.getvalue()


def example():
    with open(EXAMPLE, "rb") as f:
        return tomllib.load(f)


def test_validate():
    check(cp.validate(example()) == [], "the committed example plan is valid")

    def fails(what, needle, change):
        plan = example()
        change(plan)
        errs = cp.validate(plan)
        check(any(needle in e for e in errs), f"validator: {what} ({needle!r} in {errs})")

    sha = "a" * 40
    fails("unknown key", "unknown key 'colour'", lambda p: p.update(colour=1))
    fails("missing seeds", "no 'seeds'", lambda p: p.pop("seeds"))
    fails("19 seeds", "at least 20", lambda p: p.update(seeds=19))
    fails("debug base", "optimized", lambda p: p.update(base="3.48-debug"))
    fails("short digest", "@sha256", lambda p: p.update(base="3.48-optimized@sha256:abc"))
    fails("digest, no tag", "@sha256", lambda p: p.update(base=BASE))
    fails("pinned debug base", "@sha256", lambda p: p.update(base="3.48-debug@" + BASE))
    for base in ("3.48-optimized@" + BASE, "latest-optimized@" + BASE, "3.48.1-optimized"):
        plan = example()
        plan["base"] = base
        check(cp.validate(plan) == [], f"validator: base {base[:30]}... is valid")
    fails("one arm", "two distinct arms", lambda p: p.update(arms=["aodv"]))
    fails("reference off the arms", "is not one of the arms", lambda p: p.update(reference="olsr"))
    fails(
        "unpinned module",
        "40-char commit",
        lambda p: p["modules"].append("swarm-core=swarm-routing/ns3-swarm-core@main"),
    )
    fails(
        "subdir escapes",
        "leaves the repository",
        lambda p: p["modules"].append(f"x=o/r@{sha}:../etc"),
    )
    fails(
        "module twice",
        "named twice",
        lambda p: p["modules"].append(f"anthocnet=o/r@{sha}"),
    )
    fails("harness module missing", "harness module", lambda p: p.update(harness="probe"))
    fails("install of a non-module", "is not a module", lambda p: p["install"].update(ghost="make"))
    fails(
        "install with a subdir",
        "has a subdir",
        lambda p: p["install"].update({"routing-bench": "make"}),
    )
    fails(
        "reserved flag",
        "set by the driver",
        lambda p: p["cells"]["grid-rwp"].update(args="--runs=5"),
    )
    fails(
        "repeated flag",
        "--nNodes is given more than once",
        lambda p: p["cells"]["grid-rwp"].update(args="--nNodes=50 --nNodes=100"),
    )
    fails("blocks not dividing", "must divide", lambda p: p["cells"]["grid-rwp"].update(blocks=3))
    fails("cap above 20", "cap 40", lambda p: p.update(cap=40))
    fails("bad cell name", "is not [a-z0-9._-]", lambda p: p["cells"].update({"Grid": {}}))

    code, _o, _e = run(["validate", EXAMPLE])
    check(code is None, "validate exits 0 on the example")
    with tempfile.TemporaryDirectory() as d:
        bad = os.path.join(d, "bad.toml")
        with open(bad, "w") as f:
            f.write('name = "x"\n')
        code, _o, _e = run(["validate", bad])
        check(code and "invalid plan" in code, "validate exits non-zero on an invalid plan")


def test_plan_and_inputs():
    code, out, _e = run(["plan", EXAMPLE, "--work", tempfile.mkdtemp()])
    check(code is None, "plan runs offline")
    labels = [
        ln.split("\t")[0] for ln in out.splitlines() if ln.startswith("anthocnet-aodv-smoke/")
    ]
    check(
        labels
        == [
            "anthocnet-aodv-smoke/grid-rwp",
            "anthocnet-aodv-smoke/static-mesh-s1",
            "anthocnet-aodv-smoke/static-mesh-s11",
        ],
        f"plan: one job per cell, one per seed block ({labels})",
    )
    check("--runs=10 --firstRun=11" in out, "plan: the second block starts at seed 11")
    check(
        f"ns3-tools-dev:{cp.modules(example())[0]['commit'][:7]}-{{base7}}-optimized" in out,
        "plan: names the image it needs",
    )
    code, out, _e = run(["image-inputs", EXAMPLE])
    check(
        code and "campaigns/<name>.toml" in code,
        "image-inputs: refuses a path not under campaigns/",
    )
    old = os.getcwd()
    os.chdir(os.path.join(HERE, "..", ".."))
    try:
        code, out, _e = run(["image-inputs", "campaigns/anthocnet-aodv-smoke.toml"])
    finally:
        os.chdir(old)
    check(code is None, "image-inputs runs")
    check(
        "dependencies<<EOF_DEPS\nrouting-bench=swarm-routing/ns3-tools@" in out
        and ":ns3/routing-bench\nEOF_DEPS" in out,
        "image-inputs: the plain module is a dependency, with its subdir",
    )
    check(
        "modules=anthocnet=.stage/ns3/contrib/anthocnet\n" in out,
        "image-inputs: the installed one is staged",
    )
    check(
        "ns3-version=3.48\n" in out and re.search(r"\ntag=[0-9a-f]{7}-\{base7\}\n", out),
        "image-inputs: version and tag",
    )
    lead = cp.modules(example())[0]
    check(
        f"\ntag={lead['commit'][:7]}-{{base7}}\n" in out and lead["name"] == "anthocnet",
        "image-inputs: the tag names the first module's commit",
    )
    check(
        re.search(r"\nexpect=anthocnet@[0-9a-f]{40},routing-bench@[0-9a-f]{40}\n", out),
        "image-inputs: the modules the image must hold",
    )
    check("\nbase-digest=\n" in out, "image-inputs: a tag-only base pins no digest")
    # campaign-image.yml hands that output to reusable-ns3-image.yml's input of
    # the same name, so a pinned plan is built FROM its digest (.github#1152).
    with open(os.path.join(HERE, "..", "..", ".github", "workflows", "campaign-image.yml")) as f:
        workflow = f.read()
    check(
        re.search(r"\n {6}base-digest: \$\{\{ needs\.inputs\.outputs\.base-digest \}\}", workflow),
        "campaign-image.yml: the plan's base-digest reaches reusable-ns3-image.yml",
    )
    test_image_inputs_inline()
    check(
        cp.parameters("--nNodes=50 --speed=2.5 --mobility=rwp --diag")
        == {"nNodes": 50, "speed": 2.5, "mobility": "rwp", "diag": True},
        "parameters: typed flags",
    )


def run_stdin(argv, text):
    """run(argv) with `text` on stdin."""
    old = sys.stdin
    sys.stdin = io.StringIO(text)
    try:
        return run(argv)
    finally:
        sys.stdin = old


def toml_of(plan):
    """A minimal TOML writer for a plan's keys (strings, ints, lists, tables)."""

    def val(v):
        if isinstance(v, list):
            return "[" + ", ".join(val(x) for x in v) + "]"
        return json.dumps(v) if isinstance(v, str) else str(v)

    top = [f"{k} = {val(v)}" for k, v in plan.items() if not isinstance(v, dict)]
    out = "\n".join(top) + "\n"
    for k, v in plan.items():
        if k == "cells":
            for c, cell in v.items():
                out += f"[cells.{c}]\n" + "".join(f"{ck} = {val(cv)}\n" for ck, cv in cell.items())
        elif isinstance(v, dict) and v:
            out += f"[{k}]\n" + "".join(f"{ik} = {val(iv)}\n" for ik, iv in v.items())
    return out


def test_image_inputs_inline():
    # campaign-image.yml's plan_toml: the plan's text on stdin (`-`).
    plan = example()
    lead = "anthocnet=swarm-routing/AntHocNet@" + "a" * 40 + ":ns3"
    plan["modules"] = [lead, *plan["modules"][1:]]
    del plan["install"]
    code, out, _e = run_stdin(["image-inputs", "-"], toml_of(plan))
    check(code is None, f"image-inputs -: an inline plan is read from stdin ({code})")
    check(
        f"dependencies<<EOF_DEPS\n{lead}\nrouting-bench=" in out,
        "image-inputs -: every module is a dependency, its subdir kept",
    )
    check(
        "\nmodules=\n" in out and "\nstage=\n" in out,
        "image-inputs -: nothing to stage",
    )
    check(f"\ntag={'a' * 7}-{{base7}}\n" in out, "image-inputs -: the tag names the first module")
    code, _o, _e = run_stdin(["image-inputs", "-"], open(EXAMPLE).read())
    check(
        code and "[install]" in code and "campaigns/<name>.toml" in code,
        "image-inputs -: refuses an inline plan with an [install] table",
    )
    bad = dict(plan, suites=["routing-bench\nstage=evil"])
    code, _o, _e = run_stdin(["image-inputs", "-"], toml_of(bad))
    check(code and "suites" in code, "image-inputs -: a suite name cannot carry a new output line")
    for key, change in (
        ("suites", {"suites": ["routing-bench\n"]}),
        ("module", {"modules": [plan["modules"][0] + "\n", *plan["modules"][1:]]}),
        ("base", {"base": plan["base"] + "\n"}),
        ("name", {"name": plan["name"] + "\n"}),
    ):
        code, _o, _e = run_stdin(["image-inputs", "-"], toml_of(dict(plan, **change)))
        check(
            code and "invalid plan" in code, f"image-inputs -: a final newline in {key} is refused"
        )
    code, out, _e = run_stdin(
        ["image-inputs", "-"], toml_of(dict(plan, base="3.48-optimized@" + BASE))
    )
    check(
        code is None and "\nns3-version=3.48\n" in out and f"\nbase-digest={BASE}\n" in out,
        f"image-inputs -: a pinned base gives the version and its digest ({code})",
    )
    code, _o, _e = run_stdin(["image-inputs", "-"], "name = [")
    check(code and code.startswith("-:"), "image-inputs -: a TOML error names stdin")


def test_stage():
    with tempfile.TemporaryDirectory() as d:
        repo = os.path.join(d, "git", "o", "proto")
        os.makedirs(os.path.join(repo, "mod"))
        with open(os.path.join(repo, "mod", "CMakeLists.txt"), "w") as f:
            f.write("build_lib(LIBNAME proto)\n")
        git = ["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@t"]
        subprocess.run(["git", "init", "-q", repo], check=True)
        subprocess.run([*git, "add", "-A"], check=True)
        subprocess.run([*git, "commit", "-qm", "m"], check=True)
        sha = subprocess.run(
            [*git, "rev-parse", "HEAD"], capture_output=True, text=True
        ).stdout.strip()
        plan = example()
        plan["modules"].append(f"proto=o/proto@{sha}")
        plan["install"] = {"proto": 'cp -r mod "$NS3DIR/contrib/proto"'}
        path = os.path.join(d, "plan.toml")
        with open(path, "w") as f:
            f.write(toml(plan))
        cp.GIT = os.path.join(d, "git")
        code, out, _e = run(["stage", path, "--root", os.path.join(d, "stage")])
        check(code is None, f"stage runs ({code})")
        marker = os.path.join(d, "stage", "ns3", "contrib", "proto", ".swarm-module")
        with open(marker) as f:
            check(f.read() == f"proto=o/proto@{sha}\n", "stage: the module records its commit")
        plan["install"] = {"proto": "true"}
        with open(path, "w") as f:
            f.write(toml(plan))
        code, _o, _e = run(["stage", path, "--root", os.path.join(d, "stage2")])
        check(code and "left no" in code, "stage: an install that leaves no module fails")


def toml(plan):
    """The few shapes a plan uses, as TOML (tomllib cannot write)."""

    def val(v):
        if isinstance(v, str):
            return json.dumps(v)
        if isinstance(v, list):
            return "[" + ", ".join(val(x) for x in v) + "]"
        return str(v).lower() if isinstance(v, bool) else str(v)

    lines = [f"{k} = {val(v)}" for k, v in plan.items() if not isinstance(v, dict)]
    for k, v in plan.items():
        if isinstance(v, dict) and k != "cells":
            lines.append(f"[{k}]")
            lines += [f'"{kk}" = {val(vv)}' for kk, vv in v.items()]
    for name, cell in plan.get("cells", {}).items():
        lines.append(f'[cells."{name}"]')
        lines += [f"{kk} = {val(vv)}" for kk, vv in cell.items()]
    return "\n".join(lines) + "\n"


class FakeGitHub:
    """The endpoints campaign.py calls, over in-memory runs and artifacts."""

    def __init__(self, plan, image=IMAGE, active=0, wrong=(), failed=(), partial=(), perf=None):
        self.plan, self.image, self.active, self.wrong = plan, image, active, set(wrong)
        self.failed, self.partial = tuple(failed), tuple(partial)
        self.perf = perf  # {arm: wall_s}: ##PERF## rows and 10-minute runs (#95)
        self.runs, self.artifacts, self.dispatched = {}, {}, []
        self.next_id = 1000
        self.expired = set()  # run ids whose artifact has expired

    def zip_of(self, files):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            for name, text in files.items():
                z.writestr(name, text)
        return buf.getvalue()

    def results(self, inputs):
        """What campaign-cell.yml uploads: the harness output, ##ARGS##, ##PROV##."""
        args = cp.parameters(inputs["args"])
        first, n = args["firstRun"], args["runs"]
        rng = random.Random(first)
        size = " nNodes=50 time=300" if self.perf else ""
        out = [f"##CONFIG## scenario=paper{size} runs={n} firstRun={first}"]
        for arm in args["protocols"].split(","):
            # A partial run (a crash or timeout): aodv lost its last seed.
            last = first + n - (arm == "aodv" and inputs["label"].endswith(self.partial or ("\0",)))
            for s in range(first, last):
                pdr = (90.0 if arm == "anthocnet" else 80.0) + rng.uniform(-2, 2)
                d99 = 200.0 + rng.uniform(-20, 20)
                nrl = 5.0 + rng.uniform(-0.5, 0.5)
                out.append(
                    f"##RUN## {s} {arm} {pdr:.1f} 18.4 {d99:.1f} 12.51 {nrl:.2f} 27.79 2.5 120.5 7.7219"
                )
                if self.perf:
                    w = self.perf[arm]
                    out.append(f"##PERF## paper {arm} {s} {w:.3f} {w:.3f} 1000 -")
        mods = ",".join(f"{m['name']}@{m['commit']}" for m in cp.modules(self.plan))
        image = OTHER if inputs["label"].endswith(tuple(self.wrong)) else inputs["image"]
        out.append(f"##ARGS## {inputs['program']} {inputs['args']}")
        key = f" key={inputs['key']}" if inputs.get("key") else ""
        out.append(
            f"##PROV## base=ghcr.io/swarm-routing/ns3-dev:3.48-optimized-1a2b3c4@{BASE} "
            f"image={cp.IMAGE}:{LEAD7}-bbbbbbb-optimized@{image.split('@')[1]} "
            f"modules={mods} run_id=1 attempt=1{key}"
        )
        return "\n".join(out) + "\n"

    new_status = None  # of a dispatched run, instead of completed
    answers_id = True  # GitHub's answer to return_run_details (#619)
    unlisted = ()  # the runs its list does not show yet

    def __call__(self, *args, stdin=None, binary=False):
        path = args[2] if args[0] == "-X" else args[0]
        m = re.match(r"repos/[^/]+/[^/]+/actions/workflows/([^/]+)/dispatches$", path)
        if m:
            body = json.loads(stdin)
            wf, inputs = m[1], body["inputs"]
            rid = self.next_id = self.next_id + 1
            if wf == cp.CELL_WORKFLOW:
                title = inputs["label"]
            else:  # campaign-image.yml's run-name: image ${{ plan || label || 'inline plan' }}
                title = f"image {inputs.get('plan') or inputs.get('label') or 'inline plan'}"
            self.runs[rid] = {
                "id": rid,
                "display_title": title,
                "wf": wf,
                "status": self.new_status or "completed",
                "conclusion": None
                if self.new_status
                else "failure"
                if self.failed and title.endswith(self.failed)
                else "success",
                "created_at": TODAY + "T10:00:00Z",
                "head_branch": body["ref"],
            }
            if self.perf:
                self.runs[rid].update(
                    run_started_at="2026-11-20T10:00:00Z", updated_at="2026-11-20T10:10:00Z"
                )
            self.dispatched.append((wf, body))
            if wf == cp.IMAGE_WORKFLOW:
                files = {
                    "campaign-image.json": json.dumps(
                        {"image": self.image, "tag": f"{LEAD7}-bbbbbbb-optimized"}
                    )
                }
                name = "campaign-image"
            else:
                files = {"results.txt": self.results(inputs)}
                name = "campaign-cell" + (f"-{inputs['key']}" if inputs.get("key") else "")
            self.artifacts[rid] = (name, self.zip_of(files))
            if self.answers_id and body.get("return_run_details") is True:
                return json.dumps({"workflow_run_id": rid, "run_url": "", "html_url": ""})
            return ""
        m = re.match(r"repos/[^/]+/[^/]+/actions/workflows/([^/]+)/runs\?(.*)$", path)
        if m:
            if "status=" in m[2] and m[2].endswith("per_page=1"):  # active_runs' count
                return str(self.active if "queued" in m[2] else 0)
            status = re.search(r"status=(\w+)", m[2])
            runs = [
                r
                for r in self.runs.values()
                if r["wf"] == m[1]
                and (not status or r["status"] == status[1])
                and r["id"] not in self.unlisted
            ]
            runs.sort(key=lambda r: -r["id"])  # newest first, as GitHub lists them
            page = re.search(r"[?&]page=(\d+)", "&" + m[2])
            if page:
                size = int(re.search(r"per_page=(\d+)", m[2])[1])
                runs = runs[(int(page[1]) - 1) * size : int(page[1]) * size]
            return json.dumps({"workflow_runs": runs})
        m = re.match(r"repos/[^/]+/[^/]+/actions/runs/(\d+)/artifacts$", path)
        if m:
            rid = int(m[1])
            arts = [
                {"id": rid, "name": self.artifacts[r][0], "expired": rid in self.expired}
                for r in self.artifacts
                if r == rid
            ]
            return json.dumps({"artifacts": arts})
        m = re.match(r"repos/[^/]+/[^/]+/actions/artifacts\?name=([^&]+)", path)
        if m:
            arts = [
                {"id": rid, "name": name, "expired": rid in self.expired,
                 "workflow_run": {"id": rid}}
                for rid, (name, _z) in self.artifacts.items()
                if name == m[1]
            ]  # fmt: skip
            return json.dumps({"total_count": len(arts), "artifacts": arts})
        m = re.match(r"repos/[^/]+/[^/]+/actions/artifacts/(\d+)/zip$", path)
        if m:
            return self.artifacts[int(m[1])][1]
        m = re.match(r"repos/[^/]+/[^/]+/actions/runs/(\d+)$", path)
        if m:
            return json.dumps(self.runs[int(m[1])])
        raise AssertionError(f"unexpected gh api {args}")


def test_campaign():
    root = os.path.join(HERE, "..", "..")
    old = os.getcwd()
    os.chdir(root)
    plan_path = "campaigns/anthocnet-aodv-smoke.toml"
    plan = cp.load_plan(plan_path)
    try:
        with tempfile.TemporaryDirectory() as d:
            work, runs_root = os.path.join(d, "work"), os.path.join(d, "runs")
            fake = FakeGitHub(plan)
            cp.gh = fake
            code, _o, _e = run(["dispatch", plan_path, "--work", work])
            check(code and "build" in code, "dispatch refuses to run before the image is built")
            code, out, _e = run(["build", plan_path, "--work", work])
            check(code is None and IMAGE in out, f"build: records the image by digest ({code})")
            check(
                fake.dispatched[0][1]["inputs"] == {"plan": plan_path}, "build: dispatches the plan"
            )
            code, out, _e = run(["build", plan_path, "--work", work])
            check(len(fake.dispatched) == 1, "build: a second call reuses the recorded image")

            fake.active = 12
            code, _o, err = run(["dispatch", plan_path, "--work", work])
            check(
                len(fake.dispatched) == 1 and "cap 12 reached" in err, "dispatch: holds at the cap"
            )
            fake.active = 0
            code, out, _e = run(["dispatch", plan_path, "--work", work])
            cells = [b for wf, b in fake.dispatched if wf == cp.CELL_WORKFLOW]
            check(code is None and len(cells) == 3, "dispatch: one run per job")
            check(
                all(b["inputs"]["image"] == IMAGE for b in cells),
                "dispatch: every cell runs the image by digest",
            )
            check(
                cells[2]["inputs"]["args"].endswith(
                    "--protocols=anthocnet,aodv --runs=10 --firstRun=11"
                ),
                "dispatch: the harness flags carry arms and the seed block",
            )
            code, out, _e = run(["dispatch", plan_path, "--work", work])
            check(len(fake.dispatched) == 4, "dispatch: resumable, nothing dispatched twice")
            code, out, err = run(["status", plan_path, "--work", work])
            check("3 success" in err, "status: every label successful")

            code, _o, err = run(["collect", plan_path, "--work", work, "--out", runs_root])
            check(code is None, f"collect runs ({code})")
            date = json.load(open(os.path.join(work, "state.json")))["date"]
            run_dir = os.path.join(runs_root, f"{date}-anthocnet-aodv-smoke")
            m = json.load(open(os.path.join(run_dir, "manifest.json")))
            check(m["seeds"] == list(range(1, 21)), "manifest: 20 seeds")
            check(
                m["campaign_image"]["digest"] == IMAGE.split("@")[1],
                "manifest: the campaign image digest",
            )
            check(
                m["campaign_image"]["ref"] == f"{cp.IMAGE}:{LEAD7}-bbbbbbb-optimized",
                "manifest: the pushed tag, -optimized included",
            )
            check(
                m["base_image"]["digest"] == BASE and m["base_image"]["ns3_version"] == "3.48",
                "manifest: the base",
            )
            check(
                [x["name"] for x in m["modules"]] == ["anthocnet", "routing-bench"],
                "manifest: every module",
            )
            cmds = m["commands"]
            check(len(cmds) == 1 + 3 * 3, "manifest: the image dispatch, then 3 commands per job")
            sent = [json.loads(shlex.split(c)[-1]) for c in cmds[0:2]]
            check(
                [{**c, "return_run_details": True} for c in sent]  # it shapes the answer only
                == [fake.dispatched[0][1], fake.dispatched[1][1]],
                "manifest: the dispatch commands send exactly the requests made",
            )
            other = os.path.join(d, "copy.toml")
            shutil.copyfile(plan_path, other)
            run(["collect", other, "--work", work, "--out", runs_root + "-copy"])
            m2 = json.load(
                open(os.path.join(runs_root + "-copy", os.path.basename(run_dir), "manifest.json"))
            )
            check(
                m2["commands"][0] == cmds[0],
                "manifest: the image dispatch names the plan path build sent, whatever path collect reads",
            )
            check(
                shlex.split(cmds[2])[:3] == ["docker", "run", "--rm"]
                and IMAGE in cmds[2]
                and shlex.split(cmds[2])[-1] == './ns3 run --no-build "$PROGRAM $ARGS"',
                "manifest: the container command runs the image by digest, no rebuild",
            )
            check(
                cmds[3].startswith("routing-compare ") and cmds[3].endswith("--firstRun=1"),
                "manifest: the harness line",
            )
            check(m["scenarios"][0]["parameters"]["nNodes"] == 50, "manifest: cell parameters")
            for f in m["files"]:
                with open(os.path.join(run_dir, f["path"]), "rb") as fh:
                    check(
                        hashlib.sha256(fh.read()).hexdigest() == f["sha256"],
                        f"manifest: sha256 of {f['path']}",
                    )
            with open(os.path.join(run_dir, "cells", "static-mesh.txt")) as f:
                runs = cp.bench_parse.parse_runs(f.read())
            check(
                sorted(runs["aodv"]) == list(range(1, 21)),
                "collect: the seed blocks joined in one cell",
            )
            bench = os.environ.get("NS3_TOOL_BENCHMARKS") or os.path.join(HERE, "benchmarks")
            p = subprocess.run(
                [
                    sys.executable,
                    os.path.join(bench, "tools", "validate_run.py"),
                    "check",
                    run_dir,
                ],
                capture_output=True,
                text=True,
            )
            check(p.returncode == 0, f"benchmarks validate_run.py passes:\n{p.stdout}{p.stderr}")

            code, out, err = run(["verdicts", plan_path, "--dir", run_dir])
            lines = out.splitlines()
            check(
                len(lines) == 2
                and all("anthocnet - aodv" in ln and "PAIRED-IMPROVED" in ln for ln in lines),
                f"verdicts: paired per-seed deltas per cell ({lines})",
            )
            check(code is None and err == "", f"verdicts: no ##PERF##, nothing new ({err!r})")

            # A cell that ran another image is refused.
            work2 = os.path.join(d, "work2")
            cp.gh = FakeGitHub(plan, wrong=["static-mesh-s11"])
            run(["build", plan_path, "--work", work2])
            run(["dispatch", plan_path, "--work", work2, "--no-reuse"])
            code, _o, _e = run(["collect", plan_path, "--work", work2, "--out", runs_root + "2"])
            check(
                code and "not the campaign image" in code,
                "collect: refuses a cell from another image",
            )
            for kind, needle in (
                ("failed", "is failure, not success"),
                (
                    "partial",
                    "arm aodv lacks seeds [20] of its block 11..20",
                ),
            ):
                work4 = os.path.join(d, f"work-{kind}")
                label = "static-mesh-s1" if kind == "failed" else "static-mesh-s11"
                cp.gh = FakeGitHub(plan, **{kind: [label]})
                run(["build", plan_path, "--work", work4])
                run(["dispatch", plan_path, "--work", work4, "--no-reuse"])
                code, _o, _e = run(
                    ["collect", plan_path, "--work", work4, "--out", work4 + "-runs"]
                )
                check(
                    code and needle in code and f"{label}: run" in code,
                    f"collect: refuses a {kind} run, naming the cell ({code})",
                )
                check(
                    not os.path.exists(work4 + "-runs"),
                    f"collect: writes nothing after a {kind} run",
                )
            bad = copy.deepcopy(plan)
            bad["modules"][0] = bad["modules"][0][:-1] + "0"
            cp.gh = FakeGitHub(bad)
            work3 = os.path.join(d, "work3")
            run(["build", plan_path, "--work", work3])
            run(["dispatch", plan_path, "--work", work3, "--no-reuse"])
            code, _o, _e = run(["collect", plan_path, "--work", work3, "--out", runs_root + "3"])
            check(
                code and "has modules" in code, "collect: refuses a cell built from other commits"
            )
    finally:
        os.chdir(old)


def test_resend():
    """#603: one cell again, and a killed dispatch's run, without editing runs.tsv."""
    old, cache = os.getcwd(), cp.CACHE
    os.chdir(os.path.join(HERE, "..", ".."))
    path = "campaigns/anthocnet-aodv-smoke.toml"
    plan, bad = cp.load_plan(path), "static-mesh-s1"
    try:
        with tempfile.TemporaryDirectory() as d:
            cp.CACHE = os.path.join(d, "cache")
            work, out = os.path.join(d, "work"), os.path.join(d, "runs")
            fake = cp.gh = FakeGitHub(plan, failed=[bad])
            run(["build", path, "--work", work])
            run(["dispatch", path, "--work", work])
            log = cp.read_log(work)
            collect = ["collect", path, "--work", work, "--out", out]
            code, _o, _e = run(collect)
            check(
                "--redispatch drops the 1 finished run(s)" in code and cp.read_log(work) == log,
                f"collect: says how to send a failed cell again ({code})",
            )
            first = fake.runs[int(log[bad])]
            first.update(status="in_progress", conclusion=None)
            code, _o, _e = run([*collect, "--redispatch"])
            check(
                "is in_progress" in code and cp.read_log(work) == log,
                "collect --redispatch: a run still running is kept",
            )
            first.update(status="completed", conclusion="failure")

            def silent(*args, **k):
                if "/actions/runs/" in args[0]:
                    raise RuntimeError("HTTP 502")
                return fake(*args, **k)

            cp.gh = silent
            code, _o, _e = run([*collect, "--redispatch"])
            check(
                "502" in code and cp.read_log(work) == log,
                "collect --redispatch: no answer from GitHub drops nothing",
            )
            cp.gh = fake
            code, _o, _e = run([*collect, "--redispatch"])
            rest = {k: v for k, v in log.items() if k != bad}
            check(
                "dropped 1 label(s)" in code
                and cp.read_log(work) == rest
                and not os.path.exists(out),
                "collect --redispatch: only the failed run is dropped",
            )
            fake.failed, sent = (), len(fake.dispatched)
            code, _o, _e = run(["dispatch", path, "--work", work])
            now = cp.read_log(work)
            check(
                code is None
                and len(fake.dispatched) == sent + 1
                and {**now, bad: 0} == {**log, bad: 0},
                f"dispatch: sends only that cell again ({code}, {now})",
            )
            code, _o, _e = run(collect)
            check(code is None, f"collect: succeeds then ({code})")

            # Killed before its line in runs.tsv, the run active, then finished.
            shutil.rmtree(cp.CACHE)
            shutil.rmtree(os.path.join(work, "artifacts"))
            sent, rid = len(fake.dispatched), int(now[bad])
            with open(os.path.join(work, "runs.tsv"), "w") as f:
                f.writelines(f"{k}\t{v}\n" for k, v in rest.items())
            for status in ("requested", "queued", "in_progress"):
                fake.runs[rid].update(status=status, conclusion=None)
                code, _o, _e = run(["dispatch", path, "--work", work])
                check(
                    code and f"{bad} (run {rid})" in code and len(fake.dispatched) == sent
                    and cp.read_log(work) == rest and not cp.read_reused(work),
                    f"dispatch: a {status} run that nothing logs is not sent twice ({code})",
                )  # fmt: skip
            fake.runs[rid].update(status="completed", conclusion="success")
            code, _o, _e = run(["dispatch", path, "--work", work])
            check(
                code is None and len(fake.dispatched) == sent
                and cp.read_reused(work) == {bad: f"run:{rid}"},
                f"dispatch: nor once it has finished ({code})",
            )  # fmt: skip
            # Of another version of the plan (another key): held while active, then not taken.
            os.remove(os.path.join(work, "reused.tsv"))
            shutil.rmtree(cp.CACHE, ignore_errors=True)
            name, data = fake.artifacts[rid]
            fake.artifacts[rid] = (name[:-4] + "0000", data)
            fake.artifacts = {
                r: x for r, x in fake.artifacts.items()
                if r == rid or fake.runs[r]["display_title"] != fake.runs[rid]["display_title"]
            }  # fmt: skip
            code, _o, _e = run(["dispatch", path, "--work", work])
            check(
                code is None and len(fake.dispatched) == sent + 1
                and cp.read_log(work)[bad] != str(rid),
                f"dispatch: a run of another version of the plan is not taken ({code})",
            )  # fmt: skip
    finally:
        cp.CACHE = cache
        os.chdir(old)


def test_run_id():
    """#619: GitHub's run list lags behind a dispatch."""
    old, cache, sleep = os.getcwd(), cp.CACHE, cp.time.sleep
    os.chdir(os.path.join(HERE, "..", ".."))
    path = "campaigns/anthocnet-aodv-smoke.toml"
    plan = cp.load_plan(path)
    labels = [j[0] for j in cp.jobs(plan)]
    everything = range(10**9)
    try:
        with tempfile.TemporaryDirectory() as d:
            cp.CACHE = os.path.join(d, "cache")
            slept = []
            cp.time.sleep = slept.append

            def start(name):
                fake, work = FakeGitHub(plan), os.path.join(d, name)
                cp.gh = fake
                run(["build", path, "--work", work])
                slept.clear()
                return fake, work, ["dispatch", path, "--work", work, "--no-reuse"]

            fake, work, cmd = start("id")
            fake.unlisted = everything
            code, _o, _e = run(cmd)
            log = cp.read_log(work)
            check(
                code is None and not slept and list(log) == labels
                and all(fake.runs[int(r)]["display_title"].endswith(k) for k, r in log.items()),
                f"dispatch: takes the id GitHub answers, whatever its list shows ({code}, {log})",
            )  # fmt: skip

            fake, work, cmd = start("no-id")
            fake.answers_id = False
            code, _o, _e = run(cmd)
            check(
                code is None and list(cp.read_log(work)) == labels,
                f"dispatch: without an id, the run is found by its name ({code})",
            )

            # No id, and a list that lags for longer than dispatch waits.
            fake, work, cmd = start("lag")
            fake.answers_id, fake.unlisted = False, everything
            try:
                run(cmd)
                check(False, "dispatch: no id and no listed run is an error")
            except RuntimeError as e:
                check("no new run appeared" in str(e), f"dispatch: says so ({e})")
            sent, rid = len(fake.dispatched), max(fake.runs)
            check(cp.read_log(work) == {}, "dispatch: the run it did not find is not logged")
            fake.answers_id, fake.unlisted = True, ()
            fake.runs[rid].update(status="in_progress", conclusion=None)
            code, _o, _e = run(cmd[:-1])
            check(
                code and f"{labels[0]} (run {rid})" in code
                and len(fake.dispatched) == sent + len(labels) - 1,
                f"dispatch: once listed, it is held, not sent twice ({code})",
            )  # fmt: skip
            fake.runs[rid].update(status="completed", conclusion="success")
            code, _o, _e = run(cmd[:-1])
            check(
                code is None and len(fake.dispatched) == sent + len(labels) - 1
                and cp.read_reused(work) == {labels[0]: f"run:{rid}"},
                f"dispatch: finished, it is taken ({code})",
            )  # fmt: skip

            # The cap counts what this call sent and the list does not show.
            fake, work, cmd = start("cap")
            fake.unlisted, fake.new_status = everything, "queued"
            code, _o, err = run([*cmd, "--cap", "1"])
            check(
                "cap 1 reached" in err and len(cp.read_log(work)) == 1,
                f"dispatch: the cap counts a run the list does not show ({err})",
            )
    finally:
        cp.CACHE, cp.time.sleep = cache, sleep
        os.chdir(old)

    def state(rid):
        if rid == 4:
            raise RuntimeError("HTTP 404")
        return {1: "success", 2: "queued", 3: "queued"}[rid]

    sent = {1, 2, 3, 4}
    n = cp.change_plan.lagging(sent, {"t": [3]}, state)
    check(n == 2 and sent == {2, 4}, f"lagging: listed or over leaves, no answer counts ({sent})")


def test_resend_guards():
    """#612's review: what a drop may not undo, and what a held cell may not hide."""
    old, cache = os.getcwd(), cp.CACHE
    os.chdir(os.path.join(HERE, "..", ".."))
    path = "campaigns/anthocnet-aodv-smoke.toml"
    plan = cp.load_plan(path)
    labels = [j[0] for j in cp.jobs(plan)]
    try:
        with tempfile.TemporaryDirectory() as d:
            cp.CACHE = os.path.join(d, "cache")
            work, out = os.path.join(d, "work"), os.path.join(d, "runs")
            # A successful run without all its seeds: its artifact stays, under the cell's key.
            fake = cp.gh = FakeGitHub(plan, partial=[labels[0]])
            run(["build", path, "--work", work])
            run(["dispatch", path, "--work", work])
            log, sent = cp.read_log(work), len(fake.dispatched)
            with open(os.path.join(work, "reused.tsv"), "w") as f:  # what it was run to replace
                f.write(f"{labels[0]}\trun:7\n{labels[1]}\trun:8\n")
            run(["collect", path, "--work", work, "--out", out, "--redispatch"])
            check(
                labels[0] not in cp.read_log(work) and cp.read_reused(work) == {labels[1]: "run:8"},
                "collect --redispatch: a dropped cell does not fall back to an older source",
            )
            os.remove(os.path.join(work, "reused.tsv"))
            fake.partial = ()
            # An earlier collect cached it whole, before a re-run on GitHub under its id.
            _title, inputs = cp.cell_inputs(
                plan, cp.load_state(work), labels[0], cp.jobs(plan)[0][2]
            )
            cp.cache_put(inputs["key"], fake.results(inputs), f"run:{log[labels[0]]}")
            code, _o, _e = run(["dispatch", path, "--work", work])
            check(
                code is None and len(fake.dispatched) == sent + 1
                and cp.read_log(work)[labels[0]] != log[labels[0]],
                f"dispatch: the rejected run is not found by its key again ({code})",
            )  # fmt: skip

            # A label dropped after the budget and the step limit were checked.
            sent, rid = len(fake.dispatched), cp.read_log(work)[labels[0]]

            def meanwhile(*args, **k):
                if "status=queued" in args[0] and "per_page=100" in args[0]:
                    cp.change_plan.drop_runs(work, {(labels[0], rid): "rejected"})
                return fake(*args, **k)

            cp.gh = meanwhile
            code, _o, err = run(["dispatch", path, "--work", work])
            check(
                code is None and len(fake.dispatched) == sent
                and f"dropped from runs.tsv meanwhile, run dispatch again: {labels[0]}" in err,
                f"dispatch: sends no cell its guards did not check ({code}, {err})",
            )  # fmt: skip

            # The cap is reached before the held cell's turn.
            cp.gh = fake
            last = labels[-1]
            fake.runs[int(log[last])].update(status="in_progress", conclusion=None)
            os.remove(os.path.join(work, "runs.tsv"))
            for r in fake.artifacts:
                fake.expired.add(r)
            shutil.rmtree(cp.CACHE, ignore_errors=True)
            fake.active = 99
            code, _o, err = run(["dispatch", path, "--work", work])
            check(
                "cap" in err and code and f"{last} (run {log[last]})" in code
                and len(fake.dispatched) == sent,
                f"dispatch: at the cap, a held cell further on is named, and it fails ({code})",
            )  # fmt: skip
    finally:
        cp.CACHE = cache
        os.chdir(old)


def test_resend_reused():
    """#612's second review: the cells that reused.tsv names, and the cache's removal."""
    old, cache = os.getcwd(), cp.CACHE
    os.chdir(os.path.join(HERE, "..", ".."))
    path = "campaigns/anthocnet-aodv-smoke.toml"
    plan = cp.load_plan(path)
    label, _cell, args = cp.jobs(plan)[0]
    try:
        with tempfile.TemporaryDirectory() as d:
            cp.CACHE = os.path.join(d, "cache")
            first, work, out = (os.path.join(d, n) for n in ("first", "work", "runs"))
            fake = cp.gh = FakeGitHub(plan)
            run(["build", path, "--work", first])
            run(["dispatch", path, "--work", first])
            run(["build", path, "--work", work])
            run(["dispatch", path, "--work", work])
            was, sent = cp.read_reused(work), len(fake.dispatched)
            check(len(was) == 3 and not cp.read_log(work), f"every cell is reused ({was})")
            source = int(was[label].removeprefix("run:"))

            # Its source's artifact expires before the collect, no copy of it left here.
            shutil.rmtree(cp.CACHE)
            shutil.rmtree(os.path.join(work, "artifacts"))
            fake.expired.add(source)
            collect = ["collect", path, "--work", work, "--out", out]
            code, _o, _e = run(collect)
            check(
                "--redispatch drops the 1 finished" in code and cp.read_reused(work) == was,
                f"collect: a reused source that is gone can be dropped ({code})",
            )
            code, _o, _e = run([*collect, "--redispatch"])
            rest = {k: v for k, v in was.items() if k != label}
            check(
                "dropped 1 label(s)" in code and cp.read_reused(work) == rest,
                f"collect --redispatch: only that source is dropped ({code})",
            )
            code, _o, _e = run(["dispatch", path, "--work", work])
            check(
                code is None and len(fake.dispatched) == sent + 1
                and list(cp.read_log(work)) == [label],
                f"dispatch: sends only that cell ({code})",
            )  # fmt: skip
            code, _o, _e = run(collect)
            check(code is None, f"collect: succeeds then ({code})")

            # --no-reuse killed before its line: the replacement is held, then taken.
            fake.expired.clear()
            os.remove(os.path.join(work, "runs.tsv"))
            os.remove(os.path.join(work, "dropped.tsv"))
            with open(os.path.join(work, "reused.tsv"), "w") as f:
                f.writelines(f"{k}\t{v}\n" for k, v in was.items())
            key = cp.job_key(plan, cp.load_state(work), args)
            cp.cache_put(key, cp.source_text(work, key, was[label]), was[label])

            def killed(*a, **k):
                answer = fake(*a, **k)
                if a[0] == "-X":
                    raise KeyboardInterrupt
                return answer

            cp.gh = killed
            try:
                run(["dispatch", path, "--work", work, "--no-reuse"])
                raise AssertionError("the dispatch was to be killed")
            except KeyboardInterrupt:
                pass
            cp.gh, sent = fake, len(fake.dispatched)
            rid = max(fake.runs)
            check(
                not cp.read_log(work) and cp.read_reused(work) == rest,
                "dispatch --no-reuse: the cell it sends leaves reused.tsv, the others stay",
            )
            fake.runs[rid].update(status="in_progress", conclusion=None)
            code, _o, _e = run(["dispatch", path, "--work", work])
            check(
                code and f"{label} (run {rid})" in code and len(fake.dispatched) == sent,
                f"dispatch: the unlogged replacement is held ({code})",
            )
            fake.runs[rid].update(status="completed", conclusion="success")
            code, _o, _e = run(["dispatch", path, "--work", work])
            check(
                code is None and len(fake.dispatched) == sent
                and cp.read_reused(work) == {**rest, label: f"run:{rid}"},
                f"dispatch: then taken, not the source it replaces ({code})",
            )  # fmt: skip

            # Killed between its writes to dropped.tsv and reused.tsv.
            with open(os.path.join(work, "reused.tsv"), "w") as f:
                f.writelines(f"{k}\t{v}\n" for k, v in was.items())
            _c, out_s, _e = run(["status", path, "--work", work])
            code, _o, _e = run(collect)
            check(
                f"{label}: not dispatched" in code and f"{label}\t-\tnot-dispatched" in out_s,
                f"collect, status: a replaced source is not taken from reused.tsv ({code})",
            )
            code, _o, _e = run(["dispatch", path, "--work", work])
            check(
                code is None and cp.read_reused(work) == {**was, label: f"run:{rid}"},
                f"dispatch: nor is it ({code})",
            )

            # The reused source is being run again, or GitHub does not say.
            shutil.rmtree(cp.CACHE)
            shutil.rmtree(os.path.join(work, "artifacts"))
            fake.expired.add(rid)
            fake.runs[rid].update(status="in_progress", conclusion=None)
            now = cp.read_reused(work)

            def silent(*a, **k):
                if a[0].endswith(f"/actions/runs/{rid}"):
                    raise RuntimeError("HTTP 502")
                return fake(*a, **k)

            for gh, why in ((fake, "running"), (silent, "unknown")):
                cp.gh = gh
                code, _o, _e = run([*collect, "--redispatch"])
                check(
                    "has no artifact" in code and "dropped" not in code
                    and cp.read_reused(work) == now,
                    f"collect --redispatch: a reused run whose state is {why} is kept ({code})",
                )  # fmt: skip
            cp.gh = fake
            fake.expired.discard(rid)
            fake.runs[rid].update(status="completed", conclusion="success")

            # The cache entry goes between the read of its files and the timestamp.
            cp.cache_put(key, cp.source_text(work, key, f"run:{rid}"), f"run:{rid}")
            utime = os.utime

            def late(p, *a, **k):
                shutil.rmtree(p)
                return utime(p, *a, **k)

            os.utime = late
            try:
                check(cp.cache_get(key) is None, "cache_get: an entry removed meanwhile is a miss")
            finally:
                os.utime = utime
            cp.gh = lambda url, *_a: "1" if "status=requested" in url else "0"
            check(cp.active_runs() == 1, "the cap counts a requested run")
            cp.gh = fake
            cp.cache_put(key, cp.source_text(work, key, f"run:{rid}"), f"run:{rid}")

            # Two commands remove the cache entry of a dropped run at once.
            cp.change_plan.drop_runs(work, {(label, str(rid)): "rejected"})
            rmtree = shutil.rmtree

            def twice(p, *a, **k):
                rmtree(p)
                return rmtree(p, *a, **k)

            shutil.rmtree = twice
            try:
                code, _o, err = run(["plan", path, "--work", work])
            finally:
                shutil.rmtree = rmtree
            check(
                code is None and not os.path.exists(os.path.join(cp.CACHE, key)),
                f"plan: a cache entry removed meanwhile is a miss ({code})",
            )

            # A replaced benchmarks cell is not found there again; its file's others are.
            fake.expired.update(fake.artifacts)
            path_b, find = "benchmarks:/b/cells/x.txt", cp.benchmarks_cell
            cp.change_plan.drop_runs(work, {(label, cp.dropped_id(path_b, key)): "replaced"})
            cp.benchmarks_cell = lambda _root, _key: (path_b, "text")
            try:
                found = [
                    cp.find_reuse(plan, {}, work, label, args, k, "/b", verify=False)
                    for k in (key, "f" * 64)
                ]
            finally:
                cp.benchmarks_cell = find
            check(
                found == [None, (path_b, "text")],
                f"dropped.tsv names a benchmarks source by the cell's key ({found})",
            )
    finally:
        cp.CACHE = cache
        os.chdir(old)


def test_build_inline():
    # build --inline: the plan's text as campaign-image.yml's plan_toml (#448).
    plan = example()
    del plan["install"]
    plan["modules"] = [
        "anthocnet=swarm-routing/AntHocNet@" + "a" * 40 + ":ns3",
        *plan["modules"][1:],
    ]
    text = toml_of(plan)
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "release-anthocnet.toml")
        with open(path, "w") as f:
            f.write(text)
        fake = FakeGitHub(cp.load_plan(path))
        cp.gh = fake
        work = os.path.join(d, "work")
        code, _o, _e = run(["build", path, "--work", work])
        check(
            code and "--inline" in code and not fake.dispatched,
            "build: a plan outside campaigns/ is refused, naming --inline",
        )
        code, out, _e = run(["build", path, "--inline", "--work", work])
        check(code is None and IMAGE in out, f"build --inline: records the image ({code})")
        label = f"inline {plan['name']}@{hashlib.sha256(text.encode()).hexdigest()[:12]}"
        check(
            fake.dispatched[0][1]["inputs"] == {"plan_toml": text, "label": label},
            "build --inline: dispatches the plan's text and a label naming its sha256",
        )
        state = cp.load_state(work)
        check(
            state["image_inputs"]["plan_toml"] == text and state["plan"] == path,
            "build --inline: the state records the inputs the image was built from",
        )
        run_dir = os.path.join(d, "runs")
        run(["dispatch", path, "--work", work])
        code, _o, _e = run(["collect", path, "--work", work, "--out", run_dir])
        check(code is None, f"build --inline: the campaign collects ({code})")
        (manifest,) = [
            os.path.join(r, "manifest.json")
            for r, _ds, fs in os.walk(run_dir)
            if "manifest.json" in fs
        ]
        with open(manifest) as f:
            first = json.load(f)["commands"][0]
        check(
            "/campaign-image.yml/dispatches" in first and '"plan_toml"' in first,
            "build --inline: the manifest's image command carries the plan's text",
        )
        with_install = os.path.join(d, "with-install.toml")
        shutil.copyfile(EXAMPLE, with_install)
        code, _o, _e = run(["build", with_install, "--inline", "--work", os.path.join(d, "w2")])
        check(code and "[install]" in code, "build --inline: refuses a plan with [install]")


def test_recover():
    # A campaign dispatched in one session, collected in another (#459).
    root = os.path.join(HERE, "..", "..")
    old = os.getcwd()
    os.chdir(root)
    plan_path = "campaigns/anthocnet-aodv-smoke.toml"
    plan = cp.load_plan(plan_path)
    try:
        with tempfile.TemporaryDirectory() as d:
            fake = FakeGitHub(plan)
            cp.gh = fake
            first, again = os.path.join(d, "first"), os.path.join(d, "again")
            run(["build", plan_path, "--work", first])
            run(["dispatch", plan_path, "--work", first, "--no-reuse"])
            run(
                [
                    "collect",
                    plan_path,
                    "--work",
                    first,
                    "--out",
                    os.path.join(d, "runs1"),
                ]
            )
            code, _o, _e = run(["collect", plan_path, "--work", again, "--out", d])
            check(code and "recover" in code, "collect: an empty --work points at recover")
            # Noise the recovery must skip: a failed rebuild of the image.
            fake.next_id += 100
            other = copy.deepcopy(fake.runs[min(fake.runs)])
            other.update(id=fake.next_id + 1, conclusion="failure")
            fake.runs[other["id"]] = other
            code, out, err = run(["recover", plan_path, "--work", again])
            check(code is None, f"recover runs ({code}, {err})")
            want, got = cp.load_state(first), cp.load_state(again)
            check(got == want, "recover: state.json as build and dispatch wrote it")
            check(
                cp.read_log(again) == cp.read_log(first),
                "recover: runs.tsv, every label to its run",
            )
            code, _o, _e = run(["recover", plan_path, "--work", again])
            check(code and "already holds" in code, "recover: never overwrites a state")
            code, _o, _e = run(
                [
                    "collect",
                    plan_path,
                    "--work",
                    again,
                    "--out",
                    os.path.join(d, "runs2"),
                ]
            )
            check(code is None, f"collect: from the recovered state ({code})")
            name = f"{TODAY}-anthocnet-aodv-smoke"
            for f in ("manifest.json", "cells/static-mesh.txt"):
                a = open(os.path.join(d, "runs1", name, f)).read()
                b = open(os.path.join(d, "runs2", name, f)).read()
                check(a == b, f"collect: {f} byte-identical from recovered state")

            # The ##PROV## checks still bite: a cell that ran another image.
            fake2 = FakeGitHub(plan, wrong=["static-mesh-s11"])
            cp.gh = fake2
            w1, w2 = os.path.join(d, "w1"), os.path.join(d, "w2")
            run(["build", plan_path, "--work", w1])
            run(["dispatch", plan_path, "--work", w1, "--no-reuse"])
            code, _o, _e = run(["recover", plan_path, "--work", w2])
            code, _o, _e = run(["collect", plan_path, "--work", w2, "--out", w2 + "-runs"])
            check(
                code and "not the campaign image" in code,
                "collect from recovered state: the same ##PROV## checks",
            )

            # A cell still running has no artifact yet, so nothing ties it to
            # the campaign: recover writes nothing until it finishes.
            fake3 = FakeGitHub(plan)
            cp.gh = fake3
            w3, w4 = os.path.join(d, "w3"), os.path.join(d, "w4")
            run(["build", plan_path, "--work", w3])
            run(["dispatch", plan_path, "--work", w3, "--no-reuse"])
            log = cp.read_log(w3)
            busy = int(log["static-mesh-s11"])
            fake3.runs[busy].update(status="in_progress", conclusion=None)
            saved = fake3.artifacts.pop(busy)
            code, _o, _e = run(["recover", plan_path, "--work", w4])
            check(
                code
                and "still queued or running: static-mesh-s11" in code
                and not os.path.exists(w4),
                f"recover: a running cell, nothing written ({code})",
            )
            # ... also when an older keyed run of the label exists (a failed one).
            fake3.artifacts[busy] = saved
            older = copy.deepcopy(fake3.runs[busy])
            older.update(id=busy - 500, status="completed", conclusion="failure")
            fake3.runs[older["id"]] = older
            fake3.artifacts[older["id"]] = saved
            del fake3.artifacts[busy]
            code, _o, _e = run(["recover", plan_path, "--work", w4])
            check(
                code and "static-mesh-s11 (run " + str(busy) in code,
                "recover: a newer running cell wins over an older keyed run",
            )
            fake3.runs[busy].update(status="completed", conclusion="success")
            fake3.artifacts[busy] = saved
            gone = int(log["static-mesh-s1"])
            del fake3.artifacts[gone]  # reused at dispatch, or never sent: no run to find
            # An image run past the first page: 120 newer image runs of other plans.
            for i in range(120):
                fake3.runs[5000 + i] = dict(
                    fake3.runs[min(fake3.runs)], id=5000 + i, display_title=f"image other-{i}"
                )
            code, out, err = run(["recover", plan_path, "--work", w4])
            check(
                code is None
                and cp.read_log(w4) == {"grid-rwp": log["grid-rwp"], "static-mesh-s11": str(busy)}
                and "no run found for static-mesh-s1" in err,
                f"recover: the image run on page 2, a missing cell named ({cp.read_log(w4)}, {err})",
            )
            # Every cell reused (no run of this campaign): the image alone is recovered.
            fake3.artifacts = {
                k: v for k, v in fake3.artifacts.items() if fake3.runs[k]["wf"] == cp.IMAGE_WORKFLOW
            }
            w8 = os.path.join(d, "w8")
            code, _o, err = run(["recover", plan_path, "--work", w8])
            check(
                code is None
                and cp.read_log(w8) == {}
                and cp.load_state(w8)["image"] == IMAGE
                and "date" not in cp.load_state(w8),
                f"recover: no cell run, the image alone ({code}, {err})",
            )
            run(["dispatch", plan_path, "--work", w8])
            check(
                "date" in cp.load_state(w8), "dispatch after an image-only recovery sets the date"
            )
            code, _o, _e = run(
                [
                    "recover",
                    plan_path,
                    "--work",
                    os.path.join(d, "w5"),
                    "--image-run",
                    str(busy),
                ]
            )
            check(
                code and "not the plan's" in code,
                "recover --image-run: refuses another run",
            )
            # Another version of the plan at the same path has the same run-name (#554).
            image_run = str(cp.load_state(first)["image_run"])
            version, load = cp.base_pin(plan)[0], cp.load_plan
            for what, change, want in (
                (
                    "first module",
                    {"modules": [plan["modules"][0].replace(LEAD7, "0" * 7)]},
                    "0" * 7,
                ),
                ("pin", {"base": f"{version}@sha256:{'c' * 64}"}, f"{LEAD7}-ccccccc-optimized"),
                ("own pin", {"base": f"{version}@sha256:{'b' * 64}"}, None),
            ):
                cp.load_plan = lambda path, change=change: {**load(path), **change}
                for i, extra in enumerate(([], ["--image-run", image_run])):
                    w = os.path.join(d, f"{what}{i}")
                    code, _o, _e = run(["recover", plan_path, "--work", w, *extra])
                    if want is None:
                        check(
                            cp.load_state(w).get("image"), f"recover {extra}: the {what} ({code})"
                        )
                        continue
                    check(
                        code and want in code and f"{LEAD7}-bbbbbbb" in code,
                        f"recover {extra}: refuses the image of another {what} ({code})",
                    )
                    check(
                        not os.path.exists(w), f"recover {extra}: another {what}, nothing written"
                    )
            cp.load_plan = load
            cp.gh = FakeGitHub(plan)
            code, _o, _e = run(["recover", plan_path, "--work", os.path.join(d, "w7")])
            check(
                code and "no successful" in code,
                "recover: no image run, nothing written",
            )
            check(
                not os.path.exists(os.path.join(d, "w7")),
                "recover: writes nothing on failure",
            )

        # build --inline: the image run is found by the inline name.
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "inline.toml")
            text = toml_of({k: v for k, v in example().items() if k != "install"})
            with open(path, "w") as f:
                f.write(text)
            fake = FakeGitHub(cp.load_plan(path))
            cp.gh = fake
            first, again = os.path.join(d, "first"), os.path.join(d, "again")
            code, _o, _e = run(["build", path, "--inline", "--work", first])
            run(["dispatch", path, "--work", first, "--no-reuse"])
            code, _o, err = run(["recover", path, "--work", again])
            check(
                code is None and cp.load_state(again) == cp.load_state(first),
                f"recover: an --inline build's state ({code}, {err})",
            )
    finally:
        os.chdir(old)


def test_pinned_base():
    # #457: a plan pins its base by digest; collect refuses a cell on another.
    plan = example()
    del plan["install"]
    plan["modules"] = [
        "anthocnet=swarm-routing/AntHocNet@" + "a" * 40 + ":ns3",
        *plan["modules"][1:],
    ]
    with tempfile.TemporaryDirectory() as d:
        for pin, ok in ((BASE, True), ("sha256:" + "e" * 64, False)):
            path = os.path.join(d, f"pinned-{ok}.toml")
            with open(path, "w") as f:
                f.write(toml_of(dict(plan, base="3.48-optimized@" + pin)))
            cp.gh = FakeGitHub(cp.load_plan(path))
            work = os.path.join(d, f"work-{ok}")
            code, out, _e = run(["plan", path, "--work", work])
            check(
                f"FROM ghcr.io/swarm-routing/ns3-dev:3.48-optimized@{pin}" in out,
                "plan: names the pinned base",
            )
            run(["build", path, "--inline", "--work", work])
            run(["dispatch", path, "--work", work, "--no-reuse"])
            out_dir = os.path.join(d, f"runs-{ok}")
            code, _o, _e = run(["collect", path, "--work", work, "--out", out_dir])
            if ok:
                check(code is None, f"collect: cells on the pinned base collect ({code})")
            else:
                check(
                    code and f"the plan pins {pin}" in code and not os.path.exists(out_dir),
                    f"collect: refuses cells on another base than the pin ({code})",
                )


def test_cell_key():
    mods = ["anthocnet@" + "1" * 40, "routing-bench@" + "2" * 40]
    args = "--scenario=paper --nNodes=50 --diag --protocols=anthocnet,aodv --runs=10 --firstRun=11"
    k = cp.cell_key(IMAGE, mods, "routing-compare", args)
    check(re.fullmatch(r"[0-9a-f]{64}", k), "cell_key: a 64-hex sha256")
    toks = args.split()
    for seed in range(5):
        random.Random(seed).shuffle(toks)
        same = cp.cell_key(IMAGE, list(reversed(mods)), "routing-compare", " ".join(toks))
        check(same == k, f"cell_key: flags and modules in any order give the same key ({seed})")
    check(
        cp.cell_key(cp.IMAGE + ":tag@sha256:" + "c" * 64, mods, "routing-compare", args) == k,
        "cell_key: only the image digest counts, not its tag",
    )
    other_mods = [mods[0], "routing-bench@" + "3" * 40]
    changed = {
        "the image digest": (OTHER, mods, "routing-compare", args),
        "a module commit": (IMAGE, other_mods, "routing-compare", args),
        "the module list": (IMAGE, mods[:1], "routing-compare", args),
        "the program": (IMAGE, mods, "isl-grid", args),
        "a flag value": (IMAGE, mods, "routing-compare", args.replace("50", "51")),
        "a flag added": (IMAGE, mods, "routing-compare", args + " --pause=0"),
        "the arms": (IMAGE, mods, "routing-compare", args.replace(",aodv", "")),
        "the arm order": (
            IMAGE,
            mods,
            "routing-compare",
            args.replace("anthocnet,aodv", "aodv,anthocnet"),
        ),
        "the seed block": (IMAGE, mods, "routing-compare", args.replace("=11", "=1")),
        "the seed count": (IMAGE, mods, "routing-compare", args.replace("--runs=10", "--runs=9")),
    }
    for what, inputs in changed.items():
        check(cp.cell_key(*inputs) != k, f"cell_key: changing {what} changes the key")
    real = cp.MARKERS_VERSION
    try:
        cp.MARKERS_VERSION = real + 1
        check(
            cp.cell_key(IMAGE, mods, "routing-compare", args) != k,
            "cell_key: the marker contract version changes the key",
        )
    finally:
        cp.MARKERS_VERSION = real


def cell_files(run_dir):
    """{cell: text without collect's '#' header line} of a collected run."""
    out = {}
    for name in sorted(os.listdir(os.path.join(run_dir, "cells"))):
        with open(os.path.join(run_dir, "cells", name)) as f:
            out[name] = f.read().split("\n", 1)[1]
    return out


def only_run(parent):
    return os.path.join(parent, os.listdir(parent)[0])


def test_reuse():
    """#94: dispatch reuses a cell found by its key; status, collect and
    verdicts read it as any other; a mismatch is an error."""
    root = os.path.join(HERE, "..", "..")
    old, cache = os.getcwd(), cp.CACHE
    os.chdir(root)
    plan_path = "campaigns/anthocnet-aodv-smoke.toml"
    plan = cp.load_plan(plan_path)

    def fresh(d, name, fake):
        """A new work directory with the image built in it."""
        cp.gh = fake
        work = os.path.join(d, name)
        run(["build", plan_path, "--work", work])
        return work

    def sent(fake):
        return [b for wf, b in fake.dispatched if wf == cp.CELL_WORKFLOW]

    def results(fake, rid):
        with zipfile.ZipFile(io.BytesIO(fake.artifacts[rid][1])) as z:
            return z.read("results.txt").decode()

    try:
        with tempfile.TemporaryDirectory() as d:
            cp.CACHE = os.path.join(d, "cache")
            fake = FakeGitHub(plan)
            work = fresh(d, "a", fake)
            code, out, err = run(["plan", plan_path, "--work", work])
            keys = [
                ln.split("\t")[1]
                for ln in out.splitlines()
                if ln.startswith("anthocnet-aodv-smoke/")
            ]
            check(
                code is None
                and all(re.fullmatch(r"[0-9a-f]{64}", k) for k in keys)
                and len(set(keys)) == 3,
                "plan: prints each cell's key once the image is built",
            )
            check("3 cells, 0 reusable, 3 to run" in err, f"plan: nothing reusable yet ({err})")
            code, _o, _e = run(["dispatch", plan_path, "--work", work])
            check(
                code is None
                and len(sent(fake)) == 3
                and [b["inputs"]["key"] for b in sent(fake)] == keys,
                "dispatch: found nowhere, so every cell runs, each with its key",
            )
            rid = max(fake.artifacts)
            check(
                fake.artifacts[rid][0] == f"campaign-cell-{keys[-1]}"
                and f" key={keys[-1]}\n" in results(fake, rid),
                "the cell's artifact and ##PROV## carry its key",
            )
            code, _o, _e = run(["collect", plan_path, "--work", work, "--out", d + "/runs-a"])
            check(code is None, f"collect: a keyed run ({code})")
            run_a = only_run(d + "/runs-a")
            _c, verdicts_a, _e = run(["verdicts", plan_path, "--dir", run_a])

            # Found in the workflow artifacts (the cache emptied).
            shutil.rmtree(cp.CACHE, ignore_errors=True)
            work_b = fresh(d, "b", fake)
            n = len(sent(fake))
            code, _o, err = run(["plan", plan_path, "--work", work_b])
            check(
                "3 cells, 3 reusable, 0 to run" in err, f"plan: counts the reusable cells ({err})"
            )
            code, out, err = run(["dispatch", plan_path, "--work", work_b])
            check(
                code is None
                and len(sent(fake)) == n
                and out.count("\treused run:") == 3
                and "(3 reused)" in err,
                f"dispatch: found in the workflow artifacts, nothing dispatched ({out})",
            )
            code, _o, err = run(["status", plan_path, "--work", work_b])
            check(
                "3 reused" in err and "3 cells, 3 reused, 0 run here" in err,
                f"status: reused cells count as done ({err})",
            )
            code, _o, _e = run(["collect", plan_path, "--work", work_b, "--out", d + "/runs-b"])
            check(code is None, f"collect: reads the reused cells ({code})")
            run_b = only_run(d + "/runs-b")
            check(
                cell_files(run_b) == cell_files(run_a), "collect: a reused cell's text is the run's"
            )
            _c, verdicts_b, _e = run(["verdicts", plan_path, "--dir", run_b])
            check(
                verdicts_a and verdicts_b == verdicts_a,
                "verdicts: byte-identical, reused or re-run",
            )
            bench = os.environ.get("NS3_TOOL_BENCHMARKS") or os.path.join(HERE, "benchmarks")
            p = subprocess.run(
                [sys.executable, os.path.join(bench, "tools", "validate_run.py"), "check", run_b],
                capture_output=True,
                text=True,
            )
            check(
                p.returncode == 0,
                f"benchmarks validate_run.py passes a run of keyed, reused cells:\n{p.stdout}{p.stderr}",
            )

            # The same cells with their flags in another order: the key sorts
            # them, so the earlier cells are reused, and the manifest names the
            # command each cell ran (its own ##ARGS##), not this plan's order.
            with open(plan_path) as f:
                toml = f.read()
            for spec in plan["cells"].values():
                toml = toml.replace(spec["args"], " ".join(reversed(spec["args"].split())))
            os.makedirs(os.path.join(d, "campaigns"))
            with open(os.path.join(d, plan_path), "w") as f:
                f.write(toml)
            os.chdir(d)  # build takes campaigns/<name>.toml, relative
            plan_r = plan_path
            cp.gh = fake
            work_r = os.path.join(d, "r")
            run(["build", plan_r, "--work", work_r])
            n = len(sent(fake))
            code, out, _e = run(["dispatch", plan_r, "--work", work_r])
            check(
                code is None and len(sent(fake)) == n and out.count("\treused run:") == 3,
                f"dispatch: flags in another order, same keys, every cell reused ({out})",
            )
            code, _o, _e = run(["collect", plan_r, "--work", work_r, "--out", d + "/runs-r"])
            run_r = only_run(d + "/runs-r")
            with open(os.path.join(run_r, "manifest.json")) as f:
                commands = json.load(f)["commands"]
            ran = [
                ln.removeprefix("##ARGS## ")
                for name in sorted(os.listdir(os.path.join(run_r, "cells")))
                for ln in open(os.path.join(run_r, "cells", name)).read().splitlines()
                if ln.startswith("##ARGS## ")
            ]
            check(
                code is None and ran and all(r in commands for r in ran),
                f"collect: the manifest names each reused cell's own command ({code})",
            )
            p = subprocess.run(
                [sys.executable, os.path.join(bench, "tools", "validate_run.py"), "check", run_r],
                capture_output=True,
                text=True,
            )
            check(
                p.returncode == 0,
                f"benchmarks validate_run.py passes reused cells whose flags the plan reorders:\n{p.stdout}{p.stderr}",
            )
            os.chdir(root)

            # The local cache: artifacts expired, no benchmarks, still reused, offline.
            fake.expired = set(fake.artifacts)
            work_c = fresh(d, "c", fake)
            code, out, _e = run(["dispatch", plan_path, "--work", work_c])
            check(
                code is None and out.count("\treused run:") == 3 and len(sent(fake)) == n,
                "dispatch: found in the local cache",
            )

            # Expired and not cached: not found, so the cells run.
            shutil.rmtree(cp.CACHE, ignore_errors=True)
            work_d = fresh(d, "d", fake)
            code, _o, err = run(["dispatch", plan_path, "--work", work_d])
            check(
                code is None and len(sent(fake)) == n + 3 and "artifact expired" in err,
                "dispatch: an expired artifact is not reused; the cell runs",
            )

            # A swarm-routing/benchmarks checkout holding the run collected above.
            shutil.rmtree(cp.CACHE, ignore_errors=True)
            bench_root = os.path.join(d, "benchmarks")
            shutil.copytree(d + "/runs-a", os.path.join(bench_root, "runs"))
            fake.expired = set(fake.artifacts)
            work_e = fresh(d, "e", fake)
            n = len(sent(fake))
            code, out, _e = run(
                ["dispatch", plan_path, "--work", work_e, "--benchmarks", bench_root]
            )
            check(
                code is None and out.count("\treused benchmarks:") == 3 and len(sent(fake)) == n,
                f"dispatch: found in a benchmarks run ({code})",
            )
            shutil.rmtree(cp.CACHE, ignore_errors=True)  # collect reads the benchmarks file again
            code, _o, _e = run(["collect", plan_path, "--work", work_e, "--out", d + "/runs-e"])
            _c, verdicts_e, _e = run(["verdicts", plan_path, "--dir", only_run(d + "/runs-e")])
            check(
                code is None and verdicts_e == verdicts_a,
                f"verdicts: byte-identical from a benchmarks run ({code})",
            )
            shutil.rmtree(cp.CACHE, ignore_errors=True)
            cell = os.path.join(
                bench_root, "runs", os.path.basename(run_a), "cells", "grid-rwp.txt"
            )
            with open(cell, "a") as f:
                f.write("# edited\n")
            code, _o, _e = run(
                ["dispatch", plan_path, "--work", fresh(d, "f", fake), "--benchmarks", bench_root]
            )
            check(
                code and "sha256 is not its manifest entry" in code,
                f"dispatch: a benchmarks cell that is not its manifest's is an error ({code})",
            )

            # A mismatched ##PROV## under the right artifact name: an error, never a re-run.
            shutil.rmtree(cp.CACHE, ignore_errors=True)
            fake.expired = set()
            rid = max(r for r, (nm, _z) in fake.artifacts.items() if nm.endswith(keys[0]))
            good = results(fake, rid)
            name = fake.artifacts[rid][0]
            for what, bad, needle in (
                (
                    "modules",
                    re.sub(r"modules=\S+", "modules=anthocnet@" + "9" * 40, good),
                    "has modules",
                ),
                ("key", good.replace(f"key={keys[0]}", "key=" + "0" * 64), "key=" + "0" * 64),
                ("seeds", good.replace("--firstRun=1", "--firstRun=2"), "recompute to key"),
            ):
                fake.artifacts[rid] = (name, fake.zip_of({"results.txt": bad}))
                work_g = os.path.join(d, f"g-{what}")
                fresh(d, f"g-{what}", fake)
                n = len(sent(fake))
                code, _o, _e = run(["dispatch", plan_path, "--work", work_g])
                check(
                    code and code.startswith("reuse:") and needle in code and len(sent(fake)) == n,
                    f"dispatch: a reused cell whose ##ARGS##/##PROV## {what} disagrees stops dispatch",
                )
            fake.artifacts[rid] = (name, fake.zip_of({"results.txt": good}))

            # --no-reuse runs every cell; plan counts nothing.
            work_h = fresh(d, "h", fake)
            n = len(sent(fake))
            code, _o, _e = run(["dispatch", plan_path, "--work", work_h, "--no-reuse"])
            check(code is None and len(sent(fake)) == n + 3, "dispatch --no-reuse: every cell runs")
            code, _o, err = run(["plan", plan_path, "--work", work_h, "--no-reuse"])
            check(
                "3 cells, 0 reusable, 3 to run" in err, "plan --no-reuse: counts nothing reusable"
            )
            # --no-reuse in a work directory whose cells were reused: they run,
            # and status and collect then read the runs.
            n = len(sent(fake))
            code, _o, _e = run(["dispatch", plan_path, "--work", work_b, "--no-reuse"])
            check(
                code is None and len(sent(fake)) == n + 3, "dispatch --no-reuse: reused labels run"
            )
            code, _o, err = run(["status", plan_path, "--work", work_b])
            check("3 success" in err and "0 reused" in err, f"status: the new runs win ({err})")
            # A dispatched cell's artifact whose ##ARGS## no longer match its key.
            rid = max(fake.artifacts)
            bad = results(fake, rid).replace("--diag", "--diag --pause=1", 1)
            fake.artifacts[rid] = (fake.artifacts[rid][0], fake.zip_of({"results.txt": bad}))
            shutil.rmtree(os.path.join(work_b, "artifacts"), ignore_errors=True)
            code, _o, _e = run(["collect", plan_path, "--work", work_b, "--out", d + "/runs-bb"])
            check(
                code and "recompute to key" in code,
                f"collect: a keyed cell gets the key checks too ({code})",
            )
            # collect reads a reused benchmarks cell from the file recorded at
            # dispatch (edited above, so its sha256 fails), not from another
            # run in the checkout that names the same key.
            shutil.copytree(
                os.path.join(d, "runs-a", os.path.basename(run_a)),
                os.path.join(bench_root, "runs", "0000-copy"),
            )
            shutil.rmtree(cp.CACHE, ignore_errors=True)
            code, _o, _e = run(["collect", plan_path, "--work", work_e, "--out", d + "/runs-ee"])
            check(
                code
                and "sha256 is not its manifest entry" in code
                and os.path.basename(run_a) in code,
                f"collect: reads the recorded benchmarks file, no key search ({code})",
            )

            # The cache keeps to its bound, the least recently used out first.
            cp.CACHE = os.path.join(d, "small")
            real = cp.CACHE_BYTES
            try:
                cp.CACHE_BYTES = 250
                for i in range(4):
                    cp.cache_put(f"{i:064x}", "x" * 100, "run:1")
                    os.utime(os.path.join(cp.CACHE, f"{i:064x}"), (1000 + i, 1000 + i))
                cp.cache_put("f" * 64, "y" * 100, "run:2")
                left = sorted(os.listdir(cp.CACHE))
                check(left == [f"{3:064x}", "f" * 64], f"cache: trimmed to its bound, LRU ({left})")
                check(cp.cache_get("f" * 64) == ("y" * 100, "run:2"), "cache: text and source")
            finally:
                cp.CACHE_BYTES = real
    finally:
        cp.CACHE = cache
        os.chdir(old)


def test_image_gone():
    """#174: a campaign image the registry no longer has (HTTP 404) stops
    dispatch before any cell; one it has, or a registry it cannot read, does not."""
    import urllib.error

    class Answer:
        def read(self, *_a):
            return b'{"token": "t"}'

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def close(self):
            pass

    def registry(head):
        def urlopen(req, timeout=None):
            if isinstance(req, str) or head is None:  # the token, or a manifest found
                return Answer()
            raise head

        return urlopen

    def http(code):
        return urllib.error.HTTPError("https://ghcr.io/v2/x", code, "x", {}, None)

    real = cp.urllib.request.urlopen
    try:
        for head, want, what in (
            (None, False, "the digest is there"),
            (http(404), True, "the registry says 404"),
            (http(403), False, "403: not readable, so not known gone"),
            (urllib.error.URLError("offline"), False, "the registry cannot be reached"),
        ):
            cp.urllib.request.urlopen = registry(head)
            check(REAL_IMAGE_GONE(IMAGE) is want, f"image_gone: {what}")
    finally:
        cp.urllib.request.urlopen = real

    root = os.path.join(HERE, "..", "..")
    old = os.getcwd()
    os.chdir(root)
    plan_path = "campaigns/anthocnet-aodv-smoke.toml"
    try:
        with tempfile.TemporaryDirectory() as d:
            fake = FakeGitHub(cp.load_plan(plan_path))
            cp.gh = fake
            work = os.path.join(d, "w")
            run(["build", plan_path, "--work", work])
            cp.image_gone = lambda image: True
            code, _o, _e = run(["dispatch", plan_path, "--work", work, "--no-reuse"])
            cells = [b for wf, b in fake.dispatched if wf == cp.CELL_WORKFLOW]
            check(
                code and "is gone from the registry" in code and "new --work" in code and not cells,
                f"dispatch: a gone image stops it before any cell, with the way out ({code})",
            )
    finally:
        cp.image_gone = lambda image: False
        os.chdir(old)


def test_cost():
    """#95: collect learns ##PERF## samples, plan prints the estimate, dispatch's budget guard."""
    root = os.path.join(HERE, "..", "..")
    old, old_env, old_cache = os.getcwd(), os.environ.get("NS3_CAMPAIGN_PERF"), cp.CACHE
    os.chdir(root)
    plan_path = "campaigns/anthocnet-aodv-smoke.toml"
    walls = {"anthocnet": 2.0, "aodv": 1.0}
    try:
        with tempfile.TemporaryDirectory() as d:
            store = os.environ["NS3_CAMPAIGN_PERF"] = os.path.join(d, "perf.jsonl")
            cp.CACHE = os.path.join(d, "cache")
            empty_out = run(["plan", plan_path, "--work", os.path.join(d, "none")])
            check("estimate" not in empty_out[2], "plan: no sample, no estimate line")
            fails(cp, "budget_minutes", lambda p: p.update(budget_minutes=0))

            work = os.path.join(d, "w")
            cp.gh = FakeGitHub(cp.load_plan(plan_path), perf=walls)
            run(["build", plan_path, "--work", work])
            run(["dispatch", plan_path, "--work", work])
            code, _o, err = run(["collect", plan_path, "--work", work, "--out", d + "/runs"])
            samples = cp.cost.read_samples(store)
            perf = [s for s in samples if s["kind"] == "perf"]
            over = sorted(s["seconds"] for s in samples if s["kind"] == "overhead")
            check(
                code is None and len(perf) == 2 * 40 and "recorded 83 cost sample(s)" in err,
                f"collect: every ##PERF## row and one overhead per run recorded ({code}, {err})",
            )
            check(over == [540.0, 570.0, 570.0], f"collect: overhead = run time - walls ({over})")
            check(
                {(s["arm"], s["nNodes"], s["time"], s["wall_s"]) for s in perf}
                == {("anthocnet", 50, 300, 2.0), ("aodv", 50, 300, 1.0)},
                "collect: samples carry their ##CONFIG##",
            )
            run(["collect", plan_path, "--work", work, "--out", d + "/runs2"])
            check(len(cp.cost.read_samples(store)) == 83, "collect: a second collect adds nothing")

            # #91: verdicts print per-arm cost on stderr, after stdout's unchanged verdicts.
            code, v_perf, err = run(["verdicts", plan_path, "--dir", only_run(d + "/runs")])
            cp.gh = FakeGitHub(cp.load_plan(plan_path))  # the same cells, without ##PERF##
            run(["build", plan_path, "--work", os.path.join(d, "bare")])
            run(["dispatch", plan_path, "--work", os.path.join(d, "bare"), "--no-reuse"])
            bare = os.path.join(d, "runs-bare")
            run(["collect", plan_path, "--work", os.path.join(d, "bare"), "--out", bare])
            code_b, v_bare, err_b = run(["verdicts", plan_path, "--dir", only_run(bare)])
            check(
                code is None and code_b is None and v_perf == v_bare and v_bare.count("\n") == 2,
                "verdicts: stdout byte-identical with and without ##PERF##",
            )
            check(err_b == "", f"verdicts: no ##PERF##, nothing on stderr ({err_b!r})")
            rows = err.splitlines()
            check(
                rows[0].startswith("cost\tcell\tarm\tn\tcpu_s/sim_s median [min..max]\t")
                and rows[0].endswith("descriptive, unpaired, noisy; never a verdict or a gate)")
                and rows[1:]
                == [
                    f"cost\t{c}\t{arm}\t20\t{cpu} [{cpu}..{cpu}]\t{eps} [{eps}..{eps}]"
                    for c in ("grid-rwp", "static-mesh")
                    for arm, cpu, eps in (
                        ("anthocnet", "0.006667", "500"),
                        ("aodv", "0.003333", "1000"),
                    )
                ],
                f"verdicts: per cell and arm, cpu_s / ##CONFIG## time= and events / wall ({rows})",
            )

            code, out, err = run(["plan", plan_path, "--work", os.path.join(d, "none")])
            check(out == empty_out[1], "plan: stdout byte-identical with samples")
            lines = [ln for ln in err.splitlines() if ln.startswith("estimate\t")]
            check(
                lines[0].startswith(
                    "estimate\tanthocnet\t3 cells, 0 reusable\t~1.3 runner-min\t"
                    "~0.7 min elapsed at cap 12\t(fit: cpu_s/sim_s, of another image, n=40, k=1.00"
                )
                and lines[1].startswith("estimate\taodv\t3 cells, 0 reusable\t~0.7 runner-min"),
                f"plan: per-arm runner-minutes and elapsed ({lines})",
            )
            check(
                lines[2]
                == "estimate\toverhead\t9.5 min per run (median of 3 run(s) of swarm-routing/sim-tools)"
                and lines[3]
                == "estimate\ttotal\t3 cells, 0 reusable\t~30.5 runner-min\t~10.5 min elapsed at cap 12",
                f"plan: overhead and total ({lines[2:]})",
            )
            _c, _o, err = run(["plan", plan_path, "--work", work])
            check(
                "estimate\ttotal\t3 cells, 3 reusable\t~0.0 runner-min" in err,
                "plan: reusable cells are free",
            )

            with open(store) as f:
                kept = [ln for ln in f if '"aodv"' not in ln]
            with open(store, "w") as f:
                f.writelines(kept)
            _c, _o, err = run(["plan", plan_path, "--work", os.path.join(d, "none")])
            check(
                "estimate\taodv\t3 cells, 0 reusable\t<=1.3 runner-min" in err
                and "upper bound from the slowest known arm, anthocnet" in err
                and "estimate\ttotal\t3 cells, 0 reusable\t<=" in err,
                "plan: an arm without samples is bounded by the slowest known arm",
            )

            def dispatched(fake):
                return len([b for wf, b in fake.dispatched if wf == cp.CELL_WORKFLOW])

            def guarded(name, *extra, plan=plan_path):
                fake = FakeGitHub(cp.load_plan(plan_path), perf=walls)
                cp.gh = fake
                w = os.path.join(d, name)
                run(["build", plan_path, "--work", w])
                return (*run(["dispatch", plan, "--work", w, "--no-reuse", *extra]), fake)

            code, _o, _e, fake = guarded("g1", "--budget-minutes", "10")
            check(
                code
                and code.startswith("dispatch refused: estimated")
                and "over the budget of 10.0" in code
                and "estimate\taodv\t" in code
                and dispatched(fake) == 0,
                f"dispatch: over the budget, refused before any cell, with the breakdown ({code})",
            )
            code, _o, err, fake = guarded("g2", "--budget-minutes", "10", "--yes-over-budget")
            check(
                code is None and dispatched(fake) == 3 and "over budget, dispatching anyway" in err,
                "dispatch: --yes-over-budget dispatches anyway",
            )
            code, _o, _e, fake = guarded("g3", "--budget-minutes", "100")
            check(code is None and dispatched(fake) == 3, "dispatch: within the budget")
            capped = os.path.join(d, "capped.toml")
            with open(plan_path) as f:
                text = f.read()
            with open(capped, "w") as f:
                f.write("budget_minutes = 10\n" + text)
            code, _o, _e, fake = guarded("g4", plan=capped)
            check(
                code and "over the budget of 10" in code and dispatched(fake) == 0,
                "dispatch: the plan's budget_minutes",
            )
            os.remove(store)
            code, _o, _e, fake = guarded("g5", "--budget-minutes", "10")
            check(
                code and "unknown cost" in code and dispatched(fake) == 0,
                "dispatch: a budget and no samples refuses (fails safe)",
            )
            code, _o, _e, fake = guarded("g6")
            check(code is None and dispatched(fake) == 3, "dispatch: no budget, no guard")
    finally:
        os.chdir(old)
        cp.CACHE = old_cache
        if old_env is None:
            os.environ.pop("NS3_CAMPAIGN_PERF", None)
        else:
            os.environ["NS3_CAMPAIGN_PERF"] = old_env


def test_shared_store():
    """#467: an empty ~/.cache, and plan's limit line from the shared store."""
    old, old_env = os.getcwd(), os.environ.pop("NS3_CAMPAIGN_PERF", None)
    old_cache, old_gh = cp.CACHE, cp.gh
    os.chdir(os.path.join(HERE, "..", ".."))
    plan_path = "campaigns/anthocnet-aodv-smoke.toml"
    args = cp.parameters(cp.load_plan(plan_path)["cells"]["grid-rwp"]["args"])
    rows = [
        {"kind": "perf", "id": f"{arm}{seed}", "arm": arm, "program": "routing-compare",
         "profile": "optimized", "image": BASE, "nNodes": args["nNodes"], "time": args["time"],
         "seed": seed, "wall_s": 3.0}
        for arm in ("anthocnet", "aodv") for seed in range(3)
    ]  # fmt: skip
    body = "".join(json.dumps(r) + "\n" for r in rows).encode()
    asked = []

    def served(*a, **_kw):
        asked.append(a)
        return base64.encodebytes(body).decode()

    def refused(*_a, **_kw):
        raise RuntimeError("HTTP 404")

    def limits(gh, d):
        cp.gh, cp.SHARED, cp.CACHE = gh, None, os.path.join(d, "cache")
        err = run(["plan", plan_path, "--work", os.path.join(d, "none")])[2]
        return err, [ln for ln in err.splitlines() if ln.startswith("limit\tgrid-rwp")]

    try:
        with tempfile.TemporaryDirectory() as d:
            err, lines = limits(refused, d)
            check(not lines and "using the local store only: HTTP 404" in err,
                  f"shared store: unreachable and no copy, said and not fatal ({err})")  # fmt: skip
            err, lines = limits(served, d)
            check(lines and "~2.0 min\tok" in lines[0] and "not read" not in err,
                  f"shared store: an empty cache has a limit line ({err})")  # fmt: skip
            check(asked == [("repos/swarm-routing/sim-tools/contents/campaigns/perf-samples.jsonl",
                             "--jq", ".content")], f"shared store: read once ({asked})")  # fmt: skip
            err, again = limits(refused, d)
            check(again == lines and "using its last copy" in err,
                  f"shared store: GitHub gone, the cached copy ({err})")  # fmt: skip
            for bad in (
                "",
                base64.b64encode(body[:-9]).decode(),
                base64.b64encode(b"[1]\n").decode(),
                base64.b64encode(json.dumps({**rows[0], "nNodes": 0}).encode()).decode(),  # no fit
                base64.b64encode(json.dumps(rows[0]).encode("utf-16")).decode(),
            ):
                err, again = limits(lambda *_a, _b=bad, **_kw: _b, d)
                check(again == lines and "using its last copy" in err,
                      f"shared store: an unusable answer keeps the cached copy ({bad[:9]!r}: {err})")  # fmt: skip
            # no curve, still a reading: a newer overhead replaces the cached one, and
            # the estimate from the local curve follows it
            with tempfile.TemporaryDirectory() as other:
                store = os.path.join(other, "own.jsonl")
                os.environ["NS3_CAMPAIGN_PERF"] = store
                cp.cost.append_samples(store, rows)
                totals = []
                for seconds in (5.0, 600.0):
                    over = {"kind": "overhead", "id": "o", "seconds": seconds}
                    answer = base64.b64encode(json.dumps(over).encode()).decode()
                    err, _lines = limits(lambda *_a, _s=answer, **_kw: _s, other)
                    check(cp.SHARED == [over] and "not read" not in err,
                          f"shared store: overhead samples alone are read ({cp.SHARED}, {err})")  # fmt: skip
                    totals.append(next(ln for ln in err.splitlines() if "total" in ln))
                del os.environ["NS3_CAMPAIGN_PERF"]
                check("~2.1 min elapsed" in totals[0] and "~12.0 min elapsed" in totals[1],
                      f"shared store: a newer overhead alone raises the estimate ({totals})")  # fmt: skip
            cp.gh = served  # one shared row re-measured here, one fuller there, one only here
            cp.SHARED = [{**rows[0], "wall_s": 3.0}, {**rows[1], "cpu_s": 3.0}]
            mine = [{**rows[2], "wall_s": 5.0}, {**rows[0], "wall_s": 9.0}, rows[1]]
            store = os.path.join(d, "own.jsonl")
            os.environ["NS3_CAMPAIGN_PERF"] = store
            cp.cost.append_samples(store, mine)
            got = cp.perf_samples()[-3:]
            check([(s["id"], s["wall_s"], s.get("cpu_s")) for s in got]
                  == [("anthocnet2", 5.0, None), ("anthocnet0", 9.0, None), ("anthocnet1", 3.0, 3.0)],
                  f"shared store: the local reading wins unless the shared one says more ({got})")  # fmt: skip
            del os.environ["NS3_CAMPAIGN_PERF"]
            cp.gh = lambda *_a, **_kw: open(os.path.join(d, "no", "gh"))  # gh not installed
            check(cp.run_seconds(7) is None, "a run's duration without gh is unknown, not an error")
            cp.OFFLINE = True
            check(limits(served, d)[1] == lines and len(asked) == 1, "shared store: --offline")
            cp.OFFLINE, cp.SHARED, cp.gh = False, None, served
            err = run(["plan", plan_path, "--offline", "--work", os.path.join(d, "none")])[2]
            check(cp.OFFLINE and len(asked) == 1 and lines[0] in err,
                  f"plan --offline: a TOML plan asks GitHub nothing ({asked}, {err})")  # fmt: skip
    finally:
        cp.gh, cp.SHARED, cp.CACHE, cp.OFFLINE = old_gh, [], old_cache, False
        os.chdir(old)
        if old_env is not None:
            os.environ["NS3_CAMPAIGN_PERF"] = old_env


def test_step_limit():
    """#460: plan's limit lines, the margin (flag, plan key), dispatch's refusal."""
    root = os.path.join(HERE, "..", "..")
    old, old_env, old_cache = os.getcwd(), os.environ.get("NS3_CAMPAIGN_PERF"), cp.CACHE
    os.chdir(root)
    plan_path = "campaigns/anthocnet-aodv-smoke.toml"
    plan = cp.load_plan(plan_path)
    try:
        with tempfile.TemporaryDirectory() as d:
            store = os.environ["NS3_CAMPAIGN_PERF"] = os.path.join(d, "perf.jsonl")
            cp.CACHE = os.path.join(d, "cache")
            none = os.path.join(d, "none")
            _c, _o, err = run(["plan", plan_path, "--work", none])
            check(
                "limit\tno ##PERF## samples: no job's wall time is known" in err,
                f"plan: no sample, said plainly ({err})",
            )
            fails(cp, "step_limit_margin", lambda p: p.update(step_limit_margin=0))
            fails(cp, "step_limit_margin", lambda p: p.update(step_limit_margin=1.5))
            p = cp.parameters(plan["cells"]["grid-rwp"]["args"])
            cp.cost.append_samples(store, [
                {"kind": "perf", "id": f"s{arm}{seed}", "arm": arm, "program": plan["program"],
                 "profile": "optimized", "scenario": "x", "nNodes": p["nNodes"],
                 "time": p["time"], "seed": seed, "wall_s": wall}
                for arm, wall in (("anthocnet", 2.0), ("aodv", 1.0)) for seed in range(3)
            ])  # fmt: skip
            _c, _o, err = run(["plan", plan_path, "--work", none])
            lines = [ln for ln in err.splitlines() if ln.startswith("limit\t")]
            check(
                # scenario=x is not the cell's: priced from the arm's curve and
                # said to be an extrapolation (#504)
                lines[0]
                == "limit\tgrid-rwp\t~1.0 min\tok\t(wall_s, of an image not recorded, extrapolated: no samples of its "
                "configuration, the arm's curve over all its samples)"
                and lines[-1].startswith("limit\t0 of 3 job(s) over 238 min"),
                f"plan: each job's wall time, ok under the margin ({lines})",
            )
            # 0.001 of 340 min is 20.4 s: every job (3 s a seed) is over, 6 seeds fit.
            _c, _o, err = run(["plan", plan_path, "--work", none, "--step-limit-margin", "0.001"])
            check(
                "limit\tgrid-rwp\t~1.0 min\tOVER 0.3 min (0.1% of the 340-min step limit): "
                "20 seed(s) in the block, blocks of at most 6 seed(s) fit"
                in err
                and "limit\tstatic-mesh-s1\t~0.5 min\tOVER" in err,
                f"plan --step-limit-margin: flags, with the largest block that fits ({err})",
            )
            keyed = os.path.join(d, "keyed.toml")
            with open(plan_path) as f:
                text = f.read()
            with open(keyed, "w") as f:
                f.write("step_limit_margin = 0.001\n" + text)
            _c, _o, err = run(["plan", keyed, "--work", none])
            check("blocks of at most 6 seed(s) fit" in err, "plan: the plan's step_limit_margin")
            code, _o, _e = run(["plan", plan_path, "--work", none, "--step-limit-margin", "2"])
            check(code and "0 < margin <= 1" in code, "plan: a margin outside (0, 1] is refused")

            def sent(name, *extra, path=plan_path):
                fake = FakeGitHub(plan)
                cp.gh = fake
                w = os.path.join(d, name)
                run(["build", plan_path, "--work", w])
                got = run(["dispatch", path, "--work", w, "--no-reuse", *extra])
                return (*got, len([b for wf, b in fake.dispatched if wf == cp.CELL_WORKFLOW]))

            code, _o, _e, n = sent("l1", "--step-limit-margin", "0.001")
            check(
                code and code.startswith("dispatch refused: 3 job(s) over the step-limit margin")
                and "blocks of at most 6 seed(s) fit" in code and n == 0,
                f"dispatch: refuses a flagged job before any cell ({code})",
            )  # fmt: skip
            code, _o, _e, n = sent("l2", path=keyed)
            check(code and code.startswith("dispatch refused") and n == 0,
                  "dispatch: refuses on the plan's margin")  # fmt: skip
            code, _o, err, n = sent("l3", "--step-limit-margin", "0.001", "--yes-over-limit")
            check(
                code is None and n == 3 and "dispatching anyway" in err,
                f"dispatch --yes-over-limit: dispatches anyway ({code})",
            )
            code, _o, _e, n = sent("l4")
            check(code is None and n == 3, "dispatch: under the margin, no refusal")
    finally:
        os.chdir(old)
        cp.CACHE = old_cache
        if old_env is None:
            os.environ.pop("NS3_CAMPAIGN_PERF", None)
        else:
            os.environ["NS3_CAMPAIGN_PERF"] = old_env


@contextlib.contextmanager
def image_lock():
    """The validator checks a run's base image against the history of
    swarm-routing/.github's ns3-image.lock (swarm-routing/benchmarks#211): a
    repository whose lock names BASE before every run here, so it stays offline."""
    old = os.environ.get("NS3_IMAGE_LOCK_REPO")
    with tempfile.TemporaryDirectory() as repo:
        with open(os.path.join(repo, "ns3-image.lock"), "w", encoding="utf-8") as f:
            f.write(f"NS3_VERSION=3.48\nIMAGE_OPTIMIZED_DIGEST={BASE}\n")
        git = ["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@t"]
        when = {"GIT_COMMITTER_DATE": "2026-01-01T00:00:00Z"}
        subprocess.run(["git", "init", "-q", repo], check=True)
        subprocess.run([*git, "add", "ns3-image.lock"], check=True)
        subprocess.run([*git, "commit", "-qm", "lock"], check=True, env={**os.environ, **when})
        os.environ["NS3_IMAGE_LOCK_REPO"] = repo
        try:
            yield
        finally:
            if old is None:
                del os.environ["NS3_IMAGE_LOCK_REPO"]
            else:
                os.environ["NS3_IMAGE_LOCK_REPO"] = old


def fails(mod, needle, change):
    plan = example()
    change(plan)
    errs = mod.validate(plan)
    check(any(needle in e for e in errs), f"validator: {needle} ({errs})")


if __name__ == "__main__":
    with image_lock():
        test_validate()
        test_plan_and_inputs()
        test_stage()
        test_campaign()
        test_resend()
        test_run_id()
        test_resend_guards()
        test_resend_reused()
        test_build_inline()
        test_recover()
        test_pinned_base()
        test_cell_key()
        test_reuse()
        test_image_gone()
        test_cost()
        test_shared_store()
    test_step_limit()
    print("test_campaign: all ok")
