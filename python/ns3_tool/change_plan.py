#!/usr/bin/env python3
# Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
# SPDX-License-Identifier: MIT OR GPL-2.0-only
"""Change-test campaigns in a protocol repository (#81): AntHocNet's plans.

Ported from AntHocNet's tools/bench/campaign.py (AntHocNet#662), with the
repository, the caller workflow and the plan path as parameters, so every
protocol repository runs its own change tests through
swarm-routing/.github's reusable-benchmark-cell.yml (swarm-routing/.github#157,
epic #156). `ns3-campaign` routes a plan here when it has a `generation` key
(a .yaml/.yml plan always does); the multi-protocol release plans
(campaigns/*.toml) stay in campaign.py.

    ns3-campaign validate PLAN [--require-dependencies]   # its commits against the caller's (#454)
    ns3-campaign validate PLAN --cells DIR          # its stored cells against the plan (#454)
    ns3-campaign plan     PLAN                      # every job; dispatches nothing
    ns3-campaign dispatch PLAN [--arm A] [--cap N] [--wait] [--dry-run] [--no-reuse]
    ns3-campaign recover  PLAN [--arm A]            # state.json + runs.tsv rebuilt from GitHub (#497)
    ns3-campaign status   PLAN [--arm A] [--brief]
    ns3-campaign collect  PLAN --out DIR [--from DIR] [--arm A] [--redispatch]
    ns3-campaign verdicts PLAN --dir DIR [--arm A] [--control B]

Every GitHub command takes `--repo owner/name` (default: the plan's `repo`)
and `--workflow FILE` (default: the plan's `workflow`, else
benchmark-cell.yml): the repository's thin caller of the reusable cell, and
`--dispatcher gh|rest` (default $NS3_CAMPAIGN_DISPATCHER, else gh): `gh api`,
or the same calls through urllib with GH_TOKEN/GITHUB_TOKEN for a session
that may not run gh (`rest_api`, #435; campaign.py's docstring). `plan` takes
`--dispatcher` too, as campaign.py's does, without effect (NST-003). State
(pins, dispatch date, the label -> run id log `runs.tsv`, downloaded
artifacts) lives in `--work`, default .campaign/<generation>/, so `dispatch`
is resumable: it dispatches until the cap and exits, and is re-run until every
label is logged.

    state.json   repo, workflow, date, pins (arm -> [source_sha, image]); with
                 freeze: true, ref ({branch, sha, tag}); with rolling_image:
                 true, images (tag -> digest ref); deps, from the first collect
    runs.tsv     label<TAB>run id[<TAB>reused], one line per dispatched job
    dropped.tsv  label<TAB>run id<TAB>why (rejected | lost), one line per run that
                 `collect --redispatch` dropped: `dispatch` never takes it again
    runs.lock    held while these are written, empty

A campaign whose dispatching session is gone (#497): in a new session, with
an empty --work, `recover PLAN` rebuilds state.json and runs.tsv from the
repository's caller runs (as campaign.py's `recover` does for a TOML plan,
#459), then `status`, `collect` and `verdicts` run as in the first session.
Each job's run is the newest finished workflow_dispatch run of the caller
named `<generation>/<label>`; when the caller forwards `key` (read at the
campaign's ref: with `freeze: true` the existing `campaign/<generation>` tag,
recorded as state.json `ref`, else `ref`), only a run that uploaded the job's
`benchmark-cell-<key>` (expired or not) counts, so a same-named run of
another plan, pin or caller is never taken; without `key` the run-name alone
decides. A rolling plan's digest is read back from the newest finished cell
of its arms (its ##PROV## image=; with `key`, only a cell whose run uploaded
its job's key on that digest) and recorded as `dispatch` would have. The
runs are listed unfiltered and the event checked locally (GitHub caps a
filtered run search at 1,000 results); --work must be missing or empty.
`pins` names the arms with a recovered run, `date` is the earliest recovered
run's creation date (UTC). While a run of a label is queued or running and
newer than its match, recover writes nothing and asks to be run again once
it finishes. A reused cell has no run named for this generation: recover
lists it, with the unsent jobs, as not found, and `dispatch` reuses or sends
them.

A campaign is cells x arms (AntHocNet's format, unchanged):

    generation: v230              # file suffix
    ref: main                     # the branch the caller workflow is dispatched from
    freeze: true                  # optional: dispatch every cell at a tag of it, below
    repo: swarm-routing/AntHocNet # the repository whose caller runs the cells
    workflow: benchmark-cell.yml  # that caller (default benchmark-cell.yml)
    source_sha: <40 hex>          # REQUIRED to dispatch: the commit every cell runs
    image: ghcr.io/...@sha256:... # REQUIRED to dispatch: the image every cell runs
    dependencies:                 # optional: what the caller must build beside it, below
      swarm-core: <40 hex>
      routing-bench: <40 hex>
    pins:                         # optional, per arm (a PR arm against a base arm):
      base: {source_sha: <40 hex>, image: ghcr.io/...@sha256:...}
    program: routing-compare      # the MANET program (default anthocnet-compare)
    cap: 12
    control: control              # the arm whose files carry no arm suffix
    arms:
      control: ""
      quiet: "--ns3::anthocnet::RoutingProtocol::QuietMode=true"
    cells:
      scale-500:
        workflow: benchmark-cell.yml
        inputs: {harness: anthocnet-compare, args: "--scenario=paper --runs=2 ..."}
        blocks: [1, 5, 9]          # one job per firstRun, one file
        armArgs: {quiet: "--..."}  # this cell only
    jobs:
      - {arms: [control, quiet], cells: "*", inputs: {protocols: "anthocnet,aodv"}}

`source_sha` and `image` are what every cell is pinned to: `dispatch` passes
them to the reusable cell, which checks out `source_sha` whatever the dispatch
ref and fails unless HEAD is that commit (AntHocNet#867), and runs `image` by
digest. An arm's `pins` entry overrides either for that arm. `collect` reads
each cell's ##PROV## line and rejects a cell whose commit= or image digest is
not its arm's pin; it lists the rejected labels for re-dispatch, and
`--redispatch` drops them from runs.tsv so the next `dispatch` sends them
again; so it does with a successful run whose artifact is gone (expired after 7
days), but never with one still running, or when GitHub does not answer (#603).
Never edit runs.tsv for this. It also rejects a run that is not whole (#604): one that finished without
success (not looked at with `--from`; one still running is only not ready), or
one that lacks a ##RUN## row for a seed of a protocol, or has one for a seed
that is not the job's. A run that stops at its time limit does so again: cut
its cell into smaller seed blocks in the plan, and the runs logged for the
larger blocks are rejected too. Which seeds and
protocols, the job's own `--runs`, `--firstRun` and `--protocols` say, else
the ##CONFIG## line of the run; when neither does, or an old harness printed
no ##RUN## rows, a warning says that the seeds were not checked. The file an
earlier `collect` wrote for the cell of such a run is renamed
`<file>.rejected`. The dependencies (swarm-core, routing-bench) are built at the commits
the caller workflow names, at the dispatch ref, so a dependency bump merged
on `ref` while a campaign is in flight changes its later cells (#148). A plan
that pre-registers them says so in `dependencies` (#454; module: commit, every
module of the caller's `dependencies:`, 40 hex digits). It chooses nothing, it
is compared: `validate` and `dispatch` (before any run, tag or state) refuse a
caller that names another set at the campaign's ref, and `collect` holds every
cell's ##PROV## to it instead of to the first cell's set. `validate` prints
the caller's set, so a plan without the key can take it from there, and also
fails when an arm's `source_sha` locks another swarm-core (its
swarm-core.lock) than its cells would build: the caller's own when it builds
that repository, else the one its swarm-core module locks (an ns-3 adapter). A
lock it cannot read (an older commit, a repository out of the session's reach)
is not compared, and a line says so. A plan without the key passes `validate`,
which says that nothing was compared; `--require-dependencies` refuses it.
`validate --cells DIR` holds the cells `collect` wrote, wherever they are kept
now, to the plan alone: the file of every (cell, arm) of the plan must be in DIR,
and each of its ##PROV## lines must name the arm's commit and image and the
plan's `dependencies`, which it needs. It reads nothing from GitHub, so the
command under a published result keeps its answer after the caller moved on.
Other files in DIR are not read.
An arm on a prebuilt image builds nothing, so nothing is compared for it (in
`collect`: a cell whose ##PROV## base= is another digest than its image=); any
other cell of a plan that names `dependencies` must name its own (modules=).
Jobs of the caller switched off with `if: false` are not read. For a plan that
names `dependencies` nothing unknown passes: a caller whose jobs cannot be read
(PyYAML missing, not a workflow, a dependency that is not a pinned locator,
build jobs that differ) is refused with the reason, and when a run of a cell is
rejected, the file an earlier collect wrote for it is renamed *.txt.rejected, so
`verdicts` does not read it. Without `freeze: true` the ref can still move
between the check and a run; `collect` then rejects the cell. With
`freeze: true` (opt-in, swarm-routing/ARA#288) the first `dispatch` tags the
commit `ref` names then as `campaign/<generation>` in the repository
(state.json `ref`), and every dispatch of the campaign, re-dispatches
included, runs at that tag, which such a bump cannot reach; it needs a token
that may create tags, and stops the dispatch when it may not. It is not
retroactive: set on a campaign already in flight, it freezes `ref` as it is
at the next dispatch, and cells dispatched before stay as they were (collect
still checks every cell's dependency set). Without it (the default) every
cell is dispatched at `ref` itself. `collect` reads
each cell's `##PROV## modules=` (name@commit, the module under test being the
one at the arm's source_sha), and, without `dependencies`, records the first collected cell's dependency
set in state.json (`deps`) and rejects a cell, of any arm, whose set differs,
naming both commits. A re-dispatch builds the caller's dependencies as they
are at the campaign's ref (its tag with `freeze: true`, else `ref` now): if
they moved,
start a new generation, or set `deps` in
state.json to the commits the caller names now (the report gives both) and
collect with `--redispatch`, which drops the cells on the older set. A cell
whose `modules=` names only the module under test has the empty set, which is
compared like any other; a cell with no `modules=` at all (AntHocNet's
committed cells) has nothing to check. `plan` and `verdicts` also read the committed historical plans, which
predate the pins.

A rolling image: a change test that is never published (a protocol
repository's smoke plan, head against base of one protocol, paired by seed)
may follow ns-3 releases with no plan edit by naming a tag instead of a
digest, with `rolling_image: true`:

    rolling_image: true
    image: ghcr.io/swarm-routing/ns3-dev:latest-optimized

Only then may `image` (plan-wide or in `pins.<arm>`) be
`ghcr.io/<owner>/<name>:<tag>`; without it a tag is refused, as an anchor, a
pilot and anything published pin a digest (sim-containers golden rule 13).
The campaign still runs one image for its whole life: the first `dispatch`
resolves each tag to the digest it names then (the registry's anonymous
pull token, a HEAD of the manifest, its Docker-Content-Digest), records it
in state.json (`images`: tag -> ghcr.io/...@sha256:...) and dispatches every
cell with that digest, so cell keys, reuse and collect's ##PROV## image
check are those of a pinned plan. Every later `dispatch`, `collect` and
`verdicts` (`--work`, default .campaign/<generation>/) uses the recorded
digest, never the tag again, even after the tag moved; `collect` refuses a
rolling plan with no recorded digest. `plan` prints the recorded digest, or,
before the first dispatch, the one the tag names now (not recorded;
`--offline` leaves the tag); `dispatch` prints the digest it records or
reuses; `verdicts` prints `# image <tag> = <digest>` first, so the verdict
lines carry the image. A new generation (or another `--work`) resolves
afresh; so does `dispatch --no-reuse` while nothing is logged in runs.tsv,
and never once a cell is, or was collected before its artifact was gone (it
then keeps the recorded digest and says so).

Reuse (#94, #155): when the repository's caller forwards a `key` input to the
reusable cell (its text names `inputs.key`; `dispatch` reads the caller at the
plan's `ref`), every job has a key, campaign.cell_key over what pins it: the
image digest, the commits (`<repo>@<source_sha>`, each module the caller's
`modules:` builds at source_sha, and each `name=owner/repo@<commit>[:subdir]`
of its `dependencies:`, whole locators; where the caller has a prebuilt job
beside a build one, only for a job on an ns-3 base image, `ns3-dev` or `ns3`,
as the others build nothing, #559), the harness and its flags (sorted; protocols, seeds), and the
marker contract. `dispatch` passes it; the cell writes it into ##PROV## and
names its artifact `benchmark-cell-<key>`. Before dispatching a job,
`dispatch` looks in the repository for an unexpired artifact of a successful
run with that key, checks the cell (results rows, every seed, ##PROV## commit,
image and key, modules in build mode, ##ARGS##) and logs that run for the label
(`<label>\t<run id>\treused` in runs.tsv) instead of dispatching:
`status`, `collect` and `verdicts` then read it as any other. A mismatch stops
`dispatch`, never a silent re-run. `--no-reuse` dispatches every job;
`--dry-run` prints, per job not yet logged, its key and whether it would be
reused or run, and dispatches nothing. A caller without `key` gets neither the
key nor reuse (artifacts live 7 days, so reuse spans a week of change tests).

A `dispatch` killed between GitHub's answer and its line in runs.tsv leaves a
run that nothing logs (#603). While a run named `<generation>/<label>` is
queued or running and not logged, the next `dispatch` holds that job back, sends
the others, and ends with an error that names the run: nothing ties it to this
plan yet. Once it has finished, `dispatch` takes it by its key, as above, or,
where the caller forwards none, by its name and the same checks (commit, image,
command line, seeds, the campaign's dependencies); a run that is not this very
cell is never recorded, and the job is sent. `--no-reuse` always sends it.
The same holds for a run whose id GitHub's answer did not give (#619). Both
need GitHub's run list to show the run: it can lag by minutes, and a `dispatch`
run again before that sends the job twice.

Finish a campaign with the ns3-campaign version that started it. What a key
covers can change between versions (#559 took the dependencies out of a
prebuilt job's key), and `dispatch` and `recover` look for this version's keys
only: after an upgrade a cell already run under the old key is listed as
missing and runs again. Runs already in runs.tsv are not affected. The same
holds for PyYAML with a caller that has a prebuilt job beside a build one:
without it that job's key keeps the dependencies, and stderr says so.

A cell naming the retired paper-benchmark.yml or satellite-benchmark.yml is
translated into the command line those workflows built, flag for flag
(legacy_command). A plan's `legacy_images` (AntHocNet#867's in-job builds in a
frozen image) has no counterpart in the reusable cell: such a plan is refused
by `dispatch` and stays on AntHocNet's own legacy path.

`collect` writes one file per (cell, arm), `<cell>-<generation>.txt` for the
control arm and `<cell>-<generation>-<arm>.txt` for the others; `verdicts`
runs bench_parse.py --ab --proto P on every arm's file against the control
file of the same cell, for every protocol P the cell's command line names, and
prints one line per (arm, cell, protocol): byte for byte AntHocNet's output on
the same files. `--control B` pairs every other arm, the plan's own control
included, against arm B instead (#371: a switch read on top of another one), and
prints `# control B (the plan's is A)` first; the files keep their names, so
never copy a plan with another `control` for this. An arm the plan does not
define is refused.

An anchor pairs two protocols within one cell, not two commits (#152): ARA's
runs `--protocols=ara,aodv` in one invocation per seed, and its rule reads ARA
minus AODV, paired by seed. A plan says so with `reference`, one protocol or
a list of them:

    reference: aodv               # or [aodv, dsdv]

Every cell must run each reference (`--protocols`); a plan naming one a cell
does not run is refused with the cell's protocols. `verdicts` then also
prints, for every arm (the control included) and cell, each protocol that is
not a reference minus each reference, paired by run number in that arm's file
(every seed block of the cell), as bench_parse.paired_stats / fmt_paired,
one tab-separated line each:

    <arm>  <cell>  <proto> - <reference>  paired 95% CI (n=20): dPDR ... d_d99 ... d_NRL ... -> VERDICT

after the arm-versus-control lines, which a plan without `reference` prints
alone, unchanged.

Cost (#91): after every verdict line, `verdicts` prints on stderr, for every
collected file (the control's included) and each protocol of it with ##PERF##
rows, its CPU s per simulated s (cpu_s over the ##CONFIG## time=) and events
per wall second, as median [min..max] across the file's seeds:

    cost  <arm>  <cell>  <proto>  <n>  <cpu_s/sim_s>  <events/s>

under one header that labels them descriptive, unpaired and noisy. They are
never a verdict, never change stdout (AntHocNet's bytes) or the exit code, and
without ##PERF## rows nothing is printed (cost.verdict_cost_lines).

`plan` prints one line per job: the label, the arm's ns-3 release, its image,
its source_sha and the command line (#89). The release of a legacy arm
(`legacy_arms.<arm>`, or a plan-wide `legacy_images`) is the cell's `version`,
the key its image is chosen by; an arm pinned to an image runs whatever ns-3
that image was built on, whatever the cell's `version` says, so it is read
from the image's labels (`io.github.swarm-routing.ns3-dev.tag`, else the
`NS3_VERSION` its ns3-dev base sets) through the registry's anonymous pull
API; `--offline` (or NS3_TOOL_OFFLINE=1) skips the lookup and prints `?`.
Then, per cell, the arms are compared on ns-3 release, image and source_sha:

- a plan that declares the variable it isolates (`isolates: image`, `ns3`,
  `source_sha` or `args`; a new image comes with a new commit or release, so
  isolating `source_sha` or `ns3` allows the image to differ too) is refused
  (exit 1) by `plan` and `dispatch` when its arms differ in anything else,
  unless it sets `allow_confounds: true`, which turns the refusal into a
  warning;
- any other plan gets a warning when the arms of a cell run different ns-3
  releases, the confound AntHocNet#867's image control had (MANET and ISL
  cells on 3.42 against 3.48), or where one arm's release was read and
  another's could not be (`?`); arms that all print `?` (a historical plan
  with no images pinned) are not compared.

The step limit (#460): `plan` also prints on stderr one `limit` line per
job, its estimated wall time (each protocol of its --protocols for every
seed of its --runs, from cost.py's fit over the sample store, or the slowest
known protocol's upper bound) against the cell's 340-minute run step, and
flags a job above the margin with the largest seed block that fits:

    step_limit_margin: 0.6        # optional, default 0.7; --step-limit-margin overrides it

A job whose args name no --protocols is `unknown` (the harness runs its
default arms, filtered to those installed, which the plan cannot know); an
omitted --runs counts 1 seed, 20 under --scenario=thesis, as the harness does.
With no sample one line says so (`cost.py seed results/cells --append` seeds
the store from the repository's committed cells). `dispatch` refuses a job
not yet logged that is over the margin, unless `--yes-over-limit` (a dry run
prints the lines and refuses nothing).

The budget (#95, #543): with

    budget_minutes: 600           # optional; dispatch --budget-minutes N overrides it

`dispatch` estimates the jobs it would send (--arm's, not yet in runs.tsv)
from the same fits, each job's own image first (#580), plus the median overhead per
run, the repository's own runs first, and refuses, before it
creates any run, tag or state, an estimate over the budget or unknown, unless
`--yes-over-budget`. A dry run prints the estimate and refuses nothing; `plan`
prints that of every job. Cells found reusable during that `dispatch` are not
subtracted. An arm without samples counts at the slowest fitted arm, an upper
bound that `plan` and a dry run name. A job is unknown when the store fits no
arm at all, or when its args set no --protocols, --nNodes or --time; one unknown
job makes the total unknown. Without a budget there is no estimate and no guard.
`collect` records the samples of the cells it accepts, as for a TOML plan, and
both checks also read the shared store on sim-tools' `main` (#467, cost.py).

A key this format does not define is refused, in the plan, a cell, a `jobs`
entry and the `inputs` its workflow reads, never ignored (#543). Two are
notes: a top-level `x-...` key (YAML anchors) and a cell's `source`.

Plans are YAML (PyYAML, imported only for a .yaml/.yml plan), TOML or JSON.
"""

