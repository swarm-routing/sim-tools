// Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
// SPDX-License-Identifier: GPL-2.0-only

// Packet-dropping adversaries (--blackhole, --grayhole; sim-tools#127); see
// packet-dropper.h.

#include "packet-dropper.h"

#include "ns3/abort.h"
#include "ns3/ipv4-header.h"
#include "ns3/ipv4.h"
#include "ns3/llc-snap-header.h"
#include "ns3/mac48-address.h"
#include "ns3/node.h"
#include "ns3/random-variable-stream.h"
#include "ns3/simple-ref-count.h"
#include "ns3/wifi-mac.h"
#include "ns3/wifi-net-device.h"

#include <algorithm>
#include <cmath>
#include <cstdlib>
#include <set>
#include <sstream>

namespace ns3 {
namespace bench {

namespace {

// WifiNetDevice::ForwardUp is protected. Naming it through a derived class is
// the standard way to form a pointer to it (never instantiated); the tap
// calls it on the device exactly as WifiMac's callback did.
struct ForwardUpAccess : WifiNetDevice {
    using Fn = void (WifiNetDevice::*)(Ptr<const Packet>, Mac48Address, Mac48Address);
    static Fn Get() { return &ForwardUpAccess::ForwardUp; }
};

// The run's counts; reset by InstallAttackers.
AttackCounts g_counts;
std::set<uint64_t> g_relayedUids;  // bounded by kMaxAttackTracked
AttackHooks g_hooks;

class AttackTap : public SimpleRefCount<AttackTap> {
public:
    AttackTap(WifiNetDevice* dev, Ptr<Ipv4> ipv4, double dropProb, Ptr<UniformRandomVariable> rv)
        : m_dev(dev), m_ipv4(ipv4), m_dropProb(dropProb), m_rv(rv) {}

    void ForwardUp(Ptr<const Packet> packet, Mac48Address from, Mac48Address to) {
        Ptr<Packet> ip = Overheard(from, to) ? nullptr : RelayedData(packet);
        if (ip && Drop(ip)) return;
        (m_dev->*ForwardUpAccess::Get())(packet, from, to);
    }

private:
    // NST-004: a frame for another node, which the MAC passes up only because
    // the arm receives promiscuously: nobody asked this node to forward it.
    // WifiNetDevice::ForwardUp's PACKET_OTHERHOST. A mesh MAC has discarded
    // such frames itself, and its `to` is the mesh destination, not the
    // receiver of this hop, so it says nothing here.
    bool Overheard([[maybe_unused]] Mac48Address from, Mac48Address to) const {
        Ptr<WifiMac> mac = m_dev->GetMac();
        if (mac->GetTypeOfStation() == MESH || to.IsGroup() ||
            to == Mac48Address::ConvertFrom(m_dev->GetAddress())) {
            return false;
        }
#if defined(ROUTING_BENCH_NS3_MINOR) && ROUTING_BENCH_NS3_MINOR < 38
        return true;  // one address per device: no link addresses before ns-3.38
#else
        return to != mac->GetLocalAddress(from);
#endif
    }

    // The IPv4 packet of a data packet this node is asked to forward, counted;
    // null for anything else. The packet as it leaves the MAC starts with its
    // LLC/SNAP header.
    Ptr<Packet> RelayedData(Ptr<const Packet> packet) {
        Ptr<Packet> c = packet->Copy();
        LlcSnapHeader llc;
        if (c->GetSize() < llc.GetSerializedSize()) return nullptr;
        c->RemoveHeader(llc);
        if (llc.GetType() != 0x0800 || !g_hooks.isData(c)) return nullptr;
        Ipv4Header ip;
        c->PeekHeader(ip);
        const Ipv4Address dst = ip.GetDestination();
        if (dst.IsBroadcast() || dst.IsMulticast() || m_ipv4->GetInterfaceForAddress(dst) >= 0) {
            return nullptr;  // for this node: its own flows are not attacked
        }
        ++g_counts.relayed;
        if (g_relayedUids.insert(packet->GetUid()).second) {
            NS_ABORT_MSG_IF(g_relayedUids.size() > kMaxAttackTracked,
                            "attackers relayed more than " << kMaxAttackTracked
                                << " distinct data packets in one run, the cap (sim-tools#127)");
            g_counts.relayedPkts = g_relayedUids.size();
        }
        return c;
    }

    // A blackhole drops every packet; a grayhole draws.
    bool Drop(Ptr<const Packet> ip) {
        const bool drop = !m_rv || m_rv->GetValue() < m_dropProb;
        if (drop) {
            ++g_counts.dropped;
            if (g_hooks.onDrop) g_hooks.onDrop(ip);
        }
        return drop;
    }

