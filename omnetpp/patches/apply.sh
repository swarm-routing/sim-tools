#!/usr/bin/env bash
# Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
# SPDX-License-Identifier: GPL-2.0-only
#
# The runner of omnetpp/patches/ (swarm-routing/sim-tools#487, the OMNeT++
# half of ns3/patches/apply.sh): runs each OMNET-NNN/apply.sh on an OMNeT++ or
# INET source tree, in ID order, and passes on the one line each prints:
#
#   OMNET-NNN: not-affected | applied | already-fixed | refused: <why>
#
#   apply.sh [--dry-run] [--expect RELEASE] <source dir> [OMNET-NNN ...]
#
# Every patch runs (or only the IDs named), even after a refusal; with no
# patch it says so and succeeds. Exit 0 when none is refused, 1 when one is
# (or with --expect, when an outcome differs from its README's), 2 on a usage
# error. --dry-run decides and changes nothing. --expect RELEASE (omnetpp-6.1,
# inet-4.5) compares each outcome with that release's row in the patch's
# README "Outcomes" table (`| omnetpp-6.1 | applied | ... |`); a release with
# no row is reported and not compared.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
usage="usage: $0 [--dry-run] [--expect RELEASE] <source dir> [OMNET-NNN ...]"
dry=()
release=""
while [[ $# -gt 0 && $1 == --* ]]; do
    case $1 in
    --dry-run) dry=(--dry-run) ;;
    --expect)
        [[ $# -ge 2 && -n $2 && $2 != -* ]] || {
            echo "$usage" >&2
            exit 2
        }
        release=$2
        shift
        ;;
    *)
        echo "$usage" >&2
        exit 2
        ;;
    esac
    shift
done
if [[ $# -lt 1 || ! -d "$1" ]]; then
    echo "$usage" >&2
    exit 2
fi
src=$1
shift
ids=()
if [[ $# -gt 0 ]]; then
    mapfile -t ids < <(printf '%s\n' "$@" | sort -u)
else
    shopt -s nullglob
    for d in "$here"/OMNET-*/; do
        ids+=("$(basename "$d")")
    done
    shopt -u nullglob
fi
if [[ ${#ids[@]} -eq 0 ]]; then
    echo "omnetpp/patches: no OMNET-NNN patch to run"
    exit 0
fi

status=0
for id in "${ids[@]}"; do
    if [[ ! -f "$here/$id/apply.sh" ]]; then
        echo "$id: no such patch ($here/$id/apply.sh)" >&2
        exit 2
    fi
    rc=0
    line=$(bash "$here/$id/apply.sh" ${dry[@]+"${dry[@]}"} "$src") || rc=$?
    echo "$line"
    outcome=$(sed -nE "s/^$id: (not-affected|applied|already-fixed|refused):.*/\1/p" <<<"$line" | head -1)
    if [[ -z $outcome || ($rc -ne 0 && $outcome != refused) || ($rc -eq 0 && $outcome == refused) ]]; then
        echo "$id: apply.sh broke the convention (exit $rc, line above)" >&2
        status=1
        continue
    fi
    [[ $outcome == refused ]] && status=1
    if [[ -n $release ]]; then
        want=""
        if [[ -f "$here/$id/README.md" ]]; then
            want=$(sed -nE "s/^\| *${release//./\\.} *\| *(not-affected|applied|already-fixed|refused) *\|.*/\1/p" \
                "$here/$id/README.md" | head -1)
        fi
        if [[ -z $want ]]; then
            echo "$id: its README states no outcome for $release: not compared"
        elif [[ $want != "$outcome" ]]; then
            echo "$id: expected $want on $release (its README), got $outcome" >&2
            status=1
        fi
    fi
done
exit $status
