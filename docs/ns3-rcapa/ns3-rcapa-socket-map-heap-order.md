# NS3-002: AODV and DSDV order per-interface sockets by heap address

## Summary

| | |
|---|---|
| ID | NS3-002 |
| RCAPA ticket | [swarm-routing/ns3-tools#239](https://github.com/swarm-routing/ns3-tools/issues/239) |
| Status | open upstream; reported ([nsnam/ns-3-dev#1409](https://gitlab.com/nsnam/ns-3-dev/-/work_items/1409), 2026-11-19); worked around (`--isolateArms`) |
| Found | 2026-08-05 in [swarm-routing/AntHocNet#362](https://github.com/swarm-routing/AntHocNet/issues/362); cause shown 2026-11-15 in [swarm-routing/ns3-tools#198](https://github.com/swarm-routing/ns3-tools/issues/198) |
| Last checked | 2026-11-22: DSDV on a multi-interface topology (`dsdv-ring`), ns-3.49 and ns-3-dev `master` `a150de8f`, 3 tries each: the send order moves with the heap, the rows do not ([swarm-routing/ns3-tools#301](https://github.com/swarm-routing/ns3-tools/issues/301)); DSDV's `NotifyRemoveAddress()` read at ns-3.49. 2026-11-16: `ArmIsolationTest` re-run on ns-3-dev `master` `8ec9b4a1` and on ns-3.49, 3 tries each ([comment](https://github.com/swarm-routing/ns3-tools/issues/206#issuecomment-6904893072)); the declarations and loops below read at the ns-3.48 and ns-3.49 tags |
| ns-3 versions | run: 3.42 (swarm-routing/AntHocNet#362's CI), 3.48 (swarm-routing/AntHocNet#1039), 3.49 (swarm-routing/ns3-tools#198, swarm-routing/ns3-tools#212, 2026-11-16), ns-3-dev `master` `8ec9b4a190b52dadb5a3c35572dec687e1b75379` of 2026-11-11 (2026-11-16), `master` `a150de8f8866ba0f1d8ddbeba8df91e94f02ac31` (DSDV, 2026-11-22); read: 3.42, 3.48, 3.49; earlier releases not checked |
| Modules | `aodv` (`RoutingProtocol::m_socketAddresses`, `m_socketSubnetBroadcastAddresses`), `dsdv` (`RoutingProtocol::m_socketAddresses`); `core` (`Ptr<T>::operator<`) |
| Impact on our repositories | any scenario with more than one interface per node (AntHocNet's `isl-grid` and `leo-walker`, routing-bench test arms) gives stock AODV rows that move with unrelated allocations (DSDV's send order moves too, but its rows did not on the one topology tried, swarm-routing/ns3-tools#301): byte-identity checks and attribution controls fail on them. Single-interface Wi-Fi scenarios (routing-compare's own) are unaffected. No published conclusion changed: the paired deltas stayed within noise (swarm-routing/AntHocNet#675). |
| Upstream | [nsnam/ns-3-dev#1409](https://gitlab.com/nsnam/ns-3-dev/-/work_items/1409), filed 2026-11-19 through [swarm-routing/ns3-upstream-report](https://github.com/swarm-routing/ns3-upstream-report) from the text in [swarm-routing/ns3-tools#206](https://github.com/swarm-routing/ns3-tools/issues/206); a volunteer is preparing the merge request, we open none |

Stock AODV and DSDV keep one socket per interface in a `std::map` keyed by
`Ptr<Socket>`, which orders by raw pointer, so the maps iterate in heap-address
order. AODV draws one random jitter per socket inside that loop. With several
interfaces per node, which interface gets which draw depends on where the
allocator put each socket, so the same seed gives a different result when
anything earlier in the process allocated differently (org golden rule 5).

## Problem and detection

**Symptom.** Same seed, same binary, different `##RUN##` rows for stock AODV,
depending only on what ran or allocated before it in the process.

**How it was detected.**

1. 2026-08-05, AntHocNet's seed-independence gate, `isl-grid` order case (CI
   run [31042695598](https://github.com/danieljoppi/AntHocNet/actions/runs/31042695598/job/92430653738),
   ns-3.42): `--protocols=anthocnet,aodv` and `--protocols=aodv,anthocnet`
   differ in 7 of 8 rows; AODV's seed 2 `delay99` goes 11 → 24 ms
   ([swarm-routing/AntHocNet#362](https://github.com/swarm-routing/AntHocNet/issues/362)).
2. 2026-10-16, v2.2.0 re-baseline: every row reproduced byte for byte except
   stock AODV on the satellite cells; the first shift bisected to a commit that
   touches neither AODV nor the harness
   ([swarm-routing/AntHocNet#675](https://github.com/swarm-routing/AntHocNet/issues/675)).
3. 2026-11-15, AntHocNet's `leo-walker` gate (`ns3-dev:3.48`,
   `sha256:36663efd…`): a function-local static added to the `anthocnet` arm
   moved the `aodv` arm's row, run later in the same process, from
   `##RUN## 1 aodv 60.26 105.14 849.00 6.70 140.51 74.58 12.73` to
   `56.73 103.35 870.00 6.31 138.29 73.04 13.33`
   ([swarm-routing/AntHocNet#1039](https://github.com/swarm-routing/AntHocNet/issues/1039)).
4. 2026-11-15, the cause shown in a scratch container: stock AODV on a 3×3
   point-to-point torus, 3000 dummy allocations moved `delaySum`
   3.7024096 → 4.3779808 and `l3tx` 2432 → 2431; with the maps ordered by
   interface index every churn level gave the identical row
   ([swarm-routing/ns3-tools#198](https://github.com/swarm-routing/ns3-tools/issues/198#issuecomment-6896069314)).
5. 2026-11-22, DSDV checked the same way (swarm-routing/ns3-tools#301): stock
   DSDV on the paper scenario with the 8 nodes also joined in a wired ring
   (three active interfaces per node), alone and after one or three other
   arms in the same process. The order of DSDV's per-interface sends moved
   with the heap (alone, every node sent on interfaces `1 2 3`; after
   `heap-churn`, 7 of 8 nodes sent in another order, e.g. node 0 `3 1 2` on
   ns-3.49 and `1 3 2` on `master`), but the `dsdv-ring` rows were identical
   in every run: `matches`, 3 of 3 tries on ns-3.49 and on ns-3-dev `master`
   `a150de8f`. So on this
   topology DSDV's results do not depend on the heap; that no topology makes
   them depend on it is not shown.
6. 2026-12-25, while moving `isl-grid` here (swarm-routing/sim-tools#5):
   AntHocNet's own, unmodified harness, prebuilt in its published ns-3.48
   image (`anthocnet-dev@sha256:a6d9a00f…`), on one 4×4 torus cell with a link
   break, seeds 1 and 2. Five orders of `--protocols` gave four different
   pairs of `aodv` rows, and the same order twice gave identical ones
   ([rows and command](https://github.com/swarm-routing/sim-tools/issues/239#issuecomment-8069690155)).
   AntHocNet's committed ns-3.42 files disagree among themselves in the same
   way. So no harness can be held to a committed stock `aodv` satellite row,
   and swarm-routing/sim-tools#5's byte-for-byte criterion leaves them out.
7. 2026-12-27, the size of the effect on the satellite cells
   ([swarm-routing/sim-tools#301](https://github.com/swarm-routing/sim-tools/issues/301#issuecomment-8115374232)):
   stock AODV, 20 seeds, one binary started from ten heap layouts. The 20-seed
   mean PDR moves from 76.27 to 78.39 % on `leo-walker16` (interval ± 2.73 pp)
   and from 10.52 to 19.89 % on `sagin-walker16` (± 4.03 pp); one seed moves by
   up to 28.3 and 31.9 pp. PDR does not move on `isl-grid`'s failcell, seam and
   corridor cells. So on the SAGIN cell the interval of one image's 20 seeds
   understates the uncertainty of an `aodv` row, and a single seed says little
   on either moving cell. No published PDR, delay99 or NRL comparison measured
   is closer than the spread; the Starlink cells were not measured.

## Reproduction

This repository's test suite carries the case. `aodv-spare-if` is stock AODV
with a second, idle interface on every node; `heap-churn` is stock AODV that
reshapes the heap (6000 blocks, two in three freed)
(`ns3/routing-bench/test/routing-bench-test-suite.cc`).

```bash
git clone https://github.com/swarm-routing/ns3-tools && cd ns3-tools
git checkout bb2951e1d25eee3e5d5260927f6288a443fa4ee8
docker run --rm -v "$PWD:/src:ro" \
    ghcr.io/swarm-routing/ns3-dev@sha256:dc9d3e01e3c9c90060fc2f97f576446ff9affcbd5b240193cab7deeefffc1dd6 \
    ns3-build-contrib --test routing-bench=/src/ns3/routing-bench
```

(The digest is `latest-debug` = `3.49-debug` as read from GHCR on 2026-11-16;
the recorded runs used the tag `latest-debug` on that day.)

- Expected (deterministic ns-3): `ArmIsolationTest` reports
  `isolateArms=0: aodv-spare-if after heap-churn matches its rows alone (swarm-routing/ns3-tools#198)`.
- Actual (stock ns-3.49, glibc allocator): `... DIFFERS from its rows alone (swarm-routing/ns3-tools#198)`.
  The test reports this half and does not assert it; under ASan (the sanitized
  image) freed blocks are not reused soon, so it may print `matches`.
- On ns-3-dev `master` `8ec9b4a1` (routing-bench at `bb2951e` in `contrib/`,
  built with the `ns3-dev:latest-debug` toolchain, `-d default`, then
  `test-runner --suite=routing-bench --verbose`) and on the image's ns-3.49
  tree as control: `DIFFERS` in 3 of 3 tries on each, and the suite passes on
  both, so `--isolateArms` holds on `master` too ([comment](https://github.com/swarm-routing/ns3-tools/issues/206#issuecomment-6904893072)). The run
  shows *that* the rows differ, not by how much; the `delaySum`/`l3tx`
  magnitudes above come from swarm-routing/ns3-tools#198's torus run and were not repeated: measuring
  them on `master` is [swarm-routing/ns3-tools#244](https://github.com/swarm-routing/ns3-tools/issues/244).
- Image: `ghcr.io/swarm-routing/ns3-dev:latest-debug` = `3.49-debug`
  (`sha256:dc9d3e01e3c9c90060fc2f97f576446ff9affcbd5b240193cab7deeefffc1dd6`
  on 2026-11-16).
- Seeds: the suite's own command lines. The same command line from different
  starting heaps (churn 0, 50, 500, 5000 allocations) gave three different run-2
  rows, e.g. `##RUN## 2 aodv-spare-if 53.3 5.0 11.5 …` against
  `53.3 2.7 4.5 …` ([swarm-routing/ns3-tools#212](https://github.com/swarm-routing/ns3-tools/pull/212)).
- Minimal program: the test arms above, at
  [`routing-bench-test-suite.cc` at `bb2951e`](https://github.com/swarm-routing/ns3-tools/blob/bb2951e1d25eee3e5d5260927f6288a443fa4ee8/ns3/routing-bench/test/routing-bench-test-suite.cc).
  No standalone ns-3 program is committed yet; the upstream text in swarm-routing/ns3-tools#206
  describes one (3×3 point-to-point torus, stock AODV, UDP traffic, a few
  thousand allocations kept alive before a second `Simulator::Run()`).

**DSDV** (swarm-routing/ns3-tools#301). The same suite carries `dsdv-ring`:
stock DSDV with the nodes also joined in a ring of wired links (one
`SimpleChannel` per link, so each node has its Wi-Fi interface and two wired
ones), with DSDV's `EnableBuffering` off (with it on, this topology hits
NS3-003 at +4.376445874 s on node 1: a queued packet sent on the empty route of a next hop
with no entry of its own, `NS_ASSERT failed, cond="interface >= 0"` in
`Ipv4L3Protocol::SendRealOut`). `ArmIsolationTest` runs it with
`--isolateArms=0` alone, after `heap-churn`, and after `heap-churn,olsr,aodv`,
and reports each comparison:

```text
isolateArms=0: dsdv-ring alone (#301):
##RUN## 1 dsdv-ring 73.3 2.4 9.5 1.01 10.64 2.86 0.5 inf 6.9368
##RUN## 2 dsdv-ring 40.0 2.3 5.5 0.55 21.50 3.50 inf inf 14.0435
isolateArms=0: dsdv-ring after heap-churn matches its rows alone (#301)
isolateArms=0: dsdv-ring after heap-churn,olsr,aodv matches its rows alone (#301)
```

The same output, 3 of 3 tries, on ns-3.49 (`ns3-dev:latest-debug`) and on
ns-3-dev `master` `a150de8f8866ba0f1d8ddbeba8df91e94f02ac31`, while
`aodv-spare-if` printed `DIFFERS` in the same runs. A scratch print of each
node's socket-map order, as interface indices, at its first periodic update
(`probe/order.patch` on the validation branch `claude/dsdv-301-probe`, not
merged) showed that the order did move, the same in each of the 3 tries:

| run | ns-3.49 | `master` `a150de8f` |
|-----|---------|---------------------|
| alone | every node `1 2 3` | every node `1 2 3` |
| after `heap-churn` | 7 of 8 changed (node 0 `3 1 2`, node 1 `2 3 1`, node 2 `3 2 1`, ...) | 7 of 8 changed (node 0 `1 3 2`, node 1 `2 1 3`, node 2 `2 1 3`, ...) |
| after `heap-churn,olsr,aodv` | 7 of 8 changed | 6 of 8 changed |

Run: [probe-301](https://github.com/swarm-routing/ns3-tools/actions/runs/45084812696)
(jobs `dsdv-ring on release|master, stock|order`); the same locally in
`ns3-dev:latest-debug` (ns-3.49), with this command (the AODV command above
stays at `bb2951e`, whose suite has no `dsdv-ring`):

```bash
git clone https://github.com/swarm-routing/ns3-tools && cd ns3-tools
git fetch origin afc1aa00d8ddd3836024d490a44a12cb85f567d5
git checkout afc1aa00d8ddd3836024d490a44a12cb85f567d5
docker run --rm -v "$PWD:/src:ro" \
    ghcr.io/swarm-routing/ns3-dev@sha256:10b2dfad3a936be95a14f59a33348de4bfebe798a77a7d6f2ceeb4bc2980a349 \
    ns3-build-contrib --test routing-bench=/src/ns3/routing-bench
```

(The commit is the one that added `dsdv-ring`, swarm-routing/ns3-tools#306's
head; the digest is `latest-debug` = `3.49-debug` as used for the local runs.
The minimal program is
[`routing-bench-test-suite.cc` at that commit](https://github.com/swarm-routing/ns3-tools/blob/afc1aa00d8ddd3836024d490a44a12cb85f567d5/ns3/routing-bench/test/routing-bench-test-suite.cc).)

## Root cause: five whys

1. **Why does the same seed give different AODV rows?** Which interface sends
   first, and with which random jitter, changes between runs. Ordering the maps
   by interface index made every churn level give the identical row (swarm-routing/ns3-tools#198), so
   the order of the per-interface loop is what varies.
2. **Why does the loop order vary?** AODV and DSDV iterate
   `std::map<Ptr<Socket>, Ipv4InterfaceAddress>`
   (`src/aodv/model/aodv-routing-protocol.h:256`, `:259`;
   `src/dsdv/model/dsdv-routing-protocol.h:151`; ns-3.48 and ns-3.49), and a
   `std::map` iterates in key order.
3. **Why is the key order arbitrary?** `Ptr<T>`'s `operator<` compares the raw
   pointers: `return PeekPointer<T>(lhs) < PeekPointer<T>(rhs);`
   (`src/core/model/ptr.h:580–583`, ns-3.49). The order is the order of the
   sockets' heap addresses, which follows every allocation and free made
   before the sockets were created, in any code in the process.
4. **Why does the order reach the results?** AODV draws
   `m_uniformRandomVariable->GetInteger(0, 10)` once per socket inside the
   socket-map loop when it sends a RREQ (`SendRequest`,
   `aodv-routing-protocol.cc:1123`, `:1150`), forwards one (`RecvRequest`,
   `:1490`, `:1512`) and sends a hello (`SendHello`, `:1984`, `:2011`); ns-3.49.
   So the order decides which interface gets which draw, and the order of the
   sends; this is the path swarm-routing/ns3-tools#198's patched control isolated. The RERR paths
   differ: `SendRerrWhenNoRouteToForward` iterates the socket map but sends
   directly, with no draw (`:2129`), and `SendRerrMessage` draws its jitter
   while iterating the interfaces of the precursors, not the socket map
   (`:2182`, `:2223`). DSDV draws nothing per socket: its triggered and
   periodic updates send in socket-map order (`dsdv-routing-protocol.cc:820`
   `SendTriggeredUpdate`, `:902` `SendPeriodicUpdate`), and the periodic
   timer's jitter is drawn once after the loop (`:959–960`). DSDV's send
   order does move with the heap, but on the one multi-interface topology
   tried its rows did not (swarm-routing/ns3-tools#301, detection item 5): no
   DSDV result has been shown to depend on the heap.
5. **Why did our checks not see it for months?** With one interface per node
   each map holds one entry and the order cannot vary, so every single-interface
   harness passed (swarm-routing/AntHocNet#362: `anthocnet-compare` passed, `isl-grid` failed). And a
   "run it twice" determinism gate allocates identically both times; only a
   change in *preceding* work (another arm, another protocol order, a static
   in unrelated code) exposes it (swarm-routing/AntHocNet#362 "Why the existing gates did not catch
   it").

**Root cause.** A container keyed by pointer value orders by heap address;
stock AODV and DSDV use one as the per-interface iteration order. AODV consumes
random draws in that order (shown); DSDV only sends in it (the order shown
to move, its results not: swarm-routing/ns3-tools#301).

## Diagrams

### Failing call chain

```mermaid
sequenceDiagram
    autonumber
    participant H as harness, same process
    participant ARM as an earlier arm
    participant AODV as aodv RoutingProtocol
    participant MAP as m_socketAddresses, keyed by Ptr Socket
    participant RNG as m_uniformRandomVariable
    H->>ARM: run arm 1 (allocates, frees)
    Note over H,ARM: the heap layout now depends on arm 1
    H->>AODV: run stock aodv, same seed
    AODV->>MAP: one socket per interface, inserted by pointer value
    AODV->>MAP: SendRequest iterates begin to end
    loop for each socket, in heap-address order
        AODV->>RNG: GetInteger(0, 10)
        RNG-->>AODV: jitter
        AODV->>AODV: Schedule SendTo(socket, packet) after jitter
    end
    Note over AODV,RNG: the interface that gets each draw, and the send order, follow the heap
```

### ns-3 types involved

```mermaid
classDiagram
    class Ptr_T {
        -T* m_ptr
        +operator less(lhs, rhs) compares PeekPointer
    }
    class aodv_RoutingProtocol {
        -map of Ptr Socket to Ipv4InterfaceAddress m_socketAddresses
        -map of Ptr Socket to Ipv4InterfaceAddress m_socketSubnetBroadcastAddresses
        -UniformRandomVariable m_uniformRandomVariable
        +SendRequest(dst)
        +RecvRequest(p, receiver, src)
        +SendHello()
        +SendRerrMessage(packet, precursors)
    }
    class dsdv_RoutingProtocol {
        -map of Ptr Socket to Ipv4InterfaceAddress m_socketAddresses
        +SendTriggeredUpdate()
        +SendPeriodicUpdate()
    }
    class Socket
    class Ipv4InterfaceAddress
    aodv_RoutingProtocol o-- Socket : keyed by Ptr
    aodv_RoutingProtocol o-- Ipv4InterfaceAddress
    dsdv_RoutingProtocol o-- Socket : keyed by Ptr
    Ptr_T ..> Socket : map order = heap address
```

### Harness processes: what `--isolateArms` changes

```mermaid
flowchart TB
    subgraph one["--isolateArms=0: one process"]
        A1["arm 1 runs, reshapes the heap"] --> A2["stock aodv: socket order follows arm 1"]
    end
    subgraph iso["--isolateArms (default since v1.1.0)"]
        Z["zygote, forked before the harness allocates"]
        Z --> W1["worker: arm 1"]
        Z --> W2["worker: stock aodv, same starting heap every time"]
        W1 --> P["parent: ##MATCH##, ##COMMON##, table"]
        W2 --> P
    end
    N["still open: allocations inside one arm's own run<br/>(multi-interface scenario, single arm)"]
    W2 -.-> N
```

## Source excerpts

`src/aodv/model/aodv-routing-protocol.h:255–259`, ns-3.49 (same lines in
ns-3.48):

```cpp
    /// Raw unicast socket per each IP interface, map socket -> iface address (IP + mask)
    std::map<Ptr<Socket>, Ipv4InterfaceAddress> m_socketAddresses;
    /// Raw subnet directed broadcast socket per each IP interface, map socket -> iface address (IP
    /// + mask)
    std::map<Ptr<Socket>, Ipv4InterfaceAddress> m_socketSubnetBroadcastAddresses;
```

`src/core/model/ptr.h:579–583`, ns-3.49:

```cpp
bool
operator<(const Ptr<T>& lhs, const Ptr<T>& rhs)
{
    return PeekPointer<T>(lhs) < PeekPointer<T>(rhs);
}
```

`src/aodv/model/aodv-routing-protocol.cc:1122–1155`, ns-3.49 (`SendRequest`,
shortened):

```cpp
    // Send RREQ as subnet directed broadcast from each interface used by aodv
    for (auto j = m_socketAddresses.begin(); j != m_socketAddresses.end(); ++j)
    {
        Ptr<Socket> socket = j->first;
        Ipv4InterfaceAddress iface = j->second;
        ...
        Simulator::Schedule(MilliSeconds(m_uniformRandomVariable->GetInteger(0, 10)),
                            &RoutingProtocol::SendTo,
                            this,
                            socket,
                            packet,
                            destination);
    }
```

## Corrective actions (ours)

The code is stock ns-3: we do not patch it (org golden rule 2; the
`ns3-dev` images stay stock).

| Action | Where | Status |
|--------|-------|--------|
| Each arm in its own worker process, forked from one zygote, by default (`--isolateArms`) | ns3-tools [swarm-routing/ns3-tools#202](https://github.com/swarm-routing/ns3-tools/pull/202), v1.1.0; `ns3/routing-bench/README.md` "Each arm in its own process" | done |
| The isolation test forks every run from one prepared state | ns3-tools [swarm-routing/ns3-tools#212](https://github.com/swarm-routing/ns3-tools/pull/212), v1.1.1 | done |
| AntHocNet's own adapter orders its maps by the bound device's interface index | [swarm-routing/AntHocNet#471](https://github.com/swarm-routing/AntHocNet/pull/471) | done |
| The `leo-walker` gate runs the stock `aodv` arm in its own process | [swarm-routing/AntHocNet#1059](https://github.com/swarm-routing/AntHocNet/pull/1059) | done |
| The `isl-grid` order case compares the `anthocnet` rows only ("aodv is upstream ns-3 and still pointer-keyed"); methodology's threat-to-validity note | swarm-routing/AntHocNet `tools/checks/check-seed-independence.py`, `docs/benchmarks/methodology.md` | done |

## Preventive actions

| Action | Where | Status |
|--------|-------|--------|
| `ArmIsolationTest`: every stock arm and `aodv-spare-if` alone vs after `heap-churn` and other arms must be identical when isolated; the stock single-process behaviour is reported | ns3-tools `routing-bench-test-suite.cc` (swarm-routing/ns3-tools#202, swarm-routing/ns3-tools#212) | done |
| `ArmIsolationTest` also reports `dsdv-ring` (stock DSDV, three active interfaces per node) alone vs after `heap-churn` and after `heap-churn,olsr,aodv`, in one process | ns3-tools `routing-bench-test-suite.cc` ([swarm-routing/ns3-tools#301](https://github.com/swarm-routing/ns3-tools/issues/301)) | done |
| The suite also runs through the bare test runner, with a second arm module installed | ns3-tools `.github/workflows/ns3.yml` ([swarm-routing/ns3-tools#214](https://github.com/swarm-routing/ns3-tools/pull/214), swarm-routing/ns3-tools#212) | done |
| AntHocNet's seed-independence gate (order case for `isl-grid`) | swarm-routing/AntHocNet `tools/checks/check-seed-independence.py` (swarm-routing/AntHocNet#471) | done |
| Measure the dependence on ns-3-dev `master` with numbers (the differing `##RUN##` fields, swarm-routing/ns3-tools#198's torus `delaySum`/`l3tx`) for the upstream text | [swarm-routing/ns3-tools#244](https://github.com/swarm-routing/ns3-tools/issues/244) | open |
| A standalone stock-ns-3 reproducer for the upstream report | [swarm-routing/ns3-tools#241](https://github.com/swarm-routing/ns3-tools/issues/241) | open |
| On a fixed ns-3 release: a multi-interface, single-process (`--isolateArms=0`) heap-churn case that must pass for `aodv` and `dsdv` | [swarm-routing/ns3-tools#206](https://github.com/swarm-routing/ns3-tools/issues/206), [swarm-routing/ns3-tools#239](https://github.com/swarm-routing/ns3-tools/issues/239) | open (needs the upstream fix) |

## Upstream report

**Status: reported** as [nsnam/ns-3-dev#1409](https://gitlab.com/nsnam/ns-3-dev/-/work_items/1409)
on 2026-11-19, by [swarm-routing/ns3-upstream-report](https://github.com/swarm-routing/ns3-upstream-report)
from the text kept in [swarm-routing/ns3-tools#206](https://github.com/swarm-routing/ns3-tools/issues/206);
replies go out from that repository's `replies/NS3-002/`. A volunteer
(Aarohi Sharma) offered to write the fix; we review and test it, and open no
merge request ourselves. The stock dependence was re-shown on ns-3-dev `master` `8ec9b4a1`
([comment](https://github.com/swarm-routing/ns3-tools/issues/206#issuecomment-6904893072)); a standalone stock-ns-3 program for the report is
[swarm-routing/ns3-tools#241](https://github.com/swarm-routing/ns3-tools/issues/241).

Proposed fix (from swarm-routing/ns3-tools#206): key the maps by interface index, for example
`std::map<uint32_t, std::pair<Ptr<Socket>, Ipv4InterfaceAddress>>`, so
iteration follows interface order; the send loops keep their bodies and the
lookups by socket or address become lookups by interface index. The receive
path then needs the interface index directly, for example bound into the
receive callback when the socket is created: DSDV's receive sockets are bound
to `Ipv4Address::GetAny()` (`RecvDsdv()` looks the socket up with
`m_socketAddresses[socket]`, `dsdv-routing-protocol.cc:562`), so a socket's
own address does not identify its interface.

**Why the index-keyed fix, not a comparator on the bound device**
(swarm-routing/ns3-tools#301, found by the volunteer's review of 2026-11-22,
[note](https://gitlab.com/nsnam/ns-3-dev/-/work_items/1409#note_4295870704)).
The smaller alternative, keeping `Ptr<Socket>` keys with a comparator on
`socket->GetBoundNetDevice()->GetIfIndex()` (the change AntHocNet made in
swarm-routing/AntHocNet#471), needs every socket bound before it is inserted.
DSDV's `NotifyInterfaceUp()` (`:1003`) and `NotifyAddAddress()` (`:1065`)
bind theirs with `BindToNetDevice()`, and so does AODV's
`NotifyRemoveAddress()`, but DSDV's `NotifyRemoveAddress()`
(`dsdv-routing-protocol.cc:1082–1101`, ns-3.49) creates its replacement
socket without `BindToNetDevice()`:

```cpp
            Ptr<Socket> socket =
                Socket::CreateSocket(GetObject<Node>(), UdpSocketFactory::GetTypeId());
            NS_ASSERT(socket);
            socket->SetRecvCallback(MakeCallback(&RoutingProtocol::RecvDsdv, this));
            // Bind to any IP address so that broadcasts can be received
            socket->Bind(InetSocketAddress(Ipv4Address::GetAny(), DSDV_PORT));
            socket->SetAllowBroadcast(true);
            m_socketAddresses.insert(std::make_pair(socket, iface));
```

That socket has no bound device, so the comparator would have nothing to
order it by, and would fall back to pointer order. `NotifyRemoveAddress()` is
given the interface index `i`, so a map keyed by the index works there too.
The missing `BindToNetDevice()` is a separate inconsistency that the same
merge request could fix.

## Timeline

| Date | Event |
|------|-------|
| 2026-08-05 | swarm-routing/AntHocNet#362: `isl-grid` rows depend on `--protocols` order |
| 2026-09-24 | swarm-routing/AntHocNet#471 merged: AntHocNet's own maps ordered by interface; the order case gates `anthocnet` only |
| 2026-10-16 | swarm-routing/AntHocNet#675: stock AODV satellite rows move with unrelated code (v2.2.0 re-baseline) |
| 2026-11-15 | swarm-routing/AntHocNet#1039 (the `leo-walker` gate), swarm-routing/ns3-tools#198 (cause shown), swarm-routing/ns3-tools#202 merged (`--isolateArms`, v1.1.0), swarm-routing/ns3-tools#206 opened with the upstream text, swarm-routing/AntHocNet#1059 merged; swarm-routing/ns3-tools#211 and swarm-routing/ns3-tools#212 (the test's own heap, v1.1.1) |
| 2026-11-16 | registered as NS3-002, RCAPA ticket swarm-routing/ns3-tools#239; `ArmIsolationTest` still reports `DIFFERS` on ns-3-dev `master` `8ec9b4a1` and on 3.49, 3/3 each ([comment](https://github.com/swarm-routing/ns3-tools/issues/206#issuecomment-6904893072)) |
| 2026-11-19 | reported upstream as [nsnam/ns-3-dev#1409](https://gitlab.com/nsnam/ns-3-dev/-/work_items/1409) |
| 2026-11-22 | the volunteer's DSDV review on [nsnam/ns-3-dev#1409](https://gitlab.com/nsnam/ns-3-dev/-/work_items/1409): DSDV's `NotifyRemoveAddress()` creates an unbound socket (answered in swarm-routing/ns3-upstream-report#74); swarm-routing/ns3-tools#301: DSDV's send order moves with the heap, its rows do not (`dsdv-ring`, `matches` 3/3 on ns-3.49 and `master` `a150de8f`) |
| 2026-12-25 | swarm-routing/sim-tools#5: AntHocNet's unmodified `isl-grid` gives four different pairs of `aodv` rows for five arm orders on ns-3.48; the committed stock `aodv` satellite rows leave the byte-for-byte criterion ([comment](https://github.com/swarm-routing/sim-tools/issues/239#issuecomment-8069690155)) |
| 2026-12-27 | swarm-routing/sim-tools#301: the size of the effect on the satellite cells, stock AODV over ten heap layouts and 20 seeds ([comment](https://github.com/swarm-routing/sim-tools/issues/239#issuecomment-8117439181)) |

## Links

- Investigation: [swarm-routing/AntHocNet#362](https://github.com/swarm-routing/AntHocNet/issues/362), [swarm-routing/AntHocNet#675](https://github.com/swarm-routing/AntHocNet/issues/675), [swarm-routing/AntHocNet#1039](https://github.com/swarm-routing/AntHocNet/issues/1039), [swarm-routing/ns3-tools#198](https://github.com/swarm-routing/ns3-tools/issues/198), [swarm-routing/ns3-tools#211](https://github.com/swarm-routing/ns3-tools/issues/211)
- Fixes on our side: [swarm-routing/AntHocNet#471](https://github.com/swarm-routing/AntHocNet/pull/471), [swarm-routing/AntHocNet#1040](https://github.com/swarm-routing/AntHocNet/pull/1040) (hid it), [swarm-routing/AntHocNet#1059](https://github.com/swarm-routing/AntHocNet/pull/1059), [swarm-routing/ns3-tools#202](https://github.com/swarm-routing/ns3-tools/pull/202), [swarm-routing/ns3-tools#212](https://github.com/swarm-routing/ns3-tools/pull/212), [swarm-routing/ns3-tools#214](https://github.com/swarm-routing/ns3-tools/pull/214)
- Upstream: [nsnam/ns-3-dev#1409](https://gitlab.com/nsnam/ns-3-dev/-/work_items/1409); its text: [swarm-routing/ns3-tools#206](https://github.com/swarm-routing/ns3-tools/issues/206); DSDV check: [swarm-routing/ns3-tools#301](https://github.com/swarm-routing/ns3-tools/issues/301); RCAPA ticket: [swarm-routing/ns3-tools#239](https://github.com/swarm-routing/ns3-tools/issues/239)
- ns-3 sources (ns-3.49 tag): [`aodv-routing-protocol.h`](https://gitlab.com/nsnam/ns-3-dev/-/blob/ns-3.49/src/aodv/model/aodv-routing-protocol.h), [`aodv-routing-protocol.cc`](https://gitlab.com/nsnam/ns-3-dev/-/blob/ns-3.49/src/aodv/model/aodv-routing-protocol.cc), [`dsdv-routing-protocol.h`](https://gitlab.com/nsnam/ns-3-dev/-/blob/ns-3.49/src/dsdv/model/dsdv-routing-protocol.h), [`dsdv-routing-protocol.cc`](https://gitlab.com/nsnam/ns-3-dev/-/blob/ns-3.49/src/dsdv/model/dsdv-routing-protocol.cc), [`ptr.h`](https://gitlab.com/nsnam/ns-3-dev/-/blob/ns-3.49/src/core/model/ptr.h)
