# Vendored: the swarm-routing/benchmarks run validator

`tools/validate_run.py`, `schemas/manifest.schema.json` and
`schemas/markers/v1.json`, copied unchanged from
[`swarm-routing/benchmarks`](https://github.com/swarm-routing/benchmarks) at
commit `b04d1b5da58a6d4aaf2dd400af02386eb9c85f68` (its `main` after
swarm-routing/benchmarks#294: an attack line may not drop more packets than its
attackers were asked to forward), so `test_campaign.py` checks the run
`ns3-campaign collect` writes offline. The script is `MIT OR GPL-2.0-only` there and here; the schemas are its data.
Refresh all three from one benchmarks commit when the schema changes, and
update the commit above. `NS3_TOOL_BENCHMARKS=<checkout>` runs a checkout's
validator instead.
