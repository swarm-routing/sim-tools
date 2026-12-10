# NS3-008: ns-3.49's no-route ICMP errors flood route discoveries under AODV (26 pp PDR, 3.4× NRL)

## Summary

| | |
|---|---|
| ID | NS3-008 |
| RCAPA ticket | [swarm-routing/sim-tools#510](https://github.com/swarm-routing/sim-tools/issues/510): `[rcapa] NS3-008 AODV behind IcmpErrorGuardHelper on ns-3.49 loses 26 pp PDR and 3.4x NRL in a near-static MANET vs 3.42's in-tree arm` |
| Status | worked around (the `aodv` arm vetoes every no-route ICMP error); upstream draft in progress |
| Found | 2026-12-10, in AntHocNet's v2.7.0 BeeAdHoc-anchor confirmation on ns-3.49 (campaign `v270a-c349`) |
| Last checked | 2026-12-10 (runs on ns-3.48 and ns-3.49; source read of both) |
| ns-3 versions | run: 3.49 (affected), 3.48 (not affected); read: 3.48, 3.49; ns-3-dev `master` not checked yet |
| Modules | internet (`Ipv4L3Protocol::SendIcmpNoRoute`, called from `Ipv4L3Protocol::Receive` and `Ipv4L3Protocol::RouteInputError`), aodv (its RERR for the same drop) |
| Impact on our repositories | every comparison with the `aodv` arm on ns-3.49: the AODV reference of AntHocNet's, ARA's, BeeAdHoc's and HOPNET's anchors |
| Upstream | not yet reported (draft: swarm-routing/ns3-upstream-report `reports/NS3-008.md`) |

ns-3.49 answers every no-route failure of a forwarding node with an ICMP
Destination Unreachable (net) to the datagram's source (RFC 1812). Under AODV
a relay that cannot forward a data packet already reports it with its own
RERR (RFC 3561 section 6.11); the ICMP error comes on top, and the relay has
to discover a route back to the source to send it. In a near-static,
partitioned MANET those discoveries multiply: on the v270a pause-1000 cell
AODV loses 26 pp of PDR and gains 3.4× the routing overhead against ns-3.42
and ns-3.48.

## Problem and detection

AntHocNet's v2.7.0 confirmation campaign (`v270a-c349`, plan
`tools/bench/campaigns/v2.7.0-beeadhoc-anchor-confirm349.yaml` in
swarm-routing/AntHocNet) re-ran the v270a anchor cells on the org's shared
ns-3.49 image, with sim-tools' `routing-bench` v1.2.0 as the harness (its
`aodv` arm behind the NS3-001 guard). DSDV and BeeAdHoc barely moved between
ns-3.42 (v270a) and ns-3.49; AODV moved a lot. Means over seeds, v270a (n=10)
against c349 (n=20):

| Cell | Arm | v270a (3.42) PDR / NRL | c349 (3.49) PDR / NRL |
|------|-----|------------------------|-----------------------|
| pause 1000 | aodv | 84.42 / 21.04 | 58.39 / 72.51 |
| pause 1 | aodv | 67.57 / 28.63 | 59.38 / 39.69 |
| pause 1000 | dsdv | 97.94 / 9.31 | 98.05 / 9.36 |

