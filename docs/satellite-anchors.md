# The satellite validation anchors

Before any protocol comparison on a satellite topology is believed, the
simulator, the image and the harness have to give the answers the geometry
fixes. On a grid of point-to-point links with one delay on every link nothing
is random but the protocols' own timers, so those answers can be derived, not
taken from an earlier run (sim-tools#25). They say nothing about which protocol
is better, and they run stock arms only.

```bash
python3 tools/checks/check-sat-anchors.py /opt/ns-3    # a tree with routing-bench built
```

CI runs it in `ns3.yml`'s stock-arms job. The cells are
[`isl-grid`](../ns3/routing-bench/README.md)'s, at 10 Mbit/s and 4096 bit/s
per flow; S6 also runs `leo-walker`, so it needs ns-3 >= 3.48.

## What a hop costs

A data packet is 64 bytes, in UDP (8), IPv4 (20) and the point-to-point header
(2): 94 bytes on the wire. At 10 Mbit/s that is `s = 94 × 8 / 10⁷ = 0.0752 ms`
per hop. The link has no contention and no loss, so with `d` the link's
propagation delay an `h`-hop path takes

    delay(h, d) = h · (d + s)

and nothing else, except when a data packet waits behind a control packet.

## The anchors

| anchor | cell | expected, and why | ns-3.49 |
|---|---|---|---|
| **S1** one link | 1 × 2, `aodv` and `dsdv`, d = 5 ms | PDR 100 %: a point-to-point link loses nothing. Delay `1 · (5 + s)` = 5.075 ms | 100 %, 5.08 ms, both arms |
| **S2** hop count | 4 × 4 torus, `olsr`, 2 flows, d = 5 ms | The flows join opposite corners, one wrap away on each axis: h = 2, so 10.150 ms. Jitter 0: the path is fixed. Below `h · d` a packet would beat propagation | 10.15 ms, 0.00 ms |
| **S3** linearity | S2 at d = 1, 5 and 20 ms | `s` cancels: the delay grows by exactly h = 2 ms per ms of `d` | 2.15, 10.15, 40.15 ms: 2.000 |
| **S4** the wrap | 4 × 4, 6 × 6, 10 × 10 torus, `olsr`, every satellite sends to its mirror image | The mean distance of those pairs is 2, 3.33 and 5.2 hops (up to the diameter, 6 and 10, on the larger two): 10.15, 16.92, 26.39 ms. Without the wrap it is 4, 6 and 10 hops | 10.18, 16.93, 26.33 ms |
| **S5** determinism | S2, twice | The same seed prints the same bytes | identical |
| **S6** the substrate against the grid | An 8 × 8 Walker shell (2000 km, 53°, F = 1) with its motion frozen, `olsr`, 1 flow; the same path as a row of `isl-grid` | The shell's delay is the row's plus two ground links, 0.176 ms (below) | 1 hop: 21.45 ms on the row, 0.19 more on the shell; 3 hops: 41.27 ms, 0.20 more |
| **S8** control floor | 4 × 4 and 6 × 6 torus, `aodv`, 1 flow, 100 s | Nothing breaks, so after its few route requests AODV only sends hellos: one per second and interface, `nodes × 4 × 100` = 6400 and 14400 | 1.018 and 1.006 times that |

Recorded on `ns3-dev:latest-debug` and `ns3-dev:latest-optimized` (ns-3.49),
2026-12-25, seed 1. Both print the same values; S6 is recorded on the debug
image only.

**S6, how the two are made the same.** `--delayUpdate`, `--clock` and
`--clockOffset` longer than the run keep the link lengths and the serving
satellites of t = 0. The satellites still move, but in S6's 40 s none sinks to
`--minElevation`, the one case that would change the path. The check computes the
satellites' positions, the +grid links and the satellite highest over each city
itself, from the orbit's definition, never from the harness. It takes two pairs
with exactly one shortest path: New York to London (1 hop, 21.371 ms of
propagation) and Paris to Luanda (3 hops, 41.048 ms). The same path becomes a
row of `isl-grid` with each link at the mean of that propagation. What the shell
adds is a ground link at each end: CSMA with no propagation delay and a
110-byte frame, 0.088 ms each.

**The tolerances.** Each covers what its derivation leaves out:
- **0.05 ms on a delay:** the wait behind a control packet, and the 0.01 ms
  the harness prints.
- **1 % in S4:** OLSR refuses sends until it converges, for longer on longer
  paths, so the flows do not weigh exactly the same.
- **0.98 to 1.06 in S8:** the last hello interval, and a few route-request
  floods.

`tools/checks/tests/test_check_sat_anchors.py` holds the gate to its purpose: a
link that loses, a delay not applied or half applied, a torus that does not
wrap, a control plane that floods and a seed that does not repeat each fail the
anchor meant for them.

**Three choices differ from the issue.**
- **S2 to S4 run `olsr`.** It always takes a shortest path once converged, and
  it never holds a packet while it looks for a route. AODV's first packets wait
  for route discovery, which would put a protocol property into the anchor.
- **S4 uses every pair, not the worst one.** `isl-grid` prints one mean delay
  over all flows, not one per flow.

- **S6 compares the delay, not every metric.** The shell has 64 satellites and
  the row 2 or 4, so OLSR takes longer to converge there and refuses more of
  the first sends; the PDR differs for that reason alone.

## Not run

- **S7, with and without the substrate.** Not applicable: AntHocNet's
  [ADR-0022](https://github.com/swarm-routing/AntHocNet/blob/main/docs/adr/0022-satellite-substrate-is-stock-ns3-leo.md)
  made the substrate stock ns-3.48's own LEO model, so there is no image
  without it to compare with.
