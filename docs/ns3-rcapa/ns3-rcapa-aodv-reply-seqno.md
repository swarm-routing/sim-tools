# NS3-010: AODV's destination raises its sequence number only for a request exactly one ahead

## Summary

| | |
|---|---|
| ID | NS3-010 |
| RCAPA ticket | [swarm-routing/sim-tools#576](https://github.com/swarm-routing/sim-tools/issues/576): `[rcapa] NS3-010 AODV destination may answer a RREQ with a lower sequence number than the one asked for` |
| Status | **not a bug in ns-3**: the suspected case cannot occur in stock `aodv` |
| Found | 2026-12-27, suspected from swarm-routing/AntHocNet#1453 |
| Last checked | 2026-12-27: runs on ns-3.49; source read on ns-3.42, 3.48, 3.49 and ns-3-dev `master` `da109f02` |
| ns-3 versions | the rule is in ns-3.7 to 3.49 (`git tag --contains 00f4f789b`) and in `master` |
| Modules | aodv (`RoutingProtocol::SendReply`) |
| Impact on our repositories | none on the stock `aodv` arm; a protocol built from ns-3's AODV that raises other nodes' numbers must check the rule for itself |
| Upstream | nothing to report |

`SendReply` adds one to the destination's own number only when the RREQ asks
for exactly one more. A request two or more ahead would get a reply that its
originator refuses. In stock `aodv` no request is ever ahead at all.

## Problem and detection

The rule was reported to cause refused replies in AntHocNet's AOMDV, which is
derived from ns-3's AODV. This record answers whether stock `aodv` has the
problem too.

**RFC 3561 contradicts itself here.** [Section 6.1](https://www.rfc-editor.org/rfc/rfc3561#section-6.1)
has the destination take the maximum of its own number and the RREQ's.
[Section 6.6.1](https://www.rfc-editor.org/rfc/rfc3561#section-6.6.1) has it
add one only when the RREQ's number equals the incremented value, and otherwise
keep its number. ns-3 follows 6.6.1. The two differ only for a request at least
two ahead.

## Reproduction

`SendReply` was instrumented to print the number asked for minus the
destination's own.

```bash
routing-compare --scenario=paper --protocols=aodv --runs=1 --firstRun=$SEED \
    --nNodes=50 --time=900 --areaX=1500 --areaY=300 --speed=20 --range=300 --pause=30 \
    --propagation=nakagami --mobility=$MOBILITY --transport=udp --perf=0
```

- Image: `ghcr.io/swarm-routing/ns3-dev:latest-optimized@sha256:b031a4366ba7f66b8fbc01d948a498c1c31663e03d1af1ac9a5c0b4e4af59b02` (ns-3.49)
- Seed / RngRun: 1, 2, 3, each with `rwp` and `gaussmarkov`
- Expected, if it were a bug: requests two or more ahead
- Actual:

| Build | RREQs with a number | ahead by 1 | ahead by more than 1 |
|---|---|---|---|
| stock, 6 runs | 26,495 | 0 | 0 |
| control: a lost destination's number is raised (NS3-011), 6 runs | 19,737 | 13,210 | 0 |

With the maximum of section 6.1 in place of ns-3's rule, the output of all six
runs is byte-identical to stock.

## Root cause: five whys

1. **Why is no request ahead?** A RREQ carries the number in the sender's
   route entry (`src/aodv/model/aodv-routing-protocol.cc:1076`) or a relay's
   higher one (`:1477`), and an entry's valid number for a node only comes
   from that node's own messages ([source step](https://github.com/swarm-routing/sim-tools/issues/576#issuecomment-8119304791)).
2. **Why does no other node raise it?** The one place where the RFC has another
   node raise it, a route break, leaves it alone in ns-3: see
   [NS3-011](ns3-rcapa-aodv-stale-route.md).
3. **Why did the derived protocol see it?** Not investigated here: it is
   swarm-routing/AntHocNet#1453's question.

## Corrective actions (ours)

| Action | Where | Status |
|--------|-------|--------|
| none needed | | |

## Preventive actions

| Action | Where | Status |
|--------|-------|--------|
| Check this rule again with any fix of NS3-011: requests one ahead become common then (two thirds of the numbered ones in the control), and with step 1 of section 6.11 as written some are two or more ahead, which only the maximum covers | [swarm-routing/sim-tools#577](https://github.com/swarm-routing/sim-tools/issues/577) | open |

## Upstream report

None: there is no defect to report.

## Timeline

| Date | Event |
|------|-------|
| 2026-12-27 | Source read: a request cannot be ahead in stock `aodv` ([comment](https://github.com/swarm-routing/sim-tools/issues/576#issuecomment-8119304791)) |
| 2026-12-27 | Runs: never ahead, and the maximum changes nothing ([comment](https://github.com/swarm-routing/sim-tools/issues/576#issuecomment-8119822902)) |

## Links

- [swarm-routing/sim-tools#576](https://github.com/swarm-routing/sim-tools/issues/576) (the RCAPA ticket)
- [RFC 3561](https://www.rfc-editor.org/rfc/rfc3561)
