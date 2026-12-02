# NST-001: the Wilcoxon p differs in its last digit across platforms

## Summary

| | |
|---|---|
| ID | NST-001 |
| RCAPA ticket | [swarm-routing/sim-tools#444](https://github.com/swarm-routing/sim-tools/issues/444): `[rcapa] NST-001 bench_parse.paired_stats: the Wilcoxon p differs in its last digit across platforms` |
| Status | fixed on `main` ([swarm-routing/sim-tools#447](https://github.com/swarm-routing/sim-tools/pull/447)) |
| Releases | fails: v1.2.0 (tag `v1.2.0`, commit `8c1a9b36d1aa4f20242b24b8692c69256b1f8564`; `swarm-sim-tools` 1.2.0 on PyPI), and every release before it: `stats_util.wilcoxon` calls `math.erfc` in v0.1.0 to v1.2.0 alike (ported from AntHocNet's `tools/bench/stats_util.py`); last good: none |
| Found | 2026-12-02, in [swarm-routing/benchmarks#196](https://github.com/swarm-routing/benchmarks/pull/196) |
| Last checked | 2026-12-02 (benchmarks' `verdicts.py check` re-run against v1.2.0 and against the fix; the CPython and sim-tools sources read) |
| Impact | Every Wilcoxon p that takes the normal approximation (ties, or n > 25), wherever it is printed or serialised: `bench_parse` paired reads, `ns3-campaign verdicts`, and swarm-routing/benchmarks' verdict files, whose CI regenerates them and requires byte-identical output. The value is off by at most 1 ulp, never in a verdict. The exact branch (n <= 25 without ties), the deltas and the t and bootstrap CIs are unaffected. |
| Fixed in | [swarm-routing/sim-tools#447](https://github.com/swarm-routing/sim-tools/pull/447); release: not yet (a sim-tools release is the maintainer's) |

`stats_util.wilcoxon` computed the normal-approximation p with `math.erfc`,
which is the platform C library's `erfc`. That function is not correctly
rounded, and its last bit depends on the libm build and on the CPU, so the
same input gave 9.542330812821151e-05 in a Claude cloud container and
9.54233081282115e-05 on a GitHub `ubuntu-latest` runner. The fix computes
erfc in `stats_util` itself from `decimal`'s correctly rounded operations,
so every platform gets the same bits: the correctly rounded value.

## Problem and detection

swarm-routing/benchmarks#196 writes per-run verdict files with
`bench_parse.parse_runs` and `paired_stats`, and its CI regenerates them and
requires byte-identical output (benchmarks golden rules 5 and 12). Its
`validate-runs` job
([run 46863667351](https://github.com/swarm-routing/benchmarks/actions/runs/46863667351),
job 143401984056) failed on `verdicts/2026-11-10-anthocnet-aodv-smoke.json`
lines 21 and 47, the pdr Wilcoxon p of both cells. The file had been
generated in a Claude cloud container. Every other number was byte-identical.
Both sides ran `swarm-sim-tools` v1.2.0 on Python 3.13.18.

## Reproduction

```bash
git clone https://github.com/swarm-routing/sim-tools st && git -C st checkout v1.2.0
git clone https://github.com/swarm-routing/benchmarks bm && git -C bm checkout 5906af6518ce30dcc65c1554449a46f9ad9f39f6
cd bm && python3 -I tools/verdicts.py check --ns3-tools ../st/python
# the argument and the libm result, alone:
python3 -c "import math; print(math.erfc(float.fromhex('0x1.6129e447de006p+1')).hex())"
```

- Release / commit: sim-tools v1.2.0 (`8c1a9b3`); benchmarks `5906af6`.
- Platforms: a Claude cloud container (Ubuntu 24.04, glibc 2.39-0ubuntu8.12,
  Python 3.13.18, Intel Xeon with AVX-512 and FMA) against GitHub
  `ubuntu-latest` (`actions/setup-python` 3.13).
- Argument: both cells' pdr diffs have ties, so the p is
  `erfc(x)` with x = 2.7590909338869123 (`0x1.6129e447de006p+1`).
- Expected (the correctly rounded erfc(x); mpmath at 200 bits gives
  9.54233081282115069944e-05): `0x1.903bff3642b18p-14` = 9.54233081282115e-05,
  what `ubuntu-latest` printed.
- Actual (the container's libm): `0x1.903bff3642b19p-14` =
  9.542330812821151e-05, 0.587 ulp from the exact value.
- With the fix, `verdicts.py check` in the container (the fixed
  `stats_util.py` over a v1.2.0 tree) regenerates 9.54233081282115e-05 on
  both lines: the same diff as the CI failure, the other way round.

## Root cause: five whys

1. **Why did the two verdict files differ?** The pdr Wilcoxon p of both cells
   differed by 1 ulp, and nothing else did (the CI diff,
   [run 46863667351](https://github.com/swarm-routing/benchmarks/actions/runs/46863667351);
   reproduced:
   [swarm-routing/sim-tools#444, reproduce step](https://github.com/swarm-routing/sim-tools/issues/444#issuecomment-7346991156)).
2. **Why did that p differ?** Both cells have tied |differences|, so
   `wilcoxon` takes the normal approximation, `p = math.erfc(abs(z) / math.sqrt(2.0))`
   (`python/ns3_tool/stats_util.py:187` at `8c1a9b3`). Every other operation
   on that path (+, -, *, /, `math.sqrt`) is IEEE 754 correctly rounded and
   gives the same bits everywhere; tracing `math.erfc` during the check
   shows the same argument on both sides, so only `erfc`'s result can differ.
3. **Why does `math.erfc` differ between machines?** It is the C library's:
   CPython 3.13's `Modules/mathmodule.c` wraps libm `erfc` through `math_1a`
   with no Python-side implementation
   ([line 1168 at v3.13.0](https://github.com/python/cpython/blob/v3.13.0/Modules/mathmodule.c#L1168)).
   glibc's `erfc` is not correctly rounded: the container's is 0.587 ulp off
   here, and 1062 of 4811 random arguments were off by 1 ulp. Its x86_64
   build also picks code paths by CPU at load time: with
   `GLIBC_TUNABLES=glibc.cpu.hwcaps=-AVX2,-FMA` a 200000-point erfc/exp sweep
   changes its bits
   ([source step](https://github.com/swarm-routing/sim-tools/issues/444#issuecomment-7346995029)).
   Why the `ubuntu-latest` runner's libm returns the correctly rounded value
   for this argument was not observed directly (its job log was outside the
   investigating session's access): a hypothesis, consistent with a
   different CPU or libm build.
4. **Why did a platform-dependent function reach a published number?** The
   module guards determinism only against its own randomness: the bootstrap
   has a fixed seed "so a re-run of the parser on the same input must
   reproduce it byte-for-byte", while `wilcoxon` documents its method and not
   where its arithmetic comes from (`python/ns3_tool/stats_util.py` lines
   113-115 and 135-143 at `8c1a9b3`). That `math.erfc` was taken as exact
   enough is an inference from the code, not a recorded decision: it is,
   for a p value, but not for a byte-identical record regenerated on
   another machine.
5. **Why did our checks let it into a release?** Every check runs on one
   platform at a time: the self-tests (`python/tests/test_stats.py`) assert
   p values with a tolerance (`approx`) or bounds, and the byte-identical
   fixture checks run only on GitHub's runners, so no check compared one
   machine's bits with another's. benchmarks#196 was the first consumer to
   regenerate a serialised p on a second platform.

## Diagrams

### Failing call chain

```mermaid
sequenceDiagram
    participant V as benchmarks verdicts.py
    participant B as bench_parse.paired_stats
    participant W as stats_util.wilcoxon
    participant M as math.erfc
    participant L as the platform libm erfc
    V->>B: per-seed diffs of a cell
    B->>W: pdr diffs with ties
    W->>M: abs z over sqrt 2
    M->>L: the C library call
    L-->>V: p, its last bit set by the libm build and the CPU
```

### Components involved

```mermaid
classDiagram
    class stats_util {
        wilcoxon(diffs)
        erfc(x) deterministic, decimal
    }
    class math {
        erfc(x) libm
    }
    class decimal {
        exp, sqrt correctly rounded
    }
    stats_util --> math : before the fix
    stats_util --> decimal : after the fix
```

## Corrective actions

| Action | Where | Status |
|--------|-------|--------|
| `stats_util.erfc`: erfc from a positive-term series summed in `decimal` (40 digits beyond the cancellation in 1 - erf), `float()` of the result correctly rounded; `wilcoxon` uses it instead of `math.erfc`. It matched mpmath's correctly rounded erfc on all 4811 points of a sweep over [-6, 27.3] | [swarm-routing/sim-tools#447](https://github.com/swarm-routing/sim-tools/pull/447) | done |
| A sim-tools release carrying the fix, and swarm-routing/benchmarks green on it | the maintainer's release | open |

## Preventive actions

| Action | Where | Status |
|--------|-------|--------|
| `test_stats.py` "erfc: correctly rounded on reference points": 15 arguments with their correctly rounded erfc as `float.hex()`, NST-001's among them and eight where the container's libm is 1 ulp off; it fails on any platform whose result is not those bits | [swarm-routing/sim-tools#447](https://github.com/swarm-routing/sim-tools/pull/447) | done |
| `test_stats.py` "wilcoxon's normal branch never calls the platform libm's erfc": `math.erfc` replaced by a function that fails, so a libm call back on that path fails the test on every platform | [swarm-routing/sim-tools#447](https://github.com/swarm-routing/sim-tools/pull/447) | done |
| swarm-routing/benchmarks#196 serialises every number once at 12 significant digits. That makes a 1-ulp difference in any other number unlikely to reach the file, but cannot rule it out: two adjacent doubles can straddle a 12-digit rounding boundary (`1.0000000000049998` gives `1`, `1.000000000005` gives `1.00000000001`). Only the deterministic computation in sim-tools removes the cause | swarm-routing/benchmarks#196 | the consumer's workaround, a mitigation |

## Timeline

| Date | Event |
|------|-------|
| 2026-12-02 | swarm-routing/benchmarks#196's `validate-runs` fails on the pdr Wilcoxon p ([run 46863667351](https://github.com/swarm-routing/benchmarks/actions/runs/46863667351)) |
| 2026-12-02 | [swarm-routing/sim-tools#444](https://github.com/swarm-routing/sim-tools/issues/444) opened with `rcapa.py open` |
| 2026-12-02 | duplicate-search: none ([log](https://github.com/swarm-routing/sim-tools/issues/444#issuecomment-7346987412)) |
| 2026-12-02 | reproduce: the argument and both values, the correctly rounded one is `ubuntu-latest`'s ([log](https://github.com/swarm-routing/sim-tools/issues/444#issuecomment-7346991156)) |
| 2026-12-02 | source: `math.erfc` is libm's; glibc's code path follows the CPU ([log](https://github.com/swarm-routing/sim-tools/issues/444#issuecomment-7346995029)) |
| 2026-12-02 | hypothesis, untested: why `ubuntu-latest`'s libm is correctly rounded here ([log](https://github.com/swarm-routing/sim-tools/issues/444#issuecomment-7347195320)) |
| 2026-12-02 | fix: [swarm-routing/sim-tools#447](https://github.com/swarm-routing/sim-tools/pull/447) ([log](https://github.com/swarm-routing/sim-tools/issues/444#issuecomment-7347198756)) |

## Links

- [swarm-routing/sim-tools#444](https://github.com/swarm-routing/sim-tools/issues/444), the RCAPA ticket
- [swarm-routing/benchmarks#196](https://github.com/swarm-routing/benchmarks/pull/196), where it was found, and its workaround
- [CPython `Modules/mathmodule.c` at v3.13.0, `erfc`](https://github.com/python/cpython/blob/v3.13.0/Modules/mathmodule.c#L1168)
- [swarm-routing/ARA#353](https://github.com/swarm-routing/ARA/issues/353) (SWC-001), the same class of defect in ARA's C++ core
