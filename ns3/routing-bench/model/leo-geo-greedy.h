// Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
// SPDX-License-Identifier: GPL-2.0-only

/*
 * leo-walker's own control arm, `geo-greedy` (AntHocNet#297), and the location
 * service it reads. It needs this topology's serving satellites, so leo-walker
 * registers it and no other harness has it. Not part of the API.
 */

#ifndef ROUTING_BENCH_LEO_GEO_GREEDY_H
#define ROUTING_BENCH_LEO_GEO_GREEDY_H

#include "ns3/node.h"
#include "ns3/vector.h"

#include <cstdint>
#include <map>

namespace routing_bench_detail {

/// Earth-centred (ECEF) position. Not MobilityModel::GetPosition(): for a
/// ground station (GeocentricConstantPositionMobilityModel) that returns
/// topocentric coordinates around a reference point, while the satellites'
/// LeoCircularOrbitMobilityModel returns ECEF -- mixing the two put every
/// station far from the meridian out of sight of the whole constellation.
ns3::Vector EcefPosition(ns3::Ptr<ns3::Node> n);

/// Straight-line distance (m).
double Dist(const ns3::Vector& a, const ns3::Vector& b);

/// The perfect location service of the current run, kept by leo-walker.
struct LeoLocations {
    std::map<uint32_t, ns3::Ptr<ns3::Node>> byAddress;  ///< every assigned address -> node
    /// ground node id -> its serving satellite (null when unserved): the
    /// location service also knows each station's access satellite, as LEO
    /// geographic schemes assume (route to the satellite covering the
    /// destination, then down) -- greedy towards the station itself dead-ends
    /// at whichever satellite is nearest it but holds no GSL.
    std::map<uint32_t, ns3::Ptr<ns3::Node>> serving;
    /// #581: with --sagin, a station or HAPS has no single uplink, so the
    /// location service also names, per non-satellite node, the neighbour that
    /// leads up: a station's first served HAPS, a HAPS's serving satellite (or,
    /// unserved, a served ring neighbour). geo-greedy takes it when the goal is
    /// not a neighbour.
    std::map<uint32_t, ns3::Ptr<ns3::Node>> uplink;
    bool sagin = false;
};
LeoLocations& Locations();

/// Add the `geo-greedy` arm to the process-wide registry, once.
void RegisterGeoGreedyArm();

}  // namespace routing_bench_detail

#endif  // ROUTING_BENCH_LEO_GEO_GREEDY_H
