# NS3-011: AODV does not raise a lost destination's sequence number when a route breaks

## Summary

| | |
|---|---|
| ID | NS3-011 |
| RCAPA ticket | [swarm-routing/sim-tools#577](https://github.com/swarm-routing/sim-tools/issues/577): `[rcapa] NS3-011 AODV does not raise a lost destination's sequence number when a route breaks` |
| Status | open upstream; not reported; no workaround |
| Found | 2026-12-27, while reading for [swarm-routing/sim-tools#576](https://github.com/swarm-routing/sim-tools/issues/576) |
| Last checked | 2026-12-27: the reproducer on ns-3.49 and on ns-3-dev `master` `da109f02` |
| ns-3 versions | run: 3.49, `master` `da109f025915eee2b6369e2193fce996510c861d`; read: 3.20, 3.30, 3.42, 3.48, 3.49 and the same `master`; `Invalidate` first appears in `5baccd07d` (2009-07-23), which `git tag --contains` puts in 3.7 to 3.49 |
| Modules | aodv (`RoutingTableEntry::Invalidate`, `RoutingTable::InvalidateRoutesWithDst`) |
| Impact on our repositories | the stock `aodv` arm of every comparison. A pilot of 3 seeds per cell suggests a large effect (below); no verdict yet |
| Upstream | not yet reported |

[RFC 3561 section 6.11](https://www.rfc-editor.org/rfc/rfc3561#section-6.11),
step 1, raises the destination's sequence number when a route to it is lost, or
copies it from the RERR received. ns-3 does neither, so the node that lost the
route can accept an older one, and a routing loop can close.

## Problem and detection

Found by reading: NS3-010 asked who can raise another node's number, and the
answer was that nobody does, not even on a break.

## Reproduction

[`aodv-stale-route.cc`](aodv-stale-route.cc), stock ns-3 models only: five ad
hoc Wi-Fi nodes with a fixed loss per pair.

1. A sends to D over A, B, C, D. E then comes into range of A and C.
2. At 10 s the link C-D breaks. C invalidates its route; its RERR to B is lost.
3. At 13 s C has data for D and asks with the old number. The RREQ reaches A
   through E. A still holds the old route, so A answers, and C accepts.

```bash
cp docs/ns3-rcapa/aodv-stale-route.cc <ns-3>/scratch/
./ns3 build scratch/aodv-stale-route
./ns3 run --no-build "aodv-stale-route --lose=1"   # --lose=0: the RERR is received
```

- Image: `ghcr.io/swarm-routing/ns3-dev:latest-optimized@sha256:b031a4366ba7f66b8fbc01d948a498c1c31663e03d1af1ac9a5c0b4e4af59b02` (ns-3.49); `master` built inside `ns3-dev:latest-debug`
- Seed / RngRun: the defaults
- Expected: C finds no route to D
- Actual: C via E, E via A, A via B, B via C, a closed loop

| Build | RERR to B | Verdict |
|---|---|---|
| ns-3.49 and `master`, stock | lost | reproduced |
| ns-3.49 and `master`, stock | received | not reproduced |
| ns-3.49, number raised in `Invalidate` | lost | not reproduced |

The RERR has to stay lost until the RREQ is answered: the program drops every
one that reaches B, while C sends another for each further packet from B. ns-3
drops a packet that returns to its originator, so a packet from inside the loop
makes one round; one that enters from outside can circle until its TTL ends.

### Size of the effect: a pilot, not a verdict

The harness's `aodv` arm, 50 nodes, 1500 x 300 m, 900 s, nakagami, seeds 1 to 3,
stock against the number raised in `Invalidate` (range over the three seeds of
the paired change). The variant is wider than section 6.11 step 1: it also
raises the number when a route merely expires, which section 6.1 allows and
does not require. A 20-seed run of step 1 alone is defined on
[swarm-routing/sim-tools#577](https://github.com/swarm-routing/sim-tools/issues/577#issuecomment-8120080967).

| Cell | PDR, points | NRL | delay99, ms |
|---|---|---|---|
| rwp | +2.9 to +6.3 | -23.69 to -20.41 (stock 38.20 to 42.96) | +349 to +655 |
| gaussmarkov | +2.1 to +4.6 | -29.13 to -25.18 (stock 48.82 to 51.55) | +1174 to +1368 |

Why the routing load halves is not traced: the loop above is not shown to be
the cause.

## Root cause: five whys

1. **Why does C accept A's old route?** C's RREQ asks for the number C still
   has (`src/aodv/model/aodv-routing-protocol.cc:1076`, ns-3.49), and A may
   answer when its own is equal (`:1467`).
2. **Why does C still have the old number?** `Invalidate` sets the flag, the
   request count and the lifetime, not the number
   (`src/aodv/model/aodv-rtable.cc:156`).
3. **Why does nothing above it raise the number?** Both the break
   (`SendRerrWhenBreaksLinkToNextHop`, `aodv-routing-protocol.cc:2041`) and a
   received RERR (`RecvError`, `:1831`) only call `InvalidateRoutesWithDst`,
   which uses the addresses of its map and ignores the numbers
   (`aodv-rtable.cc:336`).
4. **Why was the step left out?** Not known: hypothesis only, an oversight. No
   comment in these functions mentions it.
5. **Why did no test catch it?** The module's table test calls `Invalidate`
   (`src/aodv/test/aodv-test-suite.cc:607`, ns-3.49) without checking the
   number afterwards.

## Diagrams

### Failing call chain

```mermaid
sequenceDiagram
    participant A
    participant B
    participant C
    participant E
    Note over C: link C-D breaks, number unchanged
    C--xB: RERR (lost)
    C->>E: RREQ for D, old number
    E->>A: RREQ
    Note over A: route via B still valid, same number
    A->>E: RREP
    E->>C: RREP, accepted
    C->>E: data for D
    E->>A: data
    A->>B: data
    B->>C: data, back at its origin
```

## Source excerpts

`src/aodv/model/aodv-rtable.cc:163–165`, ns-3.49:

```cpp
    m_flag = INVALID;
    m_reqCount = 0;
    m_lifeTime = badLinkLifetime + Simulator::Now();
```

## Corrective actions (ours)

| Action | Where | Status |
|--------|-------|--------|
| Decide whether the `aodv` arm changes, after a paired run of at least 20 seeds | [swarm-routing/sim-tools#577](https://github.com/swarm-routing/sim-tools/issues/577) | open, the maintainer's |

## Preventive actions

| Action | Where | Status |
|--------|-------|--------|
| The reproducer prints a `VERDICT` line: re-run it on every new `latest` until a release carries a fix | [`aodv-stale-route.cc`](aodv-stale-route.cc), [swarm-routing/sim-tools#577](https://github.com/swarm-routing/sim-tools/issues/577) | open |

## Upstream report

Status: not drafted. The maintainer files upstream reports under their own
account. A fix must also copy the number from a received RERR, which the variant
measured here does not do, and needs NS3-010's reply rule changed to the
maximum: with step 1 in place some requests are two or more ahead.

## Timeline

| Date | Event |
|------|-------|
| 2026-12-27 | The reproducer on ns-3.49: a closed loop ([comment](https://github.com/swarm-routing/sim-tools/issues/577#issuecomment-8119404292)) |
| 2026-12-27 | The pilot on the MANET cells ([comment](https://github.com/swarm-routing/sim-tools/issues/577#issuecomment-8119825516)) |
| 2026-12-27 | The source lines, in four versions ([comment](https://github.com/swarm-routing/sim-tools/issues/577#issuecomment-8119883900)) |
| 2026-12-27 | Duplicate search: nothing upstream ([comment](https://github.com/swarm-routing/sim-tools/issues/577#issuecomment-8119886478)) |
| 2026-12-27 | The 20-seed question and analysis, before the run ([comment](https://github.com/swarm-routing/sim-tools/issues/577#issuecomment-8120080967)) |
| 2026-12-27 | The reproducer on `master` ([comment](https://github.com/swarm-routing/sim-tools/issues/577#issuecomment-8119888835)) |

## Links

- [swarm-routing/sim-tools#577](https://github.com/swarm-routing/sim-tools/issues/577) (the RCAPA ticket)
- [NS3-010](ns3-rcapa-aodv-reply-seqno.md), the reply rule a fix here has to go with
- [RFC 3561](https://www.rfc-editor.org/rfc/rfc3561)
