# sim-tools

<!-- org-sync:begin badges -->
| Group | Badges |
| --- | --- |
| Build | [![CI](https://github.com/swarm-routing/sim-tools/actions/workflows/ns3.yml/badge.svg)](https://github.com/swarm-routing/sim-tools/actions/workflows/ns3.yml) [![Built on: ns3-dev](https://img.shields.io/badge/built%20on-ns3--dev%20image-blue?logo=docker)](https://github.com/orgs/swarm-routing/packages/container/package/ns3-dev) |
| Quality | [![Quality Gate Status](https://sonarcloud.io/api/project_badges/measure?project=swarm-routing_sim-tools&metric=alert_status)](https://sonarcloud.io/summary/new_code?id=swarm-routing_sim-tools) [![Bugs](https://sonarcloud.io/api/project_badges/measure?project=swarm-routing_sim-tools&metric=bugs)](https://sonarcloud.io/summary/new_code?id=swarm-routing_sim-tools) [![Security Rating](https://sonarcloud.io/api/project_badges/measure?project=swarm-routing_sim-tools&metric=security_rating)](https://sonarcloud.io/summary/new_code?id=swarm-routing_sim-tools) [![Maintainability Rating](https://sonarcloud.io/api/project_badges/measure?project=swarm-routing_sim-tools&metric=sqale_rating)](https://sonarcloud.io/summary/new_code?id=swarm-routing_sim-tools) [![codecov](https://codecov.io/gh/swarm-routing/sim-tools/branch/main/graph/badge.svg)](https://codecov.io/gh/swarm-routing/sim-tools/tree/main) [![CodeRabbit Pull Request Reviews](https://img.shields.io/coderabbit/prs/github/swarm-routing/sim-tools?utm_source=oss&utm_medium=github&utm_campaign=swarm-routing%2Fsim-tools&labelColor=171717&color=FF570A&link=https%3A%2F%2Fcoderabbit.ai&label=CodeRabbit+Reviews)](https://coderabbit.ai) |
| Release | [![Release](https://img.shields.io/github/v/release/swarm-routing/sim-tools?sort=semver&cacheSeconds=1800)](https://github.com/swarm-routing/sim-tools/releases) [![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.24136068.svg)](https://doi.org/10.5281/zenodo.24136068) [![Cite](https://img.shields.io/badge/cite-CITATION.cff-blue)](CITATION.cff) [![Licence: GPL-2.0-only, python/ tools/ MIT OR GPL-2.0-only](https://img.shields.io/badge/licence-GPL--2.0--only%2C%20python%2F%20tools%2F%20MIT%20OR%20GPL--2.0--only-blue)](LICENSING.md) |
| Trust | [![OpenSSF Best Practices](https://www.bestpractices.dev/projects/16817/badge)](https://www.bestpractices.dev/projects/16817) |
| Stack | [![C++23](https://img.shields.io/badge/C%2B%2B-23-blue?logo=cplusplus)](AGENTS.md) [![Runs on ns-3](https://img.shields.io/badge/runs%20on-ns--3-informational)](https://www.nsnam.org) [![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue?logo=python)](AGENTS.md) |
| Community & docs | [![Colony Arena: sim-tools](https://img.shields.io/badge/Colony%20Arena-project%20page-orange)](https://swarm-routing.github.io/projects/sim-tools/) [![Open RCAPA](https://img.shields.io/github/issues/swarm-routing/sim-tools/rcapa?label=open%20RCAPA&color=blue)](https://github.com/swarm-routing/sim-tools/blob/main/docs/rcapa/README.md) [![ns-3 bugs](https://img.shields.io/github/issues/swarm-routing/sim-tools/ns3-upstream?label=ns-3%20bugs&color=blue)](docs/ns3-bugs.md) [![Conventional Commits](https://img.shields.io/badge/Conventional%20Commits-1.0.0-yellow)](https://www.conventionalcommits.org) |
<!-- org-sync:end badges -->

Protocol-agnostic diagnostics and comparison tooling for ns-3: the
`routing-bench` comparison harness (`ns3/routing-bench/`), the result readers
and statistics (`python/`) behind one CLI, `ns3-tool` (`compare`, `sweep`,
`diagnose`, `scaffold`; `pip install swarm-sim-tools` from PyPI from v1.1.3 (`ns3-tools` for v1.1.0 to v1.1.2), or `pip install ./python`; then `ns3-tool --help`), the
campaign driver `ns3-campaign`, and, planned, non-intrusive probes as their
own module (#40). **Status:** v1.3.0 is released; the CLI and marker
contract v1 are stable since v1.0.0 ([docs/markers.md](docs/markers.md) "Stability").

**Moving from `ns3-tools` (PyPI, v1.1.0 to v1.1.2) to `swarm-sim-tools`:**
both distributions install the same `ns3_tool` package and console scripts,
so remove the old one first: `pip uninstall ns3-tools && pip install
swarm-sim-tools`. If both are already installed, run `pip uninstall
ns3-tools` and then `pip install --force-reinstall swarm-sim-tools`, since
uninstalling `ns3-tools` deletes files the new distribution shares.

Install it (vcpkg, the ns-3 module, `ns3-tool`): [docs/install.md](docs/install.md).

Bring your own protocol: from the released packages to a paired, gated
comparison of a new arm against AODV, OLSR and DSDV, with a worked example:
[docs/bring-your-own-protocol.md](docs/bring-your-own-protocol.md).

The network families any arm runs in are catalogued in
[scenarios/](scenarios/README.md). Each family has its harness
preset, its preflight rules and its anchors, every value sourced, and a
"configure it with ns-3" page:
- [MANET](docs/families/manet.md): the Broch/CMU field;
- [FANET](docs/families/fanet.md): a UAV swarm in 3-D;
- [VANET](docs/families/vanet.md): a city street grid;
- [static Wi-Fi mesh](docs/families/static-mesh.md): the paper field with
  nothing moving, on 802.11a;
- [disaster area](docs/families/disaster.md): responders by role around a
  walled incident site;
- [partition and merge](docs/families/partition-merge.md): two teams joined by
  a bridge that withdraws and comes back;
- [satellite grid](docs/families/isl-grid.md): inter-satellite links with a
  fixed delay;
- [moving satellites](docs/families/leo-walker.md): a Walker shell with
  handovers, up to Starlink's first shell;
- [space, air and ground](docs/families/sagin.md): the same shells reached
  through high-altitude platforms;
- [legacy defaults](docs/families/legacy.md): the preset-free cells
  (dense-small, heavy-load).

`ns3-scenario-check preflight --family` and `ns3-tool sweep --family` read
the catalogue.

What each release must show, and what blocks what: [docs/roadmap.md](docs/roadmap.md).

Upstream ns-3 bugs the org found, their workarounds and their upstream status:
[docs/ns3-bugs.md](docs/ns3-bugs.md) (the index), one root-cause record each in
[docs/ns3-rcapa/](docs/ns3-rcapa/README.md).

How to work here, for people and AI agents alike: [AGENTS.md](AGENTS.md) has
the rules and how to build and verify; the org conventions are in
[CONTRIBUTING.md](https://github.com/swarm-routing/.github/blob/main/CONTRIBUTING.md).

<!-- org-sync:begin citing -->
## Releases & citing

Versions follow [SemVer](https://semver.org) ([CHANGELOG.md](CHANGELOG.md)). Each release is listed under [Releases](https://github.com/swarm-routing/sim-tools/releases), built by the org's release workflow and archived on [Zenodo](https://zenodo.org) with its own DOI.

To cite this repository, use the “Cite this repository” button (from [CITATION.cff](CITATION.cff)):

| DOI | resolves to |
|---|---|
| [`10.5281/zenodo.24136068`](https://doi.org/10.5281/zenodo.24136068) | **concept DOI**: always the latest release. This is the badge above, and the right citation when you mean this project. |

Each release also has its own **version DOI**, listed on [its Zenodo record](https://doi.org/10.5281/zenodo.24136068): cite that one when you reproduce a number measured at that release.

Please also cite the work it builds on:

- D. H. Joppi, *AntHocNet for NS-3*, 2026, [doi:10.5281/zenodo.20981979](https://doi.org/10.5281/zenodo.20981979). The source of the routing-bench harness and the ns3-tool readers, moved from it.
- G. F. Riley, T. R. Henderson, *The ns-3 Network Simulator*, Modeling and Tools for Network Simulation, pp. 15–34, 2010, [doi:10.1007/978-3-642-12331-3_2](https://doi.org/10.1007/978-3-642-12331-3_2). ns-3, the simulator the harness, probes and arenas run on.
- J. Zhao, J. Pan, *LENS: A LEO Satellite Network Measurement Dataset*, Proceedings of the 15th ACM Multimedia Systems Conference, pp. 278–284, 2024, [doi:10.1145/3625468.3652170](https://doi.org/10.1145/3625468.3652170). The Starlink measurements python/tests/fixtures/cells/lens-bruhl-20261006.txt derives its statistics from (dataset CC BY-SA 4.0; the traces are not redistributed).
- C. Sommer, D. Eckhoff, R. German, F. Dressler, *A computationally inexpensive empirical model of IEEE 802.11p radio shadowing in urban environments*, 2011 Eighth International Conference on Wireless On-Demand Network Systems and Services, pp. 84–90, 2011, [doi:10.1109/wons.2011.5720204](https://doi.org/10.1109/wons.2011.5720204). The building-shadowing model of --propagation=urban (ns3/routing-bench/model/urban-obstacle-loss-model.h), with its fitted constants as defaults.

Using it in your work? Contributions are welcome, and citing the DOI helps just as much.
<!-- org-sync:end citing -->

<!-- org-sync:begin develop -->
## Develop

New here? [docs/development.md](docs/development.md) is the developer guide:
the tools to install, how to get the code and its dependencies, how to
build, test, run and lint it, the Docker images, what CI checks and how to
read a red run. How changes are proposed, reviewed and released is the org's
[CONTRIBUTING.md](https://github.com/swarm-routing/.github/blob/main/CONTRIBUTING.md).
Where this repository sits among the org's layers and hosts:
[the org's architecture](https://github.com/swarm-routing/.github/blob/main/docs/architecture.md).
Whether a regression here gets an RCAPA (root cause analysis with corrective
and preventive actions), and how: [docs/rcapa/README.md](docs/rcapa/README.md).
<!-- org-sync:end develop -->

**In one step:** open the repository in GitHub Codespaces, or in VS Code with
"Dev Containers: Reopen in Container". It opens with `routing-bench` built and
tested and `ns3-tool` installed
([Docker and dev containers](docs/development.md#docker-and-dev-containers)).

## Epics

<!-- epics:begin -->
<!-- Generated by swarm-routing/.github tools/epics/epics.py from the issues labelled `epic`; edit the issues, then re-run it. -->

What is planned and in progress here: the issues labelled [`epic`](https://github.com/swarm-routing/sim-tools/issues?q=label%3Aepic). An epic's open sub-issues carry a `priority:*` and a `model:*` label, so a contributor or an AI agent can pick one up ([how issues work](https://github.com/swarm-routing/.github/blob/main/CONTRIBUTING.md#issues)). The whole org's plan: the [roadmap](https://github.com/swarm-routing/.github/blob/main/ROADMAP.md#epics).

| Epic | Status | Sub-issues closed |
|------|--------|-------------------|
| [#2](https://github.com/swarm-routing/sim-tools/issues/2) A protocol-agnostic comparison harness, packaged on its own | In progress | 8 / 11 |
| [#7](https://github.com/swarm-routing/sim-tools/issues/7) metrics 2026 — age of information, delay percentile/CDF export, energy-per-bit, route lifetime/convergence as CSV metrics | In progress | 1 / 1 |
| [#224](https://github.com/swarm-routing/sim-tools/issues/224) developer experience: a newcomer can build, test and contribute from the docs alone | In progress | 2 / 2 |
| [#227](https://github.com/swarm-routing/sim-tools/issues/227) per-protocol resource metrics: state footprint, energy, overhead and simulator cost, without disturbing results | In progress | 2 / 10 |
| [#277](https://github.com/swarm-routing/sim-tools/issues/277) Agnostic orchestration split (sim-tools) & Scenario IR / probes.v1.jsonl adapter alignment | In progress | 1 / 1 |
| [#375](https://github.com/swarm-routing/sim-tools/issues/375) sim-tools layout and packages: every file classified by simulator and kind, one package per shipped group | In progress | 3 / 8 |
| [#15](https://github.com/swarm-routing/sim-tools/issues/15) Comparators: swarm, learned and secure protocols under identical conditions | Planned | 0 / 15 |
| [#34](https://github.com/swarm-routing/sim-tools/issues/34) promote AntHocNet's vendored comparator modules into ns3/arms/: aomdv, gpsr, qrouting, oracle | Planned | 0 / 2 |
| [#43](https://github.com/swarm-routing/sim-tools/issues/43) Network substrates: the ns-3 pieces new network types need, for every arm | Planned | 0 / 11 |
| [#279](https://github.com/swarm-routing/sim-tools/issues/279) Standardized Input & Output Contracts (Scenario IR & Probe Stream) | Planned | no sub-issues yet |

<!-- epics:end -->

## Licence

See [LICENSING.md](LICENSING.md).
