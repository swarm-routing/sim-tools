// Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
// SPDX-License-Identifier: GPL-2.0-only

#include "satellite-common.h"

#include "arm-isolation.h"

#include "ns3/abort.h"
#include "ns3/double.h"
#include "ns3/flow-monitor.h"
#include "ns3/ipv4-l3-protocol.h"
#include "ns3/ipv4-routing-protocol.h"
#include "ns3/ipv4.h"
#include "ns3/livelock-watch.h"
#include "ns3/node-list.h"
#include "ns3/simulator.h"
#include "ns3/udp-header.h"

#include <algorithm>
#include <iomanip>
#include <iostream>
#include <memory>
#include <sstream>

using namespace ns3;

namespace routing_bench_detail {

void TakeSatStreams(int64_t& next, int64_t base, int64_t used, const char* what) {
    next += used;
    NS_ABORT_MSG_IF(next - base >= kSatAppStreamOffset,
                    "RNG stream budget exhausted after assigning "
                        << what << ": this run has consumed " << (next - base)
                        << " streams but the application sub-block starts at "
                        << kSatAppStreamOffset
                        << ", so blocks would overlap (AntHocNet#352/#517). Raise the stride.");
}

void TakeSatAppStreams(int64_t& next, int64_t base, int64_t used, const char* what) {
    next += used;
    NS_ABORT_MSG_IF(next - base >= kSatStreamStride,
                    "RNG stream budget exhausted assigning "
                        << what
                        << ": the application sub-block is too small for this flow count "
                           "(AntHocNet#517).");
}

void WiredMeasurement::Reset(uint16_t excludedPort) {
    *this = WiredMeasurement();
    m_excludedPort = excludedPort;
}

void WiredMeasurement::Connect(const NodeContainer& nodes) {
    for (uint32_t i = 0; i < nodes.GetN(); ++i) {
        Ptr<Ipv4L3Protocol> l3 = nodes.Get(i)->GetObject<Ipv4L3Protocol>();
        if (l3) {
            l3->TraceConnectWithoutContext("Tx",
                                           MakeCallback(&WiredMeasurement::ControlTx, this));
        }
    }
}

void WiredMeasurement::AddControl(uint64_t packets, uint64_t bytes) {
    m_controlPkts += packets;
    m_controlBytes += bytes;
}

uint64_t WiredMeasurement::TypedControlTxCount(uint8_t type) const {
    const auto it = m_typedTx.find(type);
    return it == m_typedTx.end() ? 0 : it->second;
}

uint64_t WiredMeasurement::TypedControlRxCount(uint8_t type) const {
    const auto it = m_typedRx.find(type);
    return it == m_typedRx.end() ? 0 : it->second;
}

void WiredMeasurement::ControlTx(Ptr<const Packet> p, Ptr<Ipv4>, uint32_t) {
    Ptr<Packet> c = p->Copy();
    Ipv4Header ip;
    if (c->RemoveHeader(ip) == 0) return;
    if (ip.GetProtocol() != 17) return;  // routing control here is UDP
    // The trace fires once per FRAGMENT, and a continuation fragment carries
    // no UDP header to peek (AntHocNet#432: an OLSR aggregate above the p2p
    // MTU). Data and background packets are far below the MTU, so a fragment
    // is routing control; the first one is classified by its port.
    if (ip.GetFragmentOffset() != 0) {
        AddControl(1, p->GetSize());
        return;
    }
    UdpHeader udp;
    if (c->PeekHeader(udp) == 0) return;
    const uint16_t dport = udp.GetDestinationPort();
    if (dport == kSatDataPort || (m_excludedPort != 0 && dport == m_excludedPort)) return;
    AddControl(1, p->GetSize());
}

std::vector<std::string> SplitArms(const std::string& protocols) {
    std::vector<std::string> out;
    std::stringstream ss(protocols);
    std::string item;
    while (std::getline(ss, item, ',')) {
        if (!item.empty()) out.push_back(item);
    }
    return out;
}

std::string RegisteredArms() {
    std::string out;
    for (const std::string& n : bench::Registry().Names()) out += (out.empty() ? "" : ",") + n;
    return out;
}

void PrepareArms(const std::vector<std::string>& arms, const bench::RunContext& scenario,
                 const std::string& program) {
    NS_ABORT_MSG_IF(arms.empty(), "--protocols selected nothing");
    for (const std::string& name : arms) {
        Ptr<bench::Arm> arm = bench::Registry().Make(name);
        // AntHocNet#448: never the bare IP stack under an unknown name, which
        // would print a plausible 0 % row.
        NS_ABORT_MSG_IF(!arm, "unknown protocol '" << name << "': " << program << " runs "
                                                   << RegisteredArms());
        NS_ABORT_MSG_IF(arm->ProvidesDevices(),
                        "'" << name << "' brings its own wireless devices; " << program
                            << "'s links are wired");
        arm->Configure(scenario);
        arm->Validate(scenario);
    }
}

std::string KeepMarkerFields(const std::string& text, const std::string& marker,
                             const std::vector<std::string>& keep) {
    std::string out;
    std::stringstream lines(text);
    std::string line;
    while (std::getline(lines, line)) {
        if (line.rfind(marker + ' ', 0) != 0) {
            out += line + '\n';
            continue;
        }
        std::stringstream words(line);
        std::string word, kept;
        while (words >> word) {
            const std::size_t eq = word.find('=');
            if (eq != std::string::npos &&
                std::find(keep.begin(), keep.end(), word.substr(0, eq)) == keep.end()) {
                continue;
            }
            kept += (kept.empty() ? "" : " ") + word;
        }
        out += kept + '\n';
    }
    return out;
}

uint32_t SetHopTime(const NodeContainer& nodes, double seconds) {
    uint32_t took = 0;
    for (uint32_t i = 0; i < nodes.GetN(); ++i) {
        Ptr<Ipv4> ip = nodes.Get(i)->GetObject<Ipv4>();
        Ptr<Ipv4RoutingProtocol> rp = ip ? ip->GetRoutingProtocol() : nullptr;
        if (rp && rp->SetAttributeFailSafe("HopTime", DoubleValue(seconds))) ++took;
    }
    return took;
}

namespace {

/// One local delivery: FlowMonitor's own probe reports it unless the source or
/// the destination differs from those it tagged the packet with; report it here
/// when only the source does. The tag's class is private to ipv4-flow-probe.cc,
/// so it is made from its TypeId and read as it serializes itself: flow id,
/// packet id, packet size, source, destination.
void ReportRewrittenSource(Ptr<FlowMonitor> monitor, const Ipv4Header& ip, Ptr<const Packet> p,
                           uint32_t) {
    static const TypeId tid = TypeId::LookupByName("ns3::Ipv4FlowProbeTag");
    for (ByteTagIterator it = p->GetByteTagIterator(); it.HasNext();) {
        ByteTagIterator::Item item = it.Next();
        if (item.GetTypeId() != tid) continue;
        std::unique_ptr<ObjectBase> made(tid.GetConstructor()());
        Tag* tag = dynamic_cast<Tag*>(made.get());
        NS_ABORT_MSG_IF(!tag, "ns3::Ipv4FlowProbeTag is no longer a Tag");
        item.GetTag(*tag);
        std::vector<uint8_t> bytes(tag->GetSerializedSize());
        NS_ABORT_MSG_IF(bytes.size() != 20, "ns3::Ipv4FlowProbeTag has another layout");
        tag->Serialize(TagBuffer(bytes.data(), bytes.data() + bytes.size()));
        TagBuffer in(bytes.data(), bytes.data() + bytes.size());
        const uint32_t flowId = in.ReadU32(), packetId = in.ReadU32();
        in.ReadU32();  // the size at the first send; the probe reports the received one
        uint8_t src[4], dst[4];
        in.Read(src, sizeof src);
        in.Read(dst, sizeof dst);
        if (Ipv4Address::Deserialize(dst) == ip.GetDestination() &&
            Ipv4Address::Deserialize(src) != ip.GetSource()) {
            monitor->ReportLastRx(monitor->GetAllProbes().front(), flowId, packetId,
                                  p->GetSize() + ip.GetSerializedSize());
        }
        return;  // the first tag, as the probe reads it
    }
}

}  // namespace

void CountRewrittenSources(Ptr<FlowMonitor> monitor) {
    // UDP and TCP drop such a packet: its checksum covers the first source.
    if (Node::ChecksumEnabled()) return;
    for (uint32_t i = 0; i < NodeList::GetNNodes(); ++i) {
        if (Ptr<Ipv4L3Protocol> l3 = NodeList::GetNode(i)->GetObject<Ipv4L3Protocol>()) {
            l3->TraceConnectWithoutContext("LocalDeliver",
                                           MakeBoundCallback(&ReportRewrittenSource, monitor));
        }
    }
}

void RunWatched(uint64_t limit, const std::string& arm, uint32_t seed) {
    bench::WatchForLivelock(limit);
    Simulator::Run();
    if (const bench::LivelockReport lk = bench::LivelockStatus(); lk.fired) {
        std::cerr << std::setprecision(9) << std::fixed << "routing-bench: livelock: arm '" << arm
                  << "' seed " << seed << ": simulated time stuck at " << lk.at.GetSeconds()
                  << " s for " << lk.events
                  << " events (--livelockEvents), a zero-time event storm like NS3-001, see "
                     "docs/ns3-bugs.md in swarm-routing/sim-tools"
                  << std::endl;
        ArmIsolation::Fail(bench::kLivelockExit);
    }
}

}  // namespace routing_bench_detail