`scenario_check` passed every cell, so the move was not a broken run. The
anchor reading was held (the plan's rule 4) and the ticket opened before the
investigation.

## Reproduction

```bash
# The v270a pause-1000 cell, seeds 1-2, on each image (routing-bench at
# sim-tools main 60f4ca0; the two scratch arms below were local, never shipped)
ns3-build-contrib routing-bench=/src/ns3/routing-bench
./ns3 run --no-build "routing-compare --scenario=paper --nNodes=100 --time=900 \
    --areaX=3000 --areaY=1000 --flows=20 --cbrBps=2048 --speed=10 --speedMin=0 \
    --pause=1000 --propagation=tworay --range=250 --diag --mobility=rwp \
    --transport=udp --firstRun=1 --runs=2 --protocols=aodv,dsdv"
```

- Images: `ghcr.io/swarm-routing/ns3-dev:3.49-optimized@sha256:07e6332093217db66896defe2c8ac3f9ef29782948cae1809573455ff166d6e8`, `ghcr.io/swarm-routing/ns3-dev:3.48-optimized@sha256:5585a93c5cea1980592539e2d26a4e111e0ff4b0cc63b3dfd6ea5de459d80d3f`
- Seeds: `--firstRun=1 --runs=2`
- Expected: AODV at ns-3.48's level (as DSDV stays at its own)
- Actual (PDR / NRL per seed; `# guard` = the guard's counters: no-route failures where 3.49 sends an error, of which [nsnam/ns-3-dev!3101](https://gitlab.com/nsnam/ns-3-dev/-/merge_requests/3101)'s rules allow, of which the guard vetoed):

| ns-3 | Arm | Seed 1 | Seed 2 | Guard (seed 1; seed 2) |
|------|-----|--------|--------|------------------------|
| 3.49 | `aodv` (v1.2.0: guard with the merge request's rules) | 41.5 / 335.0 | 87.8 / 42.4 | 32008 / 25529 / 6479; 8496 / 6899 / 1597 |
| 3.49 | scratch `aodv-noicmp` (guard vetoes every error) | 83.4 / 75.9 | 94.8 / 18.7 | 7215 / 0 / 7215; 2424 / 0 / 2424 |
| 3.49 | scratch `aodv-raw` (no guard) | livelock at 287.77 s (NS3-001) | – | – |
| 3.48 | `aodv` (guard inert) | 82.3 / 78.6 | 94.8 / 18.7 | 7632 / 7249 / 0; 2424 / 2362 / 0 |
| 3.42 | AntHocNet's in-tree arm (v270a) | 77.3 / 92.4 | 94.2 / 17.9 | – |
| 3.49 | `dsdv` | 96.6 / 22.6 | 98.7 / 17.4 | – |

Seed 2's `##RUN##` row of `aodv-noicmp` on ns-3.49 is byte-identical to
`aodv` on ns-3.48. v270a's in-tree harness assigns its streams differently,
so 3.42 compares in level only.

- Standalone program on stock ns-3 (no routing-bench), for the upstream
  report: [`aodv-icmp-flood.cc`](aodv-icmp-flood.cc), a 100-node near-static
  field (random waypoint, U(0, 10) m/s, 1000 s pause, two-ray ground),
  stock `AodvHelper`, 20 CBR flows for 300 s. Stock ns-3.49 livelocks
  (NS3-001), so it runs on ns-3.49 with
  [nsnam/ns-3-dev!3101](https://gitlab.com/nsnam/ns-3-dev/-/merge_requests/3101) applied
  (`ns3/patches/apply.sh <tree> NS3-001`) against stock ns-3.48
  (`--RngRun=1` and `2`, `ns3-dev:3.4x-optimized`):

  | ns-3 | seed 1: PDR / no-route drops / ICMP errors sent | seed 2 |
  |------|-------------------------------------------------|--------|
  | 3.48, stock | 88.9 / 996 / 0 | 91.6 / 881 / 0 |
  | 3.49 with the merge request | 75.8 / 3702 / 2999 | 89.0 / 1429 / 1231 |

- Minimal test: `AodvRelayIcmpVetoTest` in
  `ns3/routing-bench/test/routing-bench-test-suite.cc` (a chain 0 - 1 - 2
  whose relay loses its link mid-flow: under the merge request's rules node 0 receives
  ICMP errors on ns-3.49, none under `veto-all`).

## Root cause: five whys

1. **Why does AODV lose PDR on ns-3.49 and not on ns-3.48?** Because on 3.49
   the arm's relays send ICMP errors that 3.48 never sends; vetoing every one
   of them gives 3.48's rows back (seed 2 byte for byte), and nothing else
   differs: ns-3's AODV source is unchanged between 3.48 and 3.49 (only
   includes, the log macro and configuration checks in `DoInitialize`), and
   the harness's `aodv` arm is AntHocNet's in-tree arm with the guard around
   it (evidence: the runs above; the source diff logged on the ticket).
2. **Why does ns-3.49 send those errors?** `Ipv4L3Protocol::Receive` calls
   `SendIcmpNoRoute` when `RouteInput` returns false, and
   `Ipv4L3Protocol::RouteInputError` calls it for the error callback
   (`src/internet/model/ipv4-l3-protocol.cc:647` and `:1424`, ns-3.49): an
   RFC 1812 router answers an unforwardable datagram with a net unreachable
   (the source comment cites
   [nsnam/ns-3-dev#825](https://gitlab.com/nsnam/ns-3-dev/-/issues/825),
   "Ping does not react to ICMP errors").
3. **Why are they sent under AODV at all, after the NS3-001 guard?** The guard
   applies [nsnam/ns-3-dev!3101](https://gitlab.com/nsnam/ns-3-dev/-/merge_requests/3101)'s rules, which stop only the errors that can
   livelock (to a non-host or own source, for a non-unicast destination, a
   fragment or an ICMP error). An AODV relay with no route for another host's
   data packet sends its RERR and returns no route
   (`RoutingProtocol::Forwarding`, `src/aodv/model/aodv-routing-protocol.cc:633–689`,
   ns-3.49); `Receive` then sends the error to that host, which the merge request allows
   (25529 of 32008 failures on seed 1).
4. **Why does each error cost so much?** The error is a new datagram from the
   relay to the source. The relay often has no route to the source (AODV
   keeps routes per destination, and the reverse route may have expired), so
   AODV queues the error and floods an RREQ for it; that discovery fails or
   succeeds late in a partitioned, near-static topology, and its own drops
   raise further no-route failures (seed 1: 32008 with the errors against
   7215 without). NRL rises 4.4× on seed 1 (the RREQs; the ICMP itself is not
   counted as control), the run's events about 2×, and the extra contention
   costs data delivery (PDR 41.5 against 83.4).
5. **Why did no test catch it?** NS3-001's tests checked that the guard stops
   the livelock and that the reachable flow is delivered, not what the
   allowed errors cost; DSDV and the swarm arms do not use the error
   callback this way, so only AODV moved, and the shared-image confirmation
   was the first campaign to run AODV at anchor scale on 3.49.

## Diagrams

### Failing call chain

```mermaid
sequenceDiagram
    participant S as Source (node A)
    participant R as Relay (AODV)
    participant L3 as Ipv4L3Protocol (relay)
    participant I as Icmpv4L4Protocol (relay)
    S->>R: data to D (route via R)
    R->>L3: RouteInput: no valid route to D
    R-->>S: RERR (RFC 3561 6.11)
    L3->>L3: Receive: DROP_NO_ROUTE
    L3->>I: SendIcmpNoRoute (ns-3.49)
    I->>R: RouteOutput(ICMP to S)
    R->>R: no route to S: queue the error, flood RREQ for S
    R-->>S: ICMP net unreachable (if the discovery succeeds)
```

### ns-3 types involved

```mermaid
classDiagram
    class Ipv4L3Protocol {
      Receive()
      RouteInputError()
      SendIcmpNoRoute()
    }
    class Icmpv4L4Protocol {
      SendDestUnreachNetwork()
    }
    class IcmpErrorGuardRouting {
      mode: nsnam-3101 or veto-all
      RouteInput()
      RouteOutput()
    }
    class aodv_RoutingProtocol {
      RouteInput()
      Forwarding()
      SendRerrWhenNoRouteToForward()
    }
    Ipv4L3Protocol --> IcmpErrorGuardRouting : routing protocol
    IcmpErrorGuardRouting --> aodv_RoutingProtocol : wraps
    Ipv4L3Protocol --> Icmpv4L4Protocol : no-route error
    Icmpv4L4Protocol --> IcmpErrorGuardRouting : RouteOutput (vetoed)
```

## Source excerpts

`src/internet/model/ipv4-l3-protocol.cc:643–669`, ns-3.49:

```cpp
    if (!m_routingProtocol->RouteInput(packet, ipHeader, device, m_ucb, m_mcb, m_lcb, m_ecb))
    {
        NS_LOG_WARN("No route found for forwarding packet.  Drop.");
        m_dropTrace(ipHeader, packet, DROP_NO_ROUTE, this, interface);
        SendIcmpNoRoute(ipHeader, packet);
    }
...
    if (!m_ipForward || ipHeader.GetDestination().IsMulticast() ||
        ipHeader.GetDestination() == Ipv4Address::GetBroadcast())
    {
        return;
    }
    Ptr<Icmpv4L4Protocol> icmp = GetIcmp();
    if (icmp)
    {
        icmp->SendDestUnreachNetwork(ipHeader, packet);
    }
```

`src/aodv/model/aodv-routing-protocol.cc:686–689`, ns-3.49:

```cpp
    NS_LOG_LOGIC("route not found to " << dst << ". Send RERR message.");
    NS_LOG_DEBUG("Drop packet " << p->GetUid() << " because no route to forward it.");
    SendRerrWhenNoRouteToForward(dst, 0, origin);
    return false;
```

## Corrective actions (ours)

| Action | Where | Status |
|--------|-------|--------|
| The guard gets a mode, `IcmpNoRouteMode::VetoAll`, that stops every no-route error (ns-3.48's behaviour), and the `aodv` arm uses it; the arm names it on `##CONFIG##` (`##CONFIG## attr routing-bench::aodv::IcmpNoRoute=veto-all`) where ns-3 sends the error, so ns-3.48 and earlier print the same bytes as before. Reason: RFC 3561 has AODV report an unforwardable packet with its RERR (section 6.11); the ICMP error duplicates that report at the cost of a route discovery. Maintainer decision on swarm-routing/sim-tools#510, 2026-12-10 ("Yes, proceed") | `ns3/routing-bench/model/icmp-error-guard-routing.{h,cc}`, `helper/icmp-error-guard-helper.{h,cc}`, `helper/stock-arms.cc`; this PR | done |
| Re-read the held anchors on ns-3.49 with the fixed arm (AntHocNet's v2.7.0 BeeAdHoc anchor; ARA's 3.49 confirmations), after a harness release | the orchestrator, after the release | open |

## Preventive actions

| Action | Where | Status |
|--------|-------|--------|
| A test of the relay path itself: under the guard's `nsnam-3101` mode the source receives ICMP errors on ns-3.49, under `veto-all` none, and before 3.49 both modes run the same simulation (`AodvRelayIcmpVetoTest`); the arm's `##CONFIG##` line where ns-3 sends the error and nowhere else (`AodvIcmpModeConfigTest`) | `ns3/routing-bench/test/routing-bench-test-suite.cc` | done |
| A cross-release control for every stock arm when the images' `latest` moves: a change of more than the seed noise on an anchor-scale cell opens an RCAPA before any reading (as the v270a-c349 plan's rule 4 did here) | the release that next moves `latest` | open |

## Upstream report

Status: draft in progress in swarm-routing/ns3-upstream-report
(`reports/NS3-008.md`). The maintainer files upstream reports under their
own account. The ask: `RouteInputError` (the routing protocol's own error
callback) should not send the RFC 1812 error, or a routing protocol should be
able to opt out, since a reactive MANET protocol reports the failure itself
and the error costs a route discovery.
[nsnam/ns-3-dev!3101](https://gitlab.com/nsnam/ns-3-dev/-/merge_requests/3101)
(open) does not address it.

Duplicate search (2026-12-10, nsnam/ns-3-dev issues, searches
`SendIcmpNoRoute`, `ICMP unreachable AODV`, `net unreachable`, `icmp no route`,
`RouteInputError`): only
[nsnam/ns-3-dev#1408](https://gitlab.com/nsnam/ns-3-dev/-/work_items/1408)
(NS3-001, ours: the livelock from errors answering ICMP errors and a node's
own packets) touches this code; none reports the cost of the errors the merge request
still sends.

## Timeline

| Date | Event |
|------|-------|
| 2026-12-10 | AntHocNet's `v270a-c349` confirmation shows AODV 26 pp lower on ns-3.49; the ticket is opened ([swarm-routing/sim-tools#510](https://github.com/swarm-routing/sim-tools/issues/510)) and the investigation plan logged ([comment](https://github.com/swarm-routing/sim-tools/issues/510#issuecomment-7589694696)) |
| 2026-12-10 | Source comparison: AODV unchanged 3.48 → 3.49, the harness arm = AntHocNet's plus the guard, `SendIcmpNoRoute` new ([comment](https://github.com/swarm-routing/sim-tools/issues/510#issuecomment-7589764245)) |
| 2026-12-10 | Hypotheses H1–H3 logged ([comment](https://github.com/swarm-routing/sim-tools/issues/510#issuecomment-7589771045)) |
| 2026-12-10 | Unguarded AODV livelocks on ns-3.49 (NS3-001), so "guard off" is no baseline ([comment](https://github.com/swarm-routing/sim-tools/issues/510#issuecomment-7590674675)) |
| 2026-12-10 | Root cause isolated: vetoing every no-route error gives ns-3.48's rows on ns-3.49 ([comment](https://github.com/swarm-routing/sim-tools/issues/510#issuecomment-7591362400)) |
| 2026-12-10 | Maintainer decision: veto every error in the `aodv` arm, and report upstream; corrective action logged, swarm-routing/sim-tools#511 ([comment](https://github.com/swarm-routing/sim-tools/issues/510#issuecomment-7595036988)) |

## Links

- [swarm-routing/sim-tools#510](https://github.com/swarm-routing/sim-tools/issues/510) (the RCAPA ticket)
- NS3-001, its guard and [nsnam/ns-3-dev!3101](https://gitlab.com/nsnam/ns-3-dev/-/merge_requests/3101): [aodv-icmp-livelock](ns3-rcapa-aodv-icmp-livelock.md)
- RFC 3561 (AODV), section 6.11: [https://doi.org/10.17487/RFC3561](https://doi.org/10.17487/RFC3561)
- RFC 1812, sections 4.3.2.7 and 5.2.7.1: [https://doi.org/10.17487/RFC1812](https://doi.org/10.17487/RFC1812)
