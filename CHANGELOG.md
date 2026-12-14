## v1.3.0 (2026-12-14)

### Feat

- **checks**: check-refs checks rcapa ids, omnet-nnn included (#506)
- **cost**: price each job from the samples of its own configuration (#508)
- **routing-bench**: let an arm book a packet's terminal fate with a reason (#507)
- **routing-bench**: terminal-fate partition on ##DROPID## for every udp arm (#490)
- **campaign**: recover a change-test plan's state from github (#498)
- **scenarios**: the wsn convergecast family, on a battery (#484)
- **routing-bench**: --energySource, an ns-3 battery the arms read (#482)
- **routing-bench**: ##ROUTE## for arms with their own header after UDP (#479)
- **routing-bench**: per-seed hopsMean, hopsN and hopsDup on ##DROPID## (#477)
- **routing-bench**: --blackhole and --grayhole packet-dropping attackers for every arm (#465)
- **campaign**: flag a seed block over the cell step limit before dispatch (#462)
- **campaign**: recover a campaign's state from github (#461)
- **campaign**: a plan may pin its ns3-dev base by digest (#458)
- **campaigns**: ns3-campaign build --inline sends an uncommitted plan (#456)
- **campaigns**: campaign-image.yml takes a plan's text as plan_toml (#449)
- **campaigns**: the global suite's first run, ara v0.5.0 against aodv (#443)
- **campaign**: a --dispatcher seam (gh | rest) for sessions without gh api (#436)

### Fix

- **routing-bench**: the aodv arm vetoes every no-route icmp error (ns3-008) (#511)
- **routing-bench**: warn that --cbrBps does nothing under --transport=tcp (#486)
- **stats**: the wilcoxon p no longer follows the platform libm (nst-001) (#447)

### Refactor

- **stats**: erfc drops its x == 0 branch (#455)

## v1.2.0 (2026-11-29)

### Feat

- **scenarios**: the disaster family (the scene's fixtures and its generator) (#429)
- **scenarios**: the static wi-fi mesh family (802.11a, --standard/--rateManager) (#428)
- **scenarios**: the legacy-default cells (dense-small, heavy-load) (#427)
- **routing-bench**: --failures scripts node and link failures, identical for every arm (#361)
- **ns3**: ns3/patches/ convention, runner and ns3-001's patch (#389)
- **packaging**: check the agnostic / ns-3 boundary inside ns3_tool (#387)
- **campaign**: dispatch every cell of a change plan at a frozen tag (#368)
- **scenarios**: a network-family catalogue with manet, fanet and vanet (#365)
- **campaign**: verdicts print per-arm cost from ##PERF## as descriptive numbers (#347)
- **campaign**: runner-minute estimate from ##PERF## samples and a dispatch budget guard (#343)

### Fix

- **checks**: match a published-path exemption by whole path (#399)
- **packaging**: drop the boundary check's path arguments (#390)
- **ns3**: patch ns-3's aodv route lifetime overflow (NS3-005) (#386)
- **routing-bench**: protocol-agnostic help and scaffold, diagnose warns on a flooding arm (#356)

## v1.1.4 (2026-11-24)

A seed now draws the same scenario on every ns-3 release: ns-3.49's ad-hoc
MAC takes two more RNG streams per device, which shifted the placement,
mobility and routing streams; the harness now reserves ns-3.48's device
streams and gives the MAC's own a separate sub-block, so output on ns-3.48 is
byte-identical to v1.1.3 and ns-3.49 draws ns-3.48's fields
(swarm-routing/AntHocNet#1222). A run whose simulated time stops advancing (a
zero-time event storm like NS3-001, [`docs/ns3-bugs.md`](docs/ns3-bugs.md))
now stops after `--livelockEvents` events at one instant (default 1000000; 0
disables) with one line on stderr and exit 70, instead of running until the
job times out; a run it does not stop is byte-identical. Change-test plans may
name their image by tag with `rolling_image: true`: the campaign's first
dispatch resolves it to a digest and every later command keeps that digest.
`stock arms deliver` is now a required check (#329). Additive only: the
marker contract stays v1.

### Feat

- **routing-bench**: fail a run fast when simulated time stops advancing (#334)
- **campaign**: rolling image tag for change-test plans (#330)

### Fix

- **routing-bench**: draw the scenario independently of the device stream count (#331)

## v1.1.3 (2026-11-24)

The `aodv` arm runs on ns-3.49 again: it installs stock AODV behind a guard
that applies the proposed upstream fix's ICMP rules
([nsnam/ns-3-dev!3101](https://gitlab.com/nsnam/ns-3-dev/-/merge_requests/3101); NS3-001,
[`docs/ns3-bugs.md`](docs/ns3-bugs.md)), so a partitioned run no longer
livelocks, and output on ns-3.48 is byte-identical to v1.1.2. The Python
distribution is renamed: from this release it is **`swarm-sim-tools`** on PyPI
(`ns3-tools` holds v1.1.0 to v1.1.2; `sim-tools` is taken), with the same
`ns3_tool` package and console scripts. Uninstall `ns3-tools` before installing
it (README "Moving from `ns3-tools`"). The wheel and sdist release assets are
`swarm_sim_tools-1.1.3-*` (#324).

### Feat

- **routing-bench**: guard the aodv arm against the ns-3.49 icmp livelock (ns3-001) (#322)

### Fix

- **coverage**: leave the lines after a forked worker's gcov dump out of the report (#232)

## v1.1.2 (2026-11-15)

### Fix

- **routing-bench**: send flow keys from arm workers by value, so ##COMMON## spans isolated arms (#219)

## v1.1.1 (2026-11-15)

### Fix

- **routing-bench**: fork every isolation-test run from one process state, so its rows compare arms, not the test's heap (#212)

## v1.1.0 (2026-11-15)

### Feat

- **release**: publish ns3-tools to pypi by trusted publishing; the distribution is ns3-tools (#197)

### Fix

- **routing-bench**: write the forked workers' coverage: a strong __gcov_dump in coverage builds (#205)
- **routing-bench**: run each arm in its own process, so a row does not follow earlier arms' heap (#202)
- **release**: publish the dry run to testpypi from the dry-run environment (#200)
- **security**: run the sweep harness without a shell; pyyaml from wheels only (#194)

## v1.0.0 (2026-11-13)

The stability release: no new features or fixes, a promise. The `ns3-tool` CLI
and marker contract v1 ([`docs/markers.md`](docs/markers.md)) are frozen: from
here commands, options and fields are only appended, and a breaking change to
either is a major release. Marker contract v2 ships as 2.0.0. See
[`docs/roadmap.md`](docs/roadmap.md) and
[#181](https://github.com/swarm-routing/ns3-tools/pull/181).

## v0.2.0 (2026-11-13)

### Feat

- **campaign**: collect checks each cell's dependency commits against one set per campaign (#168)
- **campaign**: change plans pass the cell key and reuse a cell already run (#166)
- **campaign**: change-plan reference protocol, so an anchor pairs protocols within a cell (#158)
- **bench-parse**: --vs pairs two protocols of one cell seed by seed (#154)
- **cli**: ns3-tool with compare, sweep, diagnose and scaffold (#151)
- **campaign**: reuse a cell that already ran, found by a key over every pinned input (#149)
- **campaign**: plan shows each arm's ns-3 release, image and commit, and flags confounded controls (#147)
- **routing-bench**: a ##PERF## cost line per arm and seed (#97)

### Fix

- **campaign**: a malformed registry answer is a warning and ?, never a crash (#172)
- audit follow-ups (make lint and check, stale status texts, two references) (#167)
- **bench-parse**: --vs checks each '# stddev' line against its own seed block (#160)
- **readers**: reject malformed marker fields by default, --lenient to skip them (#146)
- **scenario-check**: hold each seed block's oracle refusals against its own drop row (#123)

## v0.1.0 (2026-11-11)

### Feat

- **campaign**: change-test plans in ns3-campaign, a port of AntHocNet's campaign.py (#82)
- **bench**: port scenario_check with an --anchors input and arm roles as arguments (#75)
- **campaign**: multi-protocol campaign driver on campaign images (#70)
- move the routing-bench harness and the result readers from AntHocNet (#13)

### Fix

- **campaign**: record the dispatch and container commands in the manifest (#78)
- **python**: readers fail or read n/a when two cells share no seeds; ship the licence texts (#72)
- **campaign**: find the base's immutable tag by digest, not by its revision label (#76)
