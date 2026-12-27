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
| Impact on our repositories | the stock `aodv` arm of every comparison: on two cells it delivers about 4 points less, at more than twice the routing load, than with step 1 (below) |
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
cd <ns-3>
./ns3 build scratch/aodv-stale-route
./ns3 run --no-build "aodv-stale-route --lose=1"   # --lose=0: the RERR is received
```

- Image: `ghcr.io/swarm-routing/ns3-dev:latest-optimized@sha256:b031a4366ba7f66b8fbc01d948a498c1c31663e03d1af1ac9a5c0b4e4af59b02` (ns-3.49); `master` built inside `ghcr.io/swarm-routing/ns3-dev:latest-debug@sha256:2423cff2a6314e8ef84cd11aa44fee1214b6bd0e014d964110ff076577f1f468`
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

### Size of the effect on the `aodv` arm

Stock ns-3.49 against section 6.11 step 1 alone, on the harness's `aodv` arm: 50
nodes, 1500 x 300 m, 900 s, nakagami, seeds 4 to 23. The question and the
analysis were [written down before the run](https://github.com/swarm-routing/sim-tools/issues/577#issuecomment-8120080967).
Paired change by seed, with the 95 % interval; every seed is in
[the result](https://github.com/swarm-routing/sim-tools/issues/577#issuecomment-8123262966).

| Cell | PDR, points | NRL | delay99, ms |
|---|---|---|---|
| rwp | +4.01 [+3.16, +4.87] (stock 74.02) | -21.68 [-22.45, -20.92] (stock 40.28) | +564 [+495, +635] (stock 759) |
| gaussmarkov | +4.45 [+3.41, +5.49] (stock 65.95) | -26.73 [-27.59, -25.87] (stock 49.06) | +1059 [+923, +1194] (stock 965) |

- **PDR and routing load are better on both cells.** The mean delay does not
  change on rwp (-1.4 ms, p = 0.50) and rises on gaussmarkov (+10.9 ms).
- **The worse delay99 is partly real.** Of the packets both builds deliver, the
  mean and the 95th percentile fall and the 99th rises, by 147 and 321 ms. The
  packets only step 1 delivers have a longer tail still.
- **The load falls because relays stop answering with old routes.** Relay
  replies drop from about 39,600 to 7,300 per run on rwp and from 39,700 to
  6,800 on gaussmarkov. The loop above is real and rare: on seed 1, 40 packets
  on rwp where 12,106 were delivered
  ([trace](https://github.com/swarm-routing/sim-tools/issues/577#issuecomment-8120391965)).

The variant keeps NS3-010's reply rule, so it is not a fully conforming AODV.
It covers one traffic load, one area and two mobility models.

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
| Decide whether the `aodv` arm changes, and whether published readings against AODV need a sentence, from the 20-seed run above | [swarm-routing/sim-tools#577](https://github.com/swarm-routing/sim-tools/issues/577) | open, the maintainer's |

## Preventive actions

| Action | Where | Status |
|--------|-------|--------|
| The reproducer prints a `VERDICT` line: re-run it on every new `latest` until a release carries a fix | [`aodv-stale-route.cc`](aodv-stale-route.cc), [swarm-routing/sim-tools#577](https://github.com/swarm-routing/sim-tools/issues/577) | open |

## Upstream report

Status: not drafted. The maintainer files upstream reports under their own
account. A fix must raise the number before the RERR is built, copy it from a
received RERR when it is higher, and needs NS3-010's reply rule changed to the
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
| 2026-12-27 | The mechanism, traced on one seed ([comment](https://github.com/swarm-routing/sim-tools/issues/577#issuecomment-8120391965)) |
| 2026-12-27 | The 20-seed result ([comment](https://github.com/swarm-routing/sim-tools/issues/577#issuecomment-8123262966)) |

## Links

- [swarm-routing/sim-tools#577](https://github.com/swarm-routing/sim-tools/issues/577) (the RCAPA ticket)
- [NS3-010](ns3-rcapa-aodv-reply-seqno.md), the reply rule a fix here has to go with
- [RFC 3561](https://www.rfc-editor.org/rfc/rfc3561)
