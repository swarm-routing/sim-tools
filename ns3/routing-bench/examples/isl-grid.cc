// Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
// SPDX-License-Identifier: GPL-2.0-only

/*
 * isl-grid: every arm installed beside routing-bench on a static +Grid torus
 * of point-to-point inter-satellite links (sim-tools#5). The harness is
 * model/isl-grid.cc.
 */

#include "ns3/satellite-harness.h"

namespace ns3 {
namespace bench {
void RegisterInstalledArms();  // arms-generated.cc
}  // namespace bench
}  // namespace ns3

int main(int argc, char* argv[]) {
    ns3::bench::RegisterInstalledArms();
    return ns3::bench::RunIslGrid(argc, argv);
}
