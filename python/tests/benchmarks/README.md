# Vendored: the swarm-routing/benchmarks run validator

`tools/validate_run.py`, `schemas/manifest.schema.json` and
`schemas/markers/v1.json`, copied unchanged from
[`swarm-routing/benchmarks`](https://github.com/swarm-routing/benchmarks) at
commit `42a089912ef990ecb05db4d78479570905fbb737` (its `main` after
swarm-routing/benchmarks#268: an attacked cell is checked against its control,
and a run may confirm only an earlier one), so
`test_campaign.py` checks the run `ns3-campaign collect` writes offline. The
script is `MIT OR GPL-2.0-only` there and here; the schemas are its data.
Refresh all three from one benchmarks commit when the schema changes, and
update the commit above. `NS3_TOOL_BENCHMARKS=<checkout>` runs a checkout's
validator instead.
