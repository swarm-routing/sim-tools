# Moving satellites: configure a Walker shell with ns-3

A **shell of satellites in low orbit** serving ground stations. The satellites
move at more than 7 km/s, so a station changes satellite every 15 seconds or so, the
length of every link changes all the time, and links fail with no warning. The
traffic runs between cities, not between satellites.

This page shows how to run the family in ns-3 with the harness in this
repository, for any arm. The catalogue entry is
[`scenarios/leo-walker/`](../../scenarios/leo-walker/): `preset.toml`,
`preflight.toml` and `anchors.toml`. Each value on this page comes from those
files, and each value there has its source or is marked as an assumption. The
grid that does not move is the [isl-grid](isl-grid.md) family, and
[sagin](sagin.md) reaches these shells through an air layer.

## 1. What you need

- **ns-3 3.48 or later.** The orbits are ns-3's own LEO mobility model, which
  3.48 brought. On an older release the program is not built.
- **The image** `ghcr.io/swarm-routing/ns3-dev:latest-debug`. The steps are in
  [bring-your-own-protocol.md](../bring-your-own-protocol.md#1-install). For a
  Starlink cell take the optimized image: in a debug build it needs over a
  minute only to start.
- **routing-bench**, the harness module in this repository. It provides the
  `leo-walker` program ([README](../../ns3/routing-bench/README.md)).

## 2. The cells

Every cell passes its values to `leo-walker`; there is no `--scenario`.

| cell | shell | what it adds |
|---|---|---|
| **leo-walker16** | 16 planes × 16 satellites, 1150 km, 53° | a small shell, 256 satellites |
| **leo-starlink1** | 72 × 22, 550 km, 53° | the size of Starlink's first shell, 1584 satellites |
| **leo-starlink1-storm** | as leo-starlink1 | a tenth of the satellites fail at 150 s |

All three run 300 s with four flows between six cities.

| value | what it is | from |
|---|---|---|
| 25° minimum elevation | a station uses a satellite only above it | Tanveer et al. 2023 |
| 15 s clock, from second 12 | when stations change satellite | Tanveer et al. 2023 |
| 72 planes, 550 km, 53°, 1584 satellites | the Starlink cells' shell | Mohan et al. 2024 |
| phasing 39 | how far each plane is shifted along its orbit | assumption |
| 1 % link outage, 2 s each | failures no schedule predicts | assumption |
| 10 Mbit/s links | far above the load, so delay is propagation | assumption |

- Tanveer et al., *Making Sense of Constellations: Methodologies for
  Understanding Starlink's Scheduling Algorithms*, CoNEXT Companion 2023,
  <https://doi.org/10.1145/3624354.3630586>
- Mohan et al., *A Multifaceted Look at Starlink Performance*, WWW 2024,
  <https://doi.org/10.1145/3589334.3645328>

## 3. Run it

```bash
docker run --rm --cpus 2 -v "$PWD:/src:ro" ghcr.io/swarm-routing/ns3-dev:latest-debug bash -c \
  'ns3-build-contrib routing-bench=/src/ns3/routing-bench &&
   cd /opt/ns-3 && ./ns3 run "leo-walker --planes=16 --sats=16 --phasing=1 --altitude=1150 --inclination=53 --minElevation=25 --islDown=0.01 --time=300 --runs=20 --protocols=aodv,geo-greedy"'
```

`ns3-tool sweep` prints the family's command lines; run them yourself. It does
not run them, because its CSV columns are `routing-compare`'s and it would
record this program's under other names. Use it, and the `ns3-scenario-check`
commands below, from the root of a checkout of this repository.

```bash
ns3-tool sweep /opt/ns-3 --family leo-walker --catalogue scenarios --runs 20 --protocols aodv,geo-greedy --dry-run
```

**`geo-greedy` is the harness's own control.** It sends each packet to the
neighbour nearest the destination, knows every position and sends no control
traffic. An arm that knows the shortest path, or the orbit schedule, comes from
outside this repository (AntHocNet's `oracle` module).

What the program prints is in the
[harness README](../../ns3/routing-bench/README.md): `# handover`, `# outage`,
`# account` and `# churn` lines say when stations changed satellite, how long
each flow was cut and why, and where every packet went.

## 4. Preflight

```bash
ns3-scenario-check preflight --family leo-walker --cell leo-starlink1 --catalogue scenarios
```

Every cell passes (`verdict: OK (0 fail, 0 warn)`). Preflight prints how many
satellites a station sees on average (4.3 on the small shell, 8.6 on
Starlink's), how often the clock ticks, and the length of the links in a plane.
It fails a shell whose links would pass through the Earth, and a mass failure
that falls outside the run.

## 5. Anchors

| anchor | kind | cell | expected | floor (`anchors.toml`) |
|---|---|---|---|---|
| **leo-frozen-shell** | analytic | an 8 × 8 shell at 2000 km without a handover, 1 flow, 200 s, 2 seeds, arms `aodv`, `geo-greedy` | New York and London are one satellite link apart for the whole run and nothing fails, so PDR is 100 % | `leo_frozen_shell_pdr_min = 100.0` |

`--delayUpdate`, `--clock` and `--clockOffset` longer than the run put off every
delay update and scheduled handover. The satellites still move, and one that
sinks below `--minElevation` is handed over at once. None does here: in 200 s
orbit and Earth turn at most 10.3° of arc. New York's satellite starts 13.5°
from the zenith, London's 1.5°, and 10° of elevation is 31.5° away. The run
prints it: `# handover … scheduled=0 forced=0`. The full command line is in
`anchors.toml`.

```bash
ns3-scenario-check results leo-frozen-shell.txt \
  --anchors scenarios/leo-walker/anchors.toml --anchor leo_frozen_shell_pdr_min --anchor-arms aodv,geo-greedy
```

The delay over the same frozen shell is anchor S6 of
[satellite-anchors.md](../satellite-anchors.md): it must be that of the same path
in `isl-grid` plus the two ground links. `tools/checks/check-sat-anchors.py`
enforces it on every PR.

## 6. Pitfalls

- **A city that never sees a satellite stops the run.** The program's own
  default shell, 144 satellites at 550 km, is too thin for all six cities at 25°.
- **`olsr` is slow here.** It floods the topology of every satellite. On the
  small shell 20 seeds take hours, and the Starlink cells are out of its reach.
- **Stock `aodv` rows are not reproducible across builds** on nodes with several
  interfaces ([NS3-002](../ns3-bugs.md)).
- **Leave `beeadhoc` out of a comparison for now.** It runs on these shells and delivers
  nothing, and the cause is not known ([runs](https://github.com/swarm-routing/sim-tools/issues/5#issuecomment-8095881235)).
- **`dsdv`, `hwmp` and planar geographic arms are refused**, with the reason.

## Provenance

Adapted from `swarm-routing/AntHocNet`
`docs/benchmarks/satellite/leo-walker.md` and
`tools/bench/campaigns/v2.2.0-phase2.yaml` (GPL-2.0-only, like this page). Its
measured results are there.
