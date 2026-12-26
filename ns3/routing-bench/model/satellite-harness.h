// Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
// SPDX-License-Identifier: GPL-2.0-only

/*
 * The satellite harnesses' entry points (sim-tools#5): separate programs, with
 * their own topology and output, whose arms are the registry's, as
 * routing-compare's are.
 */

#ifndef ROUTING_BENCH_SATELLITE_HARNESS_H
#define ROUTING_BENCH_SATELLITE_HARNESS_H

namespace ns3 {
namespace bench {

/// isl-grid: a static +Grid of inter-satellite links. Call it first thing from
/// main(), after the arms are registered, as RunHarness.
int RunIslGrid(int argc, char* argv[]);

/// leo-walker: a moving Walker constellation serving ground stations. Built
/// only on ns-3 >= 3.48, the first release with LeoCircularOrbitMobilityModel.
int RunLeoWalker(int argc, char* argv[]);

}  // namespace bench
}  // namespace ns3

#endif  // ROUTING_BENCH_SATELLITE_HARNESS_H
