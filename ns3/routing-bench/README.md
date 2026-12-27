# routing-bench — the protocol-agnostic comparison harness module

> **Moved from [`swarm-routing/AntHocNet`](https://github.com/swarm-routing/AntHocNet)
> `ns3/routing-bench/`** (swarm-routing/ns3-tools#2), unchanged: GPL-2.0-only,
> as there. The module name stays `routing-bench`, so every arm module that
> ships a `helper/<module>-bench-arms.cc` (AntHocNet's `anthocnet`, `aomdv`,
> `gpsr`, `oracle`, `adaptive`) keeps registering against it. Issue numbers
> below without a repo are AntHocNet's.

`routing-bench` is the ns-3 module that holds the comparison harness, so
the harness builds without AntHocNet
([ADR-0027](https://github.com/swarm-routing/AntHocNet/blob/main/docs/adr/0027-the-comparison-harness-is-protocol-agnostic.md),
epic [#764](https://github.com/swarm-routing/AntHocNet/issues/764)). It links
only stock ns-3 and names no protocol of its own. Arm modules depend on it;
it depends on none of them.

## What is here

| file | what |
|---|---|
| `model/routing-bench-arm.h/.cc` | the `Arm` contract, `RunContext`, `RunCounts`, `Measurement` (what an arm may touch of the run's measurement) and the `ArmRegistry` (#766) |
| `model/routing-bench-run.cc` | one (seed, arm) run: the world (scenario presets, mobility, channels, devices, traffic), stream pinning, the measurement (FlowMonitor and the trace sinks, the drop book, route stability, the identity-matched set, energy) and `RunOne` (#767) |
| `model/routing-bench-harness.cc` | the command line, the runs over seeds and arms, and the summary and marker output: `bench::RunHarness()` |
| `model/routing-bench-internal.h` | what those two share (`Params`, `Result`, `RunOne`, the defaults); not part of the API |
| `model/arm-isolation.h/.cc` | `--isolateArms` (default on, ns3-tools#198): every arm runs in its own worker process, forked from one zygote made before the harness allocates anything; not part of the API |
| `model/urban-obstacle-loss-model.h/.cc` | the urban building-shadowing channel (#488, #580), Sommer et al.'s obstacle model |
| `model/source-refusal-counter.h/.cc` | the #510 fallback that counts the sends OLSR refuses at the source |
| `model/livelock-watch.h/.cc` | the livelock watch (`--livelockEvents`, NS3-001): a `Scheduler` decorator that stops a run once too many events have run at one simulated instant |
| `model/failure-schedule.h/.cc` | scripted node and link failures (`--failures`, ns3-tools#128): the schedule's reader and checks, the channel's `FailureLossModel`, and the events applied to a run |
| `model/packet-dropper.h/.cc` | packet-dropping attackers (`--blackhole`, `--grayhole`, sim-tools#127): the attacker sets' reader and checks, and the tap on an attacker's wifi devices that drops the data it is asked to forward |
| `model/isl-grid.cc`, `model/satellite-harness.h` | the ISL torus harness (`isl-grid`, sim-tools#5): the +Grid of point-to-point links, its traffic, its three cells (a scripted break, removed links, a loaded corridor) and its output: `bench::RunIslGrid()` |
| `model/leo-walker.cc` | the moving constellation (`leo-walker`, sim-tools#5; ns-3 >= 3.48): a Walker shell serving ground stations, its handovers and failures, the space-air-ground layer (`--sagin`) and its output: `bench::RunLeoWalker()` |
| `model/leo-geo-greedy.h/.cc` | `leo-walker`'s own control arm, `geo-greedy`, and the location service it reads; registered by that harness only |
| `model/satellite-common.h/.cc` | what the satellite harnesses share: the measurement on wired links, the arm list from the registry and its refusals, the livelock watch around a run, and the count of the deliveries FlowMonitor skips because AODV rewrote their source (NS3-009); not part of the API |
| `model/icmp-error-guard-routing.h/.cc` | the ICMP no-route guard (NS3-001): a decorator around any `Ipv4RoutingProtocol` that applies nsnam/ns-3-dev!3101's suppression rules, or vetoes every no-route error (`IcmpNoRouteMode::VetoAll`, NS3-008) |
| `helper/icmp-error-guard-helper.h/.cc` | `IcmpErrorGuardHelper`: wraps whatever another `Ipv4RoutingHelper` creates in the guard, and sums its counters |
| `helper/stock-arms.h/.cc` | `RegisterStockArms()`: `aodv` (behind the ICMP no-route guard, every no-route error vetoed, NS3-008), `olsr`, `dsdv` and `hwmp` (with its 802.11s devices) |
| `examples/routing-compare.cc` | the program |
| `examples/anthocnet-compare.cc` | the same program under its original name (ADR-0027 §4), kept at least through v3.x |
| `examples/isl-grid.cc`, `examples/leo-walker.cc` | the satellite programs on the same generated arm list; one is not built where another module still ships its own of that name (AntHocNet's releases up to this move), nor `leo-walker` before ns-3.48 |
| `examples/CMakeLists.txt` | finds the arm modules installed beside it and generates `arms-generated.cc` (#768) |
| `test/routing-bench-test-suite.cc` | registry rules, the stock arms, that every stock arm's rows are the same alone and after other arms and a reshaped heap, the ICMP no-route guard (nsnam/ns-3-dev!3101's test in both modes; a partitioned AODV network that livelocks on ns-3.49 unguarded and runs guarded; an AODV relay drop whose source gets ICMP errors under !3101's rules and none under `veto-all`, NS3-008; the `aodv` arm's mode on `##CONFIG##` where ns-3 sends the error), that the field a seed draws does not follow the devices' stream count (swarm-routing/AntHocNet#1222), and the livelock watch (a zero-time storm fails fast, isolated and not; the stock arms' output is byte-identical with it on and off), and `--failures` (on a five-node chain, a relay shutdown, a relay crash and a link down each stop delivery for aodv, olsr and dsdv, which recovers after the restart; the same schedule gives the same bytes; an empty schedule changes only its `##CONFIG##` keys; a bad file is refused with its line), and the attackers (on the same chain, a blackhole relay stops delivery for aodv, olsr, dsdv and hwmp and books every loss under `attack`, a grayhole lowers it, a blackhole at the flow's endpoints changes no row; the same attackers give the same bytes, isolated or not; an empty set changes no byte; a bad set is refused), and `--energySource` (an arm reads every node's battery, below full and within the unlogged span of the accounting; without it no node has one; the rows and energy markers of the stock arms and the chain are identical with it and without it while no source depletes; a battery that depletes turns the radios off and costs delivery; refused with `--energyJ=0`), and the WSN convergecast's options (with `--sink`, `--flows` >= nNodes makes every node but the sink a source and a smaller `--flows` keeps nodes 0 to flows-1; `##ENERGY##` ends in the residual mean only with `--energySource`, equal to `# energy`'s), and `isl-grid` (on a 3x3 torus aodv and olsr deliver, the same seed prints the same bytes, an arm's rows are the same alone and beside another; an unknown arm, hwmp and dsdv are refused before any run; the livelock watch ends a storm) (`./test.py -s routing-bench`) |

The other arms live in their own modules, each in one
`helper/<module>-bench-arms.cc`: `anthocnet`, `aomdv`, `gpsr` (`gpsr`, `gpcr`,
`gpsr3d`), `oracle` and `adaptive` (`ara`, `termite`, `qrouting`, `beeadhoc`).

## Each arm in its own process (`--isolateArms`)

Stock ns-3 AODV and DSDV keep their per-interface sockets in a
`std::map<Ptr<Socket>, Ipv4InterfaceAddress>`, ordered by heap address, and
AODV draws one broadcast jitter per socket in that order (RREQ, its
forwarding, RERR, hello). On a node with one interface the order cannot vary;
on a node with several (isl-grid, leo-walker, any arm that adds devices) it
decides which interface gets which draw. In one process the heap is what the
earlier arms left, so the same seed gave another row when an earlier arm
allocated differently (ns3-tools#198, swarm-routing/AntHocNet#1039, #362;
[`docs/ns3-bugs.md`](../../docs/ns3-bugs.md) NS3-002). It
is stock code, so the harness isolates instead: by default each arm runs in a
fresh worker process. `RunHarness` forks a zygote before it allocates
anything; for each arm the zygote forks a worker that re-runs the command
line with `--protocols=<arm>`, prints that arm's per-seed lines and sends its
aggregates back for `##MATCH##`, `##COMMON##` and the summary. Every worker
starts from the same heap with the same command line, so an arm's rows do not
depend on the arms before it. The output is byte-identical to
`--isolateArms=0` (one process, as before) wherever nothing reads the heap
layout, apart from `isolateArms=` on `##CONFIG##` and `##PERF##`'s `maxrss_kb`,
which is now each arm's own. An arm's own code is still in its own process:
isolation removes the dependence on other arms, not on the arm's own
allocations, nor on the state `RunHarness` is entered with: a program calls it
first thing from `main()`, as `routing-compare` does, and the test suite forks
every harness run from one prepared state (ns3-tools#211).

## The `aodv` arm and ns-3.49 (NS3-001)

ns-3.49's new `Ipv4L3Protocol::SendIcmpNoRoute` answers every no-route
failure of a forwarding node with an ICMP Destination Unreachable, ICMP errors
and the node's own packets included. Stock AODV defers that error, which has
no route either, through loopback into its full request queue, whose drop
raises the next one: a zero-time livelock, and the run never ends
([`docs/ns3-rcapa/ns3-rcapa-aodv-icmp-livelock.md`](../../docs/ns3-rcapa/ns3-rcapa-aodv-icmp-livelock.md),
[nsnam/ns-3-dev#1408](https://gitlab.com/nsnam/ns-3-dev/-/work_items/1408)).
The images stay stock ns-3 (maintainer decision 2026-11-23), so the harness
carries the fix instead: the `aodv` arm installs AODV behind
`IcmpErrorGuardHelper`, which stops exactly the errors the proposed upstream
fix ([nsnam/ns-3-dev!3101](https://gitlab.com/nsnam/ns-3-dev/-/merge_requests/3101))
suppresses (destination not unicast, non-initial fragment, source not a host,
source one of the node's own addresses, ICMP error), so ns-3.49 with the guard
behaves as a release with the fix. The guard forwards everything else to
AODV and draws no random number; AODV's streams are assigned through the
object aggregated to each node, in `AodvHelper::AssignStreams`'s order, so on
ns-3.48 and earlier (no `SendIcmpNoRoute`, nothing to stop) the rows are
byte-identical to unguarded AODV. On ns-3.49 a run that did finish can still
move: the errors !3101 suppresses are no longer sent. The guard is generic
over any `Ipv4RoutingHelper`; an AODV-derived arm in another module can wrap
its own helper the same way.

**NS3-008: every no-route error vetoed.** The errors !3101 still sends (a
relay's no-route drop of another host's data packet, to that host) cost AODV
a route discovery back to the source each, on top of the RERR it already
sends for the same drop (RFC 3561 section 6.11): on a near-static 100-node
cell, 26 pp of PDR and 3.4× the NRL against ns-3.48
([`docs/ns3-rcapa/ns3-rcapa-aodv-icmp-flood.md`](../../docs/ns3-rcapa/ns3-rcapa-aodv-icmp-flood.md),
swarm-routing/sim-tools#510). The guard therefore has a mode,
`IcmpErrorGuardHelper(inner, IcmpNoRouteMode::VetoAll)`, that stops every
no-route error, which is ns-3.48's behaviour, and the `aodv` arm uses it
(maintainer decision 2026-12-10). The default mode, `Nsnam3101`, keeps
!3101's rules for other helpers. Where ns-3 sends the error (3.49 on), the arm
names its mode on `##CONFIG##`:

```
##CONFIG## attr routing-bench::aodv::IcmpNoRoute=veto-all
```

On ns-3.48 and earlier nothing is added and every line is as before.

## Failing fast on a livelock (`--livelockEvents`)

NS3-001 showed in CI only as job timeouts: an unguarded AODV-family run on
ns-3.49 spins at one simulated instant for as long as the job lets it (a SAGIN
`gpsr3d` run went past 17 minutes). The harness now stops such a run itself.
`model/livelock-watch.h` installs, just before `Simulator::Run()`, a
`Scheduler` that forwards every call to the scheduler the simulator would
have used (`SchedulerType`, `MapScheduler` by default) and counts, in
`RemoveNext`, the events taken at the current timestamp. When that count
reaches `--livelockEvents` (default 1000000; 0 turns it off) it calls
`Simulator::Stop()`, and `RunOne` prints one line on stderr and exits 70:

```
routing-bench: livelock: arm 'aodv-bare' seed 1: simulated time stuck at 4.894679984 s for 1000000 events (--livelockEvents=1000000), 1004694 events in the run; a zero-time event storm like NS3-001, see docs/ns3-bugs.md in swarm-routing/sim-tools
```

Under `--isolateArms` (the default) the arm's worker exits 70 and the parent
aborts with `arm '<arm>' failed in its own process (exit 70; its error is
above)`; with `--isolateArms=0` the process exits 70. The stopped run prints
no row.

Why a scheduler: a storm at one instant never lets a check scheduled for a
later time run, and ns-3 has no public per-event hook, but every event the
simulator runs passes through its scheduler's `RemoveNext`. Every ns-3
scheduler orders events by (timestamp, uid), and the simulator assigns both,
so the wrapped scheduler hands out the same events in the same order: a run
the watch does not stop is byte-identical to the run without it (the suite
compares the stock arms' whole output with the watch on and off). The limit
is an event count, not a wall clock, so whether a seed stops is
deterministic too, and the line goes to stderr, never into a marker. The
cost is one virtual call and a comparison per event: on ns-3.49 debug,
`--scenario=paper --time=20 --runs=2` over `aodv,olsr,dsdv` (6.1 M events)
took 181.4 s of CPU with the watch off and 185.6 s on (three interleaved
runs each, 176 to 193 s), within the run-to-run noise, and printed the same
bytes apart from `##PERF##` in all three pairs.

The watch covers every arm `routing-compare` runs, the vendored AOMDV/GPSR
family's included, and the runs of `isl-grid` and `leo-walker`. A harness with
its own `main` gets the same by calling `bench::WatchForLivelock(limit)` before
`Simulator::Run()` and checking `bench::LivelockStatus()` after it.

The default, 1000000, is three orders of magnitude above the most events any
scenario ran at one instant (the watch's `maxAtTs`, ns-3.49, arms `aodv`,
`olsr`, `dsdv`; the full scenarios at their own lengths):

| scenario | seeds | most events at one instant |
|---|---|---|
| default (no `--scenario`) | 2 | 117 |
| `paper` | 2 | 313 |
| `thesis` (100 nodes, 900 s) | 1 | 843 |
| `fanet` | 2 | 212 |
| `vanet` | 1 | 562 |

An unguarded stock AODV run on ns-3.49's sparse field
(`--nNodes=16 --area=500 --range=100`, the sim-containers `sparse-aodv`
canary's shape) stops at 4.89 s of simulated time, seed 1, after 46 s of wall time on the
debug build (1000000 ICMP-storm events; the storm costs about 45 µs per event
there), where it used to run until the job's timeout; the guarded
`aodv` arm runs the same three seeds to the end without tripping it.

## Inter-satellite links (`isl-grid`)

`isl-grid` (sim-tools#5, moved from AntHocNet's
`ns3/anthocnet/examples/isl-grid.cc`) runs the registry's arms on a grid of
satellites joined by point-to-point links, each on its own subnet: a +Grid
torus (`--rows`, `--cols`, `--torus`), one delay and rate for every link
(`--islDelayMs`, `--islRate`). Three optional cells: a scripted link break
(`--breakLink`, `--breakAt`), links never built (`--removeLinks`) and one of
two equal corridors loaded (`--corridorLoad`).

```bash
./ns3 run "isl-grid --rows=4 --cols=4 --flows=8 --time=900 --runs=20 --protocols=aodv,olsr"
```

Its output is AntHocNet's, byte for byte, so the committed `sat-*` cells stay
comparable, except the stock `aodv` rows (below): `##RUN## <seed> <arm> pdr delay delay99 kbps nrl nrlBytes jitter`
and the `# failcell`, `# corridor`, `# pher` and `# diag` lines. One field is
new: a `# failcell` line ends in ` unrecovered=<flows>` when some flows had no
delivery after the break, which its `tReconverge` leaves out. It has no
`##PROV##`, `##PERF##` or `##DROPID##` line of its own.

What an arm needs to run here, beyond `routing-compare`:

- **Several interfaces per node.** `RunContext::maxInterfaces` tells
  `Arm::Validate()` how many one node holds; `dsdv` refuses more than one
  (NS3-003). An arm that brings its own wireless devices (`hwmp`) is refused.
- **No position.** The nodes have no mobility model, so an arm that reads one
  cannot run: `gpsr`, `gpcr` and `gpsr3d` end with "failed in its own process".
- **`Arm::NextHopScores()`** (optional) gives the `# pher` lines of the corridor
  cell; an arm without it prints none.

[`docs/satellite-anchors.md`](../../docs/satellite-anchors.md) derives the values
this harness must give on simple grids, and CI checks them.

**The committed stock `aodv` rows need not reproduce** (`##RUN## <seed> aodv` and
the `aodv` averages of AntHocNet's `sat-base-*`, `sat-failcell-*`, `sat-seam-*`
and `sat-corridor-*` cells). Stock AODV orders its interfaces by heap address
(NS3-002), so with four of them its row moves with the arms run before it and
with the build. AntHocNet's own harness gives four different rows for five arm
orders ([RCAPA](../../docs/ns3-rcapa/ns3-rcapa-socket-map-heap-order.md),
detection 6). Each arm runs in its own process here (`--isolateArms`), so an
`aodv` row no longer depends on the other arms; it can still move between
builds.

## A moving constellation (`leo-walker`)

`leo-walker` (sim-tools#5, moved from AntHocNet's
`ns3/anthocnet/examples/leo-walker.cc`) flies a Walker-delta shell
(`--planes`, `--sats`, `--altitude`, `--inclination`, `--phasing`, or
`--shell=starlink1`) on ns-3's `LeoCircularOrbitMobilityModel`, so it needs
ns-3 >= 3.48; before that the program is not built. Each satellite keeps four
inter-satellite links whose delay follows the positions (`--delayUpdate`); six
cities are each served by one satellite at a time and handed over on a clock
(`--clock`, `--clockOffset`) or when it sets. Links fail at random
(`--islDown`), a share of the satellites can fail at once (`--massFailAt`), and
`--sagin` puts high-altitude platforms between the stations and the shell.

```bash
./ns3 run "leo-walker --planes=16 --sats=16 --altitude=1150 --minElevation=25 --islDown=0.01 --time=300 --runs=20 --protocols=aodv,olsr"
```

Its output is AntHocNet's, byte for byte, so the committed `leo-*` and
`sagin-*` cells stay comparable, except the stock `aodv` rows, for the reason
given under `isl-grid`: a satellite here also holds four or more interfaces.

What an arm may ask for here, each through one optional hook; an arm that
overrides none runs as an ordinary protocol:

- **`Arm::Links()`**: how it learns that a link changed. `Signalled` (the
  default): only from its own messages, IP interfaces stay up. `Interface`:
  every change at once, as `Ipv4::SetDown`/`SetUp`, which makes the arm a
  global-knowledge bound, not a protocol. `Scheduled`: predicted changes
  (handovers) that way, and each unpredicted failure by a link-state flood the
  harness runs over the links that are up: `Arm::LearnLinkState()` is called at
  each node when the flood reaches it, never with an older state than the node
  already has, and every transmission of it counts in the arm's NRL (120 bytes
  each).
- **`RunContext::position`**: where a node is, for a protocol that routes on
  positions. A ground station's mobility model answers in local coordinates and
  a satellite's in Earth-centred ones, so `GetPosition()` cannot be used. The
  harness gives every node its direction from the Earth's centre on one common
  sphere. The field is 3-D (`RunContext::areaZ`), so a planar arm (`gpsr`,
  `gpcr`) refuses.
- **`RunContext::linkDelayPeriod`**: how often an arm that routes on the links'
  propagation delay reads them (`--oracleInterval`, else `--delayUpdate`).

Offered load is every send attempt of the sources, counted by the harness, so
`Arm::AdjustCounts()` is not called. `geo-greedy` (idealised greedy geographic
forwarding: perfect positions, no control traffic) is this harness's own
control arm: it reads the serving satellites, which exist nowhere else.

## Scripted failures (`--failures`)

`--failures=<file>` (ns3-tools#128) fails nodes and links at given simulated
times. Every arm sees the same failure at the same time, on stock ns-3 only:
the harness names no arm for it, and `LIBRARIES_TO_LINK` stays stock (the
maintainer decision of 2026-11-24 on #128). The file uses
swarm-routing/ns3-swarm-core#43's `<time> <node> <op>` lines, plus link lines
whose target is `a-b`:

```
# '#' starts a comment; blank lines are skipped
40   2    shutdown     # node ops: start | shutdown | crash
60   2    start
40   1-2  down         # link ops: down | up (both directions; 1-2 = 2-1)
80   1-2  up
```

| op | what happens, for every arm |
|---|---|
| link `down` / `up` | the pair is cut on the channel, or restored: `FailureLossModel`, appended to the tail of the run's `YansWifiChannel` loss chain, returns -1000 dBm between the two nodes, as `RangePropagationLossModel` does beyond its range. Neither node decodes or carrier-senses the other; everything else is unchanged |
| `shutdown` | every link of the node is cut on the channel, and its non-loopback IPv4 interfaces go down (`Ipv4::SetDown`, so the routing protocol gets `NotifyInterfaceDown`, ns-3's own path: stock AODV and DSDV close their sockets and clear their tables) |
| `crash` | a `shutdown` that also removes the node's dynamic ARP entries (neither permanent nor auto-generated) and the packets pending on them |
| `start` | the channel cut is lifted, and the interfaces the `shutdown` or `crash` took down come up (`Ipv4::SetUp`, `NotifyInterfaceUp`) |

Why the channel. A link has to fail between two nodes that stay up and in
range, which a device or an interface toggle cannot do. The wifi PHY's
`PostReceptionErrorModel` sees only the MPDU's payload, without the MAC header
that names the transmitter. Cutting the node's links too is what makes a
`shutdown` the same for an arm that forwards below IP: `hwmp`'s 802.11s mesh
points relay at layer 2 whatever IP says.

What it does not do. A protocol that keeps state across an interface down
keeps it across a `crash`. Stock OLSR's `NotifyInterfaceDown` is empty, so its
tables outlive the crash and only time out. Stock AODV does not restart its
hello timer in `NotifyInterfaceUp`, so a restarted AODV node finds routes by
RREQ but sends no hellos (NS3-004,
[swarm-routing/sim-tools#362](https://github.com/swarm-routing/sim-tools/issues/362);
[`docs/ns3-bugs.md`](../../docs/ns3-bugs.md)). Wiping a protocol's own state needs its lifecycle:
ns3-tools#150, on swarm-core's `SwarmLifecycleHelper`.

AODV restarts need a patched ns-3 (NS3-005,
[swarm-routing/sim-tools#374](https://github.com/swarm-routing/sim-tools/issues/374)).
Stock AODV gives its broadcast route the lifetime
`Simulator::GetMaximumSimulationTime()` and adds `Simulator::Now()` to it, so
the `start` of an AODV node after t=0 overflows `int64`. A sanitized build
aborts the run; any other build runs on through undefined behaviour. Run AODV
`start`s on an ns-3 with [`ns3/patches/NS3-005/`](../patches/NS3-005/README.md)
applied (`ghcr.io/swarm-routing/ns3-dev:*-patched-*`). Link `down`/`up` does not
touch AODV's interfaces and is not affected, and neither are olsr, dsdv or hwmp.
The suite reads the bug's signature in the ns-3 source at configure time
(`ROUTING_BENCH_NS3_005`, as `apply.sh` decides). Where the bug is there, it
leaves aodv out of its node `shutdown`/`crash` cases and says so. CI runs every
case for all three arms on the patched sanitized image, pinned by digest
(`ns3.yml`, job `failures-patched`).

Rules, checked before any run (each refusal names `<file>:<line>`):

- `time` is in simulated seconds, in `[0, --time)`, as `--flowsFile`'s start.
- Ids are in `[0, nNodes)`, with `nNodes` read after `--traceFile` sets it, and
  a link joins two different nodes.
- A line holds exactly three fields.
- Every node and link starts up. Events run in time order, and events at one
  time run in file order. A `shutdown` or `crash` needs the node up and a
  `start` needs it down; a link's `down` needs it up and its `up` needs it down.
- A file holds at most 10000 events (`bench::kMaxFailureEvents`, golden rule 7).

Determinism. The schedule draws no random number. Its state is a vector per
node and an ordered set of links, used for lookups only. Each run schedules
the events at the same point, just before `Simulator::Stop`, so they fall at
the same instants in the same order for every arm. With `--isolateArms`, each
worker reads the same file again. The same seed and the same file give the
same bytes.

Without `--failures` nothing is installed, and the output is byte-identical
to the harness before the option. With it, the first `##CONFIG##` line ends
in ` failures=<path> failuresSha256=<sha256 of the file>`
([`docs/markers.md`](../../docs/markers.md)). An empty schedule still installs
the pass-through loss model, and the suite checks that it changes no other
byte. To see a failure in time, add `--diag --seriesEvery=5`: each flow's
cumulative deliveries come out every 5 s as `# series` lines.

A harness with its own `main` gets the same by calling
`bench::ReadFailureSchedule` once and `bench::InstallFailures` in each run,
after the addresses are assigned.

## Packet-dropping attackers (`--blackhole`, `--grayhole`)

`--blackhole=<ids>` and `--grayhole=<ids>,<dropProb>` (sim-tools#127, step 3
of the security epic swarm-routing/.github#272) name nodes that take part in
routing as any node of their arm does and drop the data they are asked to
forward: all of it (blackhole), or each packet with probability `dropProb`,
the last field (grayhole). Ids are comma-separated; both flags can be given,
with no node in both. They apply to every arm; the harness names none.

```
routing-compare --protocols=aodv,olsr --blackhole=12,15 --grayhole=18,0.5
```

Where the drop happens. Every wifi data frame a node receives leaves the MAC
through `WifiMac`'s forward-up callback, which `WifiNetDevice` points at its own
`ForwardUp`. On an attacker the harness points it at a tap: the tap reads the
LLC/SNAP and IPv4 headers, and a data packet (the harness's data predicate:
UDP or TCP to the data port) whose IPv4 destination is not one of the node's
own addresses is a packet the node is asked to forward. A dropped packet goes
no further; anything else goes on to `WifiNetDevice::ForwardUp` unchanged.
So, for every arm:

- the attacker's MAC has acknowledged the frame, as a real blackhole's would:
  the previous hop sees a delivered hop, not a broken link, and its routing
  keeps the attacker on the path;
- routing control is never dropped (it is not data): the attacker advertises,
  answers and relays control as its arm does, so it attracts routes like any
  node; what it does *not* do is lie (an AODV blackhole that forges fresh
  RREPs is a protocol-specific attacker, and wormhole, rushing and Sybil are
  sim-tools#37);
- it is below IP and above the MAC, so it holds for an arm that routes at IP
  (`aodv`, `olsr`, `dsdv`, an arm module's) and for one that relays at layer 2
  (`hwmp`: the HWMP plugin has stripped the mesh header by then, and the frame
  has not reached the mesh point yet);
- an attacker's own flows (as source or sink) are never dropped;
- a frame addressed to another node, which an arm that receives promiscuously
  overhears, is not a packet to forward: it is neither counted nor dropped, and
  the arm still hears it (v1.3.0 counted and dropped it:
  [NST-004](../../docs/rcapa/rcapa-attackers-drop-overheard-frames.md));
- it acts on the node, not the trace, so it works on any mobility, a replayed
  `--mobility=trace` scene included (swarm-routing/.github#268's RT-7).

Rules, checked before any run (each refusal names the flag): ids are node ids
in `[0, nNodes)`, with `nNodes` read after `--traceFile` sets it; no id twice
in one flag, and no node in both; a grayhole needs at least one id and a
probability in `[0, 1]`. An empty flag is no attacker.

Determinism. A blackhole draws nothing. A grayhole draws one uniform per
packet it is asked to forward, from one stream: the last of the seed's block
(`kAttackStreamOffset`, `kStreamStride - 1`; the applications' check stops
them below it), assigned only with a grayhole. So adding an attacker moves no
other draw: the field, the movement, the flows and the arm's own jitter are
the seed's, as without it, and a paired comparison against the run without
attackers differs by the attack alone. All grayholes share the stream, and
every arm of a seed draws the same sequence from it. The state is two sorted id
vectors and a set of the distinct packets relayed (packet uids, for a count
only, capped at `bench::kMaxAttackTracked` = 2^24 per run; golden rule 7).
The same seed and attackers give the same bytes, isolated or not.

Output (`docs/markers.md` "Packet-dropping attackers"): the first `##CONFIG##`
line ends in ` blackhole=<ids>` and ` grayhole=<ids> grayholeDrop=<p>`; each
seed and arm gets a `##DIAG## <seed> <arm> attack relayed= dropped=
relayedPkts= offered=` line; and the drop book gains the `attack` cause
(`##DROPID##` ` attackDrops=`, `# drops` ` attack=`, in `sum`), so the
identity still closes. Without an attacker nothing is installed and every
byte is the harness's before the option (checked on main's standard cells:
paper, paper isolated and not, hwmp, fanet, vanet, TCP, `--diag`, a replayed
scene).

Known limit: the tap recognises data by the harness's one data predicate (the
UDP or TCP header right after IPv4, to the data port), the predicate the drop
book and the path metrics use. An arm that puts its own header between IP and
the transport (GPSR, from its module) is not recognised there: its data passes
an attacker untouched, as it already passes the path hook (`##ROUTE##` prints
no row for it). The attack then drops nothing, and `ns3-scenario-check
results` FAILs the cell (must-fire: "an attack that dropped nothing over
every seed is a broken scene"), so it cannot read as an arm the attack did
not hurt.

What it is not: a defence, or an attacker on a host that is not ns-3 (out of
scope in #127). A harness with its own `main` gets the same by calling
`bench::ParseAttackers` once and `bench::InstallAttackers` in each run, after
the devices and the internet stack exist.

## A TCP cell (`--transport=tcp`)

`--transport=udp` (the default) sends each flow as a CBR OnOff at `--cbrBps`.
`--transport=tcp` sends each flow as an unbounded `BulkSend` (#63): the
flows saturate the channel, whatever `--cbrBps` or `--offTime` say. Both flags
set no rate under TCP; routing-compare still records them in `##CONFIG##`
and, when either is given, prints one warning line on stderr (NST-002, #485;
stdout is unchanged). A TCP cell is its own regime: read `##GOODPUT##`, not
`pdr`, `thrput` or `nrl` (`docs/markers.md`, "Reading a TCP cell").

## A battery an arm reads (`--energySource`)

The harness accounts radio energy itself (#209): it integrates each radio's
PHY `State` trace at the `--txCurrentA`/`--rxCurrentA`/`--idleCurrentA`
currents and `--voltageV`, against `--energyJ` per node, and reports it on
`##ENERGY##`, `##AIR##` and `# energy`. It installs no ns-3 `EnergySource`, so
an arm that reads one (swarm-core's energy port `IEnergy` through
swarm-adapter-ns3's `EnergyMetricHook`, which takes the node's first source
from its `EnergySourceContainer`) reads NaN. `--energySource=1` (#453,
default 0) gives it a battery:

```
routing-compare --protocols=aodv,beeadhoc --energyJ=20 --energySource=1
```

- every node gets a `BasicEnergySource` (initial energy `--energyJ`, supply
  `--voltageV`, ns-3's other attributes at their defaults: the 10%
  low-battery threshold and the 1 s periodic update), aggregated to the node
  in an `EnergySourceContainer`, before the routing stack, so an arm's
  `AfterStack` finds it;
- its radio drains it with the joules the accounting books: a device energy
  model of the harness's own (`BenchRadioEnergyModel`), not ns-3's
  `WifiRadioEnergyModel`, which leaks an event per PHY state change (#256)
  and, on ns-3.49, switches itself off before its source depletes, so the
  source stops draining and the radio never turns off (NS3-006,
  sim-tools#480). The PHY logs an idle or CCA-busy period only when it ends,
  so the time since the last logged period is drawn at the current of the
  PHY's state now and netted out once logged: the source runs at most one
  unlogged span ahead of the accounting's residual, and a node left idle with
  no neighbour still drains;
- when a source reaches its low-battery threshold its radio turns off
  (`WifiPhy::SetOffMode`; mid-transmission, when the transmission ends:
  NS3-007, sim-tools#481), and an off radio draws nothing. The accounting's
  first death (`firstDeathS`) is the same 10% crossing.

It draws no random stream and changes no protocol state: for an arm that
does not read the battery, until a source depletes, every line but
`##CONFIG##`, `##PERF##` and the residual mean appended to `##ENERGY##` is the
run's without it. An arm that reads it gets
a fraction instead of NaN, which may change what it decides, and so its rows.
`--energySource` needs `--energyJ` > 0 (refused otherwise), and the first
`##CONFIG##` line then ends in ` energySource=1 energyJ= voltageV= txCurrentA=
rxCurrentA= idleCurrentA=` (`docs/markers.md` "The battery"), and each
`##ENERGY##` line in the residual mean across the nodes, so a battery's
lifetime pairs per seed (#478). Without it nothing is installed and every
byte is the harness's before the option. The family that runs on it is
[`scenarios/wsn-convergecast/`](../../scenarios/wsn-convergecast/)
([`docs/families/wsn-convergecast.md`](../../docs/families/wsn-convergecast.md)).

## The same field on every ns-3 release (stream layout)

Every random variable of a run is pinned to a stream inside the seed's own
block, `[seed * 10^6, (seed + 1) * 10^6)` (AntHocNet #352), so a run is a
function of its seed and flags, not of the runs before it. Inside the block:

| streams (from the block's start) | what |
|---|---|
| running counter, from 0 | the channel; then the devices' **reserved** range, `bench::kAdhocDeviceStreams` (2) per node; the position allocator; mobility (and the Manhattan schedule); the internet stack (ARP jitter); the arm's routing streams |
| 500 000 (`kDeviceStreamOffset`) | the device sub-block: hwmp's 802.11s devices (#708), or the ad-hoc MAC's own streams |
| 990 000 (`kAppStreamOffset`) | the applications: flow start times and on/off variables (#431) |

The reserved range is what ns-3.48's `WifiHelper::AssignStreams` takes for an
ad-hoc device (the PHY's stream and the Txop's backoff), and the running
counter advances by exactly that per node on every release and in every arm.
ns-3.49 added IBSS beacons to `AdhocWifiMac`, which take two more streams
per device; taken from the running counter, as before, they moved the
position allocator and everything after it, so the same seed drew another
field on 3.49 (swarm-routing/AntHocNet#1222). `bench::AssignWifiDeviceStreams`
gives the PHY, station manager and Txop their ns-3.48 indices on the reserved
range and the MAC's own streams (3.49's beacon jitter and beacon Txop) the
device sub-block; a release whose PHY, managers or Txops need another count
gets all of its device streams from the device sub-block instead. So:

- on ns-3.48 every stream keeps its index and the output is byte-identical to
  earlier releases of the harness;
- on ns-3.49 a seed places and moves the nodes exactly as on 3.48, and the
  arms' routing jitter, ARP and the applications draw from the same streams;
  rows still move wherever ns-3 itself changed behaviour between the releases;
- a future release whose devices take another count keeps the field too
  (the suite's placement test runs the harness with the QoS ad-hoc MAC, four
  Txops instead of one, and requires the same `--dumpTrace` movement).

No two consumers share a stream: the running counter aborts before it
reaches the device sub-block, the device sub-block before the applications.

## What the oracle bound answers (#8)

The `oracle` arm (its own module, still AntHocNet's `ns3/oracle/` until #34)
routes on the topology it knows, not on a protocol, so it is the control a
real arm is measured against. Its bound is not the same on every channel,
and the limit is accepted, not open: the maintainer chose to state it
(2026-11-24, #8 direction 3) rather than redefine the oracle.

| Question | Wired, ISL torus, `range` disk (`approx=0`) | `tworay` (`approx=1`) | `nakagami` (`approx=1`) |
|---|---|---|---|
| Delivery: oracle PDR >= every arm's | bound | bound | bound |
| Path length: oracle `##COMMON##` hops <= every arm's | bound on a static field; not on a moving one (below) | not quotable (hop bound quotable only at `approx=0`) | not quotable |
| Latency (`##COMMON##` delay) | bound | quotable under AntHocNet's published rule (danieljoppi/AntHocNet#424, danieljoppi/AntHocNet#427) | not a bound: 12–30 ms slower in the mean and 880–1230 ms worse at p99 than AntHocNet, on identical packets |

The `approx=1` columns fall back to a geometric disk (`LinkRangeM`), which
misses links the radio has and admits deeply faded ones. On moving fields
(RWP grid, FANET, VANET) the matched-hop bound fails whatever adjacency rule
replaces the disk, while the delivery bound holds on every family.

`ns3-scenario-check` enforces the same scope per seed
(`python/ns3_tool/scenario_check.py`, `ORACLE_COMMON_HOP_EPS` and
`ORACLE_COMMON_HOP_DEFECT`):

- the delivery bound is checked on every cell;
- the matched-hop bound FAILs at an excess over 0.05 hops wherever the oracle's
  mode claims it (wired, disk, decode-approx, and any unknown mode);
- on a `p50-approx` (Nakagami) seed an excess up to 0.15 hops is a WARN, the
  honest residual of a probabilistic link; a larger one still FAILs;
- on a 3-D field (FANET, `z` > 0) or a moving Manhattan grid (VANET,
  `mobility=manhattan` with `speed` > 0), a seed's excess over 0.05 hops skips
  the per-seed check whatever its size, and the file gets one WARN instead:
  the check's premise does not hold there.

So quote the oracle for the delivery decomposition everywhere, for path
length only at `approx=0` on a static field, and for latency at `approx=0`
and on `tworay`. Two ways to lift the limit were left
undone on purpose, because each changes what the bound means: adjacency
observed from links the PHY actually delivered on (bounded by the same
channel realisation as the arms), or an ETX-weighted graph (expected
transmissions instead of hop count). A link-budget rule (`Prx >=
RxSensitivity` on `tworay`) was tried and refuted: it made 2440 of 2450
edges adjacent and its "upper bound" delivered 30.4 % PDR, below every arm it
bounds (danieljoppi/AntHocNet#431, AntHocNet's `ns3/oracle/README.md`).

## Registering an arm

Registration is an explicit call, never a static initialiser (ADR-0027 §3).
A module adds its arms in one function, in a file named
`helper/<module>-bench-arms.cc`:

```cpp
#include "ns3/routing-bench-arm.h"

class MyArm : public ns3::bench::Arm {
  public:
    std::string Name() const override { return "myproto"; }
    void InstallRouting(ns3::InternetStackHelper& internet, ns3::bench::RunContext&) override {
        internet.SetRoutingHelper(m_helper);
    }
    int64_t AssignStreams(ns3::bench::RunContext& run, int64_t stream) override {
        return m_helper.AssignStreams(run.nodes, stream);
    }
  private:
    MyHelper m_helper;
};

ns3::Ptr<ns3::bench::Arm> MakeMyArm() { return ns3::Create<MyArm>(); }

namespace ns3 { namespace bench {
void RegisterArms_mymodule() { RegisterArm("myproto", "My protocol (Author 2026)", &MakeMyArm); }
}}
```

Compile the file only when `routing-bench` is installed and enabled, and name
its library through a variable: ns-3 scans module CMakeLists for library
tokens to resolve dependencies, and your module should still build alone. The
pattern, from `ns3/baselines/adaptive/CMakeLists.txt`:

```cmake
set(mymodule_bench_sources)
set(mymodule_bench_libs)
set(mymodule_bench_module routing-bench)
if(EXISTS ${PROJECT_SOURCE_DIR}/contrib/${mymodule_bench_module}/CMakeLists.txt
   AND mymodule_bench_module IN_LIST ns3-all-enabled-modules)
  set(mymodule_bench_sources helper/mymodule-bench-arms.cc)
  set(mymodule_bench_lib lib${mymodule_bench_module})
  set(mymodule_bench_libs ${${mymodule_bench_lib}})
endif()
# then ${mymodule_bench_sources} in SOURCE_FILES, ${mymodule_bench_libs} in LIBRARIES_TO_LINK
```

`routing-compare`'s CMake globs `contrib/*/helper/*-bench-arms.cc`, keeps the
enabled modules, and calls each `RegisterArms_<module>()` at start-up. A
duplicate or empty name aborts.

The optional hooks, in the order the harness calls them, are documented in
[`routing-bench-arm.h`](model/routing-bench-arm.h) and ADR-0027 §2.

An arm whose protocol drops data for a reason the IP traces cannot see (its
own header's hop limit, say, which reaches IP as a no-route error callback)
books that packet's terminal fate itself from `ConnectTraces`, so the
`##DROPID##` partition files it under the right class (sim-tools#501,
[`docs/markers.md`](../../docs/markers.md)):

```cpp
void ConnectTraces(ns3::bench::RunContext& run, ns3::bench::Measurement& m) override {
    ns3::bench::Measurement* mp = &m;
    for (uint32_t i = 0; i < run.nodes.GetN(); ++i) {
        // the protocol's own trace: (const Ipv4Header&, Ptr<const Packet>), the
        // packet as RouteInput holds it (from the UDP header on)
        run.nodes.Get(i)->GetObject<ns3::Ipv4>()->GetRoutingProtocol()->TraceConnectWithoutContext(
            "TtlDrop", ns3::Callback<void, const ns3::Ipv4Header&, ns3::Ptr<const ns3::Packet>>(
                           [mp](const ns3::Ipv4Header& ip, ns3::Ptr<const ns3::Packet> p) {
                               mp->BookPacketFate(ip, p, ns3::bench::PacketFate::Ttl);
                           }));
    }
}
```

The call writes the harness's book only: no event, no traffic, and an arm
that never calls it is unchanged.

## Compatibility

No published number may move: the byte-identical control on the committed
cells was AntHocNet's
[#769](https://github.com/swarm-routing/AntHocNet/issues/769). The user guide
is [`docs/bring-your-own-protocol.md`](../../docs/bring-your-own-protocol.md)
(swarm-routing/sim-tools#4): install, the stock arms, an arm from
`ns3-tool scaffold`, a paired comparison and the three gates. It supersedes
AntHocNet's
[comparison-harness.md](https://github.com/swarm-routing/AntHocNet/blob/main/docs/comparison-harness.md)
for anyone outside AntHocNet.
