# CONTEXT.md — orientation and history

Background an agent or a new contributor needs that does not belong in
`AGENTS.md`: domain notes, current state, glossary, open questions. Read the
section a task needs, not the whole file.

## Current state

**State on 2026-12-27; v1.3.0 is the latest release.** On `main`:

- the `routing-bench` comparison harness (`ns3/routing-bench/`, moved from
  AntHocNet) with the stock AODV, OLSR, DSDV and HWMP arms, scripted failures
  (#128), packet-dropping attackers (#127), an energy source (#453), and the
  satellite harnesses `isl-grid` and `leo-walker` (#5) with their analytical
  anchors (#25);
- the `ns3_tool` readers and statistics (`python/`) behind the `ns3-tool` CLI
  (#39), the plausibility checker (#28), and the campaign driver
  `ns3-campaign` with its result cache (#66, #94), cost estimates (#95) and
  the change-test plans of any protocol repository (#81);
- the network-family catalogue (`scenarios/`, #55, #478, #415).

AntHocNet consumes the harness and the readers from here (#29).

Next, by the ladder in `docs/roadmap.md`: v1.4.0, the satellite family, whose
scope is on `main`; then v2.0.0, the marker contract v2 (#79). Not scheduled:
the probes as their own module (#40), one plan schema (#83) and the comparator
arms (epic #15).

## Glossary

## Open questions
