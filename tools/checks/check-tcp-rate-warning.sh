#!/usr/bin/env bash
# Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
# SPDX-License-Identifier: MIT OR GPL-2.0-only
#
# check-tcp-rate-warning.sh NS3DIR [ARM]
#
# NST-002 (#485): under --transport=tcp every flow is a saturating BulkSend,
# so --cbrBps and --offTime set no rate. routing-compare says so with one
# warning line on stderr when either is given under TCP, and only then:
#   - tcp + --cbrBps, tcp + --offTime: exactly one warning line on stderr;
#   - udp + --cbrBps, tcp with neither: no warning;
#   - the warning never reaches stdout (marker contract v1 unchanged).
set -euo pipefail
ns3=$1
arm=${2:-dsdv}
tmp=$(cd "$(mktemp -d)" && pwd)  # absolute: the runs below cd into NS3DIR
trap 'rm -rf "$tmp"' EXIT
cd "$ns3"

base="--scenario=paper --nNodes=6 --time=5 --runs=1 --perf=0 --protocols=$arm"
run() { ./ns3 run --no-build "routing-compare $base $2" > "$tmp/$1.out" 2> "$tmp/$1.err"; }
run tcp_cbr "--transport=tcp --cbrBps=5120"
run tcp_off "--transport=tcp --offTime=1"
run tcp_plain "--transport=tcp"
run udp_cbr "--transport=udp --cbrBps=5120"

fails=0
fail() { echo "FAIL: $*" >&2; fails=$((fails + 1)); }
pat='warning: --transport=tcp'
count() { grep -c -- "$pat" "$tmp/$1.err" || true; }

for c in tcp_cbr tcp_off; do
    [ "$(count "$c")" = 1 ] || fail "$c: expected one '$pat' line on stderr, got $(count "$c")"
done
for c in tcp_plain udp_cbr; do
    [ "$(count "$c")" = 0 ] || fail "$c: unexpected '$pat' line on stderr"
done
for c in tcp_cbr tcp_off tcp_plain udp_cbr; do
    grep -q '^##RUN##' "$tmp/$c.out" || fail "$c: no ##RUN## row on stdout"
    if grep -q -- "$pat" "$tmp/$c.out"; then fail "$c: the warning reached stdout"; fi
done

if [ "$fails" -gt 0 ]; then
    echo "check-tcp-rate-warning: $fails failure(s)" >&2
    exit 1
fi
echo "check-tcp-rate-warning: OK (warning on stderr only under tcp with --cbrBps/--offTime; stdout clean)"
