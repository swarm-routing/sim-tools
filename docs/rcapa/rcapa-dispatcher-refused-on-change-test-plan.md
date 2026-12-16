# NST-003: `--dispatcher` is refused on a change-test plan's `plan`

## Summary

| | |
|---|---|
| ID | NST-003 |
| RCAPA ticket | [swarm-routing/sim-tools#488](https://github.com/swarm-routing/sim-tools/issues/488): `[rcapa] NST-003 ns3-campaign: --dispatcher is refused on a YAML change-test plan` |
| Status | fix in review ([swarm-routing/sim-tools#491](https://github.com/swarm-routing/sim-tools/pull/491)) |
| Releases | fails: `main` from commit `a3a65c7907c1a827abda642088059599adda7b21` ([swarm-routing/sim-tools#436](https://github.com/swarm-routing/sim-tools/pull/436), merged 2026-11-29) to `5c2e6b93e85863f29c948f7aff0eeae46e32a251`; no release: v1.2.0 (`8c1a9b36d1aa4f20242b24b8692c69256b1f8564`) predates the option (`git tag --contains a3a65c7` lists none); last good: none, the option was introduced with the defect |
| Found | 2026-12-08, planning swarm-routing/Termite's `tools/bench/campaigns/anchor-s-amend1-af48768.yaml` (the ticket) |
| Last checked | 2026-12-08 (the reproducer at v1.2.0, `a3a65c7`, `5c2e6b9` and the fix; the sources read; an AST walk of `change_plan.py`) |
| Impact | Any command line that passes `--dispatcher` to `ns3-campaign plan` with a change-test plan (a `generation` key: every `.yaml`/`.yml`/`.json` plan) exits 2 before doing anything; a script or agent that adds the flag to every command, as AGENTS.md documents, stops at `plan`. Nothing it computes changes: `plan` reaches no GitHub API for these plans. Workaround: `NS3_CAMPAIGN_DISPATCHER=rest`. |
| Fixed in | [swarm-routing/sim-tools#491](https://github.com/swarm-routing/sim-tools/pull/491); release: not yet (a sim-tools release is the maintainer's) |

`ns3-campaign` parses a change-test plan's command line with
`change_plan.main`, a second parser, and that parser gave `--dispatcher`
only to `dispatch`, `status` and `collect`. `campaign.py`'s own parser, whose
help `ns3-campaign plan --help` prints, and AGENTS.md give it to `plan` as
well, so `plan P.yaml --dispatcher rest` was refused. The fix declares it on
the change-test `plan` too, and a test holds the two parsers to the same set.

## Problem and detection

`PYTHONPATH=python/ns3_tool python3 python/ns3_tool/campaign.py plan P.yaml
--dispatcher rest` exits 2 with `ns3-campaign: error: unrecognized
arguments: --dispatcher rest`. Seen on `main` (`5c2e6b9`) while planning a
Termite change-test campaign from a cloud session, where every command that
reaches GitHub must use `--dispatcher rest` (AGENTS.md, "Where to look", the
change-test row: "`--dispatcher rest` as in the row above"). Reported in the
ticket, with the environment variable as the workaround.

## Reproduction

From the repository root (PyYAML installed; the same plan as
`python/tests/test_dispatcher.py` `test_change_plan_cli_matches_campaign`):

```bash
# P.yaml: a change-test plan (one arm, one cell, one job, a `generation` key),
# written to a temporary directory so no file in the checkout is touched
D=$(mktemp -d)
cat > "$D/P.yaml" <<'EOF'
generation: nst003
ref: main
repo: swarm-routing/AntHocNet
source_sha: aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
image: ghcr.io/swarm-routing/anthocnet-ns3-campaign@sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb
arms: {control: ""}
cells:
  grid: {workflow: paper-benchmark.yml, inputs: {runs: 20}}
jobs:
  - {arms: [control], cells: "*"}
EOF
export NS3_TOOL_OFFLINE=1
PYTHONPATH=python/ns3_tool python3 python/ns3_tool/campaign.py plan "$D/P.yaml" --dispatcher rest; echo $?
# dispatch reads the plan's repository through the GitHub API (GH_TOKEN or
# GITHUB_TOKEN with read access to swarm-routing/AntHocNet); without one it
# stops on the API call, after the arguments are parsed. The point is exit 2
# (an argument error) or not.
PYTHONPATH=python/ns3_tool python3 python/ns3_tool/campaign.py dispatch "$D/P.yaml" --dispatcher rest --dry-run --work "$D/W"; echo $?
```

With the fix, `plan` prints `1 job(s), cap 12, ref main, source_sha aaaa…`
and a `limit` line, then `0`; on `5c2e6b9` it prints
`ns3-campaign: error: unrecognized arguments: --dispatcher rest`, then `2`.

- Release / commit: v1.2.0, `a3a65c7` (the seam), `5c2e6b9` (`main` when found), and the fix.
- Expected: `plan` prints the jobs and exits 0, as with a campaign (TOML) plan.
- Actual, `plan`: exit 2, `unrecognized arguments: --dispatcher rest`, at all three
  commits; exit 0 with the fix. `dispatch`: exit 2 at v1.2.0 (no
  `--dispatcher` anywhere before swarm-routing/sim-tools#436); accepted at `a3a65c7` and
  `5c2e6b9` (the call goes through REST). `verdicts`: refused, as
  `campaign.py verdicts` refuses it (no GitHub call on either side).

## Root cause: five whys

1. **Why does `plan P.yaml --dispatcher rest` exit 2?** `campaign.main`
   hands any plan whose first file argument has a `generation` key to
   `change_plan.main(args)` before building its own parser
   (`python/ns3_tool/campaign.py:1553-1554` at `5c2e6b9`), and
   `change_plan.main` adds `--dispatcher` only `if name in ("dispatch",
   "status", "collect")` (`python/ns3_tool/change_plan.py:1594` at
   `5c2e6b9`), so its `plan` subparser rejects the flag.
2. **Why does `--help` say otherwise?** Without a plan file the routing does
   not apply, so `campaign.py plan --help` prints `campaign.py`'s parser,
   which adds `--dispatcher` to `plan`, `build`, `recover`, `dispatch`,
   `status` and `collect` (`python/ns3_tool/campaign.py:1561-1562` at
   `5c2e6b9`).
3. **Why did the two parsers get different sets?**
   swarm-routing/sim-tools#436 (`a3a65c7`) put the flag on the change-test
   commands whose code reaches `gh()`. `cmd_plan` and `cmd_verdicts` of
   `change_plan.py` never call `gh()` or `rest_api` (an AST walk of the call
   graph at `5c2e6b9`; the image registry is read with `urllib`), so the
   flag was left off `plan`, while the PR text and AGENTS.md describe it as
   on every command of both kinds of plan.
4. **Why are there two parsers at all?** The change-test driver is a port of
   AntHocNet's `campaign.py` with its own CLI (swarm-routing/sim-tools#81),
   reached by routing on the plan's content, so every option is declared
   twice and nothing ties the declarations together.
5. **Why did our checks let it reach `main`?**
   `python/tests/test_dispatcher.py` drives change-test plans only through
   `dispatch`, `status` and `collect`, and no test compared the two parsers'
   options. It reached no release: v1.2.0 predates the option.

## Diagrams

### Failing call chain

```mermaid
sequenceDiagram
    participant U as ns3-campaign plan P.yaml --dispatcher rest
    participant C as campaign.main
    participant P as change_plan.main
    U->>C: argv
    C->>C: P.yaml has a generation key
    C->>P: change_plan.main(argv)
    P-->>U: exit 2, unrecognized arguments (plan subparser has no dispatcher option)
    Note over C: campaign.py's own parser, shown by plan --help, would have accepted it
```

### Components involved

```mermaid
classDiagram
    class campaign_main {
        routes a change-test plan away
        own parser: dispatcher on plan build recover dispatch status collect
    }
    class change_plan_main {
        own parser: dispatcher on dispatch status collect, and plan since the fix
    }
    class add_dispatcher {
        the shared option, default from NS3_CAMPAIGN_DISPATCHER
    }
    campaign_main --> change_plan_main : a plan with a generation key
    campaign_main --> add_dispatcher
    change_plan_main --> add_dispatcher
```

## Corrective actions

| Action | Where | Status |
|--------|-------|--------|
| `change_plan.main` declares `--dispatcher` on `plan` as well (accepted without effect: `plan` reaches no GitHub API for a change-test plan) | [swarm-routing/sim-tools#491](https://github.com/swarm-routing/sim-tools/pull/491) | in review |
| A sim-tools release carrying the fix | the maintainer's | open |

## Preventive actions

| Action | Where | Status |
|--------|-------|--------|
| `test_change_plan_cli_matches_campaign` in `python/tests/test_dispatcher.py`: for every command both parsers have, the change-test parser takes `--dispatcher` wherever `campaign.py`'s does; and `plan` with a JSON and a YAML change-test plan, the flag before and after the path, exits 0 and selects `rest`. It fails on `5c2e6b9`. | [swarm-routing/sim-tools#491](https://github.com/swarm-routing/sim-tools/pull/491) | in review |

## Timeline

| Date | Event |
|------|-------|
| 2026-11-29 | [swarm-routing/sim-tools#436](https://github.com/swarm-routing/sim-tools/pull/436) merges the `--dispatcher` seam, on `dispatch`/`status`/`collect` only for change-test plans |
| 2026-12-08 | [swarm-routing/sim-tools#488](https://github.com/swarm-routing/sim-tools/issues/488) opened with `rcapa.py open`, planning a Termite change-test campaign |
| 2026-12-08 | hypothesis: the change-test parser declares the flag on fewer commands ([log](https://github.com/swarm-routing/sim-tools/issues/488#issuecomment-7523463245)) |
| 2026-12-08 | reproduce: v1.2.0, `a3a65c7`, `5c2e6b9`; no release carries the option ([log](https://github.com/swarm-routing/sim-tools/issues/488#issuecomment-7523467758)) |
| 2026-12-08 | source: the routing, the two parsers, `plan` reaches no `gh()` ([log](https://github.com/swarm-routing/sim-tools/issues/488#issuecomment-7523477817); line corrected in a [note](https://github.com/swarm-routing/sim-tools/issues/488#issuecomment-7523485488)) |
| 2026-12-08 | duplicate-search: none ([log](https://github.com/swarm-routing/sim-tools/issues/488#issuecomment-7523537048)) |
| 2026-12-08 | fix: [swarm-routing/sim-tools#491](https://github.com/swarm-routing/sim-tools/pull/491) ([log](https://github.com/swarm-routing/sim-tools/issues/488#issuecomment-7523714974)) |

## Links

- [swarm-routing/sim-tools#488](https://github.com/swarm-routing/sim-tools/issues/488), the RCAPA ticket
- [swarm-routing/sim-tools#436](https://github.com/swarm-routing/sim-tools/pull/436), the seam
- [swarm-routing/sim-tools#435](https://github.com/swarm-routing/sim-tools/issues/435), its issue
