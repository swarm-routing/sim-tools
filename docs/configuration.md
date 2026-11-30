<!-- docs/configuration.md stub. One row per key; this table is the only place
     a default is written. No empty Default, Unit or Source cell (`none` is a
     unit). Every ns-3 attribute of the repository's own model/ has a row.
     Delete this comment. The standard:
     https://github.com/swarm-routing/.github/blob/main/docs/documentation-standard.md -->

# Configuration

Every parameter of sim-tools: its default, its unit, where the default comes
from and how to change it. For someone reproducing a result or tuning a
scenario.

## How to set a parameter

```bash
<the ns-3 attribute syntax, the CLI flag, the environment variable or the build argument>
```

## Parameters

| Name | Type | Default | Unit | Range | Source | Set by |
|---|---|---|---|---|---|---|
| `<key>` ([`<path/to/config.h>`](../<path/to/config.h>)) | `<type>` | `<value>` | <s, ms, hops, none> | <valid values> | [<Authors, year>](https://doi.org/<DOI>) §<n>, or #<issue> (calibrated), or implementation choice: <why> | `<Attribute>` / `--<flag>` / `<ENV>` / rebuild |

## Changing a default

<What a change needs: the source for the new value, the benchmark run that
shows its effect (golden rule 6), the fidelity sheet row if it leaves the
paper.>
