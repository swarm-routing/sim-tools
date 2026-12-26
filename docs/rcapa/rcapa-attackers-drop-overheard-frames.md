# NST-004: attackers count and drop frames addressed to other nodes

## Summary

| | |
|---|---|
| ID | NST-004 |
| RCAPA ticket | [swarm-routing/sim-tools#539](https://github.com/swarm-routing/sim-tools/issues/539): `[rcapa] NST-004 routing-bench attackers count and drop frames addressed to other nodes under promiscuous reception` |
| Status | fixed on `main` ([swarm-routing/sim-tools#541](https://github.com/swarm-routing/sim-tools/pull/541), `fb2013d`); no release yet |
| Releases | fails: v1.3.0 (`c0b32385ade735dc4a8cb1bf802e104c4e385713`), the first release with `--blackhole`/`--grayhole` ([swarm-routing/sim-tools#465](https://github.com/swarm-routing/sim-tools/pull/465)); last good: none, the defect came with the options |
| Found | 2026-12-26, by the swarm-routing/benchmarks work on its attack grid (Termite v0.2.0) |
| Last checked | 2026-12-26 (v1.3.0 and the fix, run on ns-3.49; the ns-3 and arm sources read) |
| Impact | A cell with attackers and an arm that receives promiscuously (Termite; any arm that registers a promiscuous handler): `attack relayed`/`dropped`/`relayedPkts`, `attackDrops`, `termAttack` and the `attack` cause are far too high, and the attacker hears less than its arm should, so its routing, and the cell's results, differ. Arms that do not receive promiscuously (`aodv`, `olsr`, `dsdv`) and `hwmp` are not affected. No workaround in v1.3.0: do not use such a cell. |
| Fixed in | [swarm-routing/sim-tools#541](https://github.com/swarm-routing/sim-tools/pull/541); release: not yet |

An attacker drops the data it is asked to forward. In v1.3.0 it also counted
and dropped the data it merely overheard. The fix ignores a frame addressed to
another node, except on a mesh MAC, which filters those itself.

## Problem and detection

The attack-grid cell of swarm-routing/benchmarks with five blackholes reported
more attack drops for Termite than data frames sent, and an `attack` cause of
several hundred per cent.

## Reproduction

```bash
# routing-bench at v1.3.0; Termite v0.2.0 (d90276d1dd47ecf97a990315cfd55e435883c777)
# on swarm-routing/swarm-adapter-ns3 8181a491cff4dbde8b0fdd7b11278fc022b0a172
routing-compare --scenario=paper --nNodes=50 --time=900 --diag --runs=1 --firstRun=1 \
    --protocols=termite,aodv --blackhole=23,24,25,26,27
```

- Image: `ghcr.io/swarm-routing/ns3-dev@sha256:b031a4366ba7f66b8fbc01d948a498c1c31663e03d1af1ac9a5c0b4e4af59b02` (3.49-optimized), seed 1.

| | `hopTx` | `relayed` = `dropped` | `relayedPkts` | `# drops` `attack` | PDR |
|---|---|---|---|---|---|
| termite, v1.3.0 | 55476 | 96381 | 14285 | 616.76 % | 37.1 % |
| termite, fix | 56181 | 4753 | 4753 | 30.42 % | 37.2 % |
| aodv, v1.3.0 and fix | 30834 | 1488 | 1488 | 9.52 % | 78.2 % |

The `aodv` lines are the same bytes with the fix, except `##PERF##` and the two
lines computed against the other arm (`##MATCH##`, `##COMMON##`).

Without Termite: the suite's attackers case (`test.py -s routing-bench`) has an
arm with every node listening promiscuously. It fails on the v1.3.0 code.

## Root cause: five whys

1. **Why were there more attack drops than frames sent?** One frame was
   dropped, and counted, by every attacker in range of its sender, not only by
   the one it was sent to.
2. **Why did those attackers see it?** The arm registers a promiscuous handler
   (swarm-routing/Termite `ns3/model/termite-routing-protocol.cc`,
   `DoInitialize`), so `WifiNetDevice::SetPromiscReceiveCallback` calls
   `WifiMac::SetPromisc`, and the MAC passes every frame it decodes to its
   forward-up callback.
3. **Why did the tap take them for its own?** `AttackTap::ForwardUp` replaces
   that callback and never read `to`
   (`ns3/routing-bench/model/packet-dropper.cc:49` at v1.3.0). It looked at the
   IP destination only, and an overheard packet is not for this node there
   either. `WifiNetDevice::ForwardUp`, which it stands in front of, does read
   `to` and marks such a frame `PACKET_OTHERHOST`.
4. **Why was that missed in the design?** The header comment states the
   assumption: "every wifi data frame a node receives" is one it is asked to
   forward unless it is the destination. That holds only for a MAC that is not
   promiscuous.
5. **Why did our checks let it into a release?** The attackers case ran the
   four stock arms, and none of the IP ones listens promiscuously.

**Why the fix does not compare `to` with the device address on every MAC.** On
an ad hoc MAC `to` is the receiver of this hop. A mesh MAC
(`MeshWifiInterfaceMac::Receive`) discards frames for other receivers first and
then passes the mesh *destination* as `to`, so on a relay it is never the
device address. That simpler test would have switched every attacker off for
`hwmp`: on a five-node chain with a blackhole in the middle, `relayed=0` and
PDR 100 %, against `relayed=231` and PDR 0 % in v1.3.0 and with the fix.

## Not this defect: drop causes that sum to more than 100 %

The same Termite cell also has `# drops` causes that sum to 119.92 % with the
fix. This does not come from the attackers: without any, the cell sums to
126.70 %. Termite sends a packet again after a MAC loss, so one packet can be
lost several times (4173 MAC drop events, 146 packets that ended there). `#
drops` counts events unless the arm calls `Measurement::TrackPacketFate()`,
which is there for such protocols, and Termite's arm does not call it. With
that call added, both cells sum to 100.00 % and no `##RUN##` value changes. The
change belongs in swarm-routing/Termite.

## Diagrams

### Failing call chain

```mermaid
sequenceDiagram
    participant S as sender
    participant R as next hop
    participant A as attacker in range
    participant T as AttackTap on the attacker
    participant D as WifiNetDevice on the attacker
    S->>R: data frame, addressed to the next hop
    S-->>A: the same frame, overheard
    A->>T: ForwardUp(packet, from, to), promiscuous MAC
    T->>T: v1.3.0, to not read, IP destination is not this node
    Note over T: counted as relayed and dropped, the arm never hears it
    T->>D: with the fix, passed on uncounted, marked PACKET_OTHERHOST
```

### Components involved

```mermaid
classDiagram
    class AttackTap {
        ForwardUp(packet, from, to)
        Overheard(from, to)
        RelayedData(packet)
        Drop(packet)
    }
    class WifiMac {
        passes frames up, those for other nodes too once promiscuous
    }
    class MeshWifiInterfaceMac {
        discards frames for other receivers itself
        passes the mesh destination as to
    }
    class WifiNetDevice {
        ForwardUp marks PACKET_OTHERHOST from to
    }
    WifiMac <|-- MeshWifiInterfaceMac
    WifiMac --> AttackTap : forward-up callback
    AttackTap --> WifiNetDevice : what it does not drop
```

## Corrective actions

| Action | Where | Status |
|--------|-------|--------|
| The tap passes on, uncounted, a frame addressed to another node, on a MAC that does not filter by receiver itself | [swarm-routing/sim-tools#541](https://github.com/swarm-routing/sim-tools/pull/541), `ns3/routing-bench/model/packet-dropper.cc` | in review |
| A sim-tools release carrying the fix | the maintainer's | open |
| Termite's arm calls `TrackPacketFate()` (the sum over 100 %) | swarm-routing/Termite | open |

## Preventive actions

| Action | Where | Status |
|--------|-------|--------|
| The attackers case runs a promiscuous arm: a blackhole at a flow's source relays nothing, still overhears every frame and changes no result; one on the path drops all it is asked to forward, and the books close. It fails on v1.3.0. The `hwmp` part of the same case fails on the simpler fix. | [swarm-routing/sim-tools#541](https://github.com/swarm-routing/sim-tools/pull/541), `ns3/routing-bench/test/routing-bench-test-suite.cc` | in review |

## Timeline

| Date | Event |
|------|-------|
| 2026-12-04 | [swarm-routing/sim-tools#465](https://github.com/swarm-routing/sim-tools/pull/465) adds the attackers |
| 2026-12-26 | [swarm-routing/sim-tools#539](https://github.com/swarm-routing/sim-tools/issues/539) opened with `rcapa.py open` |
| 2026-12-26 | source: `to` is not read, and means another thing on a mesh MAC ([log](https://github.com/swarm-routing/sim-tools/issues/539#issuecomment-8082051218)) |
| 2026-12-26 | reproduce: the attack-grid cell on v1.3.0 ([log](https://github.com/swarm-routing/sim-tools/issues/539#issuecomment-8082439682)) |
| 2026-12-26 | fix, and why not the simpler one ([log](https://github.com/swarm-routing/sim-tools/issues/539#issuecomment-8082442375)) |
| 2026-12-26 | note: the sum over 100 % comes from Termite's arm ([log](https://github.com/swarm-routing/sim-tools/issues/539#issuecomment-8082445083)) |
| 2026-12-26 | [swarm-routing/sim-tools#541](https://github.com/swarm-routing/sim-tools/pull/541) merged as `fb2013d` |

## Links

- [swarm-routing/sim-tools#539](https://github.com/swarm-routing/sim-tools/issues/539), the RCAPA ticket
- [swarm-routing/sim-tools#465](https://github.com/swarm-routing/sim-tools/pull/465), the attackers
- [swarm-routing/sim-tools#127](https://github.com/swarm-routing/sim-tools/issues/127), their issue