import argparse
import base64
import contextlib
import datetime
import http.client
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request
import zipfile

try:
    import fcntl
except ImportError:  # not a POSIX system: runs.tsv is then not locked
    fcntl = None

try:  # as the ns3_tool package, or as a script beside its siblings
    from . import bench_parse, cost
except ImportError:
    import bench_parse
    import cost

CELL_KIND = "benchmark-cell.yml"  # a cell giving harness/args itself
WORKFLOW = "benchmark-cell.yml"  # the default caller in the protocol repository
ARTIFACT = "benchmark-cell"  # what reusable-benchmark-cell.yml uploads; -<key> appended with a key
ARTIFACT_RE = re.compile(rf"{ARTIFACT}(-[0-9a-f]{{64}})?")
RESULTS = ("results.txt", "paper-results.txt", "satellite-results.txt")
UNFINISHED = ("queued", "in_progress", "waiting", "requested", "pending")  # a run's status
# The statuses of a run that was just sent, in the order it goes through them: listed in
# that order, a run that moves on meanwhile is still seen.
ACTIVE = ("requested", "queued", "in_progress")
IMAGE_RE = re.compile(r"ghcr\.io/[a-z0-9._-]+/[a-z0-9._/-]+@sha256:[0-9a-f]{64}")
# An ns-3 base image, which holds no module: a cell on it builds its own.
BASE_IMAGE_RE = re.compile(r"ghcr\.io/[a-z0-9._-]+/ns3(-dev)?[@:]")
# A caller's job that runs the cell: its `uses:`, never a comment or a script.
CELL_CALL = "/reusable-benchmark-cell.yml@"
# A rolling image (rolling_image: true): a tag, resolved once per campaign.
TAG_RE = re.compile(r"ghcr\.io/[a-z0-9._-]+/[a-z0-9._/-]+:[A-Za-z0-9_][A-Za-z0-9._-]{0,127}")
DIGEST_RE = re.compile(r"sha256:[0-9a-f]{64}")
MANIFESTS = (
    "application/vnd.oci.image.index.v1+json,application/vnd.oci.image.manifest.v1+json,"
    "application/vnd.docker.distribution.manifest.list.v2+json,"
    "application/vnd.docker.distribution.manifest.v2+json"
)
SHA_RE = re.compile(r"[0-9a-f]{40}")
REPO_RE = re.compile(r"[A-Za-z0-9-]+/[A-Za-z0-9._-]+")
CELL_RE = re.compile(r"[a-z0-9][a-z0-9._-]*")
GENERATION_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")  # a generation, as a tag component
# A job of a caller switched off (#454).
OFF_RE = re.compile(r"""\s+if:\s*["']?(\$\{\{\s*)?false(\s*\}\})?["']?\s*(#.*)?$""")
# A caller's `dependencies:` entry, name=owner/repo@<commit>[:subdir] (#155).
DEP_RE = re.compile(
    r"(([A-Za-z0-9_.-]+)=[A-Za-z0-9-]+/[A-Za-z0-9._-]+@([0-9a-f]{40})(?::[^\s#'\"]+)?)"
)
MODULES_RE = re.compile(r"^\s*modules:\s*(\S.*?)\s*$", re.M)
POLL = float(os.environ.get("NS3_TOOL_POLL", "15"))  # seconds between GitHub polls
# How GitHub is reached (#435): `gh api`, or the REST API through urllib for a
# session that may not run gh. campaign.py reads the same setting.
DISPATCHERS = ("gh", "rest")
DISPATCHER = os.environ.get("NS3_CAMPAIGN_DISPATCHER") or "gh"
JQ_RE = re.compile(r"(\.[A-Za-z_][A-Za-z0-9_]*)+")  # the only --jq the rest dispatcher reads
# What `isolates:` may name (#89), and what else may differ with it.
ISOLATES = {"image": {"image"}, "ns3": {"ns3", "image"}, "source_sha": {"source_sha", "image"},
            "args": {"args"}}  # fmt: skip
NS3_LABEL = "io.github.swarm-routing.ns3-dev.tag"

# The retired workflows' input defaults, for inputs a plan leaves out.
PAPER_DEFAULTS = {
    "scenario": "paper", "version": "3.42", "nNodes": "50", "time": "300", "runs": "3",
    "areaX": "1500", "areaY": "", "pause": "30", "speed": "20",
    "protocols": "anthocnet,aodv,olsr,dsdv", "propagation": "range", "mobility": "rwp",
    "transport": "udp", "range": "300", "harness": "compare", "extraArgs": "",
}  # fmt: skip
SAT_DEFAULTS = {
    "harness": "isl-grid", "version": "3.42", "rows": "4", "cols": "4", "torus": "true",
    "islDelayMs": "5", "islRate": "10Mbps", "time": "300", "runs": "3", "flows": "8",
    "cbrBps": "4096", "protocols": "anthocnet,aodv,olsr,oracle", "extraArgs": "",
}  # fmt: skip

# Every key the format defines (#543): any other is refused, not ignored.
PLAN_KEYS = {
    "generation", "ref", "freeze", "repo", "workflow", "source_sha", "image",
    "dependencies", "rolling_image", "pins", "program", "cap", "control", "arms", "cells",
    "jobs", "reference", "isolates", "allow_confounds", "step_limit_margin",
    "budget_minutes", "legacy_images", "legacy_arms",
}  # fmt: skip
CELL_KEYS = {"workflow", "inputs", "blocks", "armArgs", "source"}  # source: a note
JOB_KEYS = {"arms", "cells", "inputs"}
INPUT_KEYS = {
    CELL_KIND: {"harness", "args", "extraArgs", "version"},
    "paper-benchmark.yml": set(PAPER_DEFAULTS),
    "satellite-benchmark.yml": set(SAT_DEFAULTS),
}

# The MANET-family program. AntHocNet's ADR-0027 kept anthocnet-compare as an
# alias of routing-compare, so committed plans keep their name; a plan sets
# `program: routing-compare` to run the new one.
PROGRAM = "anthocnet-compare"


# --- the plan -----------------------------------------------------------------


def legacy_command(wf, inp, program=PROGRAM):
    """(harness, args, version) for one job, as the cell's inputs.

    paper-benchmark.yml and satellite-benchmark.yml built the harness command
    line in shell from their inputs; this is that expansion, flag for flag and
    in the same order. A benchmark-cell.yml cell gives harness/args/version
    itself, and its extraArgs (seed block, arm) are appended to args.
    """
    if wf == CELL_KIND:
        args = " ".join(x for x in (inp.get("args", ""), inp.get("extraArgs", "")) if x)
        return inp.get("harness", program), args, inp.get("version", "3.42-opt")
    if wf == "paper-benchmark.yml":
        i = dict(PAPER_DEFAULTS, **inp)
        if i["harness"] != "compare":
            sys.exit(
                f"paper-benchmark harness '{i['harness']}' has no benchmark-cell "
                "equivalent (manet-baselines is not a benchmark-cell harness)"
            )
        args = [
            f"--scenario={i['scenario'] or 'paper'}", f"--runs={i['runs']}",
            f"--nNodes={i['nNodes']}", f"--time={i['time']}", f"--areaX={i['areaX']}",
            f"--pause={i['pause']}", f"--speed={i['speed']}",
            f"--propagation={i['propagation']}", f"--range={i['range']}",
        ]  # fmt: skip
        if i["areaY"]:
            args.append(f"--areaY={i['areaY']}")
        if i["extraArgs"]:
            args.append(i["extraArgs"])
        args += [
            "--diag", f"--mobility={i['mobility']}", f"--transport={i['transport']}",
            f"--protocols={i['protocols']}",
        ]  # fmt: skip
        return program, " ".join(args), i["version"]
    if wf == "satellite-benchmark.yml":
        i = dict(SAT_DEFAULTS, **inp)
        common = [
            f"--time={i['time']}", f"--runs={i['runs']}", f"--flows={i['flows']}",
            f"--cbrBps={i['cbrBps']}", f"--islRate={i['islRate']}",
        ]  # fmt: skip
        if i["harness"] == "leo-walker":
            args = common + [f"--protocols={i['protocols']}"]
        elif i["harness"] == "isl-grid":
            args = [
                f"--rows={i['rows']}", f"--cols={i['cols']}", f"--torus={i['torus']}",
                f"--islDelayMs={i['islDelayMs']}", f"--islRate={i['islRate']}",
                f"--time={i['time']}", f"--runs={i['runs']}", f"--flows={i['flows']}",
                f"--cbrBps={i['cbrBps']}", "--diag", f"--protocols={i['protocols']}",
            ]  # fmt: skip
        else:
            sys.exit(f"unknown satellite harness '{i['harness']}'")
        if i["extraArgs"]:
            args.append(i["extraArgs"])
        return i["harness"], " ".join(args), i["version"]
    sys.exit(
        f"workflow '{wf}': a cell names benchmark-cell.yml, or a retired workflow this "
        "translates (paper-benchmark.yml, satellite-benchmark.yml)"
    )


def read_plan_file(path):
    """The plan as a dict: YAML (PyYAML), TOML or JSON, by extension."""
    ext = os.path.splitext(path)[1].lower()
    try:
        if ext in (".yaml", ".yml"):
            try:
                import yaml
            except ImportError:
                sys.exit(
                    f"{path}: a YAML plan needs PyYAML (pip install pyyaml); "
                    "or write the plan as TOML or JSON"
                )
            with open(path) as f:
                return yaml.safe_load(f)
        if ext == ".toml":
            with open(path, "rb") as f:
                return tomllib.load(f)
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError) as e:
        sys.exit(f"{path}: {e}")


