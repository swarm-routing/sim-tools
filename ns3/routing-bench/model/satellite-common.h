// Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
// SPDX-License-Identifier: GPL-2.0-only

/*
 * What the satellite harnesses share (sim-tools#5): the measurement an arm may
 * touch on a wired topology, the arm list read from the registry, and the
 * fields of an arm's marker lines that belong to these harnesses' output. Not
 * part of the API.
 */

#ifndef ROUTING_BENCH_SATELLITE_COMMON_H
#define ROUTING_BENCH_SATELLITE_COMMON_H

#include "ns3/routing-bench-arm.h"

#include <cstdint>
#include <map>
#include <string>
#include <vector>

namespace routing_bench_detail {

/// The data port: every other UDP packet seen at the IP layer is routing
/// control, unless the harness excludes its port (WiredMeasurement).
constexpr uint16_t kSatDataPort = 9;

/// RNG stream pinning (AntHocNet#352, #517), as in routing-compare: each seed
/// owns the block [seed*stride, (seed+1)*stride), and the application streams
/// sit at a fixed offset at its top, so every arm draws the same flow start
/// times and failures on the same seed whatever its routing helper takes.
constexpr int64_t kSatStreamStride = 1000000;
constexpr int64_t kSatAppStreamOffset = kSatStreamStride - 10000;

/// Advance the running counter by the streams a helper took; abort if it
/// reaches the application sub-block.
void TakeSatStreams(int64_t& next, int64_t base, int64_t used, const char* what);
/// The same for the application sub-block, which ends the seed's block.
void TakeSatAppStreams(int64_t& next, int64_t base, int64_t used, const char* what);

/**
 * Bench::Measurement on point-to-point links. Control is counted at the IP
 * layer. The books that need a wifi MAC, an ARP drop or a data packet's
 * identity (re-injection, packet fate, pending queue, mesh frames) have no
 * line in these harnesses' output, so an arm that asks for one gets nothing.
 */
class WiredMeasurement : public ns3::bench::Measurement {
public:
    /// Forget the last run. `excludedPort`: offered load that is neither data
    /// under measurement nor control (0: none).
    void Reset(uint16_t excludedPort = 0);
    /// Count every node's routing control from here on.
    void Connect(const ns3::NodeContainer& nodes);
    void AddControl(uint64_t packets, uint64_t bytes);
    void AddLinkStateFlood() { ++m_floods; }
    void SetDeliveredDataBytes(double bytes) { m_dataBytes = bytes; }
    const std::map<uint8_t, uint64_t>& TypedTx() const { return m_typedTx; }
    const std::map<uint8_t, uint64_t>& TypedRx() const { return m_typedRx; }

    uint64_t ControlPackets() const override { return m_controlPkts; }
    uint64_t ControlBytes() const override { return m_controlBytes; }
    double DeliveredDataBytes() const override { return m_dataBytes; }
    void TrackReinjectionIdentity() override {}
    void MacReinjectedData(const ns3::Ipv4Header&, ns3::Ptr<const ns3::Packet>) override {}
    void ArpReinjectedData(const ns3::Ipv4Header&, ns3::Ptr<const ns3::Packet>) override {}
    uint64_t ReinjectedData() const override { return 0; }
    void TrackPacketFate() override {}
    void TrackPendingQueue() override {}
    void MeshManagementEnqueue(ns3::Ptr<const BENCH_WIFI_MPDU>) override {}
    void MeshDataEnqueue(uint32_t, ns3::Ptr<const BENCH_WIFI_MPDU>) override {}
    uint64_t MeshPeeringFrames() const override { return 0; }
    uint64_t MeshBeacons() const override { return 0; }
    void TypedControlTx(uint8_t type, uint8_t, bool) override { ++m_typedTx[type]; }
    void TypedControlRx(uint8_t type, uint8_t) override { ++m_typedRx[type]; }
    uint64_t TypedControlTxCount(uint8_t type) const override;
    uint64_t TypedControlRxCount(uint8_t type) const override;
    uint64_t LinkStateFloods() const override { return m_floods; }

private:
    void ControlTx(ns3::Ptr<const ns3::Packet> p, ns3::Ptr<ns3::Ipv4>, uint32_t);

    uint16_t m_excludedPort = 0;
    uint64_t m_controlPkts = 0;
    uint64_t m_controlBytes = 0;
    uint64_t m_floods = 0;
    double m_dataBytes = 0.0;
    std::map<uint8_t, uint64_t> m_typedTx;
    std::map<uint8_t, uint64_t> m_typedRx;
};

/// `--protocols` split at its commas, empty items dropped.
std::vector<std::string> SplitArms(const std::string& protocols);

/// Every registered arm, comma-separated and sorted, for --PrintHelp.
std::string RegisteredArms();

/// Refuse, before any run, a listed arm that is not registered, that brings
/// its own (wifi) devices, or whose own Validate() refuses `scenario`; then
/// let each configure its instrument. `program` names the harness.
void PrepareArms(const std::vector<std::string>& arms, const ns3::bench::RunContext& scenario,
                 const std::string& program);

/// `text` with only the fields in `keep` left on its `marker` lines
/// (`key=value` words; the words without '=' stay). An arm prints its
/// \#\#ORACLE\#\# line for routing-compare, whose fields grew since the
/// satellite harnesses fixed theirs; the committed satellite cells keep the
/// bytes they have.
std::string KeepMarkerFields(const std::string& text, const std::string& marker,
                             const std::vector<std::string>& keep);

/// Set the `HopTime` attribute (s) of every node's routing protocol that has
/// one: the propagation timing profile (AntHocNet#205). Call before any
/// interface is up, so a protocol builds its state with it. Returns the number
/// of nodes that took it.
uint32_t SetHopTime(const ns3::NodeContainer& nodes, double seconds);

/// Make `monitor` count the deliveries it skips because the packet's source
/// address changed under way. Stock AODV and DSDV rewrite the source of a packet
/// they queued for a route (NS3-009), which only a node with several interfaces
/// shows; FlowMonitor takes such a packet for an encapsulated one, so the row
/// was lower than what the application received (sim-tools#534). Call after
/// FlowMonitorHelper::InstallAll(). With --ChecksumEnabled=1 it counts none:
/// UDP and TCP drop such a packet. A run without such a packet is unchanged.
void CountRewrittenSources(ns3::Ptr<ns3::FlowMonitor> monitor);

/// Simulator::Run() under the livelock watch (NS3-001): a run whose simulated
/// time stands still for `limit` events ends the process with kLivelockExit and
/// a message naming `arm` and `seed`. 0: no watch.
void RunWatched(uint64_t limit, const std::string& arm, uint32_t seed);

}  // namespace routing_bench_detail

#endif  // ROUTING_BENCH_SATELLITE_COMMON_H
