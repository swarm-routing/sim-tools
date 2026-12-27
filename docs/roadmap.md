# Roadmap

The plan in one page. The live plan is this page plus the `release:` labels
below; issue state is always truer than a checked-in diagram. The ladder was
adopted by the maintainer on 2026-11-11 ("adopt the release ladder and replace
the phase-targets rule") and follows
[AntHocNet's roadmap](https://github.com/swarm-routing/AntHocNet/blob/main/docs/roadmap.md).
It was re-scoped by the maintainer on **2026-11-13** ("ns3-tools now, core
later"): *"ns3-tools v1.0.0 now: freeze today's CLI and marker contract v1,
the one AntHocNet and benchmarks already use; contract v2 becomes 2.0.0."*
AntHocNet already runs on this package (pinned in its `ns3-tools.lock`), so the
contract it uses is released as version 1 and shown as ready; what follows is
increments and later releases. This **supersedes the 2026-11-11 ladder**
(v0.3.0 contract v2 → v0.4.0 families and metrics → v1.0.0 contract v2 frozen
and the guide walked through): its v0.4.0 scope is now v1.1.0, its contract v2
is now v2.0.0, and v0.3.0 and v0.4.0 will not be released.
It was re-planned by the maintainer on **2026-11-15**: v1.1.0 ships what is
merged on `main` since v1.0.0 (each arm in its own process,
[#198](https://github.com/swarm-routing/ns3-tools/issues/198); `ns3-tools`
on PyPI by trusted publishing,
[#196](https://github.com/swarm-routing/ns3-tools/issues/196); and the other
merged fixes), and the families-and-metrics scope that carried
`release:v1.1.0` moves, unchanged, to **v1.2.0**.
It was re-planned by the maintainer on **2026-12-08** ("Re-plan: v1.3.0 =
WSN", recorded on swarm-routing/.github#1197), amending the plan of
2026-11-27 on [#413](https://github.com/swarm-routing/sim-tools/issues/413):
**v1.3.0** ships the WSN convergecast family and the energy source merged on
`main` since v1.2.0, and the satellite family that was v1.3.0 moves, unchanged,
to **v1.4.0** ([#492](https://github.com/swarm-routing/sim-tools/issues/492)).
The cross-repo release train (which repository releases in which wave) is in the
[org ROADMAP](https://github.com/swarm-routing/.github/blob/main/ROADMAP.md).

## How this plan is tracked

Each issue a release gates carries that release's **`release:` label**, so every
column of this plan is a live query rather than a diagram that drifts:

| Release | Board |
|---|---|
| v0.1.0 | [`release:v0.1.0`](https://github.com/swarm-routing/ns3-tools/issues?q=is%3Aopen+label%3A%22release%3Av0.1.0%22) |
| v0.2.0 | [`release:v0.2.0`](https://github.com/swarm-routing/ns3-tools/issues?q=is%3Aopen+label%3A%22release%3Av0.2.0%22) |
| v1.0.0 | [`release:v1.0.0`](https://github.com/swarm-routing/ns3-tools/issues?q=is%3Aopen+label%3A%22release%3Av1.0.0%22) |
| v1.1.0 | [`release:v1.1.0`](https://github.com/swarm-routing/ns3-tools/issues?q=is%3Aopen+label%3A%22release%3Av1.1.0%22) |
| v1.2.0 | [`release:v1.2.0`](https://github.com/swarm-routing/ns3-tools/issues?q=is%3Aopen+label%3A%22release%3Av1.2.0%22) |
| v1.3.0 | [`release:v1.3.0`](https://github.com/swarm-routing/sim-tools/issues?q=is%3Aopen+label%3A%22release%3Av1.3.0%22) |
| v1.4.0 | [`release:v1.4.0`](https://github.com/swarm-routing/sim-tools/issues?q=is%3Aopen+label%3A%22release%3Av1.4.0%22) |
| v2.0.0 | [`release:v2.0.0`](https://github.com/swarm-routing/ns3-tools/issues?q=is%3Aopen+label%3A%22release%3Av2.0.0%22) |
| all epics | [`epic`](https://github.com/swarm-routing/ns3-tools/issues?q=is%3Aopen+label%3Aepic) |

Only issues the ladder actually gates are labelled, one release label per issue.
The rest is unscheduled work that lands whenever it lands. Majors are reserved
for breaking changes; **1.0.0 is a stability promise**: from v1.0.0 the
`ns3-tool` CLI and marker contract v1 are frozen, which means (golden rule 11)
marker fields and CLI commands and options are only appended; removing one or
changing its meaning is a major release (the next one is v2.0.0, marker
contract v2). Additive work is a minor or a patch. The `release:v1.1.0`,
`release:v1.2.0`, `release:v1.3.0` and `release:v2.0.0` labels come from
`swarm-routing/.github`'s `labels.json` (swarm-routing/.github#211,
swarm-routing/.github#477) and reach this repository with its `sync-labels`
run; so does `release:v1.4.0`, which the satellite issues (#5, #25, #415) carry.

## Release ladder

```mermaid
flowchart LR
    V01["<b>v0.1.0</b><br/>harness<br/>packaged<br/>shipped 2026-11-11"]
    V02["<b>v0.2.0</b><br/>campaigns<br/>and CLI<br/>shipped 2026-11-13"]
    V10["<b>v1.0.0</b><br/>stable<br/>contract v1<br/>shipped 2026-11-13"]
    V11["<b>v1.1.0</b><br/>arm isolation<br/>and PyPI<br/>shipped 2026-11-15"]
    V111["<b>v1.1.1</b><br/>isolation<br/>test fix<br/>shipped 2026-11-15"]
    V112["<b>v1.1.2</b><br/>COMMON across<br/>isolated arms<br/>shipped 2026-11-15"]
    V113["<b>v1.1.3</b><br/>AODV guard<br/>on ns-3.49<br/>shipped 2026-11-24"]
    V114["<b>v1.1.4</b><br/>same field<br/>on ns-3.49<br/>shipped 2026-11-24"]
    V12["<b>v1.2.0</b><br/>families<br/>and metrics<br/>shipped 2026-11-29"]
    V13["<b>v1.3.0</b><br/>WSN convergecast<br/>and energy source<br/>shipped 2026-12-14"]
    V14["<b>v1.4.0</b><br/>satellite<br/>family"]
    V20["<b>v2.0.0</b><br/>marker<br/>contract v2"]

    V01 --> V02 --> V10 --> V11 --> V111 --> V112 --> V113 --> V114 --> V12 --> V13 --> V14 --> V20

    style V01 fill:#e2f0ed,stroke:#0f7f70,stroke-width:2px
    style V02 fill:#e2f0ed,stroke:#0f7f70,stroke-width:2px
    style V10 fill:#e2f0ed,stroke:#0f7f70,stroke-width:2px
    style V11 fill:#e2f0ed,stroke:#0f7f70,stroke-width:2px
    style V111 fill:#e2f0ed,stroke:#0f7f70,stroke-width:2px
    style V112 fill:#e2f0ed,stroke:#0f7f70,stroke-width:2px
    style V113 fill:#e2f0ed,stroke:#0f7f70,stroke-width:2px
    style V114 fill:#e2f0ed,stroke:#0f7f70,stroke-width:2px
    style V12 fill:#e2f0ed,stroke:#0f7f70,stroke-width:2px
    style V13 fill:#e2f0ed,stroke:#0f7f70,stroke-width:2px
    style V14 fill:#fff8e6,stroke:#c48f00,stroke-dasharray:4 3
    style V20 fill:#fff8e6,stroke:#c48f00,stroke-dasharray:4 3
```

Shipped releases are filled teal. **v0.1.0 shipped on 2026-11-11**
([release](https://github.com/swarm-routing/ns3-tools/releases/tag/v0.1.0),
Zenodo version DOI
[10.5281/zenodo.24136069](https://doi.org/10.5281/zenodo.24136069)), and
**v0.2.0 on 2026-11-13**
([release](https://github.com/swarm-routing/ns3-tools/releases/tag/v0.2.0),
Zenodo version DOI
[10.5281/zenodo.24189270](https://doi.org/10.5281/zenodo.24189270); from
v0.2.0 a release also publishes the image `ghcr.io/swarm-routing/ns3-tools`,
with rolling `latest` tags), and **v1.0.0 on 2026-11-13**
([release](https://github.com/swarm-routing/ns3-tools/releases/tag/v1.0.0),
Zenodo version DOI
[10.5281/zenodo.24202229](https://doi.org/10.5281/zenodo.24202229)): it adds
no feature, it declares today's CLI and contract v1 stable, and **v1.1.0 on
2026-11-15** ([release](https://github.com/swarm-routing/ns3-tools/releases/tag/v1.1.0);
its Zenodo version DOI is in [Shipped releases](#shipped-releases), read from
Zenodo; from v1.1.0 the release also publishes `ns3-tools` to
[PyPI](https://pypi.org/project/ns3-tools/)); the patches v1.1.1, v1.1.2,
v1.1.3 and v1.1.4 followed, then v1.2.0 on 2026-11-29 and v1.3.0 on 2026-12-14
(dates and DOIs in [Shipped releases](#shipped-releases)).
Dashed amber releases are not shipped yet; v1.4.0 (the satellite family,
additive, its scope merged on `main`) is next, and v2.0.0 is the next breaking
change.

## What blocks what

Solid arrows are hard dependencies; dashed are "informs". Nodes outside this
repository name their repository.

```mermaid
flowchart TB
    V01["<b>v0.1.0</b> harness packaged<br/>shipped"]
    T81["<b>issue 81</b> change-test plans<br/>(ns3-campaign)<br/>done"]
    T29["<b>issue 29</b> AntHocNet switch-over<br/>done"]
    V10["<b>v1.0.0</b> CLI + contract v1 frozen<br/>(issue 137)"]
    T79["<b>issue 79</b> marker contract v2"]
    TOOLS["<b>issue 39</b> ns3-tool CLI<br/>done"]
    FAM["<b>issue 55</b> family catalogue<br/>+ metrics<br/>done"]
    DOC["<b>issue 4</b> bring your own protocol<br/>done"]

    AHN["AntHocNet v2.7.0"]
    SC["ns3-swarm-core<br/>v0.2.0"]
    PROT["ARA, BeeAdHoc<br/>v0.2.0 (gated)"]
    BEN["benchmarks issue 33<br/>schema in step"]
    LEAD["benchmarks release runs<br/>+ global suite"]
    SITE["site leaderboard"]

    V01 --> T29 --> AHN
    V01 --> T81
    T81 --> PROT
    SC -.-> PROT
    AHN --> V10
    TOOLS --> V10
    T81 --> V10
    V10 --> V11["v1.1.0<br/>(merged scope)"]
    V11 --> FAM --> V12["v1.2.0"]
    V11 --> DOC --> V12
    V12 --> WSN["<b>issues 478, 453</b> WSN convergecast<br/>+ energy source<br/>done"] --> V13["v1.3.0"]
    V13 --> SAT["<b>issues 5, 25, 415</b><br/>satellite family<br/>done"] --> V14["v1.4.0"]
    AHS["AntHocNet satellite<br/>harnesses and cells"] --> SAT
    V10 --> T79
    BEN -.->|"in step"| T79
    T79 --> LEAD --> SITE
    T79 --> V20["v2.0.0"]

    style V01 fill:#e2f0ed,stroke:#0f7f70,stroke-width:2px
    style T29 fill:#e2f0ed,stroke:#0f7f70
    style T81 fill:#e2f0ed,stroke:#0f7f70
    style TOOLS fill:#e2f0ed,stroke:#0f7f70
    style SC fill:#e2f0ed,stroke:#0f7f70
    style AHN fill:#e2f0ed,stroke:#0f7f70
    style V10 fill:#e2f0ed,stroke:#0f7f70,stroke-width:2px
    style FAM fill:#e2f0ed,stroke:#0f7f70
    style DOC fill:#e2f0ed,stroke:#0f7f70
    style WSN fill:#e2f0ed,stroke:#0f7f70
    style SAT fill:#e2f0ed,stroke:#0f7f70
    style V11 fill:#e2f0ed,stroke:#0f7f70,stroke-width:2px
    style V12 fill:#e2f0ed,stroke:#0f7f70,stroke-width:2px
    style V13 fill:#e2f0ed,stroke:#0f7f70,stroke-width:2px
    style AHS fill:#e2f0ed,stroke:#0f7f70
```

Cross-repo reading: every protocol pipeline needs v0.2.0 (it runs a paired
campaign end to end), so v0.2.0 gates the first gated protocol releases (ARA
and BeeAdHoc v0.2.0). v1.0.0 needs nothing new: AntHocNet already consumes the
harness and the readers at contract v1, so the release states what is in use.
v1.3.0 waited on nothing outside this repository (re-plan of 2026-12-08). v1.4.0, the satellite family, waited on
AntHocNet's satellite harnesses and cells (swarm-routing/AntHocNet#1039), which
is why it no longer holds the WSN work back; that issue closed as completed on
2026-11-15, so nothing outside this repository blocks v1.4.0.
v2.0.0 moves with
[benchmarks#33](https://github.com/swarm-routing/benchmarks/issues/33) and
feeds the benchmarks release runs and the site leaderboard; until it ships,
those read contract v1.

## What each release must show to ship

| Release | Exit criteria |
|---|---|
| **v0.1.0** (shipped 2026-11-11) | **The harness packaged.** [#26](https://github.com/swarm-routing/ns3-tools/issues/26): the `routing-bench` tarball and the `ns3-tool` wheel and sdist are published by a release run, with checksums, SBOM and attestations. Gated by the tag-push fix [#105](https://github.com/swarm-routing/ns3-tools/issues/105). Unblocked [#29](https://github.com/swarm-routing/ns3-tools/issues/29) (done) and AntHocNet v2.7.0. |
| **v0.2.0** (shipped 2026-11-13) | **Campaigns and CLI.** A protocol pipeline runs a paired campaign end to end. Scope, done: [#81](https://github.com/swarm-routing/ns3-tools/issues/81) (P1, change-test plans for any repository), [#39](https://github.com/swarm-routing/ns3-tools/issues/39) (the `ns3-tool` CLI), [#89](https://github.com/swarm-routing/ns3-tools/issues/89) (plan shows each arm's ns-3 version, image and commit), [#58](https://github.com/swarm-routing/ns3-tools/issues/58) (strict readers by default for verdicts), [#94](https://github.com/swarm-routing/ns3-tools/issues/94) (result cache keyed by every pinned input), [#152](https://github.com/swarm-routing/ns3-tools/issues/152) (a change-plan `reference:` protocol, so an anchor's verdict pairs two protocols within a cell; ARA's v0.2.0 anchor needs it), [#148](https://github.com/swarm-routing/ns3-tools/issues/148) (`collect` checks each cell's `##PROV## modules=` against one dependency set per campaign, replacing the protocol repositories' manual `grep`). |
| **v1.0.0** (shipped 2026-11-13) | **Stable contract v1.** The `ns3-tool` CLI (`compare`, `sweep`, `diagnose`, `scaffold`, and the console scripts it keeps as aliases) and marker contract v1 as [`markers.md`](markers.md) documents it, the contract AntHocNet and `benchmarks` already use, are frozen: from here fields, commands and options are only appended, and a removal or a change of meaning is a major (golden rule 11; [`markers.md`](markers.md) "Stability"). Scope: [#137](https://github.com/swarm-routing/ns3-tools/issues/137) (the freeze and its policy written down in `markers.md` and the CLI's help; released through the reusable release workflow's `increment` input, swarm-routing/.github#211, with `.cz.toml`'s `major_version_zero` off). |
| **v1.1.0** (shipped 2026-11-15) | **Arm isolation and PyPI**, additive (re-plan of 2026-11-15: what is merged on `main` since v1.0.0). Exit criteria, met on `main`: a `routing-compare` row no longer depends on which arms ran before it in the same process: `--isolateArms` (default on) runs each arm in its own worker process forked from one zygote ([#202](https://github.com/swarm-routing/ns3-tools/pull/202), fixing [#198](https://github.com/swarm-routing/ns3-tools/issues/198); contract v1 unchanged, `##PERF##`'s peak RSS now per arm, [`markers.md`](markers.md)); the release publishes the `ns3-tools` distribution to PyPI by trusted publishing, and its dry run to TestPyPI from the `dry-run` environment ([#197](https://github.com/swarm-routing/ns3-tools/pull/197), [#200](https://github.com/swarm-routing/ns3-tools/pull/200); published 1.1.0 to PyPI; [#196](https://github.com/swarm-routing/ns3-tools/issues/196) closes once AntHocNet's lock reads the renamed wheel too, swarm-routing/AntHocNet#1063); the sweep harness runs without a shell and PyYAML installs from wheels only ([#194](https://github.com/swarm-routing/ns3-tools/pull/194)); the CHANGELOG says what 1.0.0 means ([#185](https://github.com/swarm-routing/ns3-tools/pull/185)). No issue carries `release:v1.1.0`: its scope is these merged PRs. |
| **v1.1.1** (shipped 2026-11-15) | **Arm-isolation test fix**, a patch (maintainer decision 2026-11-15, on [#211](https://github.com/swarm-routing/ns3-tools/issues/211)). Exit criteria: `ArmIsolationTest` forks every run it compares from one process state, so it passes under the test runner invoked directly and with another arm module (`adaptive`) installed, not only under `test.py` ([#212](https://github.com/swarm-routing/ns3-tools/pull/212), merged; the harness itself is unchanged); After the release (not a gate: AntHocNet's lock reads the published release assets), AntHocNet's `ns3-tools.lock` moves to v1.1.1 instead of v1.1.0 (swarm-routing/AntHocNet#1063), and #211 closes once that PR's package and coverage jobs pass on it. No issue carries `release:v1.1.1`: its scope is that merged PR. |
| **v1.1.2** (shipped 2026-11-15) | **`##COMMON##` across isolated arms**, a patch (maintainer decision 2026-11-15, on [#218](https://github.com/swarm-routing/ns3-tools/issues/218)). Exit criterion, met on `main`: arm workers send their flow keys by value, so the cross-arm matched set no longer depends on each worker's `ns3::Address` type registration and `--isolateArms=1` prints the same `##COMMON##` rows as `--isolateArms=0`, `hwmp` included ([#219](https://github.com/swarm-routing/ns3-tools/pull/219), merged). After the release (not a gate), swarm-routing/AntHocNet#1063 moves its lock to v1.1.2 and re-runs its static-mesh control pair; #218 closes when that pair shows only the accepted differences. No issue carries `release:v1.1.2`: its scope is that merged PR. |
| **v1.1.3** (shipped 2026-11-24) | **The `aodv` arm runs on ns-3.49**, a patch (maintainer decision 2026-11-23, on [#238](https://github.com/swarm-routing/sim-tools/issues/238)): NS3-001's harness guard, so AntHocNet can move its AODV-family arms off `ns3-dev:3.48` (swarm-routing/AntHocNet#843). Exit criteria, met on `main`: the `aodv` arm installs AODV behind the ICMP no-route guard ([nsnam/ns-3-dev!3101](https://gitlab.com/nsnam/ns-3-dev/-/merge_requests/3101)'s suppression rules, `IcmpErrorGuardHelper`, generic over any routing helper, so AntHocNet's `aomdv` can use it); the suite's partitioned-AODV case finishes on 3.49 and its !3101 case passes; `stock arms deliver` checks `aodv` on `latest`; 3.48 output byte-identical to v1.1.2 ([#322](https://github.com/swarm-routing/sim-tools/pull/322), merged). No issue carries `release:v1.1.3`: its scope is that merged PR.
| **v1.1.4** (shipped 2026-11-24) | **The same field on ns-3.49, and fail-fast on a livelock**, a patch (maintainer decision 2026-11-24: the scope carries `feat` commits, so the bump is dispatched with `increment: PATCH`; nothing in it changes the CLI or the marker contract v1). Exit criteria, met on `main`: a seed draws the same scenario on every ns-3 release: the running stream counter reserves ns-3.48's two device streams per ad-hoc node, and the MAC's own streams (3.49's IBSS beacons) move to the device sub-block, so 3.48 output stays byte-identical to v1.1.3 and 3.49 draws 3.48's fields (placement, mobility, Manhattan schedule, ARP jitter and arm routing streams; swarm-routing/AntHocNet#1222; [#331](https://github.com/swarm-routing/sim-tools/pull/331), merged); a change-test plan may name its image by tag with `rolling_image: true`, resolved to a digest on the campaign's first dispatch and recorded in `state.json`, so one campaign stays on one image while smoke plans follow `latest-optimized`; a digest-pinned plan's output is unchanged ([#330](https://github.com/swarm-routing/sim-tools/pull/330), merged); a run whose simulated time stops advancing (an NS3-001-like zero-time storm) stops after `--livelockEvents` events at one instant (default 1000000, 0 disables) with one stderr line and exit 70 instead of a job timeout, a run it does not stop byte-identical ([#334](https://github.com/swarm-routing/sim-tools/pull/334), merged); `stock arms deliver (aodv olsr dsdv hwmp on ns-latest)` is a required check, with `docs/development.md`'s CI map and local command to match ([#329](https://github.com/swarm-routing/sim-tools/pull/329), merged). No issue carries `release:v1.1.4`: its scope is those merged PRs. |
| **v1.2.0** (shipped 2026-11-29) | **Families and metrics**, additive (the 2026-11-11 ladder's v0.4.0; v1.1.0's scope until the re-plan of 2026-11-15, moved unchanged). The family catalogue and the survivorship-safe metrics every arm shares. Scope: [#55](https://github.com/swarm-routing/ns3-tools/issues/55) (family catalogue), [#22](https://github.com/swarm-routing/ns3-tools/issues/22) (jitter, delay CDF, delay at matched PDR), [#8](https://github.com/swarm-routing/ns3-tools/issues/8) (oracle exact only on wired topologies), ~~[#25](https://github.com/swarm-routing/ns3-tools/issues/25) (satellite validation anchors)~~ (v1.3.0 since 2026-11-27), ~~[#5](https://github.com/swarm-routing/ns3-tools/issues/5) (satellite harnesses on the arm registry)~~ (v1.3.0 since 2026-11-27), ~~[#40](https://github.com/swarm-routing/ns3-tools/issues/40) (probes as their own module, with a non-intrusion test)~~ (unscheduled since 2026-11-27), [#3](https://github.com/swarm-routing/ns3-tools/issues/3) (readers as an installable package with a versioned contract), [#128](https://github.com/swarm-routing/ns3-tools/issues/128) (scripted node and link failures, identical for every arm, on the harness's own path; [#150](https://github.com/swarm-routing/ns3-tools/issues/150), the same through swarm-core's lifecycle helper, left the scope on 2026-11-24), [#351](https://github.com/swarm-routing/sim-tools/issues/351) (protocol-agnostic wording, the drop book on a flooding arm; joined 2026-11-24). Also the additive items of the old v0.3.0 list, none of which changes a v1 field: [#96](https://github.com/swarm-routing/ns3-tools/issues/96) (perf, output byte-identical), [#95](https://github.com/swarm-routing/ns3-tools/issues/95) (runner-minute estimates and budget guard), [#91](https://github.com/swarm-routing/ns3-tools/issues/91) (the rest of per-arm cost: state footprint, verdicts; `##PERF##` is already a v1 line, see `markers.md` "Why this is not a version bump") and [#83](https://github.com/swarm-routing/ns3-tools/issues/83) (one plan schema for release and change-test plans, with today's plans still valid; if they cannot stay valid, it moves to v2.0.0; unscheduled since 2026-11-27). And **an outside user follows the guide ([#4](https://github.com/swarm-routing/ns3-tools/issues/4)) from zero to a gated comparison**, moved here from the old v1.0.0: the guide documents a stable interface rather than defining it, so it does not gate the freeze, and AntHocNet already runs its comparisons on v1. **Exit criteria** (written 2026-11-24, [#295](https://github.com/swarm-routing/sim-tools/issues/295)): (1) every issue labelled `release:v1.2.0` is closed as completed, or the maintainer has moved its label; (2) every new mechanism ships default-off, and with it off `routing-compare` output is byte-identical to v1.1.4 on the fixture cells for every stock arm (rules 5, 11); (3) contract v1 stays frozen: new values are only appended to an existing marker's fields, no new marker name appears (the vendored `benchmarks` validator rejects an unknown one, as for `##DROPID##` under v2.0.0), and no CLI option changes meaning; (4) `make check`, the module's `test.py` suites and `stock arms deliver` pass on `latest`. A criterion of a scoped issue that needs the `##HARNESS## version=` line (#79) is v2.0.0 work, not v1.2.0: today #3's "unknown contract version refused" and #91's v2 `##PERF##` reader and `schemas/markers/v2.json`. State of the scope on 2026-11-24 is in [v1.2.0 scope audit](#v120-scope-audit-2026-11-24). **Re-scoped on 2026-11-27** (maintainer decision on [#413](https://github.com/swarm-routing/sim-tools/issues/413), "do the recommendations"; target about 2026-12-04): #128 closed on this repository's work, its RT-3/RT-6 runs and the swarm-routing/ns3-swarm-core#43 pointer moved to [#363](https://github.com/swarm-routing/sim-tools/issues/363); #55 narrowed to manet, fanet, vanet, static-mesh, disaster and the legacy-default cells, its partition-merge and satellite families moved to [#415](https://github.com/swarm-routing/sim-tools/issues/415), its AntHocNet corpus check to [#416](https://github.com/swarm-routing/sim-tools/issues/416) and its org ROADMAP trigger to [#417](https://github.com/swarm-routing/sim-tools/issues/417); #5 and #25 moved to v1.3.0; #40 and #83 unscheduled. |
| **v1.3.0** (shipped 2026-12-14) | **WSN convergecast family and energy source**, additive (maintainer decision 2026-12-08, "Re-plan: v1.3.0 = WSN", recorded on swarm-routing/.github#1197; an amendment of the 2026-11-27 plan on [#413](https://github.com/swarm-routing/sim-tools/issues/413), whose v1.3.0 scope moved unchanged to v1.4.0; [#492](https://github.com/swarm-routing/sim-tools/issues/492)). What was merged on `main` since v1.2.0. Scope: [#478](https://github.com/swarm-routing/sim-tools/issues/478) (the WSN convergecast family: many-to-one, on a battery) and [#453](https://github.com/swarm-routing/sim-tools/issues/453) (an ns-3 `EnergySource` the arms read), delivered by [#482](https://github.com/swarm-routing/sim-tools/pull/482) (`--energySource`) and [#484](https://github.com/swarm-routing/sim-tools/pull/484) (`scenarios/wsn-convergecast/`); and [#486](https://github.com/swarm-routing/sim-tools/pull/486), the stderr warning that `--cbrBps`/`--offTime` set no rate under `--transport=tcp` ([#485](https://github.com/swarm-routing/sim-tools/issues/485), NST-002). **Exit criteria**: v1.2.0's (2) to (4), against v1.2.0's output. |
| **v1.4.0** | **Satellite family**, additive (maintainer decision 2026-11-27 on [#413](https://github.com/swarm-routing/sim-tools/issues/413), as v1.3.0; moved unchanged to v1.4.0 by the re-plan of 2026-12-08; Q1 2027, ahead of the JOSS window, swarm-routing/.github#979). The satellite harnesses on the arm registry and the families they run. Scope: [#5](https://github.com/swarm-routing/sim-tools/issues/5) (satellite harnesses `isl-grid` and `leo-walker` on the arm registry, their committed cells byte for byte), [#25](https://github.com/swarm-routing/sim-tools/issues/25) (satellite validation anchors S1 to S8 as a gate) and [#415](https://github.com/swarm-routing/sim-tools/issues/415) (partition-merge and the satellite families in `scenarios/`). [#40](https://github.com/swarm-routing/sim-tools/issues/40) (probes module) joins it once [#161](https://github.com/swarm-routing/sim-tools/issues/161) is decided. The AntHocNet harnesses and cells it waited on are ready (swarm-routing/AntHocNet#1039, closed 2026-11-15). **Exit criteria**: v1.2.0's (2) to (4), against v1.2.0's output; and every issue labelled `release:v1.4.0` closed as completed, or its label moved by the maintainer. |
| **v2.0.0** | **Marker contract v2**, breaking (the 2026-11-11 ladder's v0.3.0). Readers refuse unknown contracts; outputs are byte-identical apart from the new fields; `benchmarks`' schema moves in step ([benchmarks#33](https://github.com/swarm-routing/benchmarks/issues/33)); v1 readers' behaviour on v2 output and the migration are written down. Scope: [#79](https://github.com/swarm-routing/ns3-tools/issues/79) (routing-bench prints `##HARNESS##`, `##BENCH##`/`##DIAG##` itself, versioned), [#93](https://github.com/swarm-routing/ns3-tools/issues/93) (declarative `--stats`, scalars into the harness's `##DIAG##`), [#23](https://github.com/swarm-routing/ns3-tools/issues/23) (validate the drop-cause identity under TCP, then un-suppress `##DROPID##`: a marker name v1's validator does not know), [#352](https://github.com/swarm-routing/sim-tools/issues/352) (readers refuse an unknown contract version; from #3) and [#353](https://github.com/swarm-routing/sim-tools/issues/353) (the per-arm state footprint in `##DIAG##`, the v2 `##PERF##` reader and `schemas/markers/v2.json`; from #91), both moved from v1.2.0 on 2026-11-24. |

Issue state on 2026-12-27 (read from the tracker): v0.1.0's [#26](https://github.com/swarm-routing/ns3-tools/issues/26)
and [#105](https://github.com/swarm-routing/ns3-tools/issues/105) are closed as
completed, and so is [#29](https://github.com/swarm-routing/ns3-tools/issues/29)
(AntHocNet's switch-over: AntHocNet consumes the harness and readers from
here). Every issue of the v0.2.0 scope (#81, #39, #89, #58, #94, #152 and
[#148](https://github.com/swarm-routing/ns3-tools/issues/148)) is closed as
completed, and v0.2.0 shipped from them;
[#155](https://github.com/swarm-routing/ns3-tools/issues/155) (finishing #94 and
#89 across repositories, no `release:` label) is closed as completed too.
v1.0.0's [#137](https://github.com/swarm-routing/ns3-tools/issues/137) is
closed as completed, and v1.0.0 shipped from it. The 14 issues labelled
`release:v1.1.0` moved to `release:v1.2.0` on 2026-11-15, each with a comment
citing the re-plan; v1.1.0's scope is merged PRs. No open issue carries
`release:v1.2.0`, and v1.4.0's [#5](https://github.com/swarm-routing/sim-tools/issues/5), [#25](https://github.com/swarm-routing/sim-tools/issues/25) and [#415](https://github.com/swarm-routing/sim-tools/issues/415) are
closed as completed. Open are v2.0.0's [#23](https://github.com/swarm-routing/sim-tools/issues/23), [#79](https://github.com/swarm-routing/sim-tools/issues/79),
[#93](https://github.com/swarm-routing/sim-tools/issues/93), [#352](https://github.com/swarm-routing/sim-tools/issues/352) and [#353](https://github.com/swarm-routing/sim-tools/issues/353).

## v1.2.0 scope audit (2026-11-24)

Read from the tracker and `main` on 2026-11-24 for [#295](https://github.com/swarm-routing/sim-tools/issues/295),
and updated as PRs landed and after the maintainer's decisions of 2026-11-24
("accept all" on #295). The details and evidence are on #295 and each issue.

**Maintainer decisions (2026-11-24).** Each is recorded on its issue:

- **Contract-v2 criteria leave v1.2.0.** #3's version refusal moves to [#352](https://github.com/swarm-routing/sim-tools/issues/352). #91's `##DIAG##` state footprint, v2 `##PERF##` reader and `schemas/markers/v2.json` move to [#353](https://github.com/swarm-routing/sim-tools/issues/353). Both are labelled `release:v2.0.0`.
- **#4's criterion 1** now reads "to the paired comparison and the delivery gate, with gates 1 and 3 shown as templates". A template arm has no paper.
- **#95: no default budget,** and the seed table lives with the published runs in `benchmarks`.
- **#55's catalogue lives here,** under `scenarios/`.
- **#8 takes direction 3:** the limit is accepted and documented.
- **#128 is built without a new swarm-core dependency.** #150 is unscheduled.
- **#96: #346 is timed on an optimized build** before it is merged.
- **#351 joins v1.2.0.**

| Issue | State | Waits on |
|---|---|---|
| [#22](https://github.com/swarm-routing/sim-tools/issues/22) delay metrics | **closed**: `jitter`, `off50`, `off90` (`##RUN##`), `##MATCH##`/`##COMMON##`, `ns3-tool sweep`'s CSV columns | — |
| [#3](https://github.com/swarm-routing/sim-tools/issues/3) readers package | **closed**: CI parses AntHocNet's full corpus through the installed wheel ([#341](https://github.com/swarm-routing/sim-tools/pull/341)); the refusal moved to #352 | — |
| [#91](https://github.com/swarm-routing/sim-tools/issues/91) per-arm cost | **closed**: `##PERF##`, `profiling.md`, `verdicts`' descriptive cost rows ([#347](https://github.com/swarm-routing/sim-tools/pull/347)); the v2 criteria moved to #353 | — |
| [#95](https://github.com/swarm-routing/sim-tools/issues/95) cost estimate, budget guard | **closed** ([#343](https://github.com/swarm-routing/sim-tools/pull/343)) | — |
| [#4](https://github.com/swarm-routing/sim-tools/issues/4) bring-your-own-protocol guide | **closed**: [`bring-your-own-protocol.md`](bring-your-own-protocol.md) ([#349](https://github.com/swarm-routing/sim-tools/pull/349)), followed by a fresh session from the packages alone | — |
| [#8](https://github.com/swarm-routing/sim-tools/issues/8) oracle on wifi | **closed**: the limit documented in `ns3/routing-bench/README.md` ([#354](https://github.com/swarm-routing/sim-tools/pull/354)) | — |
| [#96](https://github.com/swarm-routing/sim-tools/issues/96) harness perf | **closed, not planned**: the harness is 3.0 % of self time on an optimized build, under the 5 % rule (re-scope of 2026-11-24); it still carries `release:v1.2.0`, so exit criterion (1) needs the maintainer to move that label (not planned is not "closed as completed") | the maintainer |
| [#351](https://github.com/swarm-routing/sim-tools/issues/351) agnostic wording, drop book on floods | **closed** ([#356](https://github.com/swarm-routing/sim-tools/pull/356); the summary title moved to [#357](https://github.com/swarm-routing/sim-tools/issues/357)) | — |
| [#128](https://github.com/swarm-routing/sim-tools/issues/128) `--failures` | **closed** 2026-11-27 ([#361](https://github.com/swarm-routing/sim-tools/pull/361)); RT-3/RT-6 and the swarm-routing/ns3-swarm-core#43 pointer moved to [#363](https://github.com/swarm-routing/sim-tools/issues/363) | — |
| [#55](https://github.com/swarm-routing/sim-tools/issues/55) family catalogue | manet, fanet, vanet ([#365](https://github.com/swarm-routing/sim-tools/pull/365), [#373](https://github.com/swarm-routing/sim-tools/pull/373)); narrowed 2026-11-27: static-mesh, disaster and the legacy-default cells left | — |
| [#83](https://github.com/swarm-routing/sim-tools/issues/83) one plan schema | **unscheduled** 2026-11-27 (no `release:` label) | swarm-routing/AntHocNet#905 |
| [#40](https://github.com/swarm-routing/sim-tools/issues/40) probes module | **unscheduled** 2026-11-27; v1.3.0 once #161 is decided | #34, #161 |
| [#5](https://github.com/swarm-routing/sim-tools/issues/5) satellite harnesses | **moved to v1.3.0** 2026-11-27 | AntHocNet's isl-grid and leo-walker, swarm-routing/AntHocNet#1039 |
| [#25](https://github.com/swarm-routing/sim-tools/issues/25) satellite anchors | **moved to v1.3.0** 2026-11-27 | #5, a satellite image |

**Shipping rule (maintainer decision 2026-11-24).** v1.2.0 ships when the
in-repo items close: #8, #96, #351, #128 and #55. Any of #5, #25, #83 and #40
still waiting on AntHocNet then moves to a later version instead of holding
v1.2.0.

**Maintainer decisions (2026-11-27, on [#413](https://github.com/swarm-routing/sim-tools/issues/413), "do the recommendations").** Each is recorded on its issue:

- **#128 closes** on what this repository can do; RT-3/RT-6 of swarm-routing/.github#268 and the swarm-routing/ns3-swarm-core#43 pointer are [#363](https://github.com/swarm-routing/sim-tools/issues/363).
- **#55 narrows** to manet, fanet, vanet, static-mesh, disaster and the legacy-default cells. Partition-merge and the satellite families are [#415](https://github.com/swarm-routing/sim-tools/issues/415) (v1.3.0), AntHocNet's corpus check is [#416](https://github.com/swarm-routing/sim-tools/issues/416), the org ROADMAP trigger is [#417](https://github.com/swarm-routing/sim-tools/issues/417) (a swarm-routing/.github edit).
- **#5 and #25** (and #415) form **v1.3.0, "satellite family"**.
- **#40 is unscheduled** until #161 is decided, then v1.3.0.
- **#83 is unscheduled** until swarm-routing/AntHocNet#905 merges.

v1.2.0 shipped on 2026-11-29. The audit above is kept as written then; the satellite issues it calls v1.3.0 are v1.4.0 since the re-plan of 2026-12-08.

## Infrastructure track

Rides along with the releases, is labelled, and never gates one: CI, formatting
(the harness keeps AntHocNet's style until a restyle PR adopts the org
`.clang-format`), release mechanics (the v0.1.0 tag-push fix [#105](https://github.com/swarm-routing/ns3-tools/issues/105) was the one that gated a release), and the temporary
`aodv` arm check on `ns3-dev:3.48` (swarm-routing/sim-containers#35).

## After 1.0

Themed lines after v1.0.0, shared with the [org ROADMAP](https://github.com/swarm-routing/.github/blob/main/ROADMAP.md)'s
*After 1.0* list. **None of them gates v1.0.0, v1.1.0, v1.2.0, v1.3.0, v1.4.0 or v2.0.0**: their issues
carry no `release:` label until this ladder schedules them. Every arm clears the
three gates (a fidelity sheet from its paper, the per-PR delivery smoke, and an
anchor reproducing the paper's own trend) before a number counts.

| Line | Theme | Issues here |
|---|---|---|
| **1.1** | **Comparators** (epic [#15](https://github.com/swarm-routing/ns3-tools/issues/15)) | the secure arms SAODV [#17](https://github.com/swarm-routing/ns3-tools/issues/17), SEAD [#18](https://github.com/swarm-routing/ns3-tools/issues/18) and TAODV [#19](https://github.com/swarm-routing/ns3-tools/issues/19), on the crypto cost model [#16](https://github.com/swarm-routing/ns3-tools/issues/16); the multi-agent DRL arm [#20](https://github.com/swarm-routing/ns3-tools/issues/20), gated (disjoint training and test seeds, a held-out family, the training budget reported); the DTN arm for the disaster family [#21](https://github.com/swarm-routing/ns3-tools/issues/21); AntHocNet's vendored AOMDV and GPSR promoted to `ns3/arms/` (epic [#34](https://github.com/swarm-routing/ns3-tools/issues/34), [#35](https://github.com/swarm-routing/ns3-tools/issues/35), [#36](https://github.com/swarm-routing/ns3-tools/issues/36)) |
| **1.2** | **Network families** (epic [#43](https://github.com/swarm-routing/ns3-tools/issues/43)) | the substrates [#44](https://github.com/swarm-routing/ns3-tools/issues/44)–[#53](https://github.com/swarm-routing/ns3-tools/issues/53); the tactical narrowband cell [#24](https://github.com/swarm-routing/ns3-tools/issues/24). The public-safety fallback cell [#48](https://github.com/swarm-routing/ns3-tools/issues/48) needs `lte` and `buildings` in the images first ([swarm-routing/sim-containers#63](https://github.com/swarm-routing/sim-containers/issues/63)) |
| **2.0** | **Security** | protocol-agnostic adversary nodes (wormhole, rushing, Sybil) [#37](https://github.com/swarm-routing/ns3-tools/issues/37) and packet droppers (blackhole, grayhole) [#127](https://github.com/swarm-routing/ns3-tools/issues/127), which the secure swarm variants ([ARA#9](https://github.com/swarm-routing/ARA/issues/9), [ARA#10](https://github.com/swarm-routing/ARA/issues/10), [BeeAdHoc#9](https://github.com/swarm-routing/BeeAdHoc/issues/9)) and the secure arms above are measured against |

A line's number names a theme, not this package's next version: an additive arm
or substrate is a minor release here; only a breaking change takes a major. So
the *1.1* line is not the v1.1.0 release above, the *1.2* line is not
v1.2.0, and the *2.0* line is not v2.0.0 (marker contract v2).

## Deliberate non-goals

Not for 1.0.0; each lands after it, in a line of [After 1.0](#after-10):

- **Substrates**, the epic [#43](https://github.com/swarm-routing/ns3-tools/issues/43) and its children (cognitive radio [#53](https://github.com/swarm-routing/ns3-tools/issues/53) and the rest): the ns-3 pieces new network types need.
- **Comparator arms**, the epic [#15](https://github.com/swarm-routing/ns3-tools/issues/15) (DTN [#21](https://github.com/swarm-routing/ns3-tools/issues/21) among them), and the arm promotion epic [#34](https://github.com/swarm-routing/ns3-tools/issues/34).
- **Adversary nodes**, [#37](https://github.com/swarm-routing/ns3-tools/issues/37): wormhole, rushing and Sybil attackers, and [#127](https://github.com/swarm-routing/ns3-tools/issues/127): blackhole and grayhole packet droppers.
- A version ladder for repositories that do not release a package: `benchmarks`, `sim-containers`, the site, `skills` and `.github` follow the org ROADMAP's waves instead.

## See also

- [Org ROADMAP](https://github.com/swarm-routing/.github/blob/main/ROADMAP.md): the release train and the epics.
- [CONTRIBUTING](https://github.com/swarm-routing/.github/blob/main/CONTRIBUTING.md): invariants, labels, issue shape, "Cutting a release".
- [AntHocNet's roadmap](https://github.com/swarm-routing/AntHocNet/blob/main/docs/roadmap.md): the model this page follows.
- [`markers.md`](markers.md): the marker-line contract v1.0.0 freezes and v2.0.0 revises.

## Shipped releases

Every published release with its Zenodo version DOI, read from Zenodo by swarm-routing/.github `tools/zenodo/zenodo.py shipped` (org-bot's `release-aftercare` task); never edit the block by hand.

<!-- releases:shipped:begin (zenodo.py shipped --write; never edit by hand) -->
- **v1.3.0** shipped 2026-12-14 ([release](https://github.com/swarm-routing/sim-tools/releases/tag/v1.3.0), Zenodo version DOI [10.5281/zenodo.25175040](https://doi.org/10.5281/zenodo.25175040))
- **v1.2.0** shipped 2026-11-29 ([release](https://github.com/swarm-routing/sim-tools/releases/tag/v1.2.0), Zenodo version DOI [10.5281/zenodo.24639894](https://doi.org/10.5281/zenodo.24639894))
- **v1.1.4** shipped 2026-11-24 ([release](https://github.com/swarm-routing/sim-tools/releases/tag/v1.1.4), Zenodo version DOI [10.5281/zenodo.24511691](https://doi.org/10.5281/zenodo.24511691))
- **v1.1.3** shipped 2026-11-24 ([release](https://github.com/swarm-routing/sim-tools/releases/tag/v1.1.3), Zenodo version DOI [10.5281/zenodo.24487627](https://doi.org/10.5281/zenodo.24487627))
- **v1.1.2** shipped 2026-11-15 ([release](https://github.com/swarm-routing/sim-tools/releases/tag/v1.1.2), Zenodo version DOI [10.5281/zenodo.24262076](https://doi.org/10.5281/zenodo.24262076))
- **v1.1.1** shipped 2026-11-15 ([release](https://github.com/swarm-routing/sim-tools/releases/tag/v1.1.1), Zenodo version DOI [10.5281/zenodo.24254998](https://doi.org/10.5281/zenodo.24254998))
- **v1.1.0** shipped 2026-11-15 ([release](https://github.com/swarm-routing/sim-tools/releases/tag/v1.1.0), Zenodo version DOI [10.5281/zenodo.24250467](https://doi.org/10.5281/zenodo.24250467))
- **v1.0.0** shipped 2026-11-13 ([release](https://github.com/swarm-routing/sim-tools/releases/tag/v1.0.0), Zenodo version DOI [10.5281/zenodo.24202229](https://doi.org/10.5281/zenodo.24202229))
- **v0.2.0** shipped 2026-11-13 ([release](https://github.com/swarm-routing/sim-tools/releases/tag/v0.2.0), Zenodo version DOI [10.5281/zenodo.24189270](https://doi.org/10.5281/zenodo.24189270))
- **v0.1.0** shipped 2026-11-11 ([release](https://github.com/swarm-routing/sim-tools/releases/tag/v0.1.0), Zenodo version DOI [10.5281/zenodo.24136069](https://doi.org/10.5281/zenodo.24136069))
<!-- releases:shipped:end -->