def is_change_plan(path):
    """A YAML/JSON plan, or a TOML one with a `generation` key."""
    ext = os.path.splitext(path)[1].lower()
    if ext in (".yaml", ".yml", ".json"):
        return True
    if ext == ".toml" and os.path.isfile(path):
        try:
            with open(path, "rb") as f:
                return "generation" in tomllib.load(f)
        except (OSError, tomllib.TOMLDecodeError):
            return False
    return False


def load_plan(path):
    plan = read_plan_file(path)
    if not isinstance(plan, dict):
        sys.exit(f"{path}: a plan is a mapping")
    for key in ("generation", "arms", "cells", "jobs"):
        if key not in plan:
            sys.exit(f"{path}: plan has no '{key}'")
    check_keys(plan, path)
    if "budget_minutes" in plan and not cost.valid_budget(plan["budget_minutes"]):
        sys.exit(f"{path}: budget_minutes {plan['budget_minutes']!r}: runner-minutes > 0")
    plan.setdefault("ref", "main")
    plan.setdefault("program", PROGRAM)
    plan.setdefault("cap", 12)
    plan.setdefault("control", "control")
    plan.setdefault("workflow", WORKFLOW)
    plan["legacy_images"] = {str(k): v for k, v in (plan.get("legacy_images") or {}).items()}
    plan["legacy_arms"] = {
        arm: {str(k): v for k, v in (images or {}).items()}
        for arm, images in (plan.get("legacy_arms") or {}).items()
    }
    maps = [("legacy_images", plan["legacy_images"])] + [
        (f"legacy_arms {arm}", m) for arm, m in plan["legacy_arms"].items()
    ]
    for where, images in maps:
        for version, ref in images.items():
            if not IMAGE_RE.fullmatch(str(ref)):
                sys.exit(
                    f"{path}: {where} {version}: {ref!r} is not "
                    "ghcr.io/<owner>/<name>@sha256:<64 hex>"
                )
    for arm in plan["legacy_arms"]:
        if arm not in plan["arms"]:
            sys.exit(f"{path}: legacy_arms names arm '{arm}', which the plan does not define")
    if plan.get("isolates") is not None and plan["isolates"] not in ISOLATES:
        sys.exit(f"{path}: isolates {plan['isolates']!r} is not one of {', '.join(ISOLATES)}")
    pins = plan.get("pins") or {}
    if not isinstance(pins, dict):
        sys.exit(f"{path}: pins is a mapping arm -> {{source_sha, image}}")
    rolling = plan.setdefault("rolling_image", False)
    if not isinstance(rolling, bool):
        sys.exit(f"{path}: rolling_image is true or false, not {rolling!r}")
    for where, d in [("plan", plan)] + [(f"pins {a}", p) for a, p in pins.items()]:
        if where != "plan" and (not isinstance(d, dict) or set(d) - {"source_sha", "image"}):
            sys.exit(f"{path}: {where}: only source_sha and image")
        if "source_sha" in d and not SHA_RE.fullmatch(str(d["source_sha"])):
            sys.exit(f"{path}: {where}: source_sha {d['source_sha']!r} is not a 40-char commit")
        image = str(d.get("image", ""))
        if "image" in d and not IMAGE_RE.fullmatch(image):
            if rolling and TAG_RE.fullmatch(image):
                continue
            hint = (
                "; a tag needs rolling_image: true (a change test that is never published)"
                if TAG_RE.fullmatch(image)
                else ""
            )
            sys.exit(
                f"{path}: {where}: image {d['image']!r} is not "
                f"ghcr.io/<owner>/<name>@sha256:<64 hex>{hint}"
            )
    deps = plan.get("dependencies")
    if "dependencies" in plan and not (
        isinstance(deps, dict)
        and deps
        and all(isinstance(k, str) for k in deps)
        and all(isinstance(v, str) and SHA_RE.fullmatch(v) for v in deps.values())
    ):
        sys.exit(f"{path}: dependencies is a mapping module -> 40-char commit, not {deps!r}")
    for arm in pins:
        if arm not in plan["arms"]:
            sys.exit(f"{path}: pins names arm '{arm}', which the plan does not define")
    plan["pins"] = pins
    plan["_path"] = path
    if plan.get("reference") is not None:
        plan["reference"] = check_reference(plan, path)
    return plan


def check_keys(plan, path):
    """Exit on a key the format does not define (#543): it would be ignored,
    and a misspelt guard then looks set."""

    def check(where, got, known):
        extra = sorted(str(k) for k in set(got) - known)
        if extra:
            sys.exit(
                f"{path}: {where}: unknown key(s) {', '.join(extra)} (known: "
                f"{', '.join(sorted(known))})"
            )

    def check_inputs(name, spec, inputs):
        known = INPUT_KEYS.get(spec.get("workflow"))  # legacy_command reports another workflow
        if known:
            check(f"cell {name}: inputs of {spec['workflow']}", inputs, known)

    check("plan", [k for k in plan if not str(k).startswith("x-")], PLAN_KEYS)
    for name, spec in plan["cells"].items():
        check(f"cell {name}", spec or {}, CELL_KEYS)
        inputs = (spec or {}).get("inputs") or {}
        check_inputs(name, spec or {}, inputs)  # also of a cell no job selects
    for n, entry in enumerate(plan["jobs"], 1):
        check(f"jobs entry {n}", entry, JOB_KEYS)
        names = entry.get("cells", "*")
        for name in plan["cells"] if names == "*" else names:
            # jobs() reports a missing cell
            check_inputs(name, plan["cells"].get(name) or {}, entry.get("inputs") or {})


def check_reference(plan, path):
    """The plan's `reference` as a list, each run by every cell (#152)."""
    refs = plan["reference"]
    refs = [refs] if isinstance(refs, str) else refs
    if not isinstance(refs, list) or not refs or not all(isinstance(r, str) and r for r in refs):
        sys.exit(f"{path}: reference is a protocol, or a list of protocols")
    for cell, arm in dict.fromkeys((c, a) for _l, c, a, *_ in jobs(plan)):
        protos = cell_protocols(plan, cell, arm)
        missing = [r for r in refs if r not in protos]
        if missing:
            sys.exit(
                f"{path}: reference {', '.join(missing)}: cell {cell} (arm {arm}) runs "
                f"{', '.join(protos)}; a reference is one of the cell's --protocols"
            )
        if not [p for p in protos if p not in refs]:
            sys.exit(
                f"{path}: cell {cell} (arm {arm}) runs only the reference(s) {', '.join(protos)}"
            )
    return refs


def pin(plan, arm):
    """(source_sha, image) an arm's cells run; exits if either is missing."""
    p = plan["pins"].get(arm, {})
    sha, image = p.get("source_sha", plan.get("source_sha")), p.get("image", plan.get("image"))
    if not sha or not image:
        sys.exit(
            f"arm {arm}: no {'source_sha' if not sha else 'image'}: every cell is pinned to a "
            "commit and an image by digest (plan keys source_sha and image, or pins.<arm>)"
        )
    return sha, image


def selected(plan, a):
    """jobs(plan), limited to --arm when it is given."""
    arm = getattr(a, "arm", None)
    if arm and arm not in plan["arms"]:
        sys.exit(f"--arm {arm}: the plan has no such arm")
    return [j for j in jobs(plan) if not arm or j[2] == arm]


def jobs(plan):
    """[(label, cell, arm, workflow, inputs)] in plan order, labels unique."""
    out, seen, files = [], set(), {}
    for entry in plan["jobs"]:
        names = entry.get("cells", "*")
        names = list(plan["cells"]) if names == "*" else names
        for arm in entry["arms"]:
            if arm not in plan["arms"]:
                sys.exit(f"job names arm '{arm}', which the plan does not define")
            for cell in names:
                if cell not in plan["cells"]:
                    sys.exit(f"job names cell '{cell}', which the plan does not define")
                name = out_name(plan, cell, arm)
                if files.setdefault(name, (cell, arm)) != (cell, arm):  # collect would lose one
                    sys.exit(
                        f"{'/'.join(files[name][::-1])} and {arm}/{cell} share the file {name}"
                    )
                spec = plan["cells"][cell]
                inp = dict(spec.get("inputs", {}), **entry.get("inputs", {}))
                extra = " ".join(
                    x
                    for x in (
                        str(inp.get("extraArgs", "")),
                        plan["arms"][arm] or "",
                        spec.get("armArgs", {}).get(arm, ""),
                    )
                    if x
                )
                for first in spec.get("blocks", [None]):
                    args = f"--firstRun={first} {extra}".strip() if first else extra
                    label = f"{arm}/{cell}" + (f"-s{first}" if first else "")
                    if label in seen:
                        sys.exit(f"label '{label}' appears twice in the plan")
                    seen.add(label)
                    job_inp = {k: str(v) for k, v in inp.items()}
                    if args:
                        job_inp["extraArgs"] = args
                    else:
                        job_inp.pop("extraArgs", None)
                    out.append((label, cell, arm, spec["workflow"], job_inp))
    return out


def out_name(plan, cell, arm):
    suffix = "" if arm == plan["control"] else f"-{arm}"
    return f"{cell}-{plan['generation']}{suffix}.txt"


def cell_protocols(plan, cell, arm):
    """The protocols an arm's jobs of a cell run, in command-line order."""
    out = []
    for _l, c, job_arm, wf, inp in jobs(plan):
        if (c, job_arm) != (cell, arm):
            continue
        args = legacy_command(wf, inp, plan["program"])[1]
        named = re.findall(r"--protocols=(\S+)", args)
        for p in named[-1].split(",") if named else ["anthocnet"]:
            if p not in out:
                out.append(p)
    return out


# --- what each arm runs (#89) --------------------------------------------------


def legacy_images(plan, arm):
    """The arm's version -> image map ({} = not a legacy arm), as AntHocNet's."""
    return plan["legacy_arms"].get(arm) or plan["legacy_images"]


def release(version):
    """The ns-3 release of a version string ('3.42-opt', '3.48-optimized'), or None."""
    m = re.match(r"(?:ns-)?(\d+\.\d+(?:\.\d+)?)", str(version or ""))
    return m.group(1) if m else None


def registry_token(host, repo):
    """An anonymous pull token for a public repository of a registry."""
    with urllib.request.urlopen(
        f"https://{host}/token?scope=repository:{repo}:pull", timeout=20
    ) as r:
        return json.load(r)["token"]


def resolve_tag(image):
    """ghcr.io/<owner>/<name>:<tag> -> ghcr.io/<owner>/<name>@sha256:<digest> it names now.

    A HEAD of the tag's manifest (index or single image) with an anonymous
    token; the digest is the registry's Docker-Content-Digest header."""
    ref, tag = image.rsplit(":", 1)
    host, repo = ref.split("/", 1)
    req = urllib.request.Request(
        f"https://{host}/v2/{repo}/manifests/{tag}",
        method="HEAD",
        headers={"Authorization": f"Bearer {registry_token(host, repo)}", "Accept": MANIFESTS},
    )
    with urllib.request.urlopen(req, timeout=20) as r:
        digest = r.headers.get("Docker-Content-Digest", "")
    if not DIGEST_RE.fullmatch(digest):
        raise ValueError(f"{image}: the registry gave no sha256 digest ({digest!r})")
    return f"{ref}@{digest}"


def rolling_tags(plan):
    """The tags a rolling plan names (plan-wide and per-arm images), sorted."""
    pins = (plan.get("pins") or {}).values()
    images = [plan.get("image")] + [p.get("image") for p in pins if isinstance(p, dict)]
    return sorted({i for i in images if i and TAG_RE.fullmatch(str(i))})


def roll(plan, state, mode, work, refresh=False):
    """Swap each tag of a rolling plan for its digest; {tag: digest ref}.

    mode "record" (dispatch): the digest recorded in state["images"], else
    the one the tag names now, written into state (the caller saves it);
    refresh re-resolves every tag. "peek" (plan, dispatch --dry-run): the
    recorded digest (the tag's now with refresh), else the tag's now, not
    recorded; "offline" leaves an unrecorded tag. "recorded"
    (collect, verdicts): the recorded digest only; an unrecorded tag stays.
    Prints one line per tag on stderr."""
    tags = rolling_tags(plan)
    images = state.setdefault("images", {}) if mode == "record" else state.get("images", {})
    out = {}
    for tag in tags:
        if tag in images and not (refresh and mode in ("record", "peek")):
            out[tag] = images[tag]
            print(f"image {tag} = {images[tag]} (recorded in {work}/state.json)", file=sys.stderr)
            continue
        if mode in ("recorded", "offline"):
            print(f"image {tag}: no digest recorded in {work}/state.json", file=sys.stderr)
            continue
        try:
            ref = resolve_tag(tag)
        except (OSError, ValueError, KeyError) as e:
            sys.exit(f"image {tag}: cannot resolve the tag to a digest: {e}")
        out[tag] = ref
        if mode == "record":
            images[tag] = ref
            print(f"image {tag} = {ref} (resolved now, recorded for this campaign)",
                  file=sys.stderr)  # fmt: skip
        else:
            print(f"image {tag} = {ref} (what the tag names now; the first dispatch records it)",
                  file=sys.stderr)  # fmt: skip
    if out:
        if plan.get("image") in out:
            plan["image"] = out[plan["image"]]
        for p in plan["pins"].values():
            if p.get("image") in out:
                p["image"] = out[p["image"]]
    plan["_rolled"] = out
    return out


def unrecorded(plan, a):
    """The tags the selected arms still name once roll() has put in the recorded digests."""
    images = {pin(plan, arm)[1] for arm in {j[2] for j in selected(plan, a)}}
    return sorted(i for i in images if TAG_RE.fullmatch(str(i)))


def registry_config(image):
    """An image's config (labels, env), read anonymously from its registry."""
    ref, digest = image.split("@", 1)
    host, repo = ref.split("/", 1)
    token = registry_token(host, repo)

    def get(path, accept):
        req = urllib.request.Request(
            f"https://{host}/v2/{repo}/{path}",
            headers={"Authorization": f"Bearer {token}", "Accept": accept},
        )
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.load(r)

    manifest = get(f"manifests/{digest}", MANIFESTS)
    if "manifests" in manifest:  # an index: the linux/amd64 image
        one = next(
            m for m in manifest["manifests"] if m.get("platform", {}).get("architecture") == "amd64"
        )
        manifest = get(
            f"manifests/{one['digest']}",
            "application/vnd.oci.image.manifest.v1+json,"
            "application/vnd.docker.distribution.manifest.v2+json",
        )
    return get(f"blobs/{manifest['config']['digest']}", "*/*").get("config") or {}


_NS3 = {}