    WifiNetDevice* m_dev;  // owns the MAC that holds this tap
    Ptr<Ipv4> m_ipv4;
    double m_dropProb;
    Ptr<UniformRandomVariable> m_rv;  // null on a blackhole
};

// Comma-separated node ids; false on an empty or malformed field.
bool ParseIds(const std::vector<std::string>& fields, uint32_t nNodes,
              std::vector<uint32_t>& ids, std::string& bad) {
    for (const std::string& f : fields) {
        // Digits only: strtoul alone would take a sign or leading spaces.
        const bool digits = !f.empty() && std::all_of(f.begin(), f.end(), [](char c) {
            return c >= '0' && c <= '9';
        });
        char* end = nullptr;
        const unsigned long v = digits ? std::strtoul(f.c_str(), &end, 10) : 0;
        if (!digits || *end != '\0' || v >= nNodes) {
            bad = f;
            return false;
        }
        ids.push_back(static_cast<uint32_t>(v));
    }
    return true;
}

std::vector<std::string> SplitCommas(const std::string& s) {
    std::vector<std::string> out;
    std::string field;
    std::istringstream in(s);
    while (std::getline(in, field, ',')) out.push_back(field);
    if (!s.empty() && s.back() == ',') out.emplace_back();
    return out;
}

std::string JoinIds(const std::vector<uint32_t>& ids) {
    std::ostringstream o;
    for (std::size_t i = 0; i < ids.size(); ++i) o << (i ? "," : "") << ids[i];
    return o.str();
}

// Sorts, and refuses an id named twice.
void SortDistinct(std::vector<uint32_t>& ids, const char* option) {
    std::sort(ids.begin(), ids.end());
    const auto dup = std::adjacent_find(ids.begin(), ids.end());
    NS_ABORT_MSG_IF(dup != ids.end(),
                    "--" << option << ": node " << *dup << " is named twice (sim-tools#127)");
}

}  // namespace

AttackerSet ParseAttackers(const std::string& blackhole, const std::string& grayhole,
                           uint32_t nNodes) {
    AttackerSet s;
    std::string bad;
    if (!blackhole.empty()) {
        NS_ABORT_MSG_UNLESS(ParseIds(SplitCommas(blackhole), nNodes, s.blackhole, bad),
                            "--blackhole='" << blackhole << "': '" << bad
                                            << "' must be a node id in [0, " << nNodes
                                            << ") (sim-tools#127)");
        SortDistinct(s.blackhole, "blackhole");
    }
    if (!grayhole.empty()) {
        std::vector<std::string> fields = SplitCommas(grayhole);
        NS_ABORT_MSG_IF(fields.size() < 2,
                        "--grayhole='" << grayhole
                                       << "': expected '<ids>,<dropProb>', at least one node id "
                                          "and the drop probability last (sim-tools#127)");
        const std::string p = fields.back();
        fields.pop_back();
        char* end = nullptr;
        s.grayholeDrop = std::strtod(p.c_str(), &end);
        // No whitespace: strtod skips a leading space, which ##CONFIG##
        // would then print inside the key's value.
        NS_ABORT_MSG_UNLESS(!p.empty() && p.find_first_of(" \t\n\r\f\v") == std::string::npos &&
                                end != p.c_str() && *end == '\0' &&
                                std::isfinite(s.grayholeDrop) && s.grayholeDrop >= 0.0 &&
                                s.grayholeDrop <= 1.0,
                            "--grayhole='" << grayhole << "': drop probability '" << p
                                           << "' must be a number in [0, 1] (sim-tools#127)");
        s.grayholeDropText = p;
        NS_ABORT_MSG_UNLESS(ParseIds(fields, nNodes, s.grayhole, bad),
                            "--grayhole='" << grayhole << "': '" << bad
                                           << "' must be a node id in [0, " << nNodes
                                           << ") (sim-tools#127)");
        SortDistinct(s.grayhole, "grayhole");
    }
    for (uint32_t id : s.grayhole) {
        NS_ABORT_MSG_IF(std::binary_search(s.blackhole.begin(), s.blackhole.end(), id),
                        "node " << id
                                << " is both a --blackhole and a --grayhole (sim-tools#127)");
    }
    return s;
}

std::string AttackerConfigKeys(const AttackerSet& set) {
    std::string keys;
    if (!set.blackhole.empty()) keys += " blackhole=" + JoinIds(set.blackhole);
    if (!set.grayhole.empty()) {
        keys += " grayhole=" + JoinIds(set.grayhole) + " grayholeDrop=" + set.grayholeDropText;
    }
    return keys;
}

void InstallAttackers(const AttackerSet& set, const NodeContainer& nodes, int64_t stream,
                      const AttackHooks& hooks) {
    g_counts = AttackCounts{};
    g_relayedUids.clear();
    g_hooks = hooks;
    NS_ABORT_MSG_UNLESS(g_hooks.isData, "InstallAttackers needs the run's data predicate");
    Ptr<UniformRandomVariable> rv;
    if (!set.grayhole.empty()) {
        rv = CreateObject<UniformRandomVariable>();
        rv->SetStream(stream);
    }
    auto install = [&nodes](uint32_t id, double prob, Ptr<UniformRandomVariable> v) {
        Ptr<Node> node = nodes.Get(id);
        Ptr<Ipv4> ipv4 = node->GetObject<Ipv4>();
        NS_ABORT_MSG_UNLESS(ipv4, "attacker node " << id << " has no IPv4 stack");
        uint32_t taps = 0;
        for (uint32_t d = 0; d < node->GetNDevices(); ++d) {
            Ptr<WifiNetDevice> dev = DynamicCast<WifiNetDevice>(node->GetDevice(d));
            if (!dev) continue;
            Ptr<AttackTap> tap = Create<AttackTap>(PeekPointer(dev), ipv4, prob, v);
            dev->GetMac()->SetForwardUpCallback(MakeCallback(&AttackTap::ForwardUp, tap));
            ++taps;
        }
        NS_ABORT_MSG_IF(taps == 0, "attacker node " << id
                                                    << " has no wifi device to attack from "
                                                       "(sim-tools#127)");
    };
    for (uint32_t id : set.blackhole) install(id, 1.0, nullptr);
    for (uint32_t id : set.grayhole) install(id, set.grayholeDrop, rv);
}

AttackCounts AttackStatus() {
    return g_counts;
}

}  // namespace bench
}  // namespace ns3
