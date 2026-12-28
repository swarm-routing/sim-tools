# Licensing

`swarm-routing/ns3-tools` is licensed per directory, under the same rules as
[AntHocNet](https://github.com/swarm-routing/AntHocNet/blob/main/LICENSING.md), the source repository
([ADR-0028](https://github.com/swarm-routing/AntHocNet/blob/main/docs/adr/0028-core-is-dual-licensed.md)):

| Path | What | Licence |
|------|------|---------|
| `python/` | the `ns3-tool` CLI (reads logs and CSVs; imports no ns-3 code) | `MIT OR GPL-2.0-only` |
| `python/tests/fixtures/` | data copied from AntHocNet: benchmark cells (`results/cells/`), its `ns3/tools/anchors.yml` and replay fixtures, and its `scenario_check.py` output on those cells; `perf/`: an excerpt of swarm-routing/BeeAdHoc's `bee-anchor-2` cells (sim-tools#460) and `smoke-cost-seed-1` cells (sim-tools#504); `attack/`: routing-compare's output on an attacked chain (sim-tools#127) | `GPL-2.0-only` |
| `tools/` | standalone scripts (checks, release, data handling) | `MIT OR GPL-2.0-only` |
| `ns3/` | the ns-3 contrib module: probes, emitters, arenas | `GPL-2.0-only` |
| `ns3/patches/` | patches to upstream ns-3's own source, one directory per ns-3 bug (`NS3-NNN/`: the patch, its apply script, reproducer and test), the runner `apply.sh` and the convention `README.md`; a patch is a derived work of ns-3, its provenance in that directory's `README.md` | `GPL-2.0-only` |
| `omnetpp/patches/` | patches to upstream OMNeT++'s and INET's own source, one directory per OMNeT++ or INET bug (`OMNET-NNN/`: the patch, its apply script, reproducer and test), the runner `apply.sh` and the convention `README.md` (swarm-routing/sim-tools#487) | `GPL-2.0-only` for the files we write (the READMEs, `apply.sh`, `test.sh`, the reproducers); a `.patch` keeps the upstream licence of the files it changes: OMNeT++'s Academic Public License, INET's LGPL, named in its directory's `README.md` before it lands. A build or image with these patches is never distributed as a binary (swarm-routing/swarm-adapter-omnet#38): they ship as source only |
| `campaigns/` | campaign plans (the pre-registration, copied into each benchmarks run) and the shared cost samples (`perf-samples.jsonl`) | `GPL-2.0-only` |
| `scenarios/` | the network-family catalogue: presets, preflight rules, anchors, fixtures (the disaster and partition-merge scenes) (data, adapted from AntHocNet's GPL-2.0-only family pages, anchors and fixtures; ns3-tools#55) | `GPL-2.0-only` |
| `.devcontainer/` | the dev container | `GPL-2.0-only` |
| `docs/`, `README.md`, `AGENTS.md`, `CLAUDE.md` | docs | `GPL-2.0-only` |
| everything else | | `GPL-2.0-only` |

<!-- org-sync:begin licence-texts -->
Texts: [`LICENSE`](LICENSE) (GPL-2.0) and [`LICENSE-MIT`](LICENSE-MIT) (the
MIT option). Each source file states its licence in its
`SPDX-License-Identifier` line; CI checks it
(`swarm-routing/.github` `cmd/check-headers`; locally `make headers`).
<!-- org-sync:end licence-texts -->

## What this means in practice

- **The dual-licensed paths** (a simulator-free `core/`, the standalone
  tooling) may be used under MIT on their own — in another simulator, a routing
  daemon, firmware, or a closed product — keeping the copyright notice and the
  MIT text, or under GPL-2.0-only.
- **The ns-3 modules, the site, docs and data are GPL-2.0-only.** An ns-3
  module builds only inside a GPL-2.0 ns-3 tree, so an MIT option would change
  nothing for it.
- **The dependency only goes one way.** GPL code may use the dual-licensed
  parts; they never pull GPL-only code in. A `core/` file includes only the C++
  standard library and other `core/` files. CI enforces it.
- **Combined artifacts** (an ns-3 build, a published image, the site) are
  distributed under GPL-2.0; each dual-licensed file inside keeps its notice.
- **Contributions** to the dual-licensed paths are accepted under both
  licences; anywhere else under GPL-2.0-only. Code arriving from another
  project keeps its own licence and may only land where that licence fits
  (GPL-2.0-only code never in a dual path; third-party code, such as AntHocNet's
  vendored AOMDV/GPSR, only with its provenance recorded).
