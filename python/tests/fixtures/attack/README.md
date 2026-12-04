# Attacked cells (sim-tools#127)

`chain-blackhole.txt` is `routing-compare`'s own output (ns-3.49,
`ghcr.io/swarm-routing/ns3-dev:latest-debug`, `--isolateArms` on) on the
five-node chain of the routing-bench suite's attackers case: nodes 0 to 4,
100 m apart on a 150 m disk, one flow 0 -> 4, a blackhole at the relay 2.

```
chain.tcl:  $node_(i) set X_ <100 i>.0, Y_ 0.0, Z_ 0.0 for i = 0..4
flows.txt:  0 4 1 59 2048

routing-compare --mobility=trace --traceFile=chain.tcl --flowsFile=flows.txt \
    --range=150 --time=60 --runs=2 --perf=0 --protocols=aodv,olsr,dsdv --blackhole=2
```

`python/tests/test_scenario_check.py` (the `#127` cases) and
`python/tests/test_cli.py` (`test_diagnose_attack`) read it.
