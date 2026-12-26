// Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
// SPDX-License-Identifier: GPL-2.0-only

/*
 * The geo-greedy control of leo-walker, moved from AntHocNet's
 * ns3/anthocnet/examples/leo-walker.cc (sim-tools#5). Bare issue numbers are
 * AntHocNet's.
 */

#include "leo-geo-greedy.h"

#include "ns3/abort.h"
#include "ns3/channel.h"
#include "ns3/geocentric-constant-position-mobility-model.h"
#include "ns3/ipv4-route.h"
#include "ns3/ipv4-routing-helper.h"
#include "ns3/ipv4-routing-protocol.h"
#include "ns3/leo-circular-orbit-mobility-model.h"
#include "ns3/routing-bench-arm.h"

#include <cmath>

using namespace ns3;

namespace routing_bench_detail {

Vector EcefPosition(Ptr<Node> n) {
    return n->GetObject<GeocentricConstantPositionMobilityModel>()->GetGeocentricPosition();
}

double Dist(const Vector& a, const Vector& b) {
    return std::sqrt((a.x - b.x) * (a.x - b.x) + (a.y - b.y) * (a.y - b.y) +
                     (a.z - b.z) * (a.z - b.z));
}

LeoLocations& Locations() {
    static LeoLocations locations;
    return locations;
}

namespace {

uint64_t g_noRouteOrigin = 0, g_noRouteForward = 0;

/// geo-greedy: the geographic comparator (#297 acceptance, baselines epic).
/// Each hop forwards to the up neighbour whose ECEF position is closest to the
/// destination node's, if strictly closer than itself (a ground station
/// always uplinks to its serving satellite); otherwise the packet is
/// dropped (a local minimum -- there is no perimeter mode: GPSR's face routing
/// planarises a 2-D graph, and a shell is not one). It is IDEALISED in the
/// same way the oracle is: positions are read from the mobility models (a
/// perfect location service) and link state from Ipv4::IsUp (it asks for
/// LinkKnowledge::Interface), so it sends no control traffic at all. It therefore
/// bounds what greedy position-based forwarding can do here from above, and
/// its losses are pure greedy dead ends, never stale beacons. On a
/// Walker-delta +grid those dead ends are structural, not rare: planes cross,
/// so a satellite can pass a few hundred km from the goal while every one of
/// its four ISL neighbours is farther (traced: 387 km from the goal, its
/// neighbours 2290-3180 km) -- the local minimum DRA-style grid routing
/// exists to avoid.
class GeoGreedy : public Ipv4RoutingProtocol {
public:
    static TypeId GetTypeId() {
        static TypeId tid = TypeId("ns3::RoutingBenchGeoGreedy")
                                .SetParent<Ipv4RoutingProtocol>()
                                .SetGroupName("Internet")
                                .AddConstructor<GeoGreedy>();
        return tid;
    }

    Ptr<Ipv4Route> RouteOutput(Ptr<Packet>, const Ipv4Header& header, Ptr<NetDevice>,
                               Socket::SocketErrno& sockerr) override {
        sockerr = Socket::ERROR_NOTERROR;
        const Ipv4Address dst = header.GetDestination();
        if (m_ipv4->GetInterfaceForAddress(dst) >= 0 || dst == Ipv4Address::GetLoopback()) {
            Ptr<Ipv4Route> r = Create<Ipv4Route>();
            r->SetDestination(dst);
            r->SetGateway(Ipv4Address::GetLoopback());
            r->SetSource(dst);
            r->SetOutputDevice(m_ipv4->GetNetDevice(0));
            return r;
        }
        Ptr<Ipv4Route> r = dst.IsBroadcast() || dst.IsMulticast() ? nullptr : Next(dst);
        if (!r) {
            ++g_noRouteOrigin;
            sockerr = Socket::ERROR_NOROUTETOHOST;
        }
        return r;
    }

    bool RouteInput(Ptr<const Packet> p, const Ipv4Header& header, Ptr<const NetDevice> idev,
                    const UnicastForwardCallback& ucb, const MulticastForwardCallback&,
                    const LocalDeliverCallback& lcb, const ErrorCallback& ecb) override {
        const int32_t iif = m_ipv4->GetInterfaceForDevice(idev);
        if (iif < 0) return false;
        const Ipv4Address dst = header.GetDestination();
        if (m_ipv4->IsDestinationAddress(dst, static_cast<uint32_t>(iif))) {
            if (!lcb.IsNull()) lcb(p, header, static_cast<uint32_t>(iif));
            return true;
        }
        if (dst.IsMulticast()) return false;
        Ptr<Ipv4Route> r = Next(dst);
        if (r) {
            ucb(r, p, header);
        } else {
            ++g_noRouteForward;
            ecb(p, header, Socket::ERROR_NOROUTETOHOST);
        }
        return true;
    }

