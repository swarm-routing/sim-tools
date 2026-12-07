# WSN convergecast: configure a static sensor field reporting to one sink, on a battery, with ns-3

A **wireless sensor network** in its convergecast form: static nodes, placed
at random, each sensing events and reporting every one of them to a single
sink, on a battery that runs down as the radio works. It is the scenario of
BeeSensor's evaluation, Saleem, Ullah & Farooq, *BeeSensor: An
energy-efficient and scalable routing protocol for wireless sensor networks*,
Information Sciences 200, 2012, §7
([https://doi.org/10.1016/j.ins.2012.02.024](https://doi.org/10.1016/j.ins.2012.02.024);
[SUF12] below), as recorded in swarm-routing/BeeSensor `docs/fidelity.md`
("Anchor candidate"): BeeSensor's golden rule 13 runs its benchmarks here.

The regime is many-to-one: every route ends at the sink, the nodes around it
carry everyone's traffic, and a protocol that spreads that load spreads the
energy it costs. Two metrics are the family's own besides delivery and
overhead: the energy the radios spent, and [SUF12]'s **lifetime**, the mean
minus the standard deviation of the energy left across the nodes, in % of the
initial energy (§8.1): high when the battery is spent little and evenly.

This page shows how to run the family in ns-3 with the harness in this
repository, for any arm. The catalogue entry is
[`scenarios/wsn-convergecast/`](../../scenarios/wsn-convergecast/):
`preset.toml`, `preflight.toml` and `anchors.toml`. Each value on this page
comes from those files, and each value there has its source.

## 1. What you need

- **The image** `ghcr.io/swarm-routing/ns3-dev:latest-debug`, with ns-3 and
  `ns3-build-contrib`. The steps are in
  [bring-your-own-protocol.md](../bring-your-own-protocol.md#1-install).
- **routing-bench**, the harness module in this repository. It provides
  `routing-compare`, its convergecast (`--sink`, `--flows`) and its battery
  (`--energySource`, swarm-routing/sim-tools#453).
- **Stock ns-3 modules only.** The family uses:
  - `RandomWaypointMobilityModel`, which with pause 300 s on a 300 s run
    places the nodes uniformly at random and never moves them;
  - `RangePropagationLossModel` (a 35 m disk: symmetric links) with
    `ConstantSpeedPropagationDelayModel`, for the channel;
  - 802.11b ad hoc at a constant 2 Mbit/s, for the radio;
  - `BasicEnergySource` (the `energy` module), one per node, for the
    battery.

  routing-bench already links every module these need.

## 2. The preset and the cells

The family has no `--scenario` preset: each cell passes its values on
routing-compare's defaults (`scenario = ""`, like [legacy](legacy.md)).

| value | flag | family | kind | source |
|---|---|---|---|---|
| nodes | `--nNodes` | 49, 64, 81, 100, 121, 144 (one cell each) | sourced | [SUF12] §7, p. 48 |
| field | `--areaX`, `--areaY` | the density of 49 nodes in 140 m × 140 m: a square of side 20√n m (140 to 240 m) | sourced | [SUF12] §7, p. 48 |
| range | `--range`, `--propagation=range` | 35 m, a disk (symmetric links) | sourced | [SUF12] §7, p. 48 |
| run | `--time` | 300 s | sourced | [SUF12] §7, p. 48 |
| static | `--pause` | 300 s (= the run: no node moves) | sourced | [SUF12] §8.1, static convergecast |
| sink | `--sink` | node 0, at its random position | chosen | repo choice |
| sources | `--flows` | `nNodes`: every node but the sink | chosen | repo choice; [SUF12]: "multiple sources, one sink" |
| events | `--cbrBps` | 512 bit/s: one 64-byte (512-bit) packet per second per source | sourced | [SUF12] §7, p. 48 |
| battery | `--energySource=1`, `--energyJ` | 20 J per node | sourced (energy), chosen (the source) | [SUF12] §7, p. 48 |
| supply | `--voltageV` | 3.0 V | chosen | CC1000 datasheet SWRS048A, p. 4 |
| TX current | `--txCurrentA` | 16.5 mA (868 MHz, 0 dBm) | chosen | CC1000 datasheet SWRS048A, p. 7 |
| RX current | `--rxCurrentA` | 9.6 mA (868 MHz) | chosen | CC1000 datasheet SWRS048A, p. 7 |
| idle current | `--idleCurrentA` | 9.6 mA: the receive current (an always-on radio listens) | chosen | CC1000 datasheet SWRS048A, p. 7 |
| radio | `--standard`, `--rateManager` | 802.11b, constant 2 Mbit/s | chosen | repo choice |

The repo choices are the orchestrator's decision on
[swarm-routing/sim-tools#478](https://github.com/swarm-routing/sim-tools/issues/478#issuecomment-7492362798),
where [SUF12] is silent:

- **The currents are mote-class**, from the datasheet of the Mica2 mote's
  radio, Texas Instruments **CC1000** (SWRS048A,
  [https://www.ti.com/lit/ds/symlink/cc1000.pdf](https://www.ti.com/lit/ds/symlink/cc1000.pdf)):
  [SUF12] evaluates on Prowler, which models Mica-class motes. The 868 MHz
  column is the higher of the datasheet's two (433/868 MHz), so the lifetime
  is not flattered; the transmit current is the 1 mW (0 dBm) row. The radio
  is always on and listens in receive mode, so the idle (and CCA-busy and
  switching) current is the receive current. ns-3's 802.11n defaults
  (routing-compare's `--*CurrentA` without flags) are not used: with them the
  20 J battery runs out after about 22 s of the 300 s run, and lifetime and
  delivery would measure the battery, not the protocol.
- **The PHY stays ns-3's 802.11b**: ns-3 has no CC1000/Prowler radio model.
  The currents carry the energy class, the 35 m range carries the topology.
  The timing is 802.11b's (2 Mbit/s, where the CC1000 sends at most
  76.8 kBaud, SWRS048A p. 4), so a frame is short on the air and an
  always-listening radio spends most of its energy idle: about 8.6 J of the
  20 J over 300 s.
- **Node 0 is the sink; every other node is a source.** With `--sink`,
  `--flows` at least `nNodes` makes every node but the sink a source
  (routing-bench before swarm-routing/sim-tools#478 left the last node out when the sink was not
  the last node; a smaller `--flows` runs as before).

| cell | flags (no `--scenario`) | class |
|---|---|---|
| **wsn-49** | `--nNodes=49 --areaX=140 --areaY=140 --range=35 --time=300 --pause=300 --flows=49 --cbrBps=512 --sink=0 --energySource=1 --energyJ=20 --voltageV=3.0 --txCurrentA=0.0165 --rxCurrentA=0.0096 --idleCurrentA=0.0096` | static / convergecast / battery |
| **wsn-64** | the same with `--nNodes=64 --areaX=160 --areaY=160 --flows=64` | static / convergecast / battery |
| **wsn-81** | `--nNodes=81 --areaX=180 --areaY=180 --flows=81` | static / convergecast / battery |
| **wsn-100** | `--nNodes=100 --areaX=200 --areaY=200 --flows=100` | static / convergecast / battery |
| **wsn-121** | `--nNodes=121 --areaX=220 --areaY=220 --flows=121` | static / convergecast / battery |
| **wsn-144** | `--nNodes=144 --areaX=240 --areaY=240 --flows=144` | static / convergecast / battery |

## 3. The battery (`--energySource`)

`--energySource=1` gives every node an ns-3 `BasicEnergySource` (initial
energy `--energyJ`, supply `--voltageV`), aggregated to the node, so an arm
that reads a battery through swarm-core's energy port (swarm-adapter-ns3's
`EnergyMetricHook`: BeeSensor, BeeAdHoc) reads this one instead of NaN. The
radio drains it with the joules routing-bench's energy accounting books from
the PHY's states at the `--txCurrentA`, `--rxCurrentA` and `--idleCurrentA`
currents; at ns-3's 10% low-battery threshold (2 J here) the radio turns off
and the node is dead. Not ns-3's `WifiRadioEnergyModel`, which on ns-3.49
switches itself off before its source depletes (NS3-006) and whose
`SetOffMode` mid-broadcast aborts (NS3-007): `docs/ns3-bugs.md`. The details
are `ns3/routing-bench/README.md` "A battery an arm reads".

What the markers report (`docs/markers.md`): the first `##CONFIG##` line ends
in ` energySource=1 energyJ=20 voltageV=3 txCurrentA=0.0165 rxCurrentA=0.0096
idleCurrentA=0.0096`, and each seed's `##ENERGY##` line in the residual mean,
so the lifetime pairs per seed:

```bash
ns3-bench-parse --get lifetime_pct --from energy --proto aodv CELL.txt   # '<seed> <lifetime %>' per seed
ns3-bench-parse --get energy_j --from energy --proto aodv CELL.txt       # joules spent per seed
```

`# energy <arm>` gives the means over the seeds and `firstDeathS`, the first
node to reach the threshold (−1: none did).

## 4. Run it

```bash
docker run --rm --cpus 2 -v "$PWD:/src:ro" ghcr.io/swarm-routing/ns3-dev:latest-debug bash -c \
  'ns3-build-contrib routing-bench=/src/ns3/routing-bench &&
   cd /opt/ns-3 && ./ns3 run "routing-compare --nNodes=49 --areaX=140 --areaY=140 --range=35 --time=300 --pause=300 --flows=49 --cbrBps=512 --sink=0 --energySource=1 --energyJ=20 --voltageV=3.0 --txCurrentA=0.0165 --rxCurrentA=0.0096 --idleCurrentA=0.0096 --runs=20 --protocols=aodv,olsr,dsdv"'
```

`ns3-tool sweep --family wsn-convergecast` runs the cells with exactly those
command lines. Run it, and the `ns3-scenario-check` commands below, from the
root of a checkout of this repository: `--catalogue scenarios` names the
catalogue there. [SUF12] ran 10 runs; a comparison here runs 20 paired seeds
or more (golden rule 6).

```bash
ns3-tool sweep /opt/ns-3 --family wsn-convergecast --catalogue scenarios --runs 20 --protocols aodv,olsr,dsdv --dry-run
```

## 5. Preflight

```bash
ns3-scenario-check preflight --family wsn-convergecast --cell wsn-49 --catalogue scenarios
```

Every cell WARNs that pause is at least the run time: the field is static,
which is the family's purpose. wsn-121 and wsn-144 WARN too that the
expected degree (about 9.5) is below 2 ln(n): [SUF12] keeps the density of
49 nodes in 140 m × 140 m at every size, so the larger fields may partition.
Compare arms paired by seed (the same field), not by absolute delivery.
Preflight has no knob for the sink or the battery: it counts `--flows`
sources (the harness runs `nNodes − 1`).

## 6. Anchors

| anchor | kind | cell | expected | floor (`anchors.toml`) |
|---|---|---|---|---|
| **wsn-single-hop** | analytic | `--nNodes=9 --areaX=24 --areaY=24 --range=35 --time=300 --pause=300 --flows=9 --cbrBps=512 --sink=0` with the family's battery, `--runs=3`, arms `aodv`, `olsr`, `dsdv` | The field's 34 m diagonal is inside the 35 m disk, so every source is one hop from the sink, the load is 0.2% of the channel, and no battery depletes (9.6 mA × 3 V × 300 s = 8.64 J of 20 J): every stock arm delivers nearly every event. | `wsn_single_hop_pdr_min = 95.0` |

```bash
ns3-scenario-check results wsn-single-hop.txt \
  --anchors scenarios/wsn-convergecast/anchors.toml --anchor wsn_single_hop_pdr_min --anchor-arms aodv,olsr,dsdv
```

Measured on ns-3.49: 99.8 to 100% for every arm and seed, every node's
residual 11.35 to 11.38 J, no first death. The anchor checks the family's
machinery (the convergecast, the battery, the mote currents), not a protocol:
[SUF12]'s own trends (BeeSensor against AODV and the ant-based arms, by size)
are BeeSensor's anchor candidate, swarm-routing/BeeSensor#120, which a
campaign on these cells reads.

## 7. Pitfalls

- **A dead node is dead.** A battery that reaches its threshold turns the
  radio off for the rest of the run; its flow stops delivering and the nodes
  that relayed through it reroute. At these currents no node depletes in
  300 s; a longer run or a lower `--energyJ` changes that.
- **The battery is the radio's only.** The currents are the CC1000's; a
  mote's microcontroller and sensors draw too, and [SUF12]'s Prowler energy
  model is not ns-3's. Absolute joules are a consistent yardstick across
  arms, not a measurement of [SUF12]'s motes.
- **802.11b is not the mote's radio.** Its MAC (DCF, RTS-free unicast with
  ACKs, unacknowledged broadcast) and its 2 Mbit/s timing are 802.11b's. A
  protocol tuned to a mote's MAC meets another medium here.
- **hwmp does not run here.** The stock `hwmp` arm needs `--standard=80211a`
  (the static-mesh family); this family's radio is 802.11b.
- **The sink is not on `##CONFIG##`.** routing-compare writes `sink=` on its
  scenario summary line (`nodes=... flows=49 sink=0`), not on `##CONFIG##`,
  so `check-scenario-configs.sh` cannot check it; the command line (`ns3-tool
  sweep --dry-run`) is its record.

## Provenance

The values come from [SUF12] §7 as recorded in swarm-routing/BeeSensor
`docs/fidelity.md`, the CC1000 datasheet and the orchestrator's decision on
swarm-routing/sim-tools#478. This page is GPL-2.0-only, like the catalogue.
