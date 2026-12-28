# Vendored: the swarm-routing/benchmarks run validator

`tools/validate_run.py`, `schemas/manifest.schema.json` and
`schemas/markers/v1.json`, copied unchanged from
[`swarm-routing/benchmarks`](https://github.com/swarm-routing/benchmarks) at
commit `322ea35e9b31385ca1bd8119177de3e2fde8e9d4` (its `main` after
swarm-routing/benchmarks#298: a quoted value on the `##ARGS##` line is read as
`ns3-campaign` reads it), so `test_campaign.py` checks the run
`ns3-campaign collect` writes offline. The script is `MIT OR GPL-2.0-only` there
and here; the schemas are its data.
Refresh all three from one benchmarks commit when the schema changes, and
update the commit above. `NS3_TOOL_BENCHMARKS=<checkout>` runs a checkout's
validator instead.