    void NotifyInterfaceUp(uint32_t) override {}
    void NotifyInterfaceDown(uint32_t) override {}
    void NotifyAddAddress(uint32_t, Ipv4InterfaceAddress) override {}
    void NotifyRemoveAddress(uint32_t, Ipv4InterfaceAddress) override {}
    void SetIpv4(Ptr<Ipv4> ipv4) override { m_ipv4 = ipv4; }
    void PrintRoutingTable(Ptr<OutputStreamWrapper>, Time::Unit) const override {}

private:
    /// The greedy step. Interfaces and channel devices are walked in index
    /// order and a tie keeps the first, so the choice is deterministic.
    Ptr<Ipv4Route> Next(Ipv4Address dst) const {
        auto it = Locations().byAddress.find(dst.Get());
        if (it == Locations().byAddress.end()) return nullptr;
        Ptr<Node> self = m_ipv4->GetObject<Node>();
        Ptr<Node> goal = it->second;
        auto sv = Locations().serving.find(goal->GetId());
        if (sv != Locations().serving.end()) {
            if (!sv->second) return nullptr;  // destination station unserved
            if (sv->second != self) goal = sv->second;
        }
        const Vector target = EcefPosition(goal);
        // A ground station's one up link is its uplink, not a routing choice:
        // it is always taken (from the ground, the serving satellite is
        // usually FARTHER from a distant destination than the station is, so
        // a strict greedy step would refuse every packet at its source).
        // Greedy applies in the space segment.
        const bool ground = !self->GetObject<LeoCircularOrbitMobilityModel>();
        double bestD = ground ? 1e300 : Dist(EcefPosition(self), target);
        Ptr<Ipv4Route> best;
        // #581: off the shell with several up links, the uplink (or the goal
        // itself, when it is a neighbour) is the only choice.
        Ptr<Node> uplink;
        if (ground && Locations().sagin) {
            auto u = Locations().uplink.find(self->GetId());
            uplink = u == Locations().uplink.end() ? nullptr : u->second;
        }
        for (uint32_t i = 1; i < m_ipv4->GetNInterfaces(); ++i) {
            if (!m_ipv4->IsUp(i) || m_ipv4->GetNAddresses(i) == 0) continue;
            Ptr<NetDevice> dev = m_ipv4->GetNetDevice(i);
            Ptr<Channel> ch = dev->GetChannel();
            if (!ch) continue;
            for (std::size_t k = 0; k < ch->GetNDevices(); ++k) {
                Ptr<NetDevice> peer = ch->GetDevice(k);
                if (peer == dev) continue;
                Ptr<Ipv4> pIp = peer->GetNode()->GetObject<Ipv4>();
                const int32_t pIf = pIp->GetInterfaceForDevice(peer);
                if (pIf < 0 || !pIp->IsUp(static_cast<uint32_t>(pIf))) continue;
                const bool isDst = peer->GetNode() == it->second || peer->GetNode() == goal;
                if (ground && Locations().sagin && !isDst && peer->GetNode() != uplink) continue;
                const double d = isDst ? -1.0 : Dist(EcefPosition(peer->GetNode()), target);
                if (d < bestD) {
                    bestD = d;
                    best = Create<Ipv4Route>();
                    best->SetDestination(dst);
                    best->SetGateway(pIp->GetAddress(static_cast<uint32_t>(pIf), 0).GetLocal());
                    best->SetSource(m_ipv4->GetAddress(i, 0).GetLocal());
                    best->SetOutputDevice(dev);
                }
            }
        }
        return best;
    }

    Ptr<Ipv4> m_ipv4;
};
NS_OBJECT_ENSURE_REGISTERED(GeoGreedy);

class GeoGreedyHelper : public Ipv4RoutingHelper {
public:
    GeoGreedyHelper* Copy() const override { return new GeoGreedyHelper(*this); }
    Ptr<Ipv4RoutingProtocol> Create(Ptr<Node>) const override { return CreateObject<GeoGreedy>(); }
};

class GeoGreedyArm : public bench::Arm {
public:
    std::string Name() const override { return "geo-greedy"; }
    void InstallRouting(InternetStackHelper& internet, bench::RunContext&) override {
        g_noRouteOrigin = g_noRouteForward = 0;
        internet.SetRoutingHelper(GeoGreedyHelper());
    }
    int64_t AssignStreams(bench::RunContext&, int64_t) override { return 0; }
    bench::LinkKnowledge Links() const override { return bench::LinkKnowledge::Interface; }
    void Check(bench::RunContext&, const bench::Measurement& m) override {
        NS_ABORT_MSG_IF(m.ControlPackets() != 0, "geo-greedy transmitted control packets");
    }
    void EmitDiagnostics(bench::RunContext& run, const bench::Measurement&, double,
                         std::ostream& out) override {
        out << "# geo " << Name() << " seed=" << run.seed << " noRouteOrigin=" << g_noRouteOrigin
            << " noRouteForward=" << g_noRouteForward << "\n";
    }
};

Ptr<bench::Arm> MakeGeoGreedyArm() {
    return Create<GeoGreedyArm>();
}

}  // namespace

void RegisterGeoGreedyArm() {
    // Once per process; another module's arm of this name is still refused.
    static bool registered = false;
    if (registered) return;
    bench::RegisterArm("geo-greedy", "idealised greedy geographic forwarding (leo-walker only)",
                       &MakeGeoGreedyArm);
    registered = true;
}

}  // namespace routing_bench_detail
