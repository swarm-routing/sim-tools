# NS3-009: AODV and DSDV rewrite a queued packet's source address when its route is found

## Summary

| | |
|---|---|
| ID | NS3-009 |
| RCAPA ticket | [swarm-routing/sim-tools#570](https://github.com/swarm-routing/sim-tools/issues/570): `[rcapa] NS3-009 AODV and DSDV rewrite a queued packet's source address when its route is found` |
| Status | open upstream; worked around (the satellite harnesses count the packets FlowMonitor skips) |
| Found | 2026-12-27, in swarm-routing/sim-tools#534 |
| Last checked | 2026-12-27 (the reproducer on ns-3.42, 3.48, 3.49 and ns-3-dev `master` `da109f02`) |
| ns-3 versions | run: 3.42, 3.48, 3.49, ns-3-dev `master` `da109f02`; read: 3.19, 3.36, 3.42, 3.48, 3.49, the same `master`; not affected: 3.10 (read) |
| Modules | aodv, dsdv (`RoutingProtocol::SendPacketFromQueue`); seen through flow-monitor (`Ipv4FlowProbe::ForwardUpLogger`) |
| Impact on our repositories | the `aodv` rows of `isl-grid` and `leo-walker`: `##RUN##` missed the packets queued at the source (up to 0.18 points of PDR on the 300 s grid cells, 1.2 on seed 1 of the 40 s SAGIN cell). `routing-compare`'s nodes have one interface: not affected |
| Upstream | not yet reported |

A packet sent before a route exists waits in AODV's queue with the source
address of the node's first interface. When the route is found and uses another
interface, AODV overwrites the source address. UDP and TCP have already built
the packet for the first one: with checksums on, UDP loses it and a TCP
connection never opens. FlowMonitor does not count its delivery. DSDV has the
same line.

## Problem and detection

`leo-walker --sagin` printed a `##RUN##` PDR for stock `aodv` below its own
`# account` books (swarm-routing/sim-tools#534): on seed 1 the application
received 558 of 567 packets, FlowMonitor 551. FlowMonitor's own table named the
missing ones: flow 10.0.2.13 to 10.0.2.49 had 9 packets sent and none received,
while 6 of them had arrived, all sent before the flow's route existed.

## Reproduction

```bash
docker run --rm -v "$PWD/docs/ns3-rcapa:/repro:ro" ghcr.io/swarm-routing/ns3-dev:latest-debug bash -c \
    'cd /opt/ns-3 && cp /repro/aodv-queued-source.cc scratch/ && ./ns3 build scratch/aodv-queued-source &&
     ./ns3 run --no-build "scratch/aodv-queued-source --transport=tcp --checksum=1"'
```

- Image: `ghcr.io/swarm-routing/ns3-dev:latest-debug@sha256:2423cff2a6314e8ef84cd11aa44fee1214b6bd0e014d964110ff076577f1f468` (ns-3.49)
- Seed / RngRun: the defaults
- Expected: ten packets received, no source address rewritten
- Actual, the same on every release run (stock AODV, ten packets):

  | Transport | Checksums | S with one interface (control) | S with two interfaces |
  |-----------|-----------|--------------------------------|-----------------------|
  | UDP | off | 10 received, FlowMonitor 10 | 10 received, FlowMonitor **9** |
  | UDP | on | 10 received, FlowMonitor 10 | **9** received, FlowMonitor 9 |
  | TCP | off | 10 received, the first at 1.13 s | 10 received, the first at **4.36 s** |
  | TCP | on | 10 received, the first at 1.13 s | **0** received |

  (ns-3.42's control times differ by 0.01 s.) DSDV with TCP rewrites the source
  as well, then aborts on NS3-003.
- Minimal program: [`aodv-queued-source.cc`](aodv-queued-source.cc), as run: [at `fb95433`](https://github.com/swarm-routing/sim-tools/blob/fb954333061c97818af32fde70f458ae508b6967/docs/ns3-rcapa/aodv-queued-source.cc)

## Root cause: five whys

1. **Why does `##RUN##` miss packets the application received?**
   `Ipv4FlowProbe::ForwardUpLogger` does not report a delivery whose source or
   destination differs from those in the tag of the first send: it takes the
   packet for an encapsulated one ("Not reporting encapsulated packet",
   `src/flow-monitor/model/ipv4-flow-probe.cc`, ns-3.49).
2. **Why does the source differ?** `SendPacketFromQueue` overwrites it with the
   route's (`header.SetSource(route->GetSource())`,
   `src/aodv/model/aodv-routing-protocol.cc:2033`,
   `src/dsdv/model/dsdv-routing-protocol.cc:1192`, ns-3.49).
3. **Why does the packet carry another one?** `RouteOutput` has no route, so
   `LoopbackRoute` answers with the address of the first AODV interface
   (`src/aodv/model/aodv-routing-protocol.cc:1024`, ns-3.49). On a node with
   several interfaces the route found later may use another one.
4. **Why is that harmful beyond a counter?** The transport has used that address
   already: in the UDP and TCP checksum, and in TCP's endpoint. The comment in
   `LoopbackRoute` says so: AODV "needs to guess correctly what the eventual
   source address will be" (lines 992 to 999). With checksums on the receiver
   drops the packet; with them off TCP's SYN-ACK goes to an address the
   connection does not have.
5. **Why did no test catch it?** With one interface the guess is always right,
   and ns-3 leaves checksums off by default. Our books check
   (`ns3-scenario-check results`) covers `leo-walker` only, and no committed
   SAGIN cell runs `aodv`.

## Effect on recorded rows

Measured with one binary, the skipped deliveries counted or not (`aodv`, 300 s,
3 seeds): `isl-grid` sat-base 99.93 / 99.90 / 99.93 % becomes 100.00 %, sat-seam
99.82 / 99.89 / 99.84 % becomes 100.00 %, and the mean delay rises, because the
skipped packets are the ones that waited. AntHocNet's committed `isl-grid`
`aodv` rows (99.95 to 99.98 %) print no books, so whether they miss packets for
this reason is not known; they were not rerun. Its committed `leo-walker` and
SAGIN rows agree with their books.

## Diagrams

### Failing call chain

```mermaid
sequenceDiagram
    participant U as UDP or TCP (S)
    participant A as AODV (S)
    participant D as D
    U->>A: RouteOutput(D): no route
    A-->>U: LoopbackRoute, source = first interface
    U->>A: packet built for that source, queued
    A->>D: RREQ
    D-->>A: RREP through the second interface
    A->>A: SendPacketFromQueue: SetSource(second interface)
    A->>D: packet
    Note over D: checksum fails, or FlowMonitor skips it
```

### ns-3 types involved

```mermaid
classDiagram
    class aodv_RoutingProtocol {
      RouteOutput()
      LoopbackRoute()
      SendPacketFromQueue()
    }
    class dsdv_RoutingProtocol {
      SendPacketFromQueue()
    }
    class Ipv4FlowProbe {
      SendOutgoingLogger()
      ForwardUpLogger()
    }
    class FlowMonitor {
      ReportLastRx()
    }
    Ipv4FlowProbe --> FlowMonitor : only when the source is the tagged one
    aodv_RoutingProtocol ..> Ipv4FlowProbe : a rewritten source
    dsdv_RoutingProtocol ..> Ipv4FlowProbe : a rewritten source
```

## Source excerpts

`src/aodv/model/aodv-routing-protocol.cc:2031–2036`, ns-3.49:

```cpp
        UnicastForwardCallback ucb = queueEntry.GetUnicastForwardCallback();
        Ipv4Header header = queueEntry.GetIpv4Header();
        header.SetSource(route->GetSource());
        header.SetTtl(header.GetTtl() +
                      1); // compensate extra TTL decrement by fake loopback routing
        ucb(route, p, header);
```

## Corrective actions (ours)

| Action | Where | Status |
|--------|-------|--------|
| `isl-grid` and `leo-walker` report to FlowMonitor each delivery it skipped because only the source differs from the tagged one, so every column of the row covers the packets the application received. The arm itself stays stock; a run without such a packet is unchanged, and with `ChecksumEnabled` on none is counted, because UDP and TCP drop it; `leo-walker`'s `# account` books leave it out then, too | `CountRewrittenSources()`, `ns3/routing-bench/model/satellite-common.cc`; `LocalDeliver()`, `ns3/routing-bench/model/leo-walker.cc` (swarm-routing/sim-tools#573, swarm-routing/sim-tools#579; found in swarm-routing/sim-tools#534) | done |

## Preventive actions

| Action | Where | Status |
|--------|-------|--------|
| The suite's `aodv` case on a 3 x 3 torus must deliver 100 %, and `aodv` under `--sagin` must print the PDR of its books; both failed before the change (97.66 % on the torus) | `ns3/routing-bench/test/routing-bench-test-suite.cc` | done |
| The reproducer, which prints a `VERDICT` line: re-run it on every new `latest` until a release carries a fix | [`aodv-queued-source.cc`](aodv-queued-source.cc), [swarm-routing/sim-tools#570](https://github.com/swarm-routing/sim-tools/issues/570) | open |

## Upstream report

Status: not yet drafted in swarm-routing/ns3-upstream-report. The maintainer
files upstream reports under their own account.

> **Title:** aodv, dsdv: a queued packet's source address is rewritten when its
> route is found, which breaks UDP and TCP on a node with several interfaces
>
> `LoopbackRoute` returns the address of the first interface, the transport
> builds the packet for it, and `SendPacketFromQueue` later replaces it with the
> route's source. With `ChecksumEnabled`, UDP loses the packet and TCP never
> connects. Removing `header.SetSource(route->GetSource())` from both files
> gives ten of ten packets in every AODV case of the attached program.

Not checked: what the change does to ns-3's own aodv and dsdv suites.

## Timeline

| Date | Event |
|------|-------|
| 2026-12-27 | FlowMonitor's table for swarm-routing/sim-tools#534's cell names the skipped packets; the two lines read in every release above ([comment](https://github.com/swarm-routing/sim-tools/issues/570#issuecomment-8113363274)) |
| 2026-12-27 | Duplicate search: nothing upstream ([comment](https://github.com/swarm-routing/sim-tools/issues/570#issuecomment-8113365573)) |
| 2026-12-27 | Reproducer on ns-3.42, 3.48 and 3.49 ([comment](https://github.com/swarm-routing/sim-tools/issues/570#issuecomment-8113367775)) |
| 2026-12-27 | The same on `master` `da109f02`: not fixed there ([comment](https://github.com/swarm-routing/sim-tools/issues/570#issuecomment-8113450581)) |
| 2026-12-27 | Trial fix on ns-3.49 ([comment](https://github.com/swarm-routing/sim-tools/issues/570#issuecomment-8113369813)) |
| 2026-12-27 | Effect on our satellite rows ([comment](https://github.com/swarm-routing/sim-tools/issues/570#issuecomment-8113382909)) |

## Links

- [swarm-routing/sim-tools#570](https://github.com/swarm-routing/sim-tools/issues/570) (the RCAPA ticket), swarm-routing/sim-tools#534 (where it was found)
- NS3-002, why two binaries cannot be compared row by row for `aodv` here: [socket-map-heap-order](ns3-rcapa-socket-map-heap-order.md)
- NS3-003, which DSDV meets first with TCP: [dsdv-null-route](ns3-rcapa-dsdv-null-route.md)
- ns-3 source: [`aodv-routing-protocol.cc` at ns-3.49](https://gitlab.com/nsnam/ns-3-dev/-/blob/ns-3.49/src/aodv/model/aodv-routing-protocol.cc), [`dsdv-routing-protocol.cc` at ns-3.49](https://gitlab.com/nsnam/ns-3-dev/-/blob/ns-3.49/src/dsdv/model/dsdv-routing-protocol.cc)