def image_ns3(image, offline=False):
    """The ns-3 release an image was built on ('?' when it cannot be read)."""
    if offline or not image or not IMAGE_RE.fullmatch(image):
        return "?"
    if image not in _NS3:
        try:  # any malformed registry answer is a release not read, never a crash
            config = registry_config(image)
            tag = (config.get("Labels") or {}).get(NS3_LABEL, "")
            if not isinstance(tag, (str, int, float)):
                raise TypeError(f"label {NS3_LABEL} is a {type(tag).__name__}")
            tag = str(tag)
            env = dict(v.split("=", 1) for v in config.get("Env") or [] if "=" in v)
        except (OSError, ValueError, KeyError, StopIteration, TypeError, AttributeError) as e:
            print(f"warning: cannot read {image}'s labels: {e}", file=sys.stderr)
            tag, env = "", {}
        _NS3[image] = release(tag.rsplit(":", 1)[-1]) or release(env.get("NS3_VERSION")) or "?"
    return _NS3[image]


def job_runs(plan, arm, version, offline=False):
    """(ns-3 release, image, source_sha) one of the arm's jobs runs."""
    p = plan["pins"].get(arm, {})
    sha = p.get("source_sha", plan.get("source_sha")) or "-"
    images = legacy_images(plan, arm)
    if images:  # the legacy in-job build: the cell's version picks the image
        return release(version) or "?", images.get(version, f"(no legacy image for {version})"), sha
    image = p.get("image", plan.get("image"))
    return image_ns3(image, offline), image or "(no image pinned)", sha


def workloads(plan):
    """label -> the job's command line with every arm's own attributes left out.

    Two arms of a cell must run the same workload; what tells them apart is
    their attributes (`arms`, `armArgs`), compared on their own as `args`.
    """
    bare = dict(
        plan,
        arms={arm: "" for arm in plan["arms"]},
        cells={c: {k: v for k, v in s.items() if k != "armArgs"} for c, s in plan["cells"].items()},
    )
    return {
        label: " ".join(legacy_command(wf, inp, plan["program"])[:2])
        for label, _c, _a, wf, inp in jobs(bare)
    }


def arm_rows(plan, offline=False):
    """[(label, cell, arm, ns3, image, sha, workload, command)] for every job."""
    work, rows = workloads(plan), []
    for label, cell, arm, wf, inp in jobs(plan):
        harness, args, version = legacy_command(wf, inp, plan["program"])
        rows.append(
            (
                label,
                cell,
                arm,
                *job_runs(plan, arm, version, offline),
                work[label],
                f"{harness} {args}",
            )
        )
    return rows


FIELDS = ("ns3", "image", "source_sha", "args", "workload")


def confounds(plan, rows):
    """{cell: [(field, {arm: value})]}: what the arms of each cell differ in.

    rows: arm_rows(). `args` is the arm's own attributes, which differ by
    design unless the plan isolates something else; `workload` is the rest of
    the command line (scenario, seeds, protocols), which may never differ.
    """
    by_cell = {}
    for _label, cell, arm, ns3, image, sha, workload, _cmd in rows:
        spec = plan["cells"][cell]
        args = " ".join(
            x for x in (plan["arms"][arm] or "", spec.get("armArgs", {}).get(arm, "")) if x
        )
        by_cell.setdefault(cell, {}).setdefault(arm, set()).add(
            (("ns3", ns3), ("image", image), ("source_sha", sha), ("args", args),
             ("workload", workload))
        )  # fmt: skip
    out = {}
    for cell, arms in by_cell.items():
        if len(arms) < 2:
            continue
        diffs = []
        for i, field in enumerate(FIELDS):
            values = {arm: ", ".join(sorted({v[i][1] for v in vs})) for arm, vs in arms.items()}
            if len(set(values.values())) > 1:
                diffs.append((field, values))
        if diffs:
            out[cell] = diffs
    return out


def check_confounds(plan, rows):
    """Warn about, or refuse, arms that differ in more than the plan isolates.

    Returns True when the plan must be refused (a declared isolation broken
    without allow_confounds)."""
    isolates = plan.get("isolates")
    allowed = ISOLATES.get(isolates, set())
    refuse = False
    for cell, diffs in confounds(plan, rows).items():
        for field, values in diffs:
            if isolates is None and field != "ns3":
                continue  # an undeclared plan: only a release difference is flagged
            if field in allowed:
                continue
            shown = ", ".join(f"{arm} {v}" for arm, v in values.items())
            if field == "workload":  # whole command lines: name the arms, not the lines
                shown = (
                    "the command lines of " + ", ".join(values) + " differ beyond their attributes"
                )
            what = "ns-3 release" if field == "ns3" else field
            if isolates is None:
                unread = " (? = not read)" if "?" in values.values() else ""
                print(
                    f"warning: {cell}: the arms run different ns-3 releases ({shown}){unread}; "
                    "a comparison of them also measures the release (declare `isolates:` "
                    "to make this an error)",
                    file=sys.stderr,
                )
            elif plan.get("allow_confounds"):
                print(
                    f"warning: {cell}: isolates {isolates}, but the arms also differ in "
                    f"{what} ({shown}); allowed by allow_confounds",
                    file=sys.stderr,
                )
            else:
                refuse = True
                print(
                    f"CONFOUND {cell}: isolates {isolates}, but the arms also differ in "
                    f"{what} ({shown}); fix the plan or set allow_confounds: true",
                    file=sys.stderr,
                )
    return refuse


# --- GitHub -------------------------------------------------------------------


def gh(*args, stdin=None, binary=False):
    if DISPATCHER == "rest":
        return rest_api(*args, stdin=stdin, binary=binary)
    p = subprocess.run(
        ["gh", "api", *args], input=stdin, capture_output=True, text=not binary, check=False
    )
    if p.returncode != 0:
        err = p.stderr if not binary else p.stderr.decode(errors="replace")
        raise RuntimeError(f"gh api {args[0]}: {err.strip()}")
    return p.stdout


