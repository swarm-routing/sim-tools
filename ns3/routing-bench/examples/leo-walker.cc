// Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
// SPDX-License-Identifier: GPL-2.0-only

/*
 * leo-walker: every arm installed beside routing-bench on a moving Walker
 * constellation serving ground stations (sim-tools#5). The harness is
 * model/leo-walker.cc; ns-3 >= 3.48 only.
 */

#include "ns3/satellite-harness.h"

namespace ns3 {
namespace bench {
void RegisterInstalledArms();  // arms-generated.cc
}  // namespace bench
}  // namespace ns3

int main(int argc, char* argv[]) {
    ns3::bench::RegisterInstalledArms();
    return ns3::bench::RunLeoWalker(argc, argv);
}
