# Satellite grid: configure fixed inter-satellite links with ns-3

A **grid of satellites** joined by inter-satellite links (ISLs), each with the
same fixed propagation delay. Nothing moves. Every satellite has four links: two
along its orbital plane and one to each neighbouring plane. Both axes close on
themselves, so the grid is a torus.

It is the simplest satellite network there is, and that is its use. The right
answer of most cells can be worked out by hand, so a wrong one shows. The shells
that move are the [leo-walker](leo-walker.md) family, and [sagin](sagin.md) adds
an air layer to them.

This page shows how to run the family in ns-3 with the harness in this
repository, for any arm. The catalogue entry is
[`scenarios/isl-grid/`](../../scenarios/isl-grid/): `preset.toml`,
`preflight.toml` and `anchors.toml`. Each value on this page comes from those
files, and each value there has its source or is marked as an assumption.

## 1. What you need

- **The image** `ghcr.io/swarm-routing/ns3-dev:latest-debug`. The steps are in
  [bring-your-own-protocol.md](../bring-your-own-protocol.md#1-install).
- **routing-bench**, the harness module in this repository. It provides the
  `isl-grid` program ([README](../../ns3/routing-bench/README.md)).
- **Stock ns-3 modules only**: point-to-point links, no radio.

## 2. The cells

Every cell passes its values to `isl-grid`; there is no `--scenario`. All of
them run 900 s with 5 ms, 10 Mbit/s links and 64-byte packets.

| cell | grid | flows | what it adds |
|---|---|---|---|
| **sat-base** | 4 × 4 | 8 | nothing: what routing costs when it has nothing to do |
| **sat-failcell** | 4 × 4 | 8 | `--breakLink=0,0,3,0 --breakAt=450`: a link on a flow's shortest path is cut half-way |
| **sat-corridor** | 6 × 6 | the probe only | `--corridorLoad=12Mbps`: two equal 3-hop paths, and one of them carries more load than its link does |
| **sat-seam** | 6 × 6 | 8 | `--removeLinks=…`: five of the six links across one seam are never built |

The cells are designed to ask one question each. They are not a model of one
constellation: the grid sizes, the 5 ms and the link rate are choices, and
`preset.toml` says so value by value.

## 3. Run it

```bash
docker run --rm --cpus 2 -v "$PWD:/src:ro" ghcr.io/swarm-routing/ns3-dev:latest-debug bash -c \
  'ns3-build-contrib routing-bench=/src/ns3/routing-bench &&
   cd /opt/ns-3 && ./ns3 run "isl-grid --rows=4 --cols=4 --flows=8 --time=900 --runs=20 --protocols=aodv,olsr"'
```

`ns3-tool sweep` prints the family's command lines; run them yourself. It does
not run them, because its CSV columns are `routing-compare`'s and it would
record this program's under other names. Use it, and the `ns3-scenario-check`
commands below, from the root of a checkout of this repository.

```bash
ns3-tool sweep /opt/ns-3 --family isl-grid --catalogue scenarios --runs 20 --protocols aodv,olsr --dry-run
```

What the program prints is in the
[harness README](../../ns3/routing-bench/README.md): the `##RUN##` rows have
their own columns, `# failcell` gives the time to detect the cut and to
reconverge, and `# corridor` gives the share of probe packets on each path.

## 4. Preflight

```bash
ns3-scenario-check preflight --family isl-grid --cell sat-failcell --catalogue scenarios
```

Every cell passes (`verdict: OK (0 fail, 0 warn)`). Preflight builds the same
grid and checks what the program cannot: that the cut link is on some flow's
shortest path, that no flow is cut off by it, and that the corridor's load is
more than its link carries.

## 5. Anchors

| anchor | kind | cell | expected | floor (`anchors.toml`) |
|---|---|---|---|---|
| **isl-single-link** | analytic | `--rows=1 --cols=2 --torus=false --flows=1 --time=30 --islDelayMs=5`, arms `aodv`, `dsdv` | A point-to-point link loses nothing, so PDR is 100 %, and the delay is 5.075 ms | `isl_single_link_pdr_min = 100.0` |

```bash
ns3-scenario-check results isl-single-link.txt \
  --anchors scenarios/isl-grid/anchors.toml --anchor isl_single_link_pdr_min --anchor-arms aodv,dsdv
```

A PDR floor is all that command can judge. The rest of the grid's anchors, on
hop count, delay, the wrap, determinism and control traffic, are derived in
[satellite-anchors.md](../satellite-anchors.md), and
`tools/checks/check-sat-anchors.py` enforces them on every PR.

## 6. Pitfalls

- **Stock `aodv` rows are not reproducible across builds.** A satellite has four
  interfaces, and ns-3's AODV keys its sockets by memory address
  ([NS3-002](../ns3-bugs.md)). Compare it over seeds, never byte for byte.
- **`dsdv` and `hwmp` are refused** on the grid, with the reason. `dsdv` runs on
  the single link of the anchor.
- **Leave `beeadhoc` out of a comparison for now.** It runs on this grid and delivers
  nothing, and the cause is not known ([runs](https://github.com/swarm-routing/sim-tools/issues/5#issuecomment-8095881235)).
- **The first seconds count.** A protocol that has no route yet refuses sends,
  and those count as offered.

## Provenance

Adapted from `swarm-routing/AntHocNet`
`docs/benchmarks/satellite/isl-grid.md` and
`tools/bench/campaigns/v2.2.0-phase2.yaml` (GPL-2.0-only, like this page). Its
measured results are there.