class _Redirect(urllib.request.HTTPRedirectHandler):
    """Follow a redirect with the same method and body (a renamed repository
    answers a dispatch with 307), and never carry the token to another host
    (an artifact zip redirects to blob storage), as gh does."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urllib.parse.urlsplit(req.full_url).scheme == "https" and (
            urllib.parse.urlsplit(newurl).scheme != "https"
        ):  # never the path, body or token over cleartext
            raise RuntimeError(f"rest dispatcher: refusing a redirect off https, to {newurl}")
        method = "GET" if code == 303 else req.get_method()
        data = None if method in ("GET", "HEAD") else req.data
        drop = {"host", "content-length"} | (set() if data is not None else {"content-type"})
        if urllib.parse.urlsplit(newurl).netloc != urllib.parse.urlsplit(req.full_url).netloc:
            drop.add("authorization")
        hdrs = {k: v for k, v in req.header_items() if k.lower() not in drop}
        return urllib.request.Request(newurl, data=data, headers=hdrs, method=method)


def rest_api(*args, stdin=None, binary=False):
    """`gh api ARGS` sent through urllib (--dispatcher rest, #435): the same
    output, so every caller of gh() is unchanged. It reads only the arguments
    this tool passes (the path, -X, --input -, -f k=v, --jq .a.b) and raises on
    any other. $GITHUB_API_URL (default https://api.github.com); the token is
    GH_TOKEN, else GITHUB_TOKEN (gh's order), and none is sent when neither is
    set."""
    path, method, body, fields, jq = None, None, None, {}, None
    it = iter(args)
    for x in it:
        if x == "-X":
            method = next(it)
        elif x == "--input":
            if next(it) != "-":
                raise RuntimeError(f"rest dispatcher: only --input - is read, in {args}")
            body = stdin.encode() if isinstance(stdin, str) else stdin
        elif x == "-f":
            k, _, v = next(it).partition("=")
            fields[k] = v
        elif x == "--jq":
            jq = next(it)
            if not JQ_RE.fullmatch(jq):
                raise RuntimeError(f"rest dispatcher: --jq {jq!r} is not a plain .a.b path")
        elif x.startswith("-") or path is not None:
            raise RuntimeError(f"rest dispatcher: unsupported gh api argument {x!r} in {args}")
        else:
            path = x
    if path is None:
        raise RuntimeError(f"rest dispatcher: no path in {args}")
    if fields:
        body = json.dumps(fields).encode()
    method = method or ("POST" if body is not None else "GET")
    base = os.environ.get("GITHUB_API_URL") or "https://api.github.com"
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "ns3-campaign",
    }
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if body is not None:
        headers["Content-Type"] = "application/json"
    url = f"{base.rstrip('/')}/{path.lstrip('/')}"
    req = urllib.request.Request(url, data=body, method=method, headers=headers)
    opener = urllib.request.build_opener(_Redirect())
    try:
        with opener.open(req, timeout=120) as r:
            data = r.read()
    except urllib.error.HTTPError as e:
        try:  # a truncated error body still raises with its status code
            detail = e.read().decode(errors="replace")
        except (http.client.HTTPException, OSError) as r:
            detail = repr(r)
        try:
            detail = json.loads(detail).get("message", detail)
        except (ValueError, AttributeError):
            pass
        raise RuntimeError(f"rest {method} {path}: HTTP {e.code}: {e.reason} ({detail})") from None
    except urllib.error.URLError as e:
        raise RuntimeError(f"rest {method} {path}: {e.reason}") from None
    except (http.client.HTTPException, OSError) as e:  # a short read, a reset, a timeout
        raise RuntimeError(f"rest {method} {path}: {e!r}") from None
    if binary:
        return data
    text = data.decode()
    if jq is None:
        return text
    value = json.loads(text)
    for k in jq.split(".")[1:]:
        value = value.get(k) if isinstance(value, dict) else None
    return (value if isinstance(value, str) else json.dumps(value)) + "\n"


def add_dispatcher(s):
    """The --dispatcher option of a command that reaches GitHub."""
    s.add_argument(
        "--dispatcher",
        default=os.environ.get("NS3_CAMPAIGN_DISPATCHER") or "gh",  # checked by set_dispatcher
        help="how GitHub is reached: gh (`gh api`, the default) or rest (the REST API "
        "through urllib with GH_TOKEN or GITHUB_TOKEN, for a session that may not run gh); "
        "default $NS3_CAMPAIGN_DISPATCHER, else gh",
    )


def target(plan, a):
    """(repo, workflow): --repo/--workflow, else the plan's."""
    repo = getattr(a, "repo", None) or plan.get("repo")
    if not repo or not REPO_RE.fullmatch(repo):
        sys.exit(
            f"the repository whose caller runs the cells: --repo owner/name or plan key repo (got {repo!r})"
        )
    return repo, getattr(a, "workflow", None) or plan["workflow"]


class Unusable(RuntimeError):
    """A finished run that no later `collect` can take: `--redispatch` drops its label.
    Any other error (still running, GitHub does not answer) never drops one."""


def active_titled(repo, wf):
    """{run-name: [run id]} of the workflow's runs that are queued or running (#603)."""
    out = {}
    for status in ACTIVE:
        page = 1
        while True:
            url = f"repos/{repo}/actions/workflows/{wf}/runs?status={status}"
            runs = json.loads(gh(f"{url}&per_page=100&page={page}")).get("workflow_runs", [])
            for r in runs:
                out.setdefault(r.get("display_title"), []).append(r["id"])
            if len(runs) < 100:
                break
            page += 1
    return out


def unlogged(active, title, log):
    """The newest of the `active` runs named `title` that runs.tsv does not log, or None."""
    logged = {str(rid) for rid in log.values()}
    return max((rid for rid in active.get(title, []) if str(rid) not in logged), default=None)


def held_text(waiting):
    """What dispatch says of the labels it held back: {label: run id}."""
    runs = ", ".join(f"{label} (run {rid})" for label, rid in waiting.items())
    return (
        f"{len(waiting)} job(s) not sent: {runs}: a run of that name is queued or running and "
        "runs.tsv does not log it (a dispatch killed before its line?). Run dispatch again once "
        "it finishes: it takes the run when it is this very cell, and sends the cell otherwise"
    )


def active_runs(repo, wf):
    """Cell runs holding or waiting for a runner."""
    n = 0
    for status in ACTIVE:
        out = gh(
            f"repos/{repo}/actions/workflows/{wf}/runs?status={status}&per_page=1",
            "--jq",
            ".total_count",
        )
        n += int(out.strip() or 0)
    return n


def lagging(sent, active, state):
    """How many of the `sent` runs may be active though GitHub's list does not
    show them yet (#619). One in `active`, or over by `state`, leaves the set."""
    listed = {rid for ids in active.values() for rid in ids}
    for rid in sorted(sent):
        try:
            if rid in listed or state(rid) not in UNFINISHED:
                sent.discard(rid)
        except RuntimeError:  # no answer: it counts
            pass
    return len(sent)


def runs_titled(repo, wf, title):
    """Ids of the workflow's dispatched runs whose run-name is `title`."""
    data = json.loads(
        gh(f"repos/{repo}/actions/workflows/{wf}/runs?event=workflow_dispatch&per_page=100")
    )
    return {r["id"] for r in data["workflow_runs"] if r.get("display_title") == title}


def dispatch_run(repo, wf, ref, inputs, title):
    """Dispatch and return the new run's id: GitHub's answer, else by its run-name `title`."""
    before = runs_titled(repo, wf, title)
    out = gh(
        "-X", "POST", f"repos/{repo}/actions/workflows/{wf}/dispatches", "--input", "-",
        stdin=json.dumps({"ref": ref, "inputs": inputs, "return_run_details": True}),
    )  # fmt: skip
    if rid := json.loads(out or "{}").get("workflow_run_id"):
        return rid
    for _ in range(30):  # an answer without the id
        new = runs_titled(repo, wf, title) - before
        if new:
            return max(new)
        time.sleep(POLL)
    raise RuntimeError(f"dispatched {wf} '{title}', but no new run appeared")


def campaign_ref(plan, state):
    """Where the campaign's caller is read now, as frozen_ref dispatches: the tag
    it recorded, else (or once `freeze: true` is dropped from the plan) its ref."""
    tag = (state.get("ref") or {}).get("tag")
    return tag if tag and plan.get("freeze") is True else plan["ref"]


def commit_of(repo, ref):
    """The commit `ref` names in the repository now."""
    return gh(f"repos/{repo}/commits/{ref}", "--jq", ".sha").strip()


def frozen_ref(plan, repo, state, dry_run, sha=None):
    """The ref every cell of the campaign is dispatched at. The first dispatch
    tags the commit `plan['ref']` names then as `campaign/<generation>` in the
    repository and records it in state.json (`ref`); every later dispatch, and
    a --redispatch, uses that tag, so a change to the caller workflow merged on
    the branch while the campaign is in flight (a dependency bump) cannot reach
    its later cells. Only with `freeze: true` (opt-in): any other plan is
    dispatched at `ref` itself. A dry run resolves the commit and creates
    nothing. sha: the commit to tag, when the caller has resolved (and checked)
    it already."""
    if plan.get("freeze") is not True:
        return plan["ref"]
    if state.get("ref"):
        return state["ref"]["tag"]
    if not GENERATION_RE.fullmatch(str(plan["generation"])):
        sys.exit(f"generation {plan['generation']!r} cannot name a tag (drop `freeze: true`)")
    tag = f"campaign/{plan['generation']}"
    sha = sha or commit_of(repo, plan["ref"])
    if dry_run:
        print(f"ref {plan['ref']} = {sha[:12]}: the first dispatch tags it {tag}", file=sys.stderr)
        return sha
    try:
        obj = json.loads(gh(f"repos/{repo}/git/ref/tags/{tag}"))["object"]
    except RuntimeError as e:
        if "404" not in str(e) and "Not Found" not in str(e):
            raise
        obj = None
    have = obj["sha"] if obj else None
    if obj and obj.get("type") == "tag":  # an annotated tag: compare the commit it targets
        have = json.loads(gh(f"repos/{repo}/git/tags/{have}"))["object"]["sha"]
    if have is None:
        try:
            gh(
                "-X",
                "POST",
                f"repos/{repo}/git/refs",
                "-f",
                f"ref=refs/tags/{tag}",
                "-f",
                f"sha={sha}",
            )
        except RuntimeError as e:  # no write access to refs: refuse, never dispatch unfrozen
            sys.exit(
                f"cannot create tag {tag} in {repo} ({e}); dispatch where the token may "
                f"create tags, or drop `freeze: true` from the plan to dispatch at {plan['ref']} "
                "without the freeze"
            )
    elif have != sha:  # an earlier campaign of this generation, or a moved tag: never reuse
        sys.exit(
            f"tag {tag} exists at {have[:12]}, not at {plan['ref']} ({sha[:12]}): "
            "start a new generation"
        )
    state["ref"] = {"branch": plan["ref"], "sha": sha, "tag": tag}
    print(f"ref {plan['ref']} = {sha[:12]}, frozen as tag {tag} for this campaign", file=sys.stderr)
    return tag


def run_state(repo, rid):
    r = json.loads(gh(f"repos/{repo}/actions/runs/{rid}"))
    return r["conclusion"] or r["status"]


def fetch(repo, rid, dest):
    """Extract run `rid`'s benchmark-cell artifact (benchmark-cell-<key> when keyed) into dest."""
    arts = json.loads(gh(f"repos/{repo}/actions/runs/{rid}/artifacts"))["artifacts"]
    found = [x for x in arts if ARTIFACT_RE.fullmatch(x["name"])]
    art = next((x for x in found if not x.get("expired")), None)
    if art is None:
        raise Unusable(f"run {rid} has no artifact '{ARTIFACT}' (expired after 7 days?)")
    data = gh(f"repos/{repo}/actions/artifacts/{art['id']}/zip", binary=True)
    with tempfile.NamedTemporaryFile(suffix=".zip") as z:
        z.write(data)
        z.flush()
        with zipfile.ZipFile(z.name) as zf:
            zf.extractall(dest)


# --- the cell key and reuse (#94, #155) -----------------------------------------


def campaign_module():
    """campaign.py, for cell_key (imported late: campaign.py imports this file)."""
    try:
        from . import campaign
    except ImportError:
        import campaign
    campaign.change_plan.DISPATCHER = DISPATCHER  # run directly, this file is another module
    return campaign


def read_caller(repo, wf, ref):
    """(own modules, dependencies, prebuilt) of the caller workflow, or None when it
    forwards no `key` input to the reusable cell. own: each `name=path` of its
    `modules:` (built at source_sha); dependencies: (spec, name, commit) of each
    `name=owner/repo@<commit>[:subdir]` it pins. The key covers the whole
    locators (path, subdir); ##PROV## names only name@commit. for_image() says
    which of it holds for a job. prebuilt: whether a job of it builds nothing."""
    text = read_file(repo, f".github/workflows/{wf}", ref)
    return parse_caller(text) if "inputs.key" in text else None


def read_file(repo, path, ref):
    """The text of a file of `repo` at `ref`."""
    out = gh(f"repos/{repo}/contents/{path}?ref={ref}", "--jq", ".content")
    return base64.b64decode(out).decode()


def live_text(text):
    """A caller's text without its comment lines and without the jobs switched
    off (`if: false`), which build nothing. Read by indentation, so the answer
    does not depend on PyYAML being there."""
    head, block, out, depth = True, [], [], None

    def flush():
        keys = [len(ln) - len(ln.lstrip()) for ln in block[1:2]]  # where the job's keys are
        if not any(OFF_RE.match(ln) and len(ln) - len(ln.lstrip()) in keys for ln in block):
            out.extend(block)  # a step's own `if: false` is deeper, and leaves the job on
        block.clear()

    for ln in text.splitlines():
        if not ln.strip() or ln.lstrip().startswith("#"):
            continue
        indent = len(ln) - len(ln.lstrip())
        if indent == 0:  # a top-level key: `jobs:` opens the jobs, another closes them
            flush()
            head, depth = not ln.startswith("jobs:"), None
            out.append(ln)
        elif head:
            out.append(ln)
        else:
            depth = depth or indent
            if indent == depth:  # the next job
                flush()
            block.append(ln)
    flush()
    return "\n".join(out)


def parse_caller(text):
    """read_caller()'s triple, of a caller's text."""
    code = live_text(text)
    m = MODULES_RE.search(code)  # one line, `modules: a=ns3 b=x`, maybe quoted or commented
    value = re.sub(r"\s+#.*$", "", m.group(1)).strip().strip("\"'") if m else ""
    return value.split(), DEP_RE.findall(code), has_prebuilt_job(text)


def has_prebuilt_job(text):
    """Whether a job of the caller workflow calls the reusable cell and builds
    nothing: `modules`, `dependencies` and `stage` empty or absent, the cell's
    own rule. A job switched off (`if: false`) does not count. Not known (no
    PyYAML, not a workflow) is False: the key then keeps every dependency,
    which can repeat a cell and never reuses a wrong one."""
    try:
        import yaml

        jobs = yaml.safe_load(text)["jobs"].values()
        return any(
            CELL_CALL in str(job.get("uses", ""))
            and str(job.get("if", "")).strip("${} ").lower() != "false"
            and not any(
                (job.get("with") or {}).get(k) for k in ("modules", "dependencies", "stage")
            )
            for job in jobs
        )
    except ImportError:
        if text.count(CELL_CALL) > 1:
            print("PyYAML is not installed: whether the caller has a prebuilt job is not known, "
                  "so the cell keys can differ from an environment that has it",
                  file=sys.stderr)  # fmt: skip
        return False
    except (yaml.YAMLError, AttributeError, KeyError, TypeError):
        return False


def for_image(caller, image):
    """(own modules, dependencies) a job on `image` builds. A caller with a
    prebuilt job beside a build one builds only on an ns-3 base image (#559)."""
    return ([], []) if builds_nothing(caller, image) else caller[:2]


def builds_nothing(caller, image):
    """Whether a job on `image` runs in the caller's prebuilt job."""
    return caller[2] and not BASE_IMAGE_RE.match(image)


def built_deps(caller, image):
    """{module: commit} of the dependencies a job on `image` builds."""
    return {name: commit for _spec, name, commit in for_image(caller, image)[1]}


def job_deps(text, image):
    """({module: commit}, why) of the caller's job that runs `image`: None for
    the set when that job builds nothing, and a `why` when the set cannot be
    told. Read from the parsed active jobs only: a plan that names its
    dependencies takes no answer from a caller that is not understood."""
    try:
        import yaml
    except ImportError:
        return None, "nothing known: PyYAML is not installed"
    try:
        jobs = [
            job.get("with") or {}
            for job in yaml.safe_load(text)["jobs"].values()
            if CELL_CALL in str(job.get("uses", ""))
            and str(job.get("if", "")).strip("${} ").lower() != "false"
        ]
        build = [w for w in jobs if any(w.get(k) for k in ("modules", "dependencies", "stage"))]
    except (yaml.YAMLError, AttributeError, KeyError, TypeError):
        return None, "nothing known: not a workflow of jobs"
    if not jobs:
        return None, "nothing known: no active job calls the reusable cell"
    if len(build) < len(jobs) and not (build and BASE_IMAGE_RE.match(image)):
        return None, ""  # its prebuilt job (as for_image)
    sets = []
    for w in build:
        lines = str(w.get("dependencies") or "").splitlines()
        tokens = " ".join(ln for ln in lines if not ln.lstrip().startswith("#")).split()
        found = [DEP_RE.fullmatch(tok) for tok in tokens]
        if not all(found):
            bad = tokens[found.index(None)]
            return None, f"nothing known: dependency {bad!r} is not name=owner/repo@<commit>"
        sets.append({m.group(2): m.group(3) for m in found})
    if any(got != sets[0] for got in sets):
        return None, "nothing known: its build jobs name different dependencies"
    return sets[0], ""


def caller_problems(plan, text, images):
    """Why the caller (its text) is not shown to build the dependencies the plan
    names ([]: it is, the plan names none, or every image is prebuilt)."""
    whys = []
    for image in images if plan.get("dependencies") else ():
        got, why = job_deps(text, image)
        if got is not None:
            why = deps_problem(got, plan["dependencies"])
        whys.append(why)
    return list(dict.fromkeys(why for why in whys if why))


def lock_of(repo, ref):
    """(repository, commit) `repo`'s swarm-core.lock names at `ref`."""
    lock = dict(
        ln.split("=", 1) for ln in read_file(repo, "swarm-core.lock", ref).splitlines() if "=" in ln
    )
    return lock.get("SWARM_CORE_REPO"), lock.get("SWARM_CORE_COMMIT")


def lock_problem(repo, sha, caller, image):
    """Why the swarm-core `sha` locks is not the one its cells build, "" when it
    is or when they build none. A lock that cannot be read (a commit older than
    the file, another repository out of the session's reach) is said, not failed."""
    deps = [d for d in for_image(caller, image)[1] if d[1] == "swarm-core"]
    if not deps:
        return ""
    spec, _name, builds = deps[0]
    module = spec.split("=", 1)[1].split("@")[0]
    via = ""
    try:
        core, want = lock_of(repo, sha)
        if core and core != module:  # an adapter, which locks its own swarm-core
            via = f" through {module}@{builds[:12]}"
            builds = lock_of(module, builds)[1]
    except RuntimeError as e:
        print(f"source_sha {sha[:12]}: swarm-core not compared, no lock{via}: {e}")
        return ""
    if want and want == builds:
        return ""
    return f"source_sha {sha[:12]} locks swarm-core {want or '-'}, its cells build {builds or '-'}{via}"


def cell_modules(repo, sha, caller):
    """What a cell's key covers: the repository, its own modules, the dependencies."""
    own, deps = caller
    return [f"{repo}@{sha}"] + [f"{tok}@{sha}" for tok in own] + [d[0] for d in deps]


def prov_modules(sha, caller):
    """The modules= set a build-mode cell's ##PROV## names (empty: prebuilt)."""
    own, deps = caller
    return {f"{tok.split('=', 1)[0]}@{sha}" for tok in own} | {f"{d[1]}@{d[2]}" for d in deps}


def keyed_run(repo, key, dropped=()):
    """The newest successful run with an unexpired benchmark-cell-<key> artifact that is
    not one of `dropped` (run ids), or None."""
    data = json.loads(gh(f"repos/{repo}/actions/artifacts?name={ARTIFACT}-{key}&per_page=100"))
    rids = sorted(
        {
            (a.get("workflow_run") or {}).get("id")
            for a in data.get("artifacts", [])
            if not a.get("expired") and (a.get("workflow_run") or {}).get("id")
        },
        reverse=True,
    )
    rids = [rid for rid in rids if str(rid) not in dropped]
    return next((rid for rid in rids if run_state(repo, rid) == "success"), None)


def key_runs(repo, key):
    """Ids of every run that uploaded benchmark-cell-<key>, expired or not (recover)."""
    ids, page = set(), 1
    while True:
        data = json.loads(
            gh(f"repos/{repo}/actions/artifacts?name={ARTIFACT}-{key}&per_page=100&page={page}")
        )
        arts = data.get("artifacts", [])
        ids |= {(x.get("workflow_run") or {}).get("id") for x in arts}
        if len(arts) < 100:
            return ids - {None}
        page += 1


def check_reused(repo, work, rid, sha, image, key, own, command, args):
    """Why run `rid` is not the cell keyed `key` ("" when it is); downloads it."""
    src = os.path.join(work, "artifacts", str(rid))
    if results_text(src) is None:
        fetch(repo, rid, src)
    text = results_text(src) or ""
    prov = prov_of(text)
    bad = [prov_problem(prov, sha, image)] if prov_problem(prov, sha, image) else []
    if "##RUN##" not in text and "##BENCH##" not in text:
        bad.append("no result rows")
    if prov and prov.get("key") != key:
        bad.append(f"key {prov.get('key') or '-'}")
    if prov and own and set((prov.get("modules") or "").split(",")) != own:
        bad.append(f"modules {prov.get('modules') or '-'}, not {','.join(sorted(own))}")
    if f"##ARGS## {command}" not in text.splitlines():
        bad.append("its ##ARGS## is not the job's command line")
    want = declared_seeds(args, text) if "##RUN##" in text else None
    if want and (why := seeds_problem(want, text)):  # collect would reject it again (#604)
        bad.append(why)
    return "; ".join(bad)


def unkeyed_run(runs, title, log, check, dropped=()):
    """The newest successful one of `runs` named `title` that runs.tsv does not log, that
    `collect --redispatch` did not drop (`dropped`, run ids) and that is this very cell (`check(run id)` finds nothing wrong), or None: what ties a run to a
    cell where the caller forwards no key (#603)."""
    logged = {str(rid) for rid in log.values()} | set(dropped)
    for r in sorted(runs, key=lambda r: r["id"], reverse=True):
        if r.get("display_title") != title or r.get("conclusion") != "success":
            continue
        if str(r["id"]) in logged:
            continue
        try:
            if not check(r["id"]):
                return r["id"]
        except Unusable:  # no artifact left: nothing ties it to the cell
            pass
    return None


# --- state --------------------------------------------------------------------


def work_dir(plan, a):
    return getattr(a, "work", None) or os.path.join(".campaign", str(plan["generation"]))


def load_state(work):
    p = os.path.join(work, "state.json")
    if not os.path.exists(p):
        return {}
    with open(p) as f:
        return json.load(f)


def save_state(work, state):
    os.makedirs(work, exist_ok=True)
    with open(os.path.join(work, "state.json"), "w") as f:
        json.dump(state, f, indent=2, sort_keys=True)
        f.write("\n")


def read_log(work):
    """label -> run id, from the TSV dispatch appends to."""
    p = os.path.join(work, "runs.tsv")
    if not os.path.exists(p):
        return {}
    with open(p) as f:
        return dict(line.rstrip("\n").split("\t")[:2] for line in f if "\t" in line)


@contextlib.contextmanager
def log_lock(work):
    """Holds runs.tsv for one append or one read-and-rewrite, so that a dispatch
    and a `collect --redispatch` at the same time lose no row."""
    os.makedirs(work, exist_ok=True)
    with open(os.path.join(work, "runs.lock"), "w") as f:
        if fcntl:
            fcntl.flock(f, fcntl.LOCK_EX)  # released when f closes
        yield


def append_log(work, *fields):
    with log_lock(work), open(os.path.join(work, "runs.tsv"), "a") as f:
        f.write("\t".join(str(x) for x in fields) + "\n")


def write_log(work, log):
    p = os.path.join(work, "runs.tsv")
    with open(p + ".tmp", "w") as f:
        f.writelines(f"{label}\t{rid}\n" for label, rid in log.items())
    os.replace(p + ".tmp", p)  # a reader sees the old rows or the new ones


def drop_runs(work, gone):
    """Take `gone` ({(label, run id): "rejected" | "lost" | "replaced"}) out of runs.tsv, so that
    `dispatch` sends those labels again, and into dropped.tsv, so that it never takes
    one of these runs for its cell again. Reads the log anew: a `dispatch` may have
    logged runs since, a replacement of a dropped one included."""
    with log_lock(work):
        with open(os.path.join(work, "dropped.tsv"), "a") as f:
            f.writelines(f"{label}\t{rid}\t{why}\n" for (label, rid), why in gone.items())
        write_log(work, {k: v for k, v in read_log(work).items() if (k, v) not in gone})


def read_dropped(work):
    """{run id: why} of the runs `dispatch` never takes again: "rejected" or "lost"
    (`collect --redispatch`), "replaced" (a TOML plan's `dispatch --no-reuse`)."""
    p = os.path.join(work, "dropped.tsv")
    if not os.path.exists(p):
        return {}
    with open(p) as f:
        return dict(line.rstrip("\n").split("\t")[1:3] for line in f if line.count("\t") == 2)


# --- commands -----------------------------------------------------------------


def validate_cells(plan, a):
    """The stored cells in --cells DIR against the plan's own commits (#454)."""
    if rolling_tags(plan):
        work = work_dir(plan, a)
        roll(plan, load_state(work), "recorded", work)
        if missing := unrecorded(plan, a):
            sys.exit(f"validate: {', '.join(missing)}: no digest recorded in {work}")
    bad, lines = [], 0
    files = dict.fromkeys((cell, arm) for _l, cell, arm, *_ in selected(plan, a))
    for cell, arm in files:
        name = out_name(plan, cell, arm)
        try:
            with open(os.path.join(a.cells, name), encoding="utf-8") as f:
                provs = [prov_of(ln) for ln in f if ln.startswith("##PROV##")]
        except (OSError, UnicodeDecodeError) as e:
            bad.append(f"{name}: not read: {e}")
            continue
        lines += len(provs)
        for prov in provs or [None]:
            why = prov_problem(prov, *pin(plan, arm))
            why = why or named_deps_problem(prov, pin(plan, arm)[0], plan["dependencies"])
            if why:
                bad.append(f"{name}: {why}")
    if bad:
        sys.exit("validate: " + "\nvalidate: ".join(dict.fromkeys(bad)))
    print(f"{plan['_path']}: ok, {len(files)} cell file(s), {lines} ##PROV## line(s) in {a.cells}")


def cmd_validate(plan, a):
    """The plan's commits against what the caller builds at the campaign's ref, or
    with --cells against the cells it collected (#454)."""
    if (a.require_dependencies or a.cells is not None) and not plan.get("dependencies"):
        sys.exit(f"validate: {plan['_path']}: the plan names no dependencies: nothing to compare")
    if a.cells is not None:
        return validate_cells(plan, a)
    repo, wf = target(plan, a)
    ref = campaign_ref(plan, load_state(work_dir(plan, a)))
    pins = {arm: pin(plan, arm) for arm in sorted({j[2] for j in selected(plan, a)})}
    try:
        text = read_file(repo, f".github/workflows/{wf}", ref)
    except RuntimeError as e:
        sys.exit(f"validate: {repo} {wf} at {ref} not read: {e}")
    caller = parse_caller(text)
    where = f"{repo} {wf} at {ref}"
    bad = []
    for sha, image in dict.fromkeys(pins.values()):
        arms = ",".join(arm for arm, p in pins.items() if p == (sha, image))
        deps = built_deps(caller, image)
        if not deps:
            print(f"{arms}\tbuilds no dependency on {image}")
            continue
        for name, commit in deps.items():
            print(f"{arms}\t{name}\t{commit}\t{where}")
        why = lock_problem(repo, sha, caller, image)
        if why:
            bad.append(f"{arms}: {why}")
    bad += [
        f"the plan's dependencies: {where} builds {why}"
        for why in caller_problems(plan, text, [image for _sha, image in pins.values()])
    ]
    if bad:
        sys.exit("validate: " + "\nvalidate: ".join(bad))
    if not plan.get("dependencies"):
        print("the plan names no dependencies: not compared with the caller's")
    print(f"{plan['_path']}: ok")


def cmd_plan(plan, a):
    if rolling_tags(plan):
        work = work_dir(plan, a)
        roll(plan, load_state(work), "offline" if a.offline else "peek", work)
    if a.offline:
        campaign_module().OFFLINE = True
    rows = arm_rows(plan, a.offline)
    for label, _cell, _arm, ns3, image, sha, _work, command in rows:
        print(f"{label}\tns-3 {ns3}\t{image}\t{sha}\t{command}")
    shas = sorted(
        {
            plan["pins"].get(a, {}).get("source_sha", plan.get("source_sha")) or "-"
            for a in plan["arms"]
        }
    )
    print(
        f"{len(jobs(plan))} job(s), cap {plan['cap']}, ref {plan['ref']}, "
        f"source_sha {', '.join(shas)}",
        file=sys.stderr,
    )
    for line in limit_lines(plan, selected(plan, a), a)[0]:
        print(line, file=sys.stderr)
    budget = cost.budget_of(a, plan)
    if budget is not None:
        print("\n".join(budget_lines(plan, selected(plan, a), budget, a)[0]), file=sys.stderr)
    if check_confounds(plan, rows):
        sys.exit(1)


def cost_rows(plan, mine):
    """cost.step_limit's rows of the jobs `mine`."""
    cm = campaign_module()
    rows = []
    for label, _cell, arm, wf, inp in mine:
        harness, args, version = legacy_command(wf, inp, plan["program"])
        p = cm.parameters(args)
        legacy = legacy_images(plan, arm)
        pinned_image = plan["pins"].get(arm, {}).get("image", plan.get("image"))
        image = legacy.get(version) if legacy else pinned_image
        # No --protocols: the harness runs its default arms, filtered to those
        # installed beside it, which this cannot know: the job is unknown.
        protos = str(p["protocols"]).split(",") if p.get("protocols") else None
        runs = p.get("runs") or (20 if p.get("scenario") == "thesis" else 1)  # the harness's
        size = (p.get("nNodes"), p.get("time"), runs)
        rows.append((label, harness, protos, *size, cost.config_of(p), image))
    return rows


def perf_samples():
    return campaign_module().perf_samples()


def limit_lines(plan, mine, a):
    """(cost.step_limit lines, flagged labels) of the jobs `mine` (#460)."""
    margin = cost.step_margin(getattr(a, "step_limit_margin", None), plan.get("step_limit_margin"))
    return cost.step_limit(cost_rows(plan, mine), perf_samples(), margin)


def budget_lines(plan, mine, budget, a, cap=None):
    """(estimate lines ending in the budget's verdict, total or None) of `mine`
    (#543); cap: --cap, else the plan's."""
    repo = getattr(a, "repo", None) or plan.get("repo")
    rows = cost_rows(plan, mine)
    lines, total = cost.job_estimates(rows, perf_samples(), cap or plan["cap"], repo=repo)
    why = cost.over_budget(total, budget)
    lines.append(f"estimate\tbudget\t{budget:g} runner-min\t" + (f"OVER: {why}" if why else "ok"))
    return lines, total


def cmd_dispatch(plan, a):
    repo, wf = target(plan, a)
    if plan["legacy_images"]:
        sys.exit(
            "legacy_images: the reusable cell runs one image by digest and has no "
            "in-job legacy build; dispatch this plan with the repository's own legacy path"
        )
    mine = selected(plan, a)
    legacy = sorted({j[2] for j in mine} & set(plan["legacy_arms"]))
    if legacy:  # what plan reports for them is an in-job build this path cannot run
        sys.exit(
            f"legacy_arms {', '.join(legacy)}: the reusable cell runs one image by digest and "
            "has no in-job legacy build; dispatch the other arms here (--arm) and these with "
            "the repository's own legacy path"
        )
    work = work_dir(plan, a)
    budget = cost.budget_of(a, plan)
    sent = read_log(work)
    state = load_state(work)
    refresh = False
    if rolling_tags(plan):  # one digest per tag for the campaign's whole life
        # before the guard, which prices the image the jobs will run (#580); saved after it.
        # A dropped run whose results are gone may have been collected before: its
        # file ran on the recorded digest, and verdicts would name the new one.
        refresh = not a.reuse and not sent and "lost" not in read_dropped(work).values()
        if not a.reuse and not refresh and state.get("images"):
            print(f"--no-reuse: {work} logs or collected cells already, so the recorded digest "
                  "stays (start a new generation to follow the tag)", file=sys.stderr)  # fmt: skip
        if refresh and state.get("images"):
            state["pins"] = {}  # nothing ran on them: the arms' pins follow the new digest
        roll(plan, state, "peek" if a.dry_run else "record", work, refresh)
    if budget is not None:  # the guard (#543), before any run, tag or state exists
        todo = [j for j in mine if j[0] not in sent]
        lines, total = budget_lines(plan, todo, budget, a, a.cap)
        if a.dry_run:
            print("\n".join(lines), file=sys.stderr)
        elif todo:
            cost.budget_guard(budget, lines, total, len(todo), getattr(a, "yes_over_budget", False))
    # The guard takes time: keep what a parallel `collect` recorded since (its
    # deps), and of the state read before the guard only what roll() decided.
    rolled = {k: state[k] for k in ("images", "pins") if k in state} if plan.get("_rolled") else {}
    state = {**load_state(work), **rolled}
    if plan.get("isolates") and check_confounds(plan, arm_rows(plan)):
        # a declared control: refuse its confounds before any run (#89)
        sys.exit("dispatch: the plan's arms differ in more than it isolates (see above)")
    pins = {arm: pin(plan, arm) for arm in sorted({j[2] for j in mine})}
    logged = state.get("pins", {})
    for arm, (sha, image) in pins.items():
        if arm in logged and logged[arm] != [sha, image]:
            sys.exit(
                f"{work}/state.json pins arm {arm} to {logged[arm][0]} on {logged[arm][1]}; "
                f"refusing {sha} on {image} (one campaign, one commit and image per arm)"
            )
        logged[arm] = [sha, image]
    state.update(pins=logged, repo=repo, workflow=wf)
    state.setdefault("date", datetime.datetime.now(datetime.timezone.utc).date().isoformat())
    tagged = None
    if plan.get("dependencies"):  # what it pre-registered, before any tag, state or run
        at = campaign_ref(plan, state)
        if plan.get("freeze") is True and not state.get("ref"):
            at = tagged = commit_of(repo, at)  # check the very commit the tag will name
        text = read_file(repo, f".github/workflows/{wf}", at)
        why = caller_problems(plan, text, [image for _sha, image in pins.values()])
        if why:
            sys.exit(
                f"dispatch refused: the plan's dependencies: {repo} {wf} at {at} "
                f"builds {'; '.join(why)}"
            )
    # The guard takes time: a parallel dispatch may have run on the old digest since.
    if refresh and read_log(work):
        sys.exit(
            f"dispatch: {work}/runs.tsv logs cells since: the recorded digest stays, run again"
        )
    ref = frozen_ref(plan, repo, state, a.dry_run, tagged)
    if not a.dry_run:
        save_state(work, state)
    caller = read_caller(repo, wf, ref)
    if caller is None:
        print(f"{repo} {wf} at {ref} forwards no `key`: no cell key, no reuse",
              file=sys.stderr)  # fmt: skip
    cap = a.cap or plan["cap"]
    active = active_titled(repo, wf)  # before the log: a parallel dispatch's run is in one of them
    fresh = set()  # this call's runs that GitHub's list may not show yet
    runs = None  # the caller's runs, listed once, and only when it forwards no key
    done = read_log(work)
    # A label a parallel `collect --redispatch` dropped since is not in the
    # budget's estimate: the next `dispatch` sends it.
    held = [j[0] for j in mine if j[0] in sent and j[0] not in done] if budget is not None else []
    done.update((label, sent[label]) for label in held)
    lines, flagged = limit_lines(plan, [j for j in mine if j[0] not in done], a)
    if flagged and not getattr(a, "yes_over_limit", False) and not a.dry_run:
        sys.exit(
            f"dispatch refused: {len(flagged)} job(s) over the step-limit margin\n"
            + "\n".join(lines)
            + "\n(re-cut the seed blocks, or --yes-over-limit dispatches anyway)"
        )
    if flagged or a.dry_run:
        print("\n".join(lines), file=sys.stderr)
    counts = {"reuse": 0, "run": 0}
    # label -> the active run that may be its own: never a second run of it (#603)
    waiting = {j[0]: unlogged(active, f"{plan['generation']}/{j[0]}", done)
               for j in mine if j[0] not in done}  # fmt: skip
    waiting = {label: rid for label, rid in waiting.items() if rid}
    dropped = read_dropped(work)
    for label, cell, arm, jwf, inp in mine:
        if label in done:
            continue
        if not CELL_RE.fullmatch(cell):
            sys.exit(f"cell '{cell}' is not [a-z0-9][a-z0-9._-]*")
        harness, args, _version = legacy_command(jwf, inp, plan["program"])
        sha, image = pins[arm]
        title = f"{plan['generation']}/{label}"
        if label in waiting:
            if a.dry_run:
                print(f"{label}\t-\theld: run {waiting[label]} is active and not logged")
            continue
        key = reused = None
        if caller is not None:
            built = for_image(caller, image)
            key = campaign_module().cell_key(image, cell_modules(repo, sha, built), harness, args)
            reused = keyed_run(repo, key, dropped) if a.reuse else None
        elif a.reuse and not a.dry_run:

            def wrong(rid, sha=sha, image=image, command=f"{harness} {args}", args=args):
                return check_reused(
                    repo, work, rid, sha, image, None, None, command, args
                ) or own_deps_problem(plan, state, work, rid, sha)

            runs = dispatched_runs(repo, wf) if runs is None else runs
            if rid := unkeyed_run(runs, title, done, wrong, dropped):
                append_log(work, label, rid)
                prov = prov_of(results_text(os.path.join(work, "artifacts", str(rid))))
                deps = None if plan.get("dependencies") else deps_of(prov, sha)
                if deps is not None and "deps" not in state:  # as collect: the first run's
                    state["deps"] = deps
                    save_state(work, state)
                print(f"{label}\t{rid}\tfound, not logged")
                continue
        if a.dry_run:
            counts["reuse" if reused else "run"] += 1
            print(f"{label}\t{key or '-'}\t" + (f"reuse run {reused}" if reused else "run"))
            continue
        if reused:
            own = prov_modules(sha, built)
            command = f"{harness} {args}"
            why = check_reused(repo, work, reused, sha, image, key, own, command, args)
            if why:
                sys.exit(
                    f"reuse: {label}: run {reused} has key {key[:12]}, but {why}\n"
                    "(a mismatch is an error; --no-reuse runs every job anew)"
                )
            append_log(work, label, reused, "reused")
            print(f"{label}\t{reused}\treused")
            counts["reuse"] += 1
            continue
        while True:
            late = 0
            if fresh:
                late = lagging(fresh, active_titled(repo, wf), lambda r: run_state(repo, r))
            if late + active_runs(repo, wf) < cap:
                break
            if not a.wait:
                print(
                    f"cap {cap} reached; {len(read_log(work))} of {len(mine)} "
                    "dispatched, run again later",
                    file=sys.stderr,
                )
                if waiting:
                    sys.exit(held_text(waiting))
                return
            time.sleep(POLL * 8)
        inputs = {"image": image, "source_sha": sha, "harness": harness, "args": args,
                  "cell": cell, "label": title}  # fmt: skip
        if key:
            inputs["key"] = key
        rid = dispatch_run(repo, wf, ref, inputs, title)
        fresh.add(rid)
        append_log(work, label, rid)
        print(f"{label}\t{rid}")
        counts["run"] += 1
    if a.dry_run:
        print(
            f"{len(mine)} job(s): {len(mine) - sum(counts.values()) - len(waiting)} logged, "
            f"{counts['reuse']} reusable, {counts['run']} to run (dry run: nothing dispatched)",
            file=sys.stderr,
        )
        if waiting:
            print(held_text(waiting), file=sys.stderr)
        return
    if waiting:
        sys.exit(held_text(waiting))
    note = f" ({counts['reuse']} reused)" if counts["reuse"] else ""
    if held:
        print(f"{len(mine) - len(held)} of {len(mine)} job(s) dispatched{note}; dropped from "
              f"runs.tsv meanwhile, run dispatch again: {', '.join(held)}", file=sys.stderr)  # fmt: skip
        return
    print(f"all {len(mine)} job(s) dispatched{note}", file=sys.stderr)


def cmd_status(plan, a):
    repo, _wf = target(plan, a)
    log = read_log(work_dir(plan, a))
    counts = {}
    for label, *_ in selected(plan, a):
        rid = log.get(label)
        state = run_state(repo, rid) if rid else "not-dispatched"
        counts[state] = counts.get(state, 0) + 1
        if not (a.brief and state == "success"):
            print(f"{label}\t{rid or '-'}\t{state}")
    print(", ".join(f"{v} {k}" for k, v in sorted(counts.items())), file=sys.stderr)


def dispatched_runs(repo, wf):
    """Every workflow_dispatch run of the caller, page by page (100 a page). The
    listing is unfiltered and the event checked here: GitHub caps a filtered
    run search (event=...) at 1,000 results, whatever the page."""
    out, page = [], 1
    while True:
        data = json.loads(gh(f"repos/{repo}/actions/workflows/{wf}/runs?per_page=100&page={page}"))
        runs = data.get("workflow_runs", [])
        out += [r for r in runs if r.get("event") == "workflow_dispatch"]
        if len(runs) < 100:
            return out
        page += 1


def tag_commit(repo, tag):
    """The commit tag `tag` names in the repository, or None when there is no such tag."""
    try:
        obj = json.loads(gh(f"repos/{repo}/git/ref/tags/{tag}"))["object"]
    except RuntimeError as e:
        if "404" not in str(e) and "Not Found" not in str(e):
            raise
        return None
    if obj.get("type") == "tag":  # an annotated tag: the commit it targets
        return json.loads(gh(f"repos/{repo}/git/tags/{obj['sha']}"))["object"]["sha"]
    return obj["sha"]


def recover_key(plan, repo, caller, job, sha, image):
    """The cell key of one job (label, cell, arm, workflow, inputs) on `image`."""
    harness, args, _version = legacy_command(job[3], job[4], plan["program"])
    mods = cell_modules(repo, sha, for_image(caller, image))
    return campaign_module().cell_key(image, mods, harness, args)


def recover_images(plan, repo, caller, titled, state):
    """A rolling plan's digests, read from the cells (recover): for each tag,
    the ##PROV## image= of the newest finished run titled for one of its arms'
    labels; with a keyed caller, only a run that uploaded the key its job has
    on that digest, so a later run of the same name on another digest is never
    taken. A tag with no such cell stays unrecorded (dispatch resolves it)."""
    images = state.setdefault("images", {})
    for tag in rolling_tags(plan):
        arms = {
            arm
            for arm in plan["arms"]
            if (plan["pins"].get(arm, {}).get("image") or plan.get("image")) == tag
        }
        runs = sorted(
            ((r, job) for job in jobs(plan) if job[2] in arms for r in titled(job[0])),
            key=lambda x: x[0]["id"],
            reverse=True,
        )
        for r, job in runs:
            if r.get("status") != "completed":
                continue
            with tempfile.TemporaryDirectory() as dest:
                try:
                    fetch(repo, r["id"], dest)
                except RuntimeError:
                    continue
                prov = prov_of(results_text(dest) or "") or {}
            digest = DIGEST_RE.search(prov.get("image", ""))
            if not digest:
                continue
            ref = f"{tag.rsplit(':', 1)[0]}@{digest.group(0)}"
            if caller is not None:
                sha = plan["pins"].get(job[2], {}).get("source_sha", plan.get("source_sha"))
                if not sha:  # an arm this plan leaves unpinned (run with --arm): no key
                    continue
                key = recover_key(plan, repo, caller, job, sha, ref)
                if r["id"] not in key_runs(repo, key):
                    continue
            images[tag] = ref
            break


def cmd_recover(plan, a):
    """Rebuild state.json and runs.tsv from GitHub: each label's newest finished
    run named <generation>/<label>, and with a keyed caller only one that
    uploaded the job's benchmark-cell-<key>."""
    work = work_dir(plan, a)
    if os.path.isdir(work) and os.listdir(work):
        sys.exit(f"{work} is not empty: recover writes only into an empty --work")
    repo, wf = target(plan, a)
    state, ref = {"repo": repo, "workflow": wf}, plan["ref"]
    if plan.get("freeze") is True:  # the tag the first dispatch made, if it made one
        tag = f"campaign/{plan['generation']}"
        sha = tag_commit(repo, tag)
        if sha:
            state["ref"], ref = {"branch": plan["ref"], "sha": sha, "tag": tag}, tag
    by_title = {}
    for r in dispatched_runs(repo, wf):
        by_title.setdefault(r.get("display_title"), []).append(r)

    def titled(label):  # newest first
        return sorted(
            by_title.get(f"{plan['generation']}/{label}", []), key=lambda r: r["id"], reverse=True
        )

    caller = read_caller(repo, wf, ref)
    if rolling_tags(plan):
        recover_images(plan, repo, caller, titled, state)
        roll(plan, state, "recorded", work)
    if caller is None:
        print(f"{repo} {wf} at {ref} forwards no `key`: runs matched by run-name only",
              file=sys.stderr)  # fmt: skip
    found, created, pins, missing, pending = {}, [], {}, [], []
    for job in selected(plan, a):
        label, arm = job[0], job[2]
        sha, image = pin(plan, arm)
        runs = titled(label)
        done = [r for r in runs if r.get("status") == "completed"]
        if not IMAGE_RE.fullmatch(image):  # a rolling tag no cell recorded: no digest to pin
            done = []
        elif caller is not None:
            ids = key_runs(repo, recover_key(plan, repo, caller, job, sha, image))
            done = [r for r in done if r["id"] in ids]
        hit = done[0] if done else None
        newer = [r["id"] for r in runs if r.get("status") != "completed"
                 and r["id"] > (hit["id"] if hit else 0)]  # fmt: skip
        if newer:
            pending.append(f"{label} (run {max(newer)})")
        elif hit is None:
            missing.append(label)
        else:
            found[label] = hit["id"]
            created.append(hit["created_at"])
            pins[arm] = [sha, image]
    if pending:
        sys.exit(
            f"still queued or running: {', '.join(pending)}; nothing written. Run `recover` "
            "again once they finish"
        )
    if found:  # dispatch's date: its first cell's, UTC; else the next dispatch sets it
        state.update(pins=pins, date=min(created)[:10])
    save_state(work, state)
    write_log(work, found)
    for label, rid in found.items():
        print(f"{label}\t{rid}")
    print(f"recovered {len(found)} of {len(selected(plan, a))} cell run(s) into {work}",
          file=sys.stderr)  # fmt: skip
    if missing:
        print(
            f"no run found for {', '.join(missing)}: reused at dispatch, never sent, or "
            "dispatched on another key; `dispatch` reuses or sends them",
            file=sys.stderr,
        )


def results_text(directory):
    for name in RESULTS:
        p = os.path.join(directory, name)
        if os.path.exists(p):
            with open(p) as f:
                return f.read()
    return None


def prov_of(text):
    """The last ##PROV## line's key=value fields, or None."""
    lines = [ln for ln in text.splitlines() if ln.startswith("##PROV##")]
    if not lines:
        return None
    return dict(t.split("=", 1) for t in lines[-1].split()[1:] if "=" in t)


def prov_problem(prov, sha, image):
    """Why a cell's ##PROV## disagrees with its pin ("" when it agrees)."""
    if prov is None:
        return "no ##PROV## line"
    got_sha = prov.get("commit", "")
    got_digest = prov.get("image", "").rpartition("@")[2]
    want_digest = image.rpartition("@")[2]
    bad = []
    if got_sha != sha:
        bad.append(f"commit {got_sha or '-'}, not {sha}")
    if got_digest != want_digest:
        bad.append(f"image digest {got_digest or '-'}, not {want_digest}")
    return "; ".join(bad)


def deps_of(prov, sha, named=None):
    """{module: commit} of ##PROV## modules=, without the module under test (at sha;
    a dependency the plan names is kept there too: both may be of one repository).

    None when the line has no modules= field (nothing to check); {} when it
    names only the module under test.
    """
    if "modules" not in prov:
        return None
    pairs = (m.partition("@") for m in prov["modules"].split(",") if "@" in m)
    return {name: commit for name, _at, commit in pairs if commit != sha or name in (named or {})}


def prebuilt_cell(prov):
    """Whether the cell ran a prebuilt image: its image is not its ns-3 base
    (in build mode the two are one digest). Without base= it is not known: no."""
    base, image = (prov.get(k, "").rpartition("@")[2] for k in ("base", "image"))
    return bool(base) and base != image


def deps_problem(got, want):
    """Why a cell's dependency commits are not the campaign's ("" when they are)."""
    bad = [
        f"{name} {got.get(name) or '-'}, not {want.get(name) or '-'}"
        for name in sorted(set(got) | set(want))
        if got.get(name) != want.get(name)
    ]
    return "; ".join(bad)


def named_deps_problem(prov, sha, named):
    """Why a cell's ##PROV## does not hold the dependencies the plan names."""
    if prebuilt_cell(prov):  # it built none of them
        return ""
    deps = deps_of(prov, sha, named)
    if deps is None:
        return "dependencies not named: no modules= in ##PROV## (the plan names them)"
    why = deps_problem(deps, named)
    return why and f"dependencies {why} (the plan)"


def own_deps_problem(plan, state, work, rid, sha):
    """Why run `rid`'s dependencies are not the campaign's, as `collect` decides ("" when
    they are): the plan's own, else the set state.json records."""
    prov = prov_of(results_text(os.path.join(work, "artifacts", str(rid))) or "")
    if plan.get("dependencies"):
        return named_deps_problem(prov, sha, plan["dependencies"])
    deps = deps_of(prov, sha)
    return "" if deps is None else deps_problem(deps, state.get("deps", deps))


def declared_seeds(args, text):
    """{protocol: seeds} one job had to run: from its own flags and, for what they
    leave to the harness, the ##CONFIG## line it printed; None when neither names them.
    The flags win one by one: a block cut anew keeps its label, and the old run's
    ##CONFIG## must not vouch for the old seeds."""
    config = [ln for ln in text.splitlines() if ln.startswith("##CONFIG##")]
    printed = [dict(t.split("=", 1) for t in ln.split() if "=" in t) for ln in config]
    own = {k: v for k, v in campaign_module().parameters(args).items() if k != "runs" or v}
    if "runs" in own:
        own.setdefault("firstRun", 1)  # the harness's default
    for f in [own, *({**p, **own} for p in printed)]:
        runs, first = (str(f.get(k, d)) for k, d in (("runs", ""), ("firstRun", 1)))
        if f.get("protocols") and first.isdecimal() and runs.isdecimal() and int(runs):
            block = set(range(int(first), int(first) + int(runs)))
            if want := {p: block for p in str(f["protocols"]).split(",") if p}:
                return want
    return None


def seeds_problem(want, text):
    """Why the ##RUN## rows of a job's protocols are not their seeds, all and only
    ("" when they are). Rows of another protocol are read, so a damaged one counts,
    but their seeds are not compared."""
    try:
        got = bench_parse.parse_runs(text)
    except bench_parse.Malformed as e:
        return f"a damaged result row: {e}"
    why = []
    for p, seeds in want.items():
        ran = set(got.get(p, ()))
        if lacks := sorted(seeds - ran):
            why.append(
                f"{p} lacks {len(lacks)} of {len(seeds)} seeds ({', '.join(map(str, lacks))})"
            )
        if more := sorted(ran - seeds):  # the plan's blocks were cut anew: another job runs them
            why.append(f"{p} has seeds that are not the job's ({', '.join(map(str, more))})")
    return "; ".join(why)


def cmd_collect(plan, a):
    work = work_dir(plan, a)
    log = read_log(work)
    state = load_state(work)
    if rolling_tags(plan):
        roll(plan, state, "recorded", work)
        if missing := unrecorded(plan, a):
            sys.exit(f"collect: {', '.join(missing)}: no digest recorded; dispatch records it")
    repo = None if a.src else target(plan, a)[0]
    groups, flags = {}, {}
    for label, cell, arm, wf, inp in selected(plan, a):
        groups.setdefault((cell, arm), []).append(label)
        flags[label] = legacy_command(wf, inp, plan["program"])[1]
    os.makedirs(a.out, exist_ok=True)
    written = skipped = 0
    rejected = []  # (label, run id, why)
    partial = set()  # the labels rejected because their run is not whole
    lost = set()  # those whose results are gone: nothing says that they were wrong
    accepted = []  # (run id, text, dispatched): the cost samples (#467)
    for (cell, arm), labels in groups.items():
        sha, image = pin(plan, arm)
        bodies = []
        for label in labels:
            rid = log.get(label)
            if a.src:
                src = os.path.join(a.src, label)
            elif rid:
                # Keyed by run id: two plans can share a label.
                src = os.path.join(work, "artifacts", str(rid))
                try:
                    run = run_state(repo, rid)
                    if run in UNFINISHED:
                        raise RuntimeError(f"run {rid} is {run}")
                    if run != "success":  # what it uploaded, if anything, may be a part (#604)
                        # Read for the message only, and kept out of the cache: a
                        # re-run on GitHub has the same id.
                        text = None
                        with tempfile.TemporaryDirectory() as part:
                            try:
                                fetch(repo, rid, part)
                                text = results_text(part)
                            except RuntimeError:
                                pass
                        want = declared_seeds(flags[label], text or "")
                        if want is None:
                            why = "seeds unknown"
                        elif text is None:
                            ran = sorted(set().union(*want.values()))
                            why = f"no results to read for its seeds {ran[0]} to {ran[-1]}"
                        else:
                            why = seeds_problem(want, text)
                        rejected.append(
                            (label, rid, f"the run is {run}, not success; {why}".rstrip("; "))
                        )
                        partial.add(label)
                        continue
                    if results_text(src) is None:
                        fetch(repo, rid, src)
                except Unusable as e:  # it succeeded, but its results are gone (#603)
                    rejected.append((label, rid, str(e)))
                    lost.add(label)
                    continue
                except RuntimeError as e:
                    print(f"{label}: {e}", file=sys.stderr)
                    continue  # not ready; the cell's other runs are checked all the same
            else:
                src = None
            text = results_text(src) if src else None
            if not rid or text is None:
                continue
            if "##RUN##" not in text and "##BENCH##" not in text:
                # A run killed at its time limit still uploads a stub with
                # only the ##PROV## line; it is a missing run, not a result.
                rejected.append((label, rid, "no result rows (a timed-out run's stub?)"))
                partial.add(label)
                continue  # every label of the cell is checked
            prov = prov_of(text)
            why = prov_problem(prov, sha, image)
            named = plan.get("dependencies")  # the plan's own (#454)
            deps = None if why or named else deps_of(prov, sha)
            if named:
                why = why or named_deps_problem(prov, sha, named)
            elif deps is not None:  # one dependency set per campaign (#148)
                why = deps_problem(deps, state.get("deps", deps))
                if why:
                    why = f"dependencies {why} (state.json deps)"
            if not why:  # every seed of the job (#604)
                want = declared_seeds(flags[label], text) if "##RUN##" in text else None
                if want is None:
                    print(f"{label}: warning: run {rid} declares no seeds or has no per-seed "
                          "rows: not checked for missing seeds", file=sys.stderr)  # fmt: skip
                elif why := seeds_problem(want, text):
                    partial.add(label)
            if why:
                rejected.append((label, rid, why))
                continue
            if deps is not None and "deps" not in state:  # the first accepted run's
                state["deps"] = deps
                save_state(work, state)
            bodies.append((label, rid, text))
        name = out_name(plan, cell, arm)
        if len(bodies) < len(labels):
            print(f"SKIP {name}: {len(bodies)} of {len(labels)} run(s) ready", file=sys.stderr)
            if os.path.exists(os.path.join(a.out, name)) and (
                partial & set(labels)
                or (
                    plan.get("dependencies")
                    and any(r[0] in labels and r[0] not in lost for r in rejected)
                )
            ):
                old = os.path.join(a.out, name)  # verdicts must not read it
                os.replace(old, old + ".rejected")
                print(f"  {old} is an earlier collect's, and a run of its cell is rejected now: "
                      f"renamed {name}.rejected", file=sys.stderr)  # fmt: skip
            elif os.path.exists(os.path.join(a.out, name)):
                print(f"  {os.path.join(a.out, name)} is an earlier collect's, not checked now; "
                      "verdicts still reads it", file=sys.stderr)  # fmt: skip
            skipped += 1
            continue
        runs = " / ".join(f"{rid} ({label})" for label, rid, _ in bodies)
        with open(os.path.join(a.out, name), "w") as f:
            f.write(
                f"# {plan['generation']} campaign {name[:-4]}: {len(bodies)} run(s): {runs}; "
                f"ref {plan['ref']}; source_sha {sha}\n"
            )
            for _l, _r, text in bodies:
                f.write(text if text.endswith("\n") else text + "\n")
        written += 1
        accepted += [(rid, text, True) for _l, rid, text in bodies]
    print(f"wrote {written} file(s), skipped {skipped}", file=sys.stderr)
    if rejected:
        print(
            "re-dispatch (each run must succeed with every seed, on its arm's source_sha and "
            "image and the campaign's dependency commits):",
            file=sys.stderr,
        )
        for label, rid, why in rejected:
            print(f"  {label}\trun {rid}\t{why}", file=sys.stderr)
        if partial:
            print(
                "  (a run that stops at its time limit does so again: cut its cell into smaller "
                "seed blocks, fewer runs in each of more blocks)",
                file=sys.stderr,
            )
        if any(why.startswith("dependencies ") for _l, _r, why in rejected):
            print(
                "  (a re-dispatch builds the caller's dependencies as they are at "
                f"{campaign_ref(plan, state)}: if they moved, start a new generation"
                + (
                    ")"
                    if plan.get("dependencies")
                    else f", or set deps in {work}/state.json "
                    "to the commits the caller names now and collect --redispatch)"
                ),
                file=sys.stderr,
            )
        if a.redispatch:
            drop_runs(work, {(label, rid): "lost" if label in lost else "rejected"
                             for label, rid, _why in rejected})  # fmt: skip
            print(
                f"dropped {len(rejected)} label(s) from {work}/runs.tsv; run dispatch again",
                file=sys.stderr,
            )
        else:
            print(
                "  (collect --redispatch drops them from runs.tsv, so dispatch sends them again)",
                file=sys.stderr,
            )
    if repo and accepted:  # last: optional, and slow without GitHub. Not --from: anyone's runs
        campaign_module().record_samples(None, accepted, repo)
    if rejected:
        sys.exit(1)


def cmd_verdicts(plan, a):
    parser = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bench_parse.py")
    control = getattr(a, "control", None) or plan["control"]
    if control not in plan["arms"]:
        sys.exit(f"--control {control}: the plan's arms are {', '.join(plan['arms'])}")
    if control != plan["control"]:
        if control == a.arm:
            sys.exit(f"--arm {a.arm} is the control: no pair to read")
        print(f"# control {control} (the plan's is {plan['control']})")
    pairs = sorted(
        {
            (cell, arm)
            for _l, cell, arm, *_ in jobs(plan)
            if arm != control and (not a.arm or arm == a.arm)
        },
        key=lambda p: (p[1], list(plan["cells"]).index(p[0])),
    )
    tags = rolling_tags(plan)
    if tags:  # the verdict lines name the digest the campaign ran
        work = work_dir(plan, a)
        got = roll(plan, load_state(work), "recorded", work)
        for tag in tags:
            print(f"# image {tag} = {got.get(tag, f'? (no digest in {work}/state.json)')}")
    for cell, arm in pairs:
        base = os.path.join(a.dir, out_name(plan, cell, control))
        test = os.path.join(a.dir, out_name(plan, cell, arm))
        if not (os.path.exists(base) and os.path.exists(test)):
            print(
                f"{arm}\t{cell}\t-\t(missing {os.path.basename(base)} or {os.path.basename(test)})"
            )
            continue
        for proto in cell_protocols(plan, cell, arm):
            out = subprocess.run(
                [sys.executable, parser, "--ab", "--proto", proto, base, test],
                capture_output=True, text=True, check=False,
            ).stdout  # fmt: skip
            line = next(
                (ln.strip() for ln in out.splitlines() if ln.strip().startswith("paired 95% CI")),
                None,
            )
            print(f"{arm}\t{cell}\t{proto}\t{line or '(no paired result; see bench_parse.py)'}")
    if plan.get("reference"):
        reference_verdicts(plan, a)
    cost_verdicts(plan, a)


def cost_verdicts(plan, a):
    """Each file's per-protocol cost on stderr, after every verdict (#91):
    descriptive and noisy, so never on stdout (AntHocNet's bytes)."""
    pairs = sorted(
        {(cell, arm) for _l, cell, arm, *_ in jobs(plan) if not a.arm or arm == a.arm},
        key=lambda p: (list(plan["arms"]).index(p[1]), list(plan["cells"]).index(p[0])),
    )
    texts = []
    for cell, arm in pairs:
        path = os.path.join(a.dir, out_name(plan, cell, arm))
        if os.path.exists(path):
            with open(path) as f:
                texts.append(([arm, cell], f.read(), cell_protocols(plan, cell, arm)))
    sys.stdout.flush()
    for line in cost.verdict_cost_lines(["arm", "cell", "protocol"], texts):
        print(line, file=sys.stderr)


def reference_verdicts(plan, a):
    """Each protocol minus each reference, paired by seed within a cell (#152)."""
    refs = plan["reference"]
    pairs = sorted(
        {(cell, arm) for _l, cell, arm, *_ in jobs(plan) if not a.arm or arm == a.arm},
        key=lambda p: (list(plan["arms"]).index(p[1]), list(plan["cells"]).index(p[0])),
    )
    for cell, arm in pairs:
        path = os.path.join(a.dir, out_name(plan, cell, arm))
        if not os.path.exists(path):
            print(f"{arm}\t{cell}\t-\t(missing {os.path.basename(path)})")
            continue
        with open(path) as f:
            try:  # strict (#58): no verdict from a cell with a malformed ##RUN## field
                runs = bench_parse.parse_runs(f.read(), bench_parse.Reader(where=path))
            except bench_parse.Malformed as e:
                sys.exit(f"verdicts: {e}")
        protos = cell_protocols(plan, cell, arm)
        for ref in refs:
            for proto in (p for p in protos if p not in refs):
                ps = bench_parse.paired_stats(runs.get(ref, {}), runs.get(proto, {}))
                line = bench_parse.fmt_paired(ps) if ps else "(no paired ##RUN## rows)"
                print(f"{arm}\t{cell}\t{proto} - {ref}\t{line}")


COMMANDS = {
    "validate": cmd_validate,
    "plan": cmd_plan,
    "dispatch": cmd_dispatch,
    "recover": cmd_recover,
    "status": cmd_status,
    "collect": cmd_collect,
    "verdicts": cmd_verdicts,
}


def main(argv=None):
    p = argparse.ArgumentParser(prog="ns3-campaign", description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in COMMANDS:
        s = sub.add_parser(name)
        s.add_argument("plan")
        s.add_argument("--arm", help="only this arm's jobs")
        # NST-003 (#488): wherever campaign.py's parser takes it, so one
        # command line serves both kinds of plan; `plan` reaches no GitHub
        # API here and accepts it without effect.
        if name in ("validate", "plan", "dispatch", "recover", "status", "collect"):
            add_dispatcher(s)
        if name in ("validate", "dispatch", "recover", "status", "collect"):
            s.add_argument("--work", help="state directory (default .campaign/<generation>)")
            s.add_argument(
                "--repo",
                help="owner/name whose caller workflow runs the cells (default: plan's repo)",
            )
            s.add_argument(
                "--workflow",
                help="that caller workflow (default: plan's workflow, else benchmark-cell.yml)",
            )
        if name == "validate":
            s.add_argument(
                "--cells",
                metavar="DIR",
                help="check the plan's stored cells in DIR instead of the caller (#454)",
            )
            s.add_argument(
                "--require-dependencies",
                action="store_true",
                help="refuse a plan that names no `dependencies`",
            )
        if name in ("plan", "verdicts"):
            s.add_argument(
                "--work",
                help="state directory, for a rolling image's recorded digest "
                "(default .campaign/<generation>)",
            )
        if name == "plan":
            s.add_argument(
                "--offline",
                action="store_true",
                default=os.environ.get("NS3_TOOL_OFFLINE") == "1",
                help="do not read an image's ns-3 release from its registry (prints ?)",
            )
        if name == "status":
            s.add_argument(
                "--brief", action="store_true", help="only the labels not yet successful"
            )
        if name in ("plan", "dispatch"):
            s.add_argument(
                "--step-limit-margin",
                type=float,
                metavar="M",
                help="flag a job above M of the 340-min step limit (default: the plan's "
                "step_limit_margin, else 0.7; #460)",
            )
        if name == "dispatch":
            s.add_argument(
                "--yes-over-limit",
                action="store_true",
                help="dispatch even when a job is over the step-limit margin",
            )
            cost.add_budget_args(s)
            s.add_argument("--cap", type=int)
            s.add_argument(
                "--dry-run",
                action="store_true",
                help="print each job's key and whether it would be reused or run; dispatch nothing",
            )
            s.add_argument(
                "--no-reuse",
                dest="reuse",
                action="store_false",
                help="dispatch every job, even one an earlier run with its key covers",
            )
            s.add_argument(
                "--wait", action="store_true", help="sleep at the cap instead of exiting"
            )
        if name == "collect":
            s.add_argument(
                "--out", required=True, help="where the <cell>-<generation>[-<arm>].txt files go"
            )
            s.add_argument(
                "--from", dest="src", help="DIR/<label>/results.txt instead of downloading"
            )
            s.add_argument(
                "--redispatch", action="store_true", help="drop rejected labels from runs.tsv"
            )
        if name == "verdicts":
            s.add_argument("--dir", required=True, help="the directory collect wrote")
            s.add_argument(
                "--control",
                metavar="ARM",
                help="pair every other arm against ARM (default: the plan's control; #371)",
            )
    a = p.parse_args(argv)
    set_dispatcher(getattr(a, "dispatcher", None))
    COMMANDS[a.cmd](load_plan(a.plan), a)


def set_dispatcher(name):
    """Use `name` (gh or rest) for every GitHub call; None keeps the current one."""
    global DISPATCHER
    if name is None:
        return
    if name not in DISPATCHERS:
        sys.exit(f"--dispatcher / NS3_CAMPAIGN_DISPATCHER: {name!r} is not one of {DISPATCHERS}")
    DISPATCHER = name


if __name__ == "__main__":
    main()
