# NS3-012: AODV stops sending its queue at the first packet bound to another interface

## Summary

| | |
|---|---|
| ID | NS3-012 |
| RCAPA ticket | [swarm-routing/sim-tools#585](https://github.com/swarm-routing/sim-tools/issues/585): `[rcapa] NS3-012 AODV stops sending its queue at the first packet bound to another interface` |
| Status | open upstream |
| Found | 2026-12-27, in swarm-routing/AntHocNet#1457 |
| Last checked | 2026-12-27: the reproducer run on ns-3.49 and on ns-3-dev `master` `da109f02` |
| ns-3 versions | run: 3.49 and `master`; the code is in every release since 3.8 (`git tag --contains f700786f`) |
| Modules | aodv (`RoutingProtocol::SendPacketFromQueue`) |
| Impact on our repositories | none on `routing-compare`: its nodes have one interface, and no socket is bound |
| Upstream | not yet reported |

Packets that wait for a route stay in the queue when one ahead of them is bound
to an interface the route does not use. They leave only if a later packet starts
another route discovery; otherwise they are lost when the queue times out.

## Problem and detection

Found by reading, while the same lines were fixed in AntHocNet's AOMDV, which is
derived from ns-3's AODV.

## Reproduction

[`aodv-bound-queue.cc`](aodv-bound-queue.cc) (as run:
[at `85a865c`](https://github.com/swarm-routing/sim-tools/blob/85a865c60c2f044a265f83fc56f4ddd7db9b0c63/docs/ns3-rcapa/aodv-bound-queue.cc)),
stock ns-3 models only: S has two interfaces, and D is two hops behind the
second. While S has no route, a socket bound to the first interface sends one
packet to D, then an ordinary socket sends four.

```bash
cp docs/ns3-rcapa/aodv-bound-queue.cc <ns-3>/scratch/
cd <ns-3>
./ns3 build scratch/aodv-bound-queue
./ns3 run --no-build "scratch/aodv-bound-queue --bound=1"   # --bound=0: the control
```

- Image: `ghcr.io/swarm-routing/ns3-dev:latest-debug@sha256:2423cff2a6314e8ef84cd11aa44fee1214b6bd0e014d964110ff076577f1f468` (ns-3.49); `master` built inside it
- Seed / RngRun: the defaults
- Expected: the four packets arrive as soon as the route is found
- Actual, the same on both versions:

| Protocol | First packet | Of the four, arrived within 2 s |
|---|---|---|
| aodv | bound | 0 |
| aodv | not bound (control) | 4 |
| aodv, `return` changed to `continue` (`master` only) | bound | 4 |
| dsdv | bound | 4 |
| dsdv | not bound (control) | 4 |

With `--later=1` a fifth packet at 10 s starts a new discovery, and all five
arrive then. DSDV has the same `return` but looks through its queue again on its
own (`LookForQueuedPackets`).

## Root cause: five whys

1. **Why do the four packets stay?** `SendPacketFromQueue` returns out of its
   loop at the first packet that does not match the route's device
   (`src/aodv/model/aodv-routing-protocol.cc:2029`, ns-3.49).
2. **Why does nothing send them afterwards?** The function is called only when a
   route has just been found (`:1721`, `:1895`).
3. **Why can one packet hold back those of another socket?** The queue is
   searched by destination alone (`src/aodv/model/aodv-rqueue.cc:80`).
4. **Why does it return there?** Hypothesis: carried over from `RouteOutput`.
   The commit that added the check gave both functions the same one, with the
   same message
   ([f700786f](https://gitlab.com/nsnam/ns-3-dev/-/commit/f700786fbe0fc0aa7a9bd2413c48eb465b424774),
   2010), and `RouteOutput` handles one packet, so returning is right there.
5. **Why did no test catch it?** The module's tests give each node one device
   and bind no socket (`src/aodv/test/aodv-regression.cc:185`,
   `bug-772.cc:151`, `loopback.cc:136`).

## Diagrams

### Failing call chain

```mermaid
sequenceDiagram
    participant P as sockets
    participant S as S, aodv
    participant R
    P->>S: packet 1, bound to the interface towards X
    P->>S: packets 2 to 5, not bound
    S->>R: RREQ for D
    R->>S: RREP
    Note over S: SendPacketFromQueue takes packet 1,<br/>the device does not match: dropped, return
    Note over S: packets 2 to 5 stay in the queue
```

### ns-3 types involved

```mermaid
classDiagram
    class aodv_RoutingProtocol {
      RouteOutput()
      SendPacketFromQueue(dst, route)
    }
    class aodv_RequestQueue {
      Dequeue(dst, entry)
    }
    class aodv_QueueEntry {
      GetPacket()
    }
    class DeferredRouteOutputTag {
      GetInterface()
    }
    class Ipv4Route {
      GetOutputDevice()
    }
    class Ipv4 {
      GetInterfaceForDevice(device)
    }
    aodv_RoutingProtocol --> aodv_RequestQueue : takes the next packet by destination only
    aodv_RequestQueue *-- aodv_QueueEntry
    aodv_QueueEntry ..> DeferredRouteOutputTag : its packet carries the bound interface
    aodv_RoutingProtocol ..> Ipv4Route : the route just found
    aodv_RoutingProtocol --> Ipv4 : the route's interface, compared with the tag's
```

## Source excerpts

`src/aodv/model/aodv-routing-protocol.cc:2021–2030`, ns-3.49:

```cpp
    while (m_queue.Dequeue(dst, queueEntry))
    {
        DeferredRouteOutputTag tag;
        Ptr<Packet> p = ConstCast<Packet>(queueEntry.GetPacket());
        if (p->RemovePacketTag(tag) && tag.GetInterface() != -1 &&
            tag.GetInterface() != m_ipv4->GetInterfaceForDevice(route->GetOutputDevice()))
        {
            NS_LOG_DEBUG("Output device doesn't match. Dropped.");
            return;
        }
```

## Corrective actions (ours)

| Action | Where | Status |
|--------|-------|--------|
| none needed: no harness here binds a socket under `aodv` | | |

## Preventive actions

| Action | Where | Status |
|--------|-------|--------|
| The reproducer prints a `VERDICT` line: re-run it on every new `latest` until a release carries a fix | [`aodv-bound-queue.cc`](aodv-bound-queue.cc), [swarm-routing/sim-tools#585](https://github.com/swarm-routing/sim-tools/issues/585) | open |

## Upstream report

Status: not drafted. The maintainer files upstream reports under their own
account. The fix is `continue` in place of `return`, with a two-interface test.

## Timeline

| Date | Event |
|------|-------|
| 2026-12-27 | Duplicate search in ns-3's tracker: nothing found ([comment](https://github.com/swarm-routing/sim-tools/issues/585#issuecomment-8128433944)) |
| 2026-12-27 | The reproducer on ns-3.49 and on `master` ([comment](https://github.com/swarm-routing/sim-tools/issues/585#issuecomment-8127127671)) |
| 2026-12-27 | The commit that introduced it ([comment](https://github.com/swarm-routing/sim-tools/issues/585#issuecomment-8127162492)) |

## Links

- [swarm-routing/sim-tools#585](https://github.com/swarm-routing/sim-tools/issues/585) (the RCAPA ticket)
- [NS3-009](ns3-rcapa-aodv-queued-source.md), the other defect of the same function
