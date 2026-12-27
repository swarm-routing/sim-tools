# Space, air and ground: configure SAGIN with ns-3

The [leo-walker](leo-walker.md) shells, reached through the air. Each city has
three **high-altitude platforms** (HAPS) above it. The city's ground station
talks only to its platforms, and each platform talks to its own satellite and
changes it on the Starlink clock. A route from city to city crosses three kinds
of link, with very different delays and lifetimes.

This page shows how to run the family in ns-3 with the harness in this
repository, for any arm. The catalogue entry is
[`scenarios/sagin/`](../../scenarios/sagin/): `preset.toml`, `preflight.toml` and
`anchors.toml`. Each value on this page comes from those files, and each value
there has its source or is marked as an assumption.

## 1. What you need

The same as the [leo-walker](leo-walker.md#1-what-you-need) family: ns-3 3.48 or
later, the image, and routing-bench, whose `leo-walker` program builds the air
layer with `--sagin=1`.

## 2. The cells

| cell | shell | what it adds |
|---|---|---|
| **sagin-walker16** | leo-walker16's | the air layer over a small shell |
| **sagin-starlink1** | leo-starlink1's | the same over 1584 satellites |
| **sagin-starlink1-storm** | leo-starlink1-storm's | a tenth of the satellites fail at 150 s |

The shell, the cities, the flows and the handover clock are the
[leo-walker](leo-walker.md#2-the-cells) family's. The air layer adds:

| value | what it is | from |
|---|---|---|
| `--haps=3` | platforms per city | assumption |
| `--hapsAltitude=20` | their altitude, km | assumption |
| `--hapsRing=150` | their distance from the city, km, evenly spread around it | assumption |

| link | length | one-way delay | lifetime |
|---|---|---|---|
| station to each of its platforms | 152 km | 0.5 ms | the whole run |
| platform to its two neighbours | 261 km | 0.9 ms | the whole run |
| platform to its satellite | changes | changes | until the next handover |

## 3. Run it

```bash
docker run --rm --cpus 2 -v "$PWD:/src:ro" ghcr.io/swarm-routing/ns3-dev:latest-debug bash -c \
  'ns3-build-contrib routing-bench=/src/ns3/routing-bench &&
   cd /opt/ns-3 && ./ns3 run "leo-walker --planes=16 --sats=16 --phasing=1 --altitude=1150 --inclination=53 --minElevation=25 --islDown=0.01 --time=300 --sagin=1 --haps=3 --hapsAltitude=20 --hapsRing=150 --runs=20 --protocols=olsr,geo-greedy"'
```

`ns3-tool sweep` prints the family's command lines; run them yourself. It does
not run them, because its CSV columns are `routing-compare`'s and it would
record this program's under other names. Use it, and the `ns3-scenario-check`
commands below, from the root of a checkout of this repository.

```bash
ns3-tool sweep /opt/ns-3 --family sagin --catalogue scenarios --runs 20 --protocols olsr,geo-greedy --dry-run
```

## 4. Preflight

```bash
ns3-scenario-check preflight --family sagin --cell sagin-walker16 --catalogue scenarios
```

Every cell passes (`verdict: OK (0 fail, 0 warn)`). The checks are the
[leo-walker](leo-walker.md#4-preflight) family's.

## 5. Anchors

| anchor | kind | cell | expected | floor (`anchors.toml`) |
|---|---|---|---|---|
| **sagin-frozen-shell** | analytic | leo-frozen-shell with the air layer, arm `geo-greedy` | No satellite is handed over and nothing fails, so the path through the platforms holds and PDR is 100 % | `sagin_frozen_shell_pdr_min = 100.0` |

```bash
ns3-scenario-check results sagin-frozen-shell.txt \
  --anchors scenarios/sagin/anchors.toml --anchor sagin_frozen_shell_pdr_min --anchor-arms geo-greedy
```

## 6. Pitfalls

- **Do not publish an `aodv` row from sim-tools v1.3.0 or earlier.** Its PDR can
  come out below the packets its own `# account` lines say arrived: FlowMonitor
  skipped those AODV had queued ([NS3-009](../ns3-bugs.md), sim-tools#534).
  `ns3-scenario-check results` fails such a cell.
- **The air layer never fails.** Only satellite links do, so the family says
  nothing about weather between a platform and the shell.
- The [leo-walker](leo-walker.md#6-pitfalls) family's pitfalls hold here too.

## Provenance

Adapted from `swarm-routing/AntHocNet` `docs/benchmarks/satellite/sagin.md` and
`tools/bench/campaigns/v2.4.0-sagin.yaml` (GPL-2.0-only, like this page). Its
measured results are there.
