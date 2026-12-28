#!/usr/bin/env bash
# Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
# SPDX-License-Identifier: GPL-2.0-only
#
# Dev container post-create (#237): build routing-bench on the image's warm ns-3
# tree and run its suite, as CI's debug leg does, then install the ns3-tool CLI.
# routing-bench needs stock ns-3 modules only, so nothing is fetched for it.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

# contrib/routing-bench in the ns-3 tree links to the checkout: an edit there is
# an edit here, and `./ns3 build` compiles only what changed
ns3-build-contrib --strict-warnings --test "routing-bench=$PWD/ns3/routing-bench"

# on PATH through devcontainer.json's remoteEnv; editable, so an edit in python/
# takes effect at once
python3 -m venv /opt/ns3-tool
/opt/ns3-tool/bin/pip install --quiet --editable ./python

cat <<EOF

>> Built and tested: routing-bench. Installed: ns3-tool, ns3-campaign. From here:

     cd ${NS3DIR:-/opt/ns-3}
     ./ns3 build && ./test.py -n -s routing-bench     # after an edit
     ./ns3 run "routing-compare --scenario=paper --nNodes=20 --time=30 --runs=1 --protocols=olsr"
EOF
