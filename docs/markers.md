# The marker-line contract

`routing-compare` (and its alias `anthocnet-compare`) prints its results as
marker lines on stdout: a line that starts with `##NAME##`, then fields. The
readers in [`python/ns3_tool/`](../python/ns3_tool/) and
[swarm-routing/benchmarks](https://github.com/swarm-routing/benchmarks)'
validator consume them, so their shape is a contract (golden rule 11): fields
are only appended; removing a field or changing its meaning bumps the contract
version and updates the readers and `benchmarks`' parsers in the same change.

The machine-readable contract is `benchmarks`'
[`schemas/markers/v<N>.json`](https://github.com/swarm-routing/benchmarks/tree/main/schemas/markers)
(vendored here under `python/tests/benchmarks/`). This page is the human
description of what the harness prints and which lines are results.

The satellite harnesses `isl-grid` and `leo-walker` (#5) print a `##RUN##` line
of their own shape, the one AntHocNet's committed `sat-*`, `leo-*` and `sagin-*`
cells have (`##RUN## <seed> <arm> pdr delay delay99 kbps nrl nrlBytes jitter`),
and none of the other lines below, except two: `leo-walker` opens with one
`##CONFIG## harness=leo-walker` line of its parameters, and an arm may write a
`##CONFIG## attr` line for itself (`Arm::EmitConfig()`: the stock `aodv` arm's,
from ns-3.49): see
[`ns3/routing-bench/README.md`](../ns3/routing-bench/README.md)
"Inter-satellite links" and "A moving constellation".

## Version

Today's output is **contract v1**: there is no `##HARNESS## version=<n>` line
yet (#3), and v1 does not require one. Version 2 (#79) adds that line, makes
the harness print `##BENCH##` and `##DIAG##` itself, and records the positional
fields of `##PERF##` below.

## Stability

From ns3-tools **v1.0.0** (maintainer decision 2026-11-13, `docs/roadmap.md`),
contract v1 as this page describes it and the `ns3-tool` CLI (`compare`,
`sweep`, `diagnose`, `scaffold`, and the console scripts kept as aliases) are
**frozen**: marker fields, marker lines, commands and options are only
appended. Removing one, or changing what one means or its units, is a
breaking change: it waits for the next major release (v2.0.0, contract v2,
#79), which says what changed and how to migrate, and moves `benchmarks`'
schema in step. Until then a replacement is added beside the old field or
option, and the old one keeps working.

## Results and cost

Every line below except `##PERF##` is a **result**: for a fixed seed it is
byte-identical run to run (org rule 5), and comparisons pair it by seed (org
rule 6). `##PERF##` is **cost**: CPU and wall time differ between two runs of
the same seed by nature. So:

- the determinism gate (`.github/workflows/ns3.yml`, `determinism:`) runs with
  `--perf=0`, and `tools/checks/check-perf-markers.sh` proves that `--perf`
  adds `##PERF##` lines and changes no other byte (two same-seed runs minus
  `##PERF##` are identical, and equal to the `--perf=0` run);
- no reader compares `##PERF##` between cells: `bench_parse` passes it through
  verbatim under the compare table and `--control` reads `##RUN##` only
  (`python/tests/test_perf.py` checks every fixture cell with `##PERF##` lines
  added); the one reader that pools it across cells is the campaign cost
  estimate (`python/ns3_tool/cost.py`, ns3-tools#95), which predicts
  runner-minutes for `ns3-campaign plan` and its `dispatch` budget guard and
  never feeds a verdict; `ns3-campaign verdicts` reads it within each cell
  only, printing per arm the CPU s per simulated s (`cpu_s` over the
  `##CONFIG##` `time=`) and events/s as median [min..max] across seeds, on
  stderr after the verdicts, labelled descriptive, unpaired and noisy, never a
  verdict or an exit code, and nothing at all for a cell without `##PERF##`
  (ns3-tools#91);
- the workflow-written lines `##ARGS##` and `##PROV##` are not harness output
  either: they describe how a cell was run, not what it measured.
- the livelock watch (`--livelockEvents`, NS3-001) adds no marker and no
  `##CONFIG##` field: a run it does not stop prints the same bytes as with it
  off, and a run it stops prints no row, only one `routing-bench: livelock:`
  line on stderr, and fails (exit 70; `ns3/routing-bench/README.md`
  "Failing fast on a livelock").

Across ns-3 releases a seed draws the same scenario: node placement, movement
and the flows' start times are pinned to streams that do not depend on how
many streams the release's devices take (swarm-routing/AntHocNet#1222; the
layout is in [`ns3/routing-bench/README.md`](../ns3/routing-bench/README.md)
"The same field on every ns-3 release"). Result lines can still differ between
releases wherever ns-3 itself behaves differently, so a cell pins its image
and two releases are compared by seed, never row for row.

## The lines, per seed and arm

For each arm (in `--protocols` order) and each seed `firstRun..firstRun+runs-1`
the harness runs one simulation and prints, in this order (some only under a
flag or a condition, absent rather than zero when they do not apply):

| Marker | Fields | When |
|--------|--------|------|
| `##DROPID##` | `<seed> <arm> key=value ...`, with `hopsMean= hopsN= [hopsDup=]` and the terminal-fate partition `delivered= term*= unseen=` (below) | UDP runs |
| `##REINJ##` | `<seed> <arm> key=value ...` | arms whose measurement keeps the re-injection books |
| `##DIAG##` | `<seed> <arm> attack key=value ...` | `--blackhole`/`--grayhole` (below) |
| `##RUN##` | `<seed> <arm> pdr delay delay99 thrput nrl jitter off50 off90 nrl_bytes` | always; positional, the row pairing uses |
| `##HOLD##` | `<seed> <arm> (count mean_ms max_ms)...` | arms with pending-queue instrumentation |
| `##AIR##`, `##ENERGY##` | `<seed> <arm> ...`; `##ENERGY##` ends in the residual mean with `--energySource` (below) | the energy model on (`--energyJ` > 0) |
| `##GOODPUT##` | `<seed> <arm> goodput_kbps` | always |
| `##ROUTE##` | `<seed> <arm> ...` | UDP runs whose data the path hook reads (below) |
| `##PERF##` | `<scenario> <arm> <seed> <cpu_s> <wall_s> <events> <maxrss_kb>` | `--perf` (default on) |

After every arm and seed: `##MATCH##` and `##COMMON##` (per seed, across arms),
the summary table and `# stddev` lines. Before the runs: `##CONFIG##`
(`key=value`).

### How `delay99` is read

`delay99` (`##RUN##`, and the matched value of `##MATCH##`) is read from
FlowMonitor's delay histogram, in bins of 1 ms, over the packets received
(`##MATCH##`: over the smallest count of the arms in that seed):

- **The rank is rounded down.** It is the first bin at which the running count
  reaches `floor(0.99 * received)`. The usual nearest-rank percentile rounds up.
  The two agree when `received` is a multiple of 100; otherwise this one is one
  packet lower, so `delay99` is the same or smaller, never larger.
- **The value is the bin's middle** in `routing-compare` (`x.5` ms), and the
  bin's upper edge in `isl-grid` and `leo-walker`.
- **Few packets make it unreliable.** With one packet the rank is 0:
  `##RUN##` prints the first bin, whatever that packet's delay, and `##MATCH##`
  prints `na`. With a few hundred, one packet can move the value by more than
  200 ms. In three cells of published size (about 1900 to 16700 packets) it
  moved a row by 27 ms at most and changed no comparison between arms ([#549](https://github.com/swarm-routing/sim-tools/issues/549)).

This is contract v1, so every published `delay99` is read this way, and stays
so. Contract v2 takes the nearest rank, rounded up
([#549](https://github.com/swarm-routing/sim-tools/issues/549)).

### Reading a TCP cell

Under `--transport=tcp` every flow is a saturating `BulkSend` (#63), not the
CBR OnOff of `--transport=udp`: the offered load is whatever TCP can push, and
`--cbrBps` and `--offTime` set no rate (they stay in `##CONFIG##`;
routing-compare warns on stderr when either is given, NST-002, #485). The
`##RUN##` columns change meaning with it:

- `pdr`: TCP retransmits until it succeeds, so FlowMonitor's sent packets
  include the retransmissions and `pdr` is not a delivery ratio;
- `thrput`: IP bytes received, retransmitted segments included, not goodput;
- `nrl`: its per-delivered-packet denominator grows with the saturating
  traffic, which flatters the arm that moves the most segments.

The headline of a TCP cell is `##GOODPUT##` (application bytes delivered,
kbit/s). A TCP cell is not a variant of a UDP cell at the same `--cbrBps`.

### Reading an arm that is not unicast routing

Two readings assume an arm that forwards data hop by hop over unicast and
spends control packets to find its routes (#351):

- **NRL** (`##RUN##` `nrl`, and `nrl_bytes`) counts routing *control*
  packets (bytes) per delivered data packet (byte). An arm that sends no
  control traffic, a flood for instance, reads 0 by definition, however
  many data copies it sends. Its cost is the channel occupancy: `##AIR##`
  `<seed> <arm> txS rxS ccaS busyPct`, the last field the percentage of
  node-time the medium was busy, compared between arms by seed.
- **The drop book** (`##DROPID##` and the `# drops` line: pdr + route +
  queue + mac + chan + ttl = 100 % of offered packets) counts one data
  transmission received at most once per hop; `chan` is the residual of
  `hopTx - hopRx` after the other causes. Under broadcast forwarding every
  reception counts as a hop received, so `hopRx` exceeds `hopTx` and `chan`
  and the sum go far negative (about -7800 % for a toy flood). The bytes
  stay as they are (contract v1); `ns3-tool diagnose` prints `n/a` for that
  arm's `chan` and `sum` and a warning line with the raw values whenever
  `hopRx` exceeds `hopTx` or a cause is below -100 %. PDR still reads as
  for any arm; the other causes count events on every copy, so read them
  with care.

## `##DROPID##`: the per-delivery hop mean of each seed (`hopsMean`)

Every `##DROPID##` line (every arm and seed of a UDP run) ends in the seed's
hop count over delivered data (sim-tools#476):

```
##DROPID## <seed> <arm> hopTx=... ... hopsMean=<mean> hopsN=<n> [hopsDup=<n>]
##DROPID## 2 aodv hopTx=... unackedRx=0 pqSilent=75 pqEcb=1201 hopsMean=1.5392 hopsN=612 hopsDup=0
```

| Key | Meaning |
|-----|---------|
| `hopsMean` | mean hop count over every data delivery at a sink (IP `LocalDeliver`), duplicate copies included, from the delivered packet's IP TTL (802.11s: the mesh hops), 4 decimals; `0.0000` when nothing was delivered. The same value, in the same format, as the last column of `##ROUTE##` (#217), so where that line is written the two are equal |
| `hopsN` | the deliveries `hopsMean` averages over (duplicates included) |
| `hopsDup` | of those, the deliveries of a `(flow, seq)` delivered before (#386's duplicate copies); only when every delivery of the seed was identified by `(flow, seq)` (UDP with the application's `SeqTsSizeHeader` right after the UDP header at the sink), absent otherwise (absence, not zero: #382) |

The seeds' `hopsMean` average to the job mean `# paths <arm> ... hopsMean=`,
which rounds to 2 decimals. `hopsMean` is a per-*delivery* mean: an arm that
delivers a second copy of a packet at another hop count pulls it towards the
copy. The per-*packet* mean needs each packet's hop count (`##COMMON##` keeps
one per `(flow, seq)`, the last delivery's); `hopsDup` says how many
deliveries separate the two (`hopsN - hopsDup` packets).

Unlike `##ROUTE##`, these keys do not need the path hook to recognise the
arm's data on every hop, so they are written whether or not `##ROUTE##` is
(which arms it covers: below). Read them through the reader:

```bash
python3 python/ns3_tool/bench_parse.py --get hopsMean --from dropid --proto termite CELL   # "<seed> <value>" per seed
```

They are appended at the end of the line under contract v1 (golden rule
11): `##DROPID##` is free-form in `benchmarks`' `schemas/markers/v1.json`, no
existing key changes meaning, every other line is byte-identical, and TCP runs
(no `##DROPID##`) are unchanged.

## `##DROPID##`: each packet's terminal fate, for every arm

The drop book's causes (`# drops`, and `macDrops`, `hopLoss` on `##DROPID##`)
count loss *events*. The per-packet book (AntHocNet #761) follows every
offered data packet by its `(flow, seq)` key through the IP and MAC traces and
keeps the last thing that happened to it, so each packet ends in exactly one
class. Since sim-tools#475 the harness keeps that book for every arm of a UDP
run and writes it on every `##DROPID##` line, so the TTL-expiry and MAC shares
are measured per seed for any arm:

```
##DROPID## <seed> <arm> ... hopsMean=<mean> hopsN=<n> [hopsDup=<n>] delivered=<n> termMac=<n> termRoute=<n> termTtl=<n> termOther=<n> termTx=<n> termAtNode=<n> unseen=<n> [termAttack=<n>]
##DROPID## 2 aodv hopTx=... unackedRx=0 pqSilent=192 pqEcb=778 hopsMean=1.2831 hopsN=219 hopsDup=0 delivered=219 termMac=0 termRoute=778 termTtl=0 termOther=0 termTx=61 termAtNode=192 unseen=0
```

| Key | The offered packets that ... |
|-----|------------------------------|
| `delivered` | reached a sink (distinct `(flow, seq)` keys; a copy counts once) |
| `termMac` | were last dropped by the MAC at its retry limit |
| `termRoute` | were last dropped at IP for want of a route (`DROP_NO_ROUTE`, `DROP_ROUTE_ERROR`: a pending-queue drop, for instance), or were refused at their source with no route and never entered IP (the sends an arm reports through `AdjustCounts`, OLSR's #510) |
| `termTtl` | were last dropped at IP with the TTL spent |
| `termOther` | were last dropped at IP for another reason |
| `termTx` | were last seen handed to a radio and never again: lost on the channel, or dropped in an interface queue (the channel pool) |
| `termAtNode` | were last seen at a node and never again: still queued when the run stopped, or shed with no trace (attributed to no cause) |
| `unseen` | were offered (FlowMonitor) but seen by no hook: `0` when the books agree; negative means a packet was booked twice (`ns3-scenario-check` FAILs that) |
| `termAttack` | were last dropped by a `--blackhole`/`--grayhole` attacker; only with an attacker |

The partition closes per seed: `delivered + termMac + termRoute + termTtl +
termOther + termTx + termAtNode + unseen [+ termAttack]` equals the offered
packets (the `##RUN##` PDR's denominator). The TTL-expiry share of a seed is
`termTtl` over that sum, the MAC share `termMac` over it. On the arms with a
pending queue the partition agrees with #229's books: AODV's `termRoute`
equals `pqEcb` and `termAtNode` `pqSilent` where no other loss occurs.

Where the fields sit depends on whether the arm asked for the book
(`Measurement::TrackPacketFate()`, the adaptive arms):

- **An arm that asked** (#761) has them after `unackedRx`/`pqSilent pqEcb`,
  preceded by `recovered=` and `recoveredPkts=` (the losses its re-injections
  undid, in events and in packets), and its drop book's `mac`, `route`, `ttl`
  and `chan` count these packets instead of loss events. Its line is
  unchanged by sim-tools#475.
- **Every other arm** has them appended at the end of the line, after the
  hop fields, without `recovered=`/`recoveredPkts=`; its drop book, `overlap`
  and every other line keep their event meaning, byte for byte.

**An arm may book a packet's fate itself** (sim-tools#501). A protocol that
drops a data packet for a reason the IP traces cannot see, on its own
header's hop limit for instance (it reaches IP as an `ERROR_NOROUTETOHOST`
error callback, which reads `termRoute`), calls
`Measurement::BookPacketFate(ip, p, PacketFate::Ttl)` (or `Route`, `Mac`,
`Other`) from that drop. The packet, keyed by `(flow, seq)` as every other
hook keys it (off the source's tag for an arm with its own header after UDP,
#474), then lands in `termTtl` (`termRoute`, `termMac`, `termOther`): the
booking replaces the generic fate the same drop leaves (the L3 `Drop`
trace's reason, whether it fires before or after the call), the packet is
counted once, and any later sign of it (on the medium, at a node, re-injected)
wins as before. The call writes the book only (no event, no traffic), so an
arm that never calls it keeps every line byte for byte, and the `##DROPID##`
line keeps its shape: the same keys, in the same places, with the booked
packets in the class the arm named. The event books (`# drops`, `macDrops`,
`hopLoss`) still count the drop by its L3 reason, except on an arm that asked
for the book, whose drop-book columns come from the partition.

They are written where the book keyed at least one of the arm's data packets,
or where no offered packet entered IP (a measured zero); an arm whose data the
book cannot read (a header between IPv4 and UDP: below) has none (absence,
not zero: #382). For an arm with its own header after UDP the key comes from
the source's packet tag (#474). Read them through the reader:

```bash
python3 python/ns3_tool/bench_parse.py --get termTtl --from dropid --proto termite CELL   # "<seed> <value>" per seed
```

Contract v1 (golden rule 11): the fields are appended, no key changes meaning,
an arm that asked keeps its line byte for byte, and keeping the book connects
trace sinks only, so no simulation event changes: on `main`'s paper, `--sink`
(converge), fanet and 802.11a static-mesh (hwmp) cells and an attacked cell,
every line but `##DROPID##` and `##PERF##` is byte-identical, `##PERF##`
differs only in CPU and wall time and peak RSS (its event counts are equal),
and every `##DROPID##` line is identical up to the appended suffix.

## `##ROUTE##`: which arms it covers

```
##ROUTE## <seed> <arm> setupMedS setupMaxS flowsNoDelivery pathChg pathLifeMedS pathLifeN pathHopsMean hopsMean
```

The path hook (#294 item 4) records, for every data packet, the nodes that
handed it to a radio at the IP layer, keyed by `(flow, seq)`: `flow` the
source address and UDP source port, `seq` the application's sequence number.
It reads that key on every hop, so `##ROUTE##` is written for an arm when its
data leave IP as **UDP to the data port right after the IPv4 header**, with
the application's `SeqTsSizeHeader` next (the stock arms; hwmp through its
mesh hops) **or any header of the arm's own after the UDP header, removed
before the sink** (Termite's, swarm-routing/Termite#95). For the second kind the
harness tags each data packet at the source application with its sequence
number (an ns-3 packet tag: never on the wire, no event changes) and reads the
tag where the `SeqTsSizeHeader` is not right after UDP (#474); no arm is
named.

Not covered: an arm that puts its header **between IPv4 and UDP** (the
GPSR family): the harness's data predicate does not recognise its data on a
hop, so it has no row (absence, not zero: #382), as with the attackers'
tap (#466). Under TCP there is no `(flow, seq)` and no row. Arms without
`##ROUTE##` still have the per-seed `hopsMean` on `##DROPID##` (#476) when
their data reach the sink as UDP.

Adding the tag changed no byte of an arm the hook already read (checked on
main's standard cells: random, paper, TCP, hwmp); for an arm with its own
header after UDP, the line appears where it was absent, so this is an
addition under contract v1.

## `##PERF##`: what one run cost

```
##PERF## <scenario> <arm> <seed> <cpu_s> <wall_s> <events> <maxrss_kb>
##PERF## paper olsr 3 0.404 0.409 4302 -
```

| Field | Meaning |
|-------|---------|
| `scenario` | `--scenario` (`-` when none was given) |
| `arm`, `seed` | the run, as in its `##RUN##` row |
| `cpu_s` | user + system CPU seconds of the process during this run (`getrusage(RUSAGE_SELF)` delta), 3 decimals |
| `wall_s` | wall seconds of this run (steady clock delta), 3 decimals |
| `events` | events the ns-3 simulator executed in this run (`Simulator::GetEventCount()`, read before `Simulator::Destroy()`); events/s is `events / wall_s` |
| `maxrss_kb` | the process's peak resident set in kB (`ru_maxrss`), **only when the process runs a single arm**; `-` otherwise |

`maxrss` is a process-lifetime peak, so with two arms in one process the second
arm's number would include the first's. It is printed only when the arm has
its process to itself: one arm in `--protocols`, or every arm under
`--isolateArms` (the default since ns3-tools#198, each arm in its own worker
process); with several seeds of that arm it is the peak up to that seed. With
`--isolateArms=0` and several arms it is `-`.

Read it through the reader, never by column position:

```bash
python3 python/ns3_tool/bench_parse.py --get row --from perf --proto olsr CELL     # scenario seed cpu_s wall_s events maxrss_kb
python3 python/ns3_tool/bench_parse.py --get maxrss_kb --from perf --proto olsr CELL
```

`bench_parse.parse_perf()` returns each line as a dict (plus `events_per_s`).
It also reads AntHocNet's older per-process form,
`##PERF## <scenario> all <wall_s> <maxrss_kb>` (swarm-routing/AntHocNet#131,
written by its `run-scenarios.py` around one process that ran every arm): the
arm is `all` and seed, CPU and events are absent. The two forms differ in field
count (7 against 4), which is how the reader tells them apart.

These numbers are descriptive and noisy: they depend on the runner's CPU and
load. Compare them only between cells run on the same kind of runner, and never
gate on them. To see *where* the time or memory goes, profile one cell
([profiling.md](profiling.md)).

### Why this is not a version bump

`routing-bench` never printed `##PERF##` before, and contract v1 lists `PERF` as
free-form, so the new line is an addition that every v1 reader and `benchmarks`'
v1 validator accept. Its positional fields enter the machine-readable contract
with v2 (#79; the matching `schemas/markers/v2.json` entry is
swarm-routing/benchmarks#33).

## `##CONFIG##`: the failure schedule (`--failures`)

A run under scripted failures (`--failures=<file>`, #128;
[`ns3/routing-bench/README.md`](../ns3/routing-bench/README.md) "Scripted
failures") names its schedule with two keys. They are appended to the end of
the first `##CONFIG##` line, after `isolateArms=`:

```
##CONFIG## scenario=- nNodes=5 ... protocols=aodv,olsr isolateArms=1 failures=scenes/rt3.failures failuresSha256=3f0c…
```

| Key | Meaning |
|-----|---------|
| `failures` | the `--failures` path, as given on the command line |
| `failuresSha256` | SHA-256 of the file's bytes, 64 lowercase hex digits: two cells ran under the same failures when this matches, whatever the path |

The keys are printed only with `--failures`. Without it, the `##CONFIG##` line
and every other line are byte-identical to the harness before #128, so this is
an appended field under contract v1, not a version bump (golden rule 11). The
failures add no marker: their effect shows in the result lines, and with
`--diag --seriesEvery` in the `# series` lines.

## `##CONFIG##`: the `aodv` arm's no-route ICMP mode (NS3-008)

Where ns-3 answers a no-route failure with an ICMP error (ns-3.49 on,
`Ipv4L3Protocol::SendIcmpNoRoute`), a run that lists the `aodv` arm prints one
more `##CONFIG##` line, among the arms' lines after the module-level ones:

```
##CONFIG## attr routing-bench::aodv::IcmpNoRoute=veto-all
```

`veto-all`: the arm's guard stops every no-route error, which is ns-3.48's
behaviour (NS3-008, swarm-routing/sim-tools#510,
[`ns3-rcapa/ns3-rcapa-aodv-icmp-flood.md`](ns3-rcapa/ns3-rcapa-aodv-icmp-flood.md);
maintainer decision 2026-12-10). An `aodv` cell on ns-3.49 without the line
ran under nsnam/ns-3-dev!3101's rules (routing-bench up to v1.2.x), whose
AODV rows are not comparable with this one's or with ns-3.48's. On ns-3.48
and earlier the line is not printed and every line is as before, and a run
that does not list `aodv` has no line. It is an appended line under contract
v1 (golden rule 11): it adds a `##CONFIG## attr` line, the form the module
dumps already use, and changes no field.

## Packet-dropping attackers (`--blackhole`, `--grayhole`)

A run with attackers (sim-tools#127;
[`ns3/routing-bench/README.md`](../ns3/routing-bench/README.md)
"Packet-dropping attackers") adds three things, each only when an attacker is
set. Without one (no flag, or `--blackhole=` and `--grayhole=` empty) every
line is byte-identical to the harness before #127.

**`##CONFIG##` keys**, appended to the end of the first line, after
`isolateArms=` and any `failures=` keys:

```
##CONFIG## scenario=- nNodes=30 ... protocols=aodv isolateArms=1 blackhole=12,15 grayhole=18 grayholeDrop=0.5
```

| Key | Meaning |
|-----|---------|
| `blackhole` | the blackhole node ids, ascending, comma-separated; only with blackholes |
| `grayhole` | the grayhole node ids, likewise; only with grayholes |
| `grayholeDrop` | the grayholes' drop probability, as given on the command line |

**One `##DIAG##` line per seed and arm**, after `##REINJ##` and before
`##RUN##`, under UDP and TCP alike:

```
##DIAG## <seed> <arm> attack relayed=<n> dropped=<n> relayedPkts=<n> offered=<n>
##DIAG## 3 aodv attack relayed=812 dropped=812 relayedPkts=809 offered=2310
```

| Field | Meaning |
|-------|---------|
| `attack` | the kind of the diagnostic: the first word after the arm, so other diagnostics can share the marker |
| `relayed` | data packets an attacker was asked to forward (events: a packet that loops through an attacker twice counts twice) |
| `dropped` | of those, the ones it dropped: all of them for a blackhole |
| `relayedPkts` | distinct data packets that reached an attacker as a relay |
| `offered` | data packets offered (FlowMonitor's transmitted count, the PDR denominator) |

The share of the traffic routed through the attackers is `relayedPkts /
offered`; `ns3-tool diagnose` prints it. `##DIAG##` is the free-form
diagnostic marker of contract v1 (`benchmarks`' `schemas/markers/v1.json`), so
an attacked cell validates as v1; contract v2 (#79) is where the harness's own
`##DIAG##` lines get a schema.

**The `attack` drop cause.** An attacker's MAC acknowledges the hop and its IP
layer never sees the packet, so the drop book counts the hop as received and
the packet under a cause of its own:

- `##DROPID##` ends in ` attackDrops=<n>` (the packets the attackers
  dropped). Every existing field keeps its v1 meaning: `hopRx`, `hopLoss =
  hopTx - hopRx` and `unackedRx = hopRx - ackedHops` are the IP layer's raw
  counts. The identity carves the attackers' drops out of the hop-loss pool:
  `chan` is `hopLoss - attackDrops` minus the other causes, `macLost` reads
  `hopRx + attackDrops - ackedHops` as the unacked arrivals (an attacker's
  ACKed hop is not an ACK lost), and `overlap = macLost + queue + attackDrops -
  hopLoss` stays exactly `-chan` in counts. An arm that keeps the per-packet fates also ends its fate partition in
  ` termAttack=<n>` (the distinct packets whose last fate was an attacker's
  drop), before ` attackDrops=`.
- `# drops` ends in ` attack=<pct>`, after its `[...]` group, and `sum` is
  `pdr + route + queue + mac + chan + ttl + attack`.

`ns3-scenario-check results` holds the identity with the sixth cause and
checks the attack itself: no attack line, key or cause on a cell whose
`##CONFIG##` names no attacker (must-not-fire), and on one that does, an
attack line for every seed of every arm, books that hold (`dropped <=
relayed`, `relayedPkts <= relayed` and `<= offered`, `dropped == relayed`
with blackholes only), and a FAIL for an arm whose attackers dropped nothing
over every seed (must-fire: an attack that drops nothing is a broken scene).
`preflight --blackhole/--grayhole` refuses what the harness refuses and FAILs
a scene where no flow has an attacker other than its own endpoints (an
attacker never drops its own flow).

All of this is appended under contract v1, not a version bump (golden rule
11): the keys, the `##DROPID##` field and the `# drops` cause exist only on an
attacked run, no existing field changes meaning, and `overlap`'s new term is
zero on every other run.

## `##CONFIG##`: the battery (`--energySource`)

A run with `--energySource` (#453;
[`ns3/routing-bench/README.md`](../ns3/routing-bench/README.md) "A battery an
arm reads") gives every node an ns-3 `BasicEnergySource`, which the energy
markers do not read: `##ENERGY##`, `##AIR##` and `# energy` stay the
harness's accounting (#209). It names the battery with six keys, appended to
the end of the first `##CONFIG##` line, after any attacker keys:

```
##CONFIG## scenario=- nNodes=20 ... protocols=aodv isolateArms=1 energySource=1 energyJ=20 voltageV=3 txCurrentA=0.38 rxCurrentA=0.313 idleCurrentA=0.273
```

| Key | Meaning |
|-----|---------|
| `energySource` | `1`: every node has a source |
| `energyJ` | each source's initial energy (J), `--energyJ` |
| `voltageV` | its supply voltage (V), `--voltageV` |
| `txCurrentA`, `rxCurrentA`, `idleCurrentA` | the radio currents (A) it is drained with, `--txCurrentA`, `--rxCurrentA`, `--idleCurrentA` (also CCA-busy and switching) |

The keys are printed only with `--energySource`. Without it nothing is
installed and every line is byte-identical to the harness before #453: an
appended field under contract v1, not a version bump (golden rule 11). With
it, for an arm that does not read the battery and until a source depletes,
every line but `##CONFIG##`, `##PERF##` and the residual mean appended to
`##ENERGY##` (below) is the run's without it (an arm
that reads it gets a fraction instead of NaN, which may change its rows); a
source that reaches its low-battery threshold turns
its radio off, which shows in the result lines.

**`##ENERGY##` ends in the residual mean** with `--energySource` (#478):

```
##ENERGY## <seed> <arm> <energy_j> <energy_per_pkt_j> <energy_per_bit_j> <res_sd_j> [<res_mean_j>]
##ENERGY## 1 aodv 77.857 0.032907 6.4271e-05 0.003 11.349
```

`res_mean_j` is the mean, over the nodes, of the energy left (J, 3 dp), from
the same accounting as `res_sd_j` (initial energy minus what the radio drew).
With a battery each node's energy left is floored at 0 (a depleted radio's
last period can be booked past the battery), in `res_sd_j`, `res_mean_j` and
`# energy` alike; without one the books are unchanged. With `res_sd_j` and
the `##CONFIG##` key `energyJ` it gives [SUF12]'s lifetime per seed, in %:
`100 * (res_mean_j - res_sd_j) / energyJ`
([https://doi.org/10.1016/j.ins.2012.02.024](https://doi.org/10.1016/j.ins.2012.02.024) §8.1;
`ns3-bench-parse --get lifetime_pct --from energy`). The field is written only
with `--energySource`, so every `##ENERGY##` line without it keeps its four
fields: appended under contract v1, every existing cell byte-identical.
