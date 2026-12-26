# Partition and merge: configure a network that splits and re-joins with ns-3

Two teams of nodes, out of radio range of each other, joined by a chain of
bridge nodes. Every 150 s the bridge withdraws or comes back, so the network
alternates between one component and two.

While it is split, half the flows have destinations that no path reaches.
That is where a protocol's failure recovery either backs off or storms, and
where a random-waypoint cell seldom looks: there a partition happens by
chance, here it is scripted. It also shows how long an arm takes to use a
path that has come back.

The family's cell is **not comparable** with the [MANET](manet.md) cells:
half the crossing traffic is lost by construction. Read it against its own
anchor.

This page shows how to run the family in ns-3 with the harness in this
repository, for any arm. The catalogue entry is
[`scenarios/partition-merge/`](../../scenarios/partition-merge/):
`preset.toml`, `preflight.toml`, `anchors.toml` and the scene in
`fixtures/`. Each value on this page comes from those files, and each value
there has its source.

## 1. What you need

- **The image** `ghcr.io/swarm-routing/ns3-dev:latest-debug`, with ns-3 and
  `ns3-build-contrib`. The steps are in
  [bring-your-own-protocol.md](../bring-your-own-protocol.md#1-install).
  Use `latest-optimized` for the full 900 s: a debug build is much slower.
- **routing-bench**, the harness module in this repository. The family has no
  `--scenario` preset: its cell passes every value on the harness's defaults.
- **The scene**, in `scenarios/partition-merge/fixtures/`: `partition.ns2`
  (the movement trace) and `partition.flows` (the flows, with the phases and
  the crossing flows in its `#` header). `python3 -m
  ns3_tool.partition_scene gen --out DIR --seed 1` writes them;
  `python/tests/test_partition_scene.py` checks that the committed files are
  what it writes, byte for byte.

## 2. The scene

| item | value |
|---|---|
| teams | 20 nodes each, random waypoint inside their own 600 × 300 m box, 1–5 m/s, pauses 0–30 s |
| gap | 800 m between the boxes (x 600 → 1400 m), at a 300 m disk range: no link crosses it |
| bridges | 3 nodes. Merged, they stand at x = 720, 960 and 1200 m and link both boxes. Split, they withdraw to x = 1000 m, 400 m from either box. They move at 20 m/s, so a transition takes about 12 s |
| phases | merged 0–150 s, split 150–300 s, merged 300–450 s, split 450–600 s, merged 600–750 s, split 750–900 s |
| flows | 10 CBR flows at 2048 bit/s (4 × 64 B/s), each to its own destination: 3 inside team A, 2 inside team B, 3 A → B, 2 B → A |
| channel | disk (`--propagation=range --range=300`), 802.11b at 2 Mbit/s |

| cell | flags | class |
|---|---|---|
| **partition-merge** | `--mobility=trace --traceFile=…/partition.ns2 --flowsFile=…/partition.flows --areaX=2000 --areaY=300 --range=300 --time=900` | stress: a field that splits and re-joins |

**Where the values come from.** The scene is a repo choice, not a published
setup: AntHocNet built it (AntHocNet #62) after two of its own bugs, a
link-failure broadcast storm and an unbounded proactive flood, that appear
only while destinations are unreachable. `preset.toml` gives the reason for
each value and marks it `chosen`. The harness's `speed`, `pause` and
`cbrBps` are printed in `##CONFIG##` but inert: the trace moves the nodes,
and the flows file sets the rates. `--areaX` and `--areaY` only record the
field.

## 3. Run it

From the root of a checkout (the image mounts it at `/src`):

```bash
docker run --rm --cpus 2 -v "$PWD:/src:ro" ghcr.io/swarm-routing/ns3-dev:latest-optimized bash -c \
  'ns3-build-contrib routing-bench=/src/ns3/routing-bench &&
   F=/src/scenarios/partition-merge/fixtures &&
   cd /opt/ns-3 && ./ns3 run "routing-compare --mobility=trace --traceFile=$F/partition.ns2 --flowsFile=$F/partition.flows --areaX=2000 --areaY=300 --range=300 --time=900 --runs=20 --protocols=aodv,olsr"'
```

`ns3-tool sweep --family partition-merge` runs the cell with the fixture
paths made absolute under the catalogue:

```bash
ns3-tool sweep /opt/ns-3 --family partition-merge --catalogue scenarios --runs 20 --protocols aodv,olsr --dry-run
```

## 4. Preflight

```bash
ns3-scenario-check preflight --family partition-merge --cell partition-merge --catalogue scenarios
```

The cell passes with three WARNs (`verdict: WARN (0 fail, 3 warn)`):
- **The trace WARN.** The degree and link-lifetime rules read
  `--speed`/`--pause`, not the trace's motion, so they are nominal.
- **The not-random-waypoint WARN.** The family is its own, validated by its
  anchor below, not by the Broch floor.
- **The path-diversity WARN.** The 10 s `--pathWindowS` exceeds the nominal
  7.5 s link lifetime, so `path_div_*` is not quotable here.

## 5. Anchor

| anchor | kind | cell | expected | floor (`anchors.toml`) |
|---|---|---|---|---|
| **partition-merge-arm** | regression | the cell at `--runs=2`, arms `aodv`, `olsr` | More than 50 %: five of the ten flows stay inside a team, so an arm that never delivers across the gap ends at 50 % at most. Measured: AODV 62.6 %, OLSR 58.2 %. | `partition_merge_arm_pdr_min = 50.0` |

No arm that only forwards can pass about 75 %: the crossing flows have a path
for half the run.

From the root of the checkout, run the anchor cell in the ns-3 tree into
`partition-merge-arm.txt`, then judge it:

```bash
F="$PWD/scenarios/partition-merge/fixtures"
cd /opt/ns-3 && ./ns3 run "routing-compare --mobility=trace --traceFile=$F/partition.ns2 --flowsFile=$F/partition.flows --areaX=2000 --areaY=300 --range=300 --time=900 --runs=2 --protocols=aodv,olsr" > partition-merge-arm.txt
ns3-scenario-check results partition-merge-arm.txt \
  --anchors "$F/../anchors.toml" --anchor partition-merge-arm --anchor-arms aodv,olsr
```

## 6. Read the split and the merge

PDR does not say whether an arm stormed or how fast it rejoined. Add
`--diag --seriesEvery=1`, which prints a `# series` line per second (the
cumulative control count and each flow's deliveries), and check the run:

```bash
python3 -m ns3_tool.partition_scene check scenarios/partition-merge/fixtures/partition.flows RUN.txt --runs 20 --strict
```

- **Bounded control.** In each split phase, after a 30 s settle, it compares
  the control rate of the second half with the first. A storm grows. It FAILs
  above 1.5 × the first half plus 1 packet/s.
- **The split is real.** It FAILs when a crossing flow delivers after the
  bridges have withdrawn: the scene is broken, not the protocol.
- **The rejoin.** It prints the time from each merge to each crossing flow's
  first delivery. With `--strict` it FAILs when one takes over 60 s.

A run whose samples do not cover the 900 s, or an arm named with `--proto`
that has none, FAILs as well. So does an arm with samples for fewer seeds than
`--runs`, the count the run was given: an interrupted batch leaves that. One sampling interval may be missing at the end:
a run sampled every second passes with its last sample at 899 s.

Measured on ns-3.49 (900 s, seeds 1 and 2, `ns3-dev:latest-optimized`):

| arm | PDR % | control while split (packets/s) | growth within a split | rejoin after a merge: median / max |
|---|---|---|---|---|
| aodv | 62.6 / 62.6 | 141–264 | 0.75–1.60 × | 16 s / 18 s |
| olsr | 58.5 / 58.2 | 24–25 | 0.99–1.04 × | 22–25 s / 41–47 s |

These are two-seed numbers, for the thresholds, not a comparison.

## 7. Pitfalls

- **AODV can trip the storm check without storming.** Its route requests come
  in bursts, so its half-against-half ratio varies by seed: the 1.60 × above
  is seed 1's first split, and the later splits stay flat. Gate your own
  protocol on the check; read the baselines' ratios as a report.
- **The oracle's loss is not zero.** While split there is no path. AntHocNet
  measured the oracle at 65.7 % on this scene. Only a store-carry-forward
  (DTN) arm can close the rest.
- **One scene seed.** Every cell replays the same scene, so the harness seeds
  vary the radio and routing randomness, not the motion or the flow start
  times. A second scene is `partition_scene gen --seed 2`: a new cell, not a
  seed of this one.
- **Fixture paths.** The harness opens `--traceFile` and `--flowsFile` from
  its own working directory (the ns-3 tree under `./ns3 run`), so pass
  absolute paths. `sweep --family` and `check-scenarios.py --commands` do.

## Provenance

This page, `scenarios/partition-merge/` and
`python/ns3_tool/partition_scene.py` were adapted from
swarm-routing/AntHocNet:
- `docs/benchmarks/scenarios/partition-merge.md`;
- `tools/bench/partition_scene.py` and its self-test (MIT OR GPL-2.0-only,
  ported unchanged in the scene it writes and the checks it makes);
- `tools/checks/check-partition.sh`.

The data and this page are GPL-2.0-only; the generator stays dual-licensed.
The flows file's first line still names the generator's AntHocNet path, so
the scene is byte-identical to AntHocNet's.
