#!/usr/bin/env bash
# Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
# SPDX-License-Identifier: MIT OR GPL-2.0-only
#
# check-scenario-configs.sh NS3DIR
#
# The family catalogue (scenarios/, #55) against the harness it
# describes, on a built ns-3 tree: every cell's line (check-scenarios.py
# --commands: routing-compare, isl-grid or leo-walker) runs once, as many at a
# time as there are processors (a debug Starlink shell takes over a minute), and check-scenarios.py --configs
# compares the ##CONFIG## line each prints with the values the catalogue
# resolves for that cell. A preset that drifts from routing-compare's
# --scenario fails here, before a benchmarks manifest built from the catalogue
# disagrees with its cells' ##CONFIG## (swarm-routing/benchmarks validate_run.py).
set -euo pipefail
ns3=$1
checks="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
tmp=$(cd "$(mktemp -d)" && pwd)  # absolute: the runs below cd into NS3DIR
trap 'rm -rf "$tmp"' EXIT

python3 -I "$checks/check-scenarios.py" --commands > "$tmp/commands.tsv"
[ -s "$tmp/commands.tsv" ] || { echo "FAIL: the catalogue lists no cell" >&2; exit 1; }
run_cell() {
    local cell=$1 args=$2 program=$3
    (cd "$ns3" && ./ns3 run --no-build "$program $args") > "$tmp/$cell.txt" 2> "$tmp/$cell.err" \
        || { echo "FAIL: $cell: $program $args" >&2; tail -20 "$tmp/$cell.err" >&2; return 1; }
}
n=0
running=0
while IFS=$'\t' read -r cell args program; do
    # Every cell is waited for once, so a failed one stops the check (set -e).
    if [[ "$running" -ge "$(nproc)" ]]; then wait -n; running=$((running - 1)); fi
    run_cell "$cell" "$args" "$program" &
    n=$((n + 1)) running=$((running + 1))
done < "$tmp/commands.tsv"
while [[ "$running" -gt 0 ]]; do wait -n; running=$((running - 1)); done
echo "ran $n cell(s)"
python3 -I "$checks/check-scenarios.py" --configs "$tmp"
