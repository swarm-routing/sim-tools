#!/usr/bin/env bash
# Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
# SPDX-License-Identifier: MIT OR GPL-2.0-only
#
# check-stock-arms.sh NS3DIR "ARMS"
#
# routing-bench alone, with stock ns-3 only (AntHocNet's routing-bench-alone
# job, moved with the harness, ns3-tools#2):
#   - routing-compare offers exactly the stock arms;
#   - every arm in ARMS delivers (a ##RUN## row with pdr > 0, read through
#     the readers by arm-delivers.sh, not by awk column position, #6);
#   - an arm that is not installed aborts with "unknown protocol" (#448);
#   - isl-grid, the satellite harness (sim-tools#5), offers the same arms:
#     aodv and olsr deliver on a 3x3 torus, dsdv is refused with its reason;
#   - leo-walker, the other one (ns-3 >= 3.48), offers them and its own
#     geo-greedy: aodv and olsr deliver on a moving 8x8 shell.
# Each run has a wall-clock budget, so a hang (ns-3.49's AODV, #843 /
# swarm-routing/sim-containers#35) fails the check instead of running to the job timeout.
set -euo pipefail
ns3=$1
arms=$2
budget=${BUDGET:-600}
delivers="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/arm-delivers.sh"
cd "$ns3"

help=$(./ns3 run "routing-compare --PrintHelp" 2>&1 || true)
printf '%s\n' "$help" | grep -q 'Comma-separated list (aodv,dsdv,hwmp,olsr)' \
    || { echo "FAIL: routing-compare alone should offer exactly the stock arms" >&2
         printf '%s\n' "$help" | grep -i protocols >&2; exit 1; }

fails=0
for arm in $arms; do
    if [ "$arm" = hwmp ]; then  # 802.11s needs its own radio settings (#708)
        args="--scenario=paper --nNodes=15 --time=20 --runs=1 --protocols=hwmp --standard=80211a --rateManager=constant6"
    else
        args="--scenario=paper --nNodes=20 --time=30 --runs=1 --protocols=$arm"
    fi
    start=$(date +%s)
    rc=0
    out=$(timeout "$budget" ./ns3 run "routing-compare $args" 2>&1) || rc=$?
    took=$(( $(date +%s) - start ))
    if [ "$rc" -eq 124 ]; then
        echo "FAIL: $arm did not finish within ${budget} s (hang)" >&2; fails=$((fails + 1)); continue
    elif [ "$rc" -ne 0 ]; then
        echo "FAIL: $arm exited $rc" >&2; tail -20 <<<"$out" >&2; fails=$((fails + 1)); continue
    fi
    rc=0
    row=$(bash "$delivers" "$arm" <<<"$out") || rc=$?
    if [ "$rc" -eq 0 ]; then
        echo "ok    $arm (${took} s): $row"
    else
        echo "FAIL: $arm delivered nothing: ${row:-no ##RUN## row}" >&2; fails=$((fails + 1))
    fi
done

if ./ns3 run "routing-compare --protocols=no-such-arm --nNodes=8 --time=5" >/tmp/u.log 2>&1; then
    echo "FAIL: an arm that is not installed must abort (#448)" >&2; fails=$((fails + 1))
elif ! grep -q "unknown protocol 'no-such-arm'" /tmp/u.log; then
    echo "FAIL: the abort does not name the unknown arm" >&2; tail -5 /tmp/u.log >&2; fails=$((fails + 1))
else
    echo "ok    an unknown arm aborts"
fi

torus="--rows=3 --cols=3 --torus=true --flows=2 --time=20"
help=$(./ns3 run "isl-grid --PrintHelp" 2>&1 || true)
if ! grep -q 'Comma-separated list (aodv,dsdv,hwmp,olsr)' <<<"$help"; then
    echo "FAIL: isl-grid alone should offer exactly the stock arms" >&2; fails=$((fails + 1))
fi
for arm in aodv olsr; do
    rc=0
    out=$(timeout "$budget" ./ns3 run "isl-grid $torus --protocols=$arm" 2>&1) || rc=$?
    if [ "$rc" -eq 0 ] && row=$(bash "$delivers" "$arm" <<<"$out"); then
        echo "ok    isl-grid $arm: $row"
    else
        echo "FAIL: isl-grid $arm (exit $rc)" >&2; tail -20 <<<"$out" >&2; fails=$((fails + 1))
    fi
done
if out=$(timeout "$budget" ./ns3 run "isl-grid $torus --protocols=dsdv" 2>&1); then
    echo "FAIL: isl-grid must refuse dsdv on several links per node (NS3-003)" >&2; fails=$((fails + 1))
elif ! grep -q "dsdv cannot run on this ISL topology" <<<"$out"; then
    echo "FAIL: isl-grid's dsdv refusal does not say why" >&2; tail -5 <<<"$out" >&2; fails=$((fails + 1))
else
    echo "ok    isl-grid refuses dsdv on several links per node"
fi

if [ -f src/mobility/model/leo-circular-orbit-mobility-model.h ]; then
    shell="--planes=8 --sats=8 --altitude=2000 --minElevation=5 --time=30 --islDown=0.02"
    help=$(./ns3 run "leo-walker --PrintHelp" 2>&1 || true)
    if ! grep -q 'Comma-separated list (aodv,dsdv,geo-greedy,hwmp,olsr)' <<<"$help"; then
        echo "FAIL: leo-walker alone should offer the stock arms and geo-greedy" >&2; fails=$((fails + 1))
    fi
    for arm in aodv olsr; do
        rc=0
        out=$(timeout "$budget" ./ns3 run "leo-walker $shell --protocols=$arm" 2>&1) || rc=$?
        if [ "$rc" -eq 0 ] && row=$(bash "$delivers" "$arm" <<<"$out"); then
            echo "ok    leo-walker $arm: $row"
        else
            echo "FAIL: leo-walker $arm (exit $rc)" >&2; tail -20 <<<"$out" >&2; fails=$((fails + 1))
        fi
    done
fi

[ "$fails" -eq 0 ] || { echo "check-stock-arms: $fails failure(s)" >&2; exit 1; }
echo "check-stock-arms: OK ($arms)"
