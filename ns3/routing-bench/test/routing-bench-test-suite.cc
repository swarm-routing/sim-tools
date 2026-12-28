// SPDX-License-Identifier: GPL-2.0-only
// Copyright (C) 2026 Daniel Henrique Joppi

/**
 * Unit tests for the routing-bench arm registry (ADR-0027, #766):
 * registration, lookup, the rejection of a duplicate or empty name, the
 * optional hooks' defaults, and the stock arms' names and stream-free hwmp
 * arm; that an arm's rows do not depend on the arms run before it
 * (--isolateArms, ns3-tools#198); and the ICMP no-route guard of the aodv arm
 * (NS3-001, #238): nsnam/ns-3-dev!3101's own test, and a partitioned AODV
 * network that livelocks on ns-3.49 without the guard and runs with it; and
 * that the scenario's streams do not follow how many the devices take
 * (swarm-routing/AntHocNet#1222); and isl-grid and leo-walker, the satellite
 * harnesses, on the same registry (#5).
 */

#include "ns3/adhoc-wifi-mac.h"
#include "ns3/aodv-helper.h"
#include "ns3/aodv-routing-protocol.h"
#include "ns3/boolean.h"
#include "ns3/constant-position-mobility-model.h"
#include "ns3/double.h"
#include "ns3/energy-source-container.h"
#include "ns3/energy-source.h"
#include "ns3/failure-schedule.h"
#include "ns3/header.h"
#include "ns3/icmp-error-guard-helper.h"
#include "ns3/icmpv4.h"
#include "ns3/inet-socket-address.h"
#include "ns3/internet-stack-helper.h"
#include "ns3/ipv4-address-helper.h"
#include "ns3/ipv4-l3-protocol.h"
#include "ns3/ipv4-raw-socket-factory.h"
#include "ns3/ipv4-route.h"
#include "ns3/ipv4-routing-helper.h"
#include "ns3/ipv4-static-routing-helper.h"
#include "ns3/ipv4-static-routing.h"
#include "ns3/ipv4.h"
#include "ns3/livelock-watch.h"
#include "ns3/olsr-helper.h"
#include "ns3/output-stream-wrapper.h"
#include "ns3/pointer.h"
#include "ns3/random-variable-stream.h"
#include "ns3/routing-bench-arm.h"
#include "ns3/satellite-harness.h"
#include "ns3/simple-channel.h"
#include "ns3/simple-net-device-helper.h"
#include "ns3/simple-net-device.h"
#include "ns3/simulator.h"
#include "ns3/stock-arms.h"
#include "ns3/string.h"
#include "ns3/test.h"
#include "ns3/udp-header.h"
#include "ns3/udp-socket-factory.h"
#include "ns3/uinteger.h"
#include "ns3/urban-obstacle-loss-model.h"
#include "ns3/wifi-helper.h"
#include "ns3/wifi-net-device.h"

#include <fcntl.h>
#include <sys/wait.h>
#include <unistd.h>

#include <algorithm>
#include <array>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <map>
#include <set>
#include <sstream>
#include <string>
#include <utility>
#include <vector>

// EnergySource and EnergySourceContainer moved into ns3::energy in ns-3.41:
// named unqualified, they resolve on either side of the move.
namespace ns3 {
namespace energy {}
}  // namespace ns3
using namespace ns3::energy;

// TestSuite/TestCase enums became scoped (enum class) in ns-3.42 and the
// unscoped aliases were removed in ns-3.47 (the oracle module's pattern).
#ifdef ROUTING_BENCH_NS3_SCOPED_TEST_ENUMS
#define BENCH_TEST_TYPE_UNIT TestSuite::Type::UNIT
#define BENCH_TEST_QUICK TestCase::Duration::QUICK
#else
#define BENCH_TEST_TYPE_UNIT UNIT
#define BENCH_TEST_QUICK TestCase::QUICK
#endif

// Does this ns-3 have Ipv4L3Protocol::SendIcmpNoRoute (new in 3.49, NS3-001)?
// A non-numeric NS3_VER (3-dev) has it.
#if defined(ROUTING_BENCH_NS3_MINOR) && ROUTING_BENCH_NS3_MINOR < 49
constexpr bool kIcmpNoRoute = false;
#else
constexpr bool kIcmpNoRoute = true;
#endif

// Does this ns-3's AODV overflow a route lifetime set after t=0 (NS3-005,
// swarm-routing/sim-tools#374)? CMakeLists.txt reads the bug's signature in
// the ns-3 source, as ns3/patches/NS3-005/apply.sh does.
#ifdef ROUTING_BENCH_NS3_005
constexpr bool kNs3005 = true;
#else
constexpr bool kNs3005 = false;
#endif

// RouteInput callbacks went from by-value to const-reference in ns-3.37 (as
// model/icmp-error-guard-routing.cc).
#ifdef ROUTING_BENCH_NS3_ROUTEINPUT_BYVALUE
#define BENCH_RI_CB(T) T
#else
#define BENCH_RI_CB(T) const T&
#endif

// A --coverage build's counters, written before the child's _exit (strong, and
// only in a coverage build: see model/arm-isolation.cc).
#ifdef ROUTING_BENCH_GCOV_DUMP
extern "C" void __gcov_dump();
#endif

namespace ns3 {
namespace bench {
namespace {

class FakeArm : public Arm {
public:
    std::string Name() const override { return "fake"; }
    void InstallRouting(InternetStackHelper&, RunContext&) override {}
    int64_t AssignStreams(RunContext&, int64_t) override { return 3; }
};

Ptr<Arm> MakeFakeArm() { return Create<FakeArm>(); }

// ns3-tools#198. Stock AODV, with a second interface on every node: a
// SimpleNetDevice alone on its own channel, so it carries nothing, but AODV
// opens sockets on it, and its RREQ loop draws one jitter per socket in the
// order of std::map<Ptr<Socket>, ...>, which is heap-address order. Which
// draw the Wi-Fi interface gets then depends on the heap: the leo-walker and
// isl-grid shape (swarm-routing/AntHocNet#1039, #362), on the harness's
// one-radio scenario.
class SpareIfAodvArm : public Arm {
public:
    std::string Name() const override { return "aodv-spare-if"; }
    void InstallRouting(InternetStackHelper& internet, RunContext&) override {
        internet.SetRoutingHelper(m_aodv);
    }
    int64_t AssignStreams(RunContext& run, int64_t stream) override {
        return m_aodv.AssignStreams(run.nodes, stream);
    }
    void AfterAddresses(RunContext& run, const Ipv4InterfaceContainer&) override {
        for (uint32_t i = 0; i < run.nodes.GetN(); ++i) {
            Ptr<Node> node = run.nodes.Get(i);
            Ptr<SimpleNetDevice> dev = CreateObject<SimpleNetDevice>();
            dev->SetChannel(CreateObject<SimpleChannel>());
            dev->SetAddress(Mac48Address::ConvertFrom(Mac48Address::Allocate()));
            node->AddDevice(dev);
            Ptr<Ipv4> ipv4 = node->GetObject<Ipv4>();
            const uint32_t ifIndex = ipv4->AddInterface(dev);
            ipv4->AddAddress(ifIndex,
                             Ipv4InterfaceAddress(Ipv4Address(0xac100001u + (i << 8)),
                                                  Ipv4Mask("255.255.255.0")));
            ipv4->SetUp(ifIndex);
        }
    }

private:
    AodvHelper m_aodv;
};

// ns3-tools#198: stock AODV that also leaves the heap in another state, the
// way an earlier arm's own allocations do (AntHocNet#1035's function-local
// static): it allocates blocks of many sizes, frees two in three and keeps
// the rest for the life of the process.
class HeapChurnArm : public Arm {
public:
    std::string Name() const override { return "heap-churn"; }
    void InstallRouting(InternetStackHelper& internet, RunContext&) override {
        static std::vector<char*> kept;
        std::vector<char*> blocks;
        for (uint32_t k = 0; k < 6000; ++k) blocks.push_back(new char[16 + (k % 256) * 8]);
        for (std::size_t k = 0; k < blocks.size(); ++k) {
            if (k % 3 == 0)
                kept.push_back(blocks[k]);
            else
                delete[] blocks[k];
        }
        internet.SetRoutingHelper(m_aodv);
    }
    int64_t AssignStreams(RunContext& run, int64_t stream) override {
        return m_aodv.AssignStreams(run.nodes, stream);
    }

private:
    AodvHelper m_aodv;
};

// NS3-002 for DSDV (#301). Stock DSDV, with the nodes also joined in a ring
// of wired links (SimpleNetDevice pairs, one SimpleChannel per link), so
// every node has three active interfaces. DSDV keeps one socket per
// interface in std::map<Ptr<Socket>, Ipv4InterfaceAddress> and sends each
// update on them in that map's order, heap-address order; it draws no random
// number inside those loops, so what the heap can change is the order of the
// sends, and with it the order of the simultaneous receptions they cause.
class RingDsdvArm : public Arm {
public:
    std::string Name() const override { return "dsdv-ring"; }
    void InstallRouting(InternetStackHelper& internet, RunContext& run) override {
        m_dsdv->InstallRouting(internet, run);
    }
    int64_t AssignStreams(RunContext& run, int64_t stream) override {
        return m_dsdv->AssignStreams(run, stream);
    }
    void AfterAddresses(RunContext& run, const Ipv4InterfaceContainer&) override {
        const uint32_t n = run.nodes.GetN();
        // Buffering off: with it, LookForQueuedPackets() uses the route to a
        // next hop without checking that LookupRoute() found one, and on these
        // nodes a next hop can be an address with no entry of its own, so a
        // queued packet goes out on an empty route (NS_ASSERT "interface >= 0"
        // in Ipv4L3Protocol::SendRealOut). That is NS3-003 (docs/ns3-bugs.md);
        // this test is about the send order.
        for (uint32_t k = 0; k < n; ++k) {
            run.nodes.Get(k)
                ->GetObject<Ipv4>()
                ->GetRoutingProtocol()
                ->SetAttribute("EnableBuffering", BooleanValue(false));
        }
        for (uint32_t k = 0; k < n; ++k) {
            Ptr<SimpleChannel> link = CreateObject<SimpleChannel>();
            for (uint32_t end = 0; end < 2; ++end) {
                Ptr<Node> node = run.nodes.Get((k + end) % n);
                Ptr<SimpleNetDevice> dev = CreateObject<SimpleNetDevice>();
                dev->SetChannel(link);
                dev->SetAddress(Mac48Address::ConvertFrom(Mac48Address::Allocate()));
                node->AddDevice(dev);
                Ptr<Ipv4> ipv4 = node->GetObject<Ipv4>();
                const uint32_t ifIndex = ipv4->AddInterface(dev);
                ipv4->AddAddress(ifIndex,
                                 Ipv4InterfaceAddress(Ipv4Address(0xac110001u + (k << 8) + end),
                                                      Ipv4Mask("255.255.255.0")));
                ipv4->SetUp(ifIndex);
            }
        }
    }

private:
    Ptr<Arm> m_dsdv = Registry().Make("dsdv");
};

// #5: what isl-grid asks of an arm beyond a delivery: next-hop scores for the
// '# pher' lines, and a diagnostics line whose newer fields isl-grid leaves out.
class SatProbeArm : public Arm {
public:
    std::string Name() const override { return "sat-probe"; }
    void InstallRouting(InternetStackHelper& internet, RunContext&) override {
        internet.SetRoutingHelper(m_olsr);
    }
    int64_t AssignStreams(RunContext& run, int64_t stream) override {
        return m_olsr.AssignStreams(run.nodes, stream);
    }
    bool NextHopScores(RunContext& run, uint32_t node, Ipv4Address, Ipv4Address, double& learned,
                       double& diffused) override {
        learned = run.nodes.GetN() + node;
        diffused = 0.5;
        return true;
    }
    void EmitDiagnostics(RunContext&, const Measurement&, double nrl, std::ostream& os) override {
        os << "# sat-probe kept=1 whole=2\n##ORACLE## 1 sat-probe mode=x range=1 later=2 nrl="
           << (nrl > 0.0 ? 1 : 0) << "\n";
    }

private:
    OlsrHelper m_olsr;
};

#ifdef ROUTING_BENCH_LEO
// #5: what leo-walker offers an arm: a position for every node, the links'
// refresh period, and the link knowledge it asks for. It routes and sends
// nothing: it only counts what it is told, so its control is the floods'.
class LeoProbeArm : public Arm {
public:
    std::string Name() const override { return "leo-probe"; }
    void InstallRouting(InternetStackHelper& internet, RunContext&) override {
        internet.SetRoutingHelper(Ipv4StaticRoutingHelper());
    }
    int64_t AssignStreams(RunContext&, int64_t) override { return 0; }
    LinkKnowledge Links() const override { return LinkKnowledge::Scheduled; }
    void AfterAddresses(RunContext& run, const Ipv4InterfaceContainer& ifs) override {
        m_addressed = ifs.GetN();
        for (uint32_t i = 0; i < run.nodes.GetN(); ++i) {
            const Vector v = run.position(run.nodes.Get(i));
            if (v.x > 0 && v.y > 0 && v.z > 0) ++m_positive;
        }
    }
    void LearnLinkState(RunContext&, Ptr<Node> node, Ptr<Channel> channel, bool down) override {
        if (!node || !channel) return;
        ++(down ? m_down : m_up);
        Belief& b = m_beliefs[{node->GetId(), channel}];
        b.down = down;
        ++b.told;
        Simulator::Schedule(Seconds(1), &LeoProbeArm::CheckBelief, this, &b, channel, false, 0);
    }
    void EmitDiagnostics(RunContext& run, const Measurement& m, double, std::ostream& os) override {
        os << "# leo-probe nodes=" << run.nodes.GetN() << " addressed=" << m_addressed
           << " positive=" << m_positive << " period=" << run.linkDelayPeriod
           << " flooded=" << (m.LinkStateFloods() > 0)
           << " control=" << (m.ControlPackets() > 0) << " down=" << (m_down > 0)
           << " up=" << (m_up > 0) << "\n"
           << "# leo-probe-order down=" << (m_down > 0) << " wrong=" << m_wrong << "\n";
    }

private:
    struct Belief {
        bool down = false;
        uint64_t told = 0;
    };
    /// #550: a flood takes far less than 1 s, so a node that disagrees with
    /// the link for 1 s and is told nothing in that time stays wrong.
    void CheckBelief(const Belief* b, Ptr<Channel> channel, bool again, uint64_t told) {
        PointerValue failed;  // the harness's failure: an error model on the devices
        channel->GetDevice(0)->GetAttribute("ReceiveErrorModel", failed);
        if (b->down == (failed.GetObject() != nullptr)) return;
        if (!again) {
            Simulator::Schedule(Seconds(1), &LeoProbeArm::CheckBelief, this, b, channel, true, b->told);
        } else if (b->told == told) {
            ++m_wrong;
        }
    }

    std::map<std::pair<uint32_t, Ptr<Channel>>, Belief> m_beliefs;
    uint64_t m_wrong = 0;
    uint32_t m_addressed = 0, m_positive = 0;
    uint64_t m_down = 0, m_up = 0;
};

Ptr<Arm> MakeLeoProbeArm() { return Create<LeoProbeArm>(); }
#endif

// NS3-001's shape without ns-3's bug: from t = 2 s an event that schedules
// itself with zero delay forever, so simulated time never moves again and
// only the livelock watch ends the run.
void ZeroTimeStorm() {
    Simulator::ScheduleNow(&ZeroTimeStorm);
}

class ZeroTimeStormArm : public Arm {
public:
    std::string Name() const override { return "zero-time-storm"; }
    void InstallRouting(InternetStackHelper&, RunContext&) override {}
    int64_t AssignStreams(RunContext&, int64_t) override { return 0; }
    void AfterAddresses(RunContext&, const Ipv4InterfaceContainer&) override {
        Simulator::Schedule(Seconds(2), &ZeroTimeStorm);
    }
};

// #476: static routing, and node 0 sends one copy of its first data packet
// again with TTL 61, so the sink gets that packet twice: once at 1 hop, once
// at 4 (TTL-based: 64 - 61 + 1). A duplicate delivery at another hop count.
class DupCopyArm : public Arm {
public:
    std::string Name() const override { return "dup-copy"; }
    void InstallRouting(InternetStackHelper& internet, RunContext&) override {
        internet.SetRoutingHelper(m_static);
    }
    int64_t AssignStreams(RunContext&, int64_t) override { return 0; }
    void AfterAddresses(RunContext& run, const Ipv4InterfaceContainer&) override {
        s_sent = false;
        Ptr<Ipv4L3Protocol> l3 = run.nodes.Get(0)->GetObject<Ipv4L3Protocol>();
        l3->TraceConnectWithoutContext("SendOutgoing", MakeBoundCallback(&DupCopyArm::Copy, l3));
    }

private:
    static void Copy(Ptr<Ipv4L3Protocol> l3, const Ipv4Header& ip, Ptr<const Packet> p, uint32_t) {
        UdpHeader udp;
        if (s_sent || ip.GetProtocol() != 17 || p->PeekHeader(udp) == 0 ||
            udp.GetDestinationPort() != 9) {
            return;
        }
        s_sent = true;
        Ipv4Header copy = ip;
        copy.SetTtl(61);
        Simulator::ScheduleNow(&DupCopyArm::Send, l3, copy, p->Copy());
    }
    static void Send(Ptr<Ipv4L3Protocol> l3, Ipv4Header ip, Ptr<Packet> p) {
        Socket::SocketErrno err;
        Ptr<Ipv4Route> route = l3->GetRoutingProtocol()->RouteOutput(p, ip, nullptr, err);
        if (route) l3->SendWithHeader(p, ip, route);
    }
    static bool s_sent;
    Ipv4StaticRoutingHelper m_static;
};

bool DupCopyArm::s_sent = false;

Ptr<Arm> MakeDupCopyArm() { return Create<DupCopyArm>(); }
// #474: a test arm with its own header right after the UDP header of every
// data packet, as Termite has (swarm-routing/Termite#95). The header: 12
// bytes, the last 4 a hop counter every relay rewrites, so the bytes after
// UDP differ hop by hop as Termite's do (read where a SeqTsSizeHeader is
// expected, they give no stable (flow, seq)).
class OwnHeader : public Header {
public:
    static TypeId GetTypeId() {
        static TypeId tid = TypeId("ns3::RoutingBenchTestOwnHeader")
                                .SetParent<Header>()
                                .SetGroupName("RoutingBench")
                                .AddConstructor<OwnHeader>();
        return tid;
    }
    TypeId GetInstanceTypeId() const override { return GetTypeId(); }
    uint32_t GetSerializedSize() const override { return 12; }
    void Serialize(Buffer::Iterator i) const override {
        i.WriteHtonU64(0);
        i.WriteHtonU32(0xffff0000u + m_hop);
    }
    uint32_t Deserialize(Buffer::Iterator i) override {
        i.ReadNtohU64();
        m_hop = i.ReadNtohU32() - 0xffff0000u;
        return 12;
    }
    void Print(std::ostream& os) const override { os << "hop=" << m_hop; }
    uint32_t m_hop = 0;
};

// Static routing that carries that header: the source sends its data through
// the loopback device to RouteInput, which adds the header and forwards;
// every relay rewrites it; the destination removes it before local delivery.
// Everything else is the inner static routing's.
class OwnHeaderRouting : public Ipv4RoutingProtocol {
public:
    static TypeId GetTypeId() {
        static TypeId tid = TypeId("ns3::RoutingBenchTestOwnHeaderRouting")
                                .SetParent<Ipv4RoutingProtocol>()
                                .SetGroupName("RoutingBench");
        return tid;
    }
    Ptr<Ipv4StaticRouting> Inner() const { return m_inner; }
    /// sim-tools#501: drop a relayed packet whose hop count would exceed
    /// `maxHops` (0: no limit), reporting it to `report` before the error
    /// callback, or after it with `after`.
    void SetHopLimit(uint32_t maxHops, bool after,
                     Callback<void, const Ipv4Header&, Ptr<const Packet>> report) {
        m_maxHops = maxHops;
        m_reportAfterEcb = after;
        m_hopLimitDrop = report;
    }

    Ptr<Ipv4Route> RouteOutput(Ptr<Packet> p, const Ipv4Header& header, Ptr<NetDevice> oif,
                               Socket::SocketErrno& err) override {
        // A UDP socket asks before the UDP header is on the packet: every UDP
        // send is data here (the arm sends no control traffic).
        if (header.GetProtocol() != 17) return m_inner->RouteOutput(p, header, oif, err);
        Ptr<Ipv4Route> loop = Create<Ipv4Route>();
        loop->SetDestination(header.GetDestination());
        loop->SetSource(m_ipv4->GetAddress(1, 0).GetLocal());
        loop->SetGateway(Ipv4Address::GetLoopback());
        loop->SetOutputDevice(m_ipv4->GetNetDevice(0));
        err = Socket::ERROR_NOTERROR;
        return loop;
    }
    bool RouteInput(Ptr<const Packet> p, const Ipv4Header& header, Ptr<const NetDevice> idev,
                    BENCH_RI_CB(UnicastForwardCallback) ucb,
                    BENCH_RI_CB(MulticastForwardCallback) mcb,
                    BENCH_RI_CB(LocalDeliverCallback) lcb,
                    BENCH_RI_CB(ErrorCallback) ecb) override {
        const int32_t iif = m_ipv4->GetInterfaceForDevice(idev);
        if (!IsData(p, header)) return m_inner->RouteInput(p, header, idev, ucb, mcb, lcb, ecb);
        const bool own = iif == 0;  // our own data, from RouteOutput
        Ptr<Packet> q = p->Copy();
        UdpHeader udp;
        q->RemoveHeader(udp);
        Ipv4Header out = header;
        if (!own && m_ipv4->IsDestinationAddress(header.GetDestination(), iif)) {
            OwnHeader h;
            q->RemoveHeader(h);
            q->AddHeader(udp);
            out.SetPayloadSize(q->GetSize());
            lcb(q, out, static_cast<uint32_t>(iif));
            return true;
        }
        // The source adds the header; every relay rewrites it (one more hop).
        OwnHeader h;
        if (own) {
            // IpForward takes a TTL off for a hop no radio carried: add it back.
            out.SetTtl(header.GetTtl() + 1);
        } else {
            q->RemoveHeader(h);
            ++h.m_hop;
            // sim-tools#501: the hop limit on the arm's own header, dropped
            // through the error callback as Termite drops on its own TTL
            // (ERROR_NOROUTETOHOST: the L3 "Drop" trace reads DROP_ROUTE_ERROR).
            if (m_maxHops != 0 && h.m_hop > m_maxHops) {
                const bool report = !m_hopLimitDrop.IsNull();
                if (report && !m_reportAfterEcb) m_hopLimitDrop(header, p);
                ecb(p, header, Socket::ERROR_NOROUTETOHOST);
                if (report && m_reportAfterEcb) m_hopLimitDrop(header, p);
                return true;
            }
        }
        q->AddHeader(h);
        q->AddHeader(udp);
        out.SetPayloadSize(q->GetSize());
        Socket::SocketErrno err;
        Ptr<Ipv4Route> route = m_inner->RouteOutput(q, out, nullptr, err);
        if (!route) return false;
        ucb(route, q, out);
        return true;
    }
    void NotifyInterfaceUp(uint32_t i) override { m_inner->NotifyInterfaceUp(i); }
    void NotifyInterfaceDown(uint32_t i) override { m_inner->NotifyInterfaceDown(i); }
    void NotifyAddAddress(uint32_t i, Ipv4InterfaceAddress a) override {
        m_inner->NotifyAddAddress(i, a);
    }
    void NotifyRemoveAddress(uint32_t i, Ipv4InterfaceAddress a) override {
        m_inner->NotifyRemoveAddress(i, a);
    }
    void SetIpv4(Ptr<Ipv4> ipv4) override {
        m_ipv4 = ipv4;
        m_inner->SetIpv4(ipv4);
    }
    void PrintRoutingTable(Ptr<OutputStreamWrapper> s, Time::Unit u) const override {
        m_inner->PrintRoutingTable(s, u);
    }

private:
    static bool IsData(Ptr<const Packet> p, const Ipv4Header& header) {
        UdpHeader udp;
        return header.GetProtocol() == 17 && p->PeekHeader(udp) != 0 &&
               udp.GetDestinationPort() == 9;
    }
    Ptr<Ipv4> m_ipv4;
    Ptr<Ipv4StaticRouting> m_inner = CreateObject<Ipv4StaticRouting>();
    uint32_t m_maxHops = 0;
    bool m_reportAfterEcb = false;
    Callback<void, const Ipv4Header&, Ptr<const Packet>> m_hopLimitDrop =
        MakeNullCallback<void, const Ipv4Header&, Ptr<const Packet>>();
};

class OwnHeaderRoutingHelper : public Ipv4RoutingHelper {
public:
    OwnHeaderRoutingHelper* Copy() const override { return new OwnHeaderRoutingHelper(*this); }
    Ptr<Ipv4RoutingProtocol> Create(Ptr<Node>) const override {
        return CreateObject<OwnHeaderRouting>();
    }
};

// The arm on a chain of nodes 100 m apart: host routes to every node along
// the chain, both ways.
class OwnHeaderArm : public Arm {
public:
    std::string Name() const override { return "own-header"; }
    void InstallRouting(InternetStackHelper& internet, RunContext&) override {
        internet.SetRoutingHelper(m_helper);
    }
    int64_t AssignStreams(RunContext&, int64_t) override { return 0; }
    void AfterAddresses(RunContext& run, const Ipv4InterfaceContainer& ifs) override {
        const uint32_t n = run.nodes.GetN();
        for (uint32_t a = 0; a < n; ++a) {
            Ptr<OwnHeaderRouting> r = DynamicCast<OwnHeaderRouting>(
                run.nodes.Get(a)->GetObject<Ipv4>()->GetRoutingProtocol());
            for (uint32_t b = 0; b < n; ++b) {
                if (b == a || b == a + 1 || b + 1 == a) continue;
                const uint32_t next = b > a ? a + 1 : a - 1;
                r->Inner()->AddHostRouteTo(ifs.GetAddress(b), ifs.GetAddress(next), 1);
            }
        }
    }

private:
    OwnHeaderRoutingHelper m_helper;
};

// #453: the own-header chain, reading each node's battery the way
// swarm-adapter-ns3's EnergyMetricHook does: the node's first EnergySource,
// through its "RemainingEnergy" trace (never GetRemainingEnergy(), which
// updates the source). EmitDiagnostics prints, per node, whether a source was
// found and the last fraction it reported.
class EnergyProbeArm : public OwnHeaderArm {
public:
    std::string Name() const override { return "energy-probe"; }
    void AfterStack(RunContext& run) override {
        const uint32_t n = run.nodes.GetN();
        m_initialJ.assign(n, 0.0);
        m_remainingJ.assign(n, std::nan(""));
        for (uint32_t i = 0; i < n; ++i) {
            Ptr<EnergySourceContainer> c = run.nodes.Get(i)->GetObject<EnergySourceContainer>();
            if (!c || c->GetN() == 0) continue;
            Ptr<EnergySource> s = c->Get(0);
            m_initialJ[i] = s->GetInitialEnergy();
            s->TraceConnectWithoutContext(
                "RemainingEnergy",
                Callback<void, double, double>(
                    [this, i](double, double now) { m_remainingJ[i] = now; }));
        }
    }
    void EmitDiagnostics(RunContext& run, const Measurement&, double, std::ostream& out) override {
        for (uint32_t i = 0; i < m_initialJ.size(); ++i) {
            std::ostringstream line;
            line << "# energy-probe " << run.seed << " node=" << i
                 << " source=" << (m_initialJ[i] > 0.0 ? 1 : 0) << std::setprecision(12)
                 << " fraction=" << m_remainingJ[i] / m_initialJ[i] << " harness="
                 << (run.residualEnergy ? run.residualEnergy(i) : -1.0) << '\n';
            out << line.str();
        }
    }

private:
    std::vector<double> m_initialJ;
    std::vector<double> m_remainingJ;
};

// NST-004: the own-header chain with every node listening promiscuously, as
// Termite does. EmitDiagnostics prints, per node, the IPv4 frames it
// overheard: those addressed to other nodes.
class OverhearArm : public OwnHeaderArm {
public:
    std::string Name() const override { return "overhear"; }
    void AfterStack(RunContext& run) override {
        const uint32_t n = run.nodes.GetN();
        m_overheard.assign(n, 0);
        for (uint32_t i = 0; i < n; ++i) {
            Ptr<Node> node = run.nodes.Get(i);
            for (uint32_t d = 0; d < node->GetNDevices(); ++d) {
                if (!DynamicCast<WifiNetDevice>(node->GetDevice(d))) continue;
                node->RegisterProtocolHandler(
                    Node::ProtocolHandler([this, i](Ptr<NetDevice>, Ptr<const Packet>, uint16_t,
                                                    const Address&, const Address&,
                                                    NetDevice::PacketType type) {
                        if (type == NetDevice::PACKET_OTHERHOST) ++m_overheard[i];
                    }),
                    0x0800, node->GetDevice(d), true);
            }
        }
    }
    void EmitDiagnostics(RunContext& run, const Measurement&, double, std::ostream& out) override {
        for (uint32_t i = 0; i < m_overheard.size(); ++i) {
            out << "# overhear " << run.seed << " node=" << i << " frames=" << m_overheard[i]
                << '\n';
        }
    }

private:
    std::vector<uint64_t> m_overheard;
};

// sim-tools#475: the own-header chain, asking for the per-packet fate book
// the way the adaptive arms do (#761), so its ##DROPID## layout is pinned.
class FateOptInArm : public OwnHeaderArm {
public:
    std::string Name() const override { return "fate-optin"; }
    void ConnectTraces(RunContext&, Measurement& m) override { m.TrackPacketFate(); }
};

// sim-tools#501: the own-header chain with a hop limit of one on its own
// header, so every packet that reaches the third node is dropped there
// through the error callback (termRoute by the L3 reason). `own-ttl` leaves
// it at that; `own-ttl-book` books each drop as TTL (Measurement::
// BookPacketFate) before the error callback, `own-ttl-book-after` after it.
enum class HopLimitBooking { None, Before, After };
template <HopLimitBooking B>
class HopLimitArm : public OwnHeaderArm {
public:
    std::string Name() const override {
        return B == HopLimitBooking::None     ? "own-ttl"
               : B == HopLimitBooking::Before ? "own-ttl-book"
                                              : "own-ttl-book-after";
    }
    void ConnectTraces(RunContext& run, Measurement& m) override {
        Measurement* mp = &m;
        Callback<void, const Ipv4Header&, Ptr<const Packet>> book =
            MakeNullCallback<void, const Ipv4Header&, Ptr<const Packet>>();
        if (B != HopLimitBooking::None) {
            book = Callback<void, const Ipv4Header&, Ptr<const Packet>>(
                [mp](const Ipv4Header& ip, Ptr<const Packet> p) {
                    mp->BookPacketFate(ip, p, PacketFate::Ttl);
                });
        }
        for (uint32_t i = 0; i < run.nodes.GetN(); ++i) {
            DynamicCast<OwnHeaderRouting>(run.nodes.Get(i)->GetObject<Ipv4>()->GetRoutingProtocol())
                ->SetHopLimit(1, B == HopLimitBooking::After, book);
        }
    }
};

Ptr<Arm> MakeOwnHeaderArm() { return Create<OwnHeaderArm>(); }
Ptr<Arm> MakeOwnTtlArm() { return Create<HopLimitArm<HopLimitBooking::None>>(); }
Ptr<Arm> MakeOwnTtlBookArm() { return Create<HopLimitArm<HopLimitBooking::Before>>(); }
Ptr<Arm> MakeOwnTtlBookAfterArm() { return Create<HopLimitArm<HopLimitBooking::After>>(); }
Ptr<Arm> MakeFateOptInArm() { return Create<FateOptInArm>(); }
Ptr<Arm> MakeEnergyProbeArm() { return Create<EnergyProbeArm>(); }
Ptr<Arm> MakeOverhearArm() { return Create<OverhearArm>(); }
Ptr<Arm> MakeSpareIfAodvArm() { return Create<SpareIfAodvArm>(); }
Ptr<Arm> MakeZeroTimeStormArm() { return Create<ZeroTimeStormArm>(); }
Ptr<Arm> MakeSatProbeArm() { return Create<SatProbeArm>(); }
Ptr<Arm> MakeRingDsdvArm() { return Create<RingDsdvArm>(); }
Ptr<Arm> MakeHeapChurnArm() { return Create<HeapChurnArm>(); }

// The harness run once per command line, each in a child process, every
// child forked from this process in the same state (#211). Every argument
// vector, temporary file and status slot is made before the first fork, and
// nothing is allocated between two forks, so each child enters RunHarness
// with the same heap whatever its arguments, as routing-compare does from
// main(), whose argv lives on the stack. --isolateArms forks its workers from
// the state RunHarness is entered with: when the test built one child's argv,
// read its output and only then forked the next, each later child started
// from another heap, and an arm's rows could differ between "alone" and
// "after other arms" for that reason alone (seen under the bare test runner
// and beside AntHocNet's arm modules, not under test.py).
struct ChildRun {
    std::string output;
    std::string errors;  // stderr, with `captureStderr` only
    int status = -1;
};

std::string Slurp(const char* path) {
    std::ifstream in(path);
    std::stringstream text;
    text << in.rdbuf();
    std::remove(path);
    return text.str();
}

// A harness's entry point: routing-compare's unless a test names another.
using HarnessMain = int (*)(int, char**);

int RoutingCompareMain(int argc, char** argv) {
    return RunHarness(argc, argv, "routing-compare");
}

std::vector<ChildRun> RunHarnessInChildren(const std::vector<std::vector<std::string>>& runs,
                                           bool captureStderr = false,
                                           HarnessMain harness = &RoutingCompareMain,
                                           const char* program = "routing-compare") {
    const std::size_t n = runs.size();
    std::vector<std::vector<std::string>> words(n);
    std::vector<std::vector<char*>> argvs(n);
    std::vector<std::array<char, 40>> paths(n);
    std::vector<std::array<char, 40>> errPaths(n);
    std::vector<int> fds(n, -1);
    std::vector<int> errFds(n, -1);
    std::vector<int> statuses(n, -1);
    for (std::size_t i = 0; i < n; ++i) {
        words[i].push_back(program);
        words[i].insert(words[i].end(), runs[i].begin(), runs[i].end());
        for (std::string& w : words[i]) argvs[i].push_back(w.data());
        argvs[i].push_back(nullptr);
        std::snprintf(paths[i].data(), paths[i].size(), "/tmp/routing-bench-isolation-XXXXXX");
        fds[i] = mkstemp(paths[i].data());
        NS_ABORT_MSG_IF(fds[i] < 0, "mkstemp failed");
        if (captureStderr) {
            std::snprintf(errPaths[i].data(), errPaths[i].size(),
                          "/tmp/routing-bench-stderr-XXXXXX");
            errFds[i] = mkstemp(errPaths[i].data());
            NS_ABORT_MSG_IF(errFds[i] < 0, "mkstemp failed");
        }
    }
    std::cout.flush();
    std::fflush(nullptr);
    // From here to the last waitpid: no allocation in this process.
    for (std::size_t i = 0; i < n; ++i) {
        const pid_t pid = fork();
        if (pid < 0) break;  // statuses[i] stays -1
        if (pid == 0) {
            dup2(fds[i], 1);
            if (errFds[i] >= 0) dup2(errFds[i], 2);
            const int rc = harness(static_cast<int>(words[i].size()), argvs[i].data());
            std::cout.flush();
            std::fflush(nullptr);
#ifdef ROUTING_BENCH_GCOV_DUMP
            __gcov_dump();
#endif
            _exit(rc);
        }
        waitpid(pid, &statuses[i], 0);
    }
    std::vector<ChildRun> out(n);
    for (std::size_t i = 0; i < n; ++i) {
        close(fds[i]);
        out[i].output = Slurp(paths[i].data());
        if (errFds[i] >= 0) {
            close(errFds[i]);
            out[i].errors = Slurp(errPaths[i].data());
        }
        out[i].status = statuses[i];
    }
    return out;
}

// Every line that starts with `marker`.
std::string MarkerLines(const std::string& output, const std::string& marker) {
    std::istringstream in(output);
    std::string line;
    std::string lines;
    while (std::getline(in, line))
        if (line.rfind(marker, 0) == 0) lines += line + "\n";
    return lines;
}

// One arm's per-seed result rows (everything printed per arm and seed except
// ##PERF##, which is cost, not result).
std::string ArmRows(const std::string& output, const std::string& arm) {
    std::istringstream in(output);
    std::string line;
    std::string rows;
    for (const char* marker : {"##RUN## ", "##GOODPUT## ", "##ROUTE## ", "##HOLD## "}) {
        in.clear();
        in.seekg(0);
        while (std::getline(in, line)) {
            if (line.rfind(marker, 0) != 0) continue;
            std::istringstream f(line);
            std::string m, seed, name;
            f >> m >> seed >> name;
            if (name == arm) rows += line + "\n";
        }
    }
    return rows;
}

/// A measurement no hook may touch: every count is zero.
class NullMeasurement : public Measurement {
public:
    uint64_t ControlPackets() const override { return 0; }
    uint64_t ControlBytes() const override { return 0; }
    double DeliveredDataBytes() const override { return 0.0; }
    void TrackReinjectionIdentity() override {}
    void MacReinjectedData(const Ipv4Header&, Ptr<const Packet>) override {}
    void ArpReinjectedData(const Ipv4Header&, Ptr<const Packet>) override {}
    uint64_t ReinjectedData() const override { return 0; }
    void TrackPacketFate() override {}
    void TrackPendingQueue() override {}
    void MeshManagementEnqueue(Ptr<const BENCH_WIFI_MPDU>) override {}
    void MeshDataEnqueue(uint32_t, Ptr<const BENCH_WIFI_MPDU>) override {}
    uint64_t MeshPeeringFrames() const override { return 0; }
    uint64_t MeshBeacons() const override { return 0; }
    void TypedControlTx(uint8_t, uint8_t, bool) override {}
    void TypedControlRx(uint8_t, uint8_t) override {}
    uint64_t TypedControlTxCount(uint8_t) const override { return 0; }
    uint64_t TypedControlRxCount(uint8_t) const override { return 0; }
};

}  // namespace

class RegistryRulesTest : public TestCase {
public:
    RegistryRulesTest() : TestCase("arm registry: add, lookup, duplicate and empty names") {}

private:
    void DoRun() override {
        ArmRegistry r;
        NS_TEST_ASSERT_MSG_EQ(r.Names().empty(), true, "starts empty");
        NS_TEST_ASSERT_MSG_EQ(r.Add("fake", "a test arm", &MakeFakeArm), true, "first add");
        NS_TEST_ASSERT_MSG_EQ(r.Add("fake", "again", &MakeFakeArm), false, "duplicate refused");
        NS_TEST_ASSERT_MSG_EQ(r.Summary("fake"), "a test arm", "duplicate changed nothing");
        NS_TEST_ASSERT_MSG_EQ(r.Add("", "no name", &MakeFakeArm), false, "empty name refused");
        NS_TEST_ASSERT_MSG_EQ(r.Add("null", "no factory", nullptr), false, "null factory refused");
        NS_TEST_ASSERT_MSG_EQ(r.Names().size(), 1u, "one arm");

        NS_TEST_ASSERT_MSG_EQ(r.Has("fake"), true, "found");
        NS_TEST_ASSERT_MSG_EQ(r.Has("aodv"), false, "absent");
        NS_TEST_ASSERT_MSG_EQ(r.Make("aodv"), Ptr<Arm>(), "unknown name gives no arm");
        Ptr<Arm> a = r.Make("fake");
        Ptr<Arm> b = r.Make("fake");
        NS_TEST_ASSERT_MSG_NE(a, Ptr<Arm>(), "known name gives an arm");
        NS_TEST_ASSERT_MSG_NE(a, b, "a fresh arm for every run");
        RunContext run;
        NS_TEST_ASSERT_MSG_EQ(a->AssignStreams(run, 0), 3, "the arm's own hook");
    }
};

class DefaultHooksTest : public TestCase {
public:
    DefaultHooksTest()
        : TestCase("arm hooks: an arm that overrides none of the optional hooks changes nothing") {}

private:
    void DoRun() override {
        Ptr<Arm> arm = MakeFakeArm();
        RunContext run;
        NullMeasurement m;
        std::ostringstream out;
        arm->Configure(run);
        arm->Validate(run);
        arm->EmitConfig(out);
        NS_TEST_ASSERT_MSG_EQ(arm->ProvidesDevices(), false, "ad-hoc Wi-Fi by default");
        NetDeviceContainer radios;
        DeviceRequest req{};
        NS_TEST_ASSERT_MSG_EQ(arm->InstallDevices(run, req, radios).GetN(), 0u, "no devices");
        NS_TEST_ASSERT_MSG_EQ(radios.GetN(), 0u, "no radios");
        NS_TEST_ASSERT_MSG_EQ(arm->AssignDeviceStreams(run, 7), 0, "no device streams");
        arm->AfterStack(run);
        arm->ConnectTraces(run, m);
        arm->AfterAddresses(run, Ipv4InterfaceContainer());
        NS_TEST_ASSERT_MSG_EQ(arm->StartReplay(run, ReplayRequest(), nullptr, nullptr), false,
                              "no replay");
        arm->FinishReplay(1, 1, 100.0);
        RunCounts c;
        c.txPackets = 10;
        c.dropRoute = 2;
        arm->AdjustCounts(run, c);
        NS_TEST_ASSERT_MSG_EQ(c.txPackets, 10u, "counts untouched");
        NS_TEST_ASSERT_MSG_EQ(c.dropRoute, 2u, "counts untouched");
        arm->EmitRunNote(run, m, out);
        DropDetail d;
        arm->FillDropDetail(run, d);
        NS_TEST_ASSERT_MSG_EQ(d.holdCauses, false, "no drop detail");
        std::vector<HoldTime> hold;
        NS_TEST_ASSERT_MSG_EQ(arm->CollectHoldTimes(run, hold), false, "no pending queue");
        NS_TEST_ASSERT_MSG_EQ(hold.empty(), true, "no hold times");
        arm->AppendDiag(run, m, out);
        arm->EmitDiagnostics(run, m, 0.0, out);
        arm->Check(run, m);
        NS_TEST_ASSERT_MSG_EQ(out.str(), "", "the default hooks print nothing");
    }
};

class StockArmsTest : public TestCase {
public:
    StockArmsTest() : TestCase("stock arms: aodv, dsdv, hwmp and olsr register once") {}

private:
    void DoRun() override {
        // The process-wide registry: other suites in this binary may have
        // registered already, so register only if absent.
        if (!Registry().Has("aodv")) RegisterStockArms();
        const std::vector<std::string> want{"aodv", "dsdv", "hwmp", "olsr"};
        for (const auto& name : want) {
            NS_TEST_ASSERT_MSG_EQ(Registry().Has(name), true, name << " registered");
            Ptr<Arm> arm = Registry().Make(name);
            NS_TEST_ASSERT_MSG_EQ(arm->Name(), name, "the arm answers to its token");
        }
        // hwmp's streams are pinned with the mesh devices; static routing
        // takes none (#708).
        RunContext run;
        NS_TEST_ASSERT_MSG_EQ(Registry().Make("hwmp")->AssignStreams(run, 100), 0,
                              "hwmp takes no routing streams");
        // An olsr arm with no refusals leaves the counts alone.
        RunCounts c;
        c.txPackets = 10;
        c.dropRoute = 2;
        Registry().Make("olsr")->AdjustCounts(run, c);
        NS_TEST_ASSERT_MSG_EQ(c.txPackets, 10u, "no refusals, no change");
        NS_TEST_ASSERT_MSG_EQ(c.dropRoute, 2u, "no refusals, no change");
    }
};

class ArmIsolationTest : public TestCase {
public:
    ArmIsolationTest()
        : TestCase("isolateArms: an arm's rows do not depend on the arms run before it (#198)") {}

private:
    void DoRun() override {
        if (!Registry().Has("aodv")) RegisterStockArms();
        if (!Registry().Has("aodv-spare-if")) {
            RegisterArm("aodv-spare-if", "test: AODV with a second, idle interface",
                        &MakeSpareIfAodvArm);
        }
        if (!Registry().Has("heap-churn")) {
            RegisterArm("heap-churn", "test: AODV that reshapes the heap", &MakeHeapChurnArm);
        }
        if (!Registry().Has("dsdv-ring")) {
            RegisterArm("dsdv-ring", "test: DSDV with a wired ring as well", &MakeRingDsdvArm);
        }
        const std::vector<std::string> base{"--scenario=paper", "--nNodes=8", "--time=8",
                                            "--runs=2", "--perf=0"};
        const auto with = [&base](std::vector<std::string> extra) {
            std::vector<std::string> a = base;
            a.insert(a.end(), extra.begin(), extra.end());
            return a;
        };
        const std::vector<std::string> arms{"aodv-spare-if", "aodv", "olsr", "dsdv"};
        // hwmp, the fourth stock arm, brings its own 802.11s devices and needs
        // 802.11a (#708). Its multi-arm run spells -protocols with one dash, a
        // spelling CommandLine reads too: the worker replaces it.
        const std::vector<std::string> mesh{"--standard=80211a", "--rateManager=constant6"};
        auto meshArgs = [&with, &mesh](const std::string& protocols) {
            std::vector<std::string> a = with(mesh);
            a.push_back(protocols);
            return a;
        };
        // Every run is made up front and forked from one state (#211).
        std::vector<std::vector<std::string>> runs;
        // 0: every arm after another arm and after a reshaped heap, in one run.
        runs.push_back(with({"--protocols=heap-churn,olsr,aodv-spare-if,aodv,dsdv"}));
        for (const std::string& arm : arms) runs.push_back(with({"--protocols=" + arm}));  // 1-4
        runs.push_back(meshArgs("--protocols=hwmp"));                                      // 5
        runs.push_back(meshArgs("-protocols=heap-churn,aodv,hwmp"));                       // 6
        // 7, 8: the same comparison with --isolateArms=0, reported below.
        runs.push_back(with({"--isolateArms=0", "--protocols=aodv-spare-if"}));
        runs.push_back(with({"--isolateArms=0", "--protocols=heap-churn,aodv-spare-if"}));
        // 9, 10 (#218): the cross-arm rows of hwmp and olsr, isolated and in one
        // process. The hwmp worker numbers its address types in another order.
        runs.push_back(meshArgs("--protocols=hwmp,olsr"));
        runs.push_back(meshArgs("--protocols=hwmp,olsr"));
        runs.back().push_back("--isolateArms=0");
        // 11-13 (#301): dsdv-ring in one process, alone, after one heap-churn
        // arm and after it and two more arms: three levels of reshaping.
        runs.push_back(with({"--isolateArms=0", "--protocols=dsdv-ring"}));
        runs.push_back(with({"--isolateArms=0", "--protocols=heap-churn,dsdv-ring"}));
        runs.push_back(with({"--isolateArms=0", "--protocols=heap-churn,olsr,aodv,dsdv-ring"}));
        const std::vector<ChildRun> res = RunHarnessInChildren(runs);
        for (std::size_t i = 0; i < res.size(); ++i) {
            NS_TEST_ASSERT_MSG_EQ(res[i].status, 0, "run " << i << " exits cleanly");
        }
        const std::string& after = res[0].output;
        for (std::size_t k = 0; k < arms.size(); ++k) {
            const std::string& arm = arms[k];
            const std::string rows = ArmRows(res[1 + k].output, arm);
            NS_TEST_ASSERT_MSG_NE(rows.find("##RUN## 2 " + arm), std::string::npos,
                                  arm << " printed its rows");
            NS_TEST_ASSERT_MSG_EQ(ArmRows(after, arm), rows,
                                  arm << ": same rows alone and after other arms");
        }
        const std::string hwmpRows = ArmRows(res[5].output, "hwmp");
        NS_TEST_ASSERT_MSG_NE(hwmpRows.find("##RUN## 2 hwmp"), std::string::npos,
                              "hwmp printed its rows");
        NS_TEST_ASSERT_MSG_EQ(ArmRows(res[6].output, "hwmp"), hwmpRows,
                              "hwmp: same rows alone and after other arms");
        // #218: ##MATCH## and ##COMMON## span arms, so the parent compares
        // keys from different workers; they must be what one process prints.
        for (const char* marker : {"##MATCH## ", "##COMMON## "}) {
            const std::string iso = MarkerLines(res[9].output, marker);
            NS_TEST_ASSERT_MSG_NE(iso, "", "hwmp,olsr isolated printed " << marker << "rows");
            NS_TEST_ASSERT_MSG_EQ(iso, MarkerLines(res[10].output, marker),
                                  "hwmp,olsr: " << marker << "rows isolated = in one process");
        }
        // The same with the reshaping in the arm's own process is not this
        // test's business: --isolateArms isolates arms, not code. What it
        // fixes shows with it off: the aodv-spare-if rows after heap-churn
        // differ from the rows alone on glibc's allocator (not under ASan,
        // which does not reuse freed blocks soon), so that half is reported,
        // not asserted.
        const std::string& inAlone = res[7].output;
        const std::string& inAfter = res[8].output;
        std::clog << "isolateArms=0: aodv-spare-if after heap-churn "
                  << (ArmRows(inAlone, "aodv-spare-if") == ArmRows(inAfter, "aodv-spare-if")
                          ? "matches"
                          : "DIFFERS from")
                  << " its rows alone (#198)\n";
        const std::string dsdvAlone = ArmRows(res[11].output, "dsdv-ring");
        NS_TEST_ASSERT_MSG_NE(dsdvAlone.find("##RUN## 2 dsdv-ring"), std::string::npos,
                              "dsdv-ring printed its rows");
        std::clog << "isolateArms=0: dsdv-ring alone (#301):\n"
                  << MarkerLines(dsdvAlone, "##RUN## ");
        for (std::size_t i : {std::size_t{12}, std::size_t{13}}) {
            const std::string rows = ArmRows(res[i].output, "dsdv-ring");
            std::clog << "isolateArms=0: dsdv-ring after "
                      << (i == 12 ? "heap-churn" : "heap-churn,olsr,aodv") << " "
                      << (rows == dsdvAlone ? "matches" : "DIFFERS from")
                      << " its rows alone (#301)\n";
            if (rows != dsdvAlone) std::clog << "alone:\n" << dsdvAlone << "after:\n" << rows;
        }
    }
};

namespace {

// The router's Destination Unreachable messages, as the source's raw ICMP
// socket sees them.
struct IcmpSink {
    uint32_t unreach = 0;
    Ipv4Address from;

    void Receive(Ptr<Socket> s) {
        Address addr;
        while (Ptr<Packet> p = s->RecvFrom(0xffffffff, 0, addr)) {
            Ipv4Header ip;
            if (p->GetSize() < ip.GetSerializedSize()) continue;
            p->RemoveHeader(ip);
            if (ip.GetProtocol() != 1 || p->GetSize() < 4) continue;
            Icmpv4Header icmp;
            p->RemoveHeader(icmp);
            if (icmp.GetType() == Icmpv4Header::ICMPV4_DEST_UNREACH) {
                ++unreach;
                from = ip.GetSource();
            }
        }
    }
};

void SendIcmpOfType(Ptr<Socket> s, uint8_t type) {
    Ptr<Packet> p = Create<Packet>(8);
    Icmpv4Header icmp;
    icmp.SetType(type);
    icmp.SetCode(0);
    p->AddHeader(icmp);
    s->SendTo(p, 0, InetSocketAddress(Ipv4Address("10.9.9.9"), 0));
}

}  // namespace

// NS3-001: nsnam/ns-3-dev!3101's change to ns-3's ipv4-icmp-no-route test,
// with the router's routing (static, so any protocol does) behind the guard.
//   A (10.0.0.1) ---- (10.0.0.2) R (10.0.1.1) ---- (nothing)
// R forwards and has no route to 10.9.9.0/24. A sends one ICMP message of a
// type to 10.9.9.9: an Echo Request (8) is answered with one net unreachable
// from R, an ICMP error (3, 4, 5, 11, 12) with none. Before ns-3.49 there is
// no no-route error at all, so the Echo Request gets none either. NS3-008: in
// IcmpNoRouteMode::VetoAll the Echo Request's error is stopped too.
class IcmpNoRouteGuardTest : public TestCase {
public:
    IcmpNoRouteGuardTest()
        : TestCase("icmp guard: ns-3-dev!3101's no-route test, router guarded, both modes "
                   "(NS3-001, NS3-008)") {}

private:
    void DoRun() override {
        for (IcmpNoRouteMode mode : {IcmpNoRouteMode::Nsnam3101, IcmpNoRouteMode::VetoAll}) {
            for (uint8_t type : {8, 3, 4, 5, 11, 12}) RunType(type, mode);
        }
    }

    void RunType(uint8_t type, IcmpNoRouteMode mode) {
        Ptr<Node> a = CreateObject<Node>();
        Ptr<Node> r = CreateObject<Node>();
        SimpleNetDeviceHelper link;
        link.SetNetDevicePointToPointMode(true);
        NetDeviceContainer net0 = link.Install(NodeContainer(a, r));
        NetDeviceContainer net1 = link.Install(NodeContainer(r));

        InternetStackHelper plain;
        plain.Install(a);
        IcmpErrorGuardHelper guard{Ipv4StaticRoutingHelper(), mode};
        InternetStackHelper guarded;
        guarded.SetRoutingHelper(guard);
        guarded.Install(r);

        auto addIf = [](Ptr<Node> n, Ptr<NetDevice> d, const char* addr) {
            Ptr<Ipv4> ipv4 = n->GetObject<Ipv4>();
            const uint32_t i = ipv4->AddInterface(d);
            ipv4->AddAddress(i, Ipv4InterfaceAddress(Ipv4Address(addr), Ipv4Mask("255.255.255.0")));
            ipv4->SetUp(i);
        };
        addIf(a, net0.Get(0), "10.0.0.1");
        addIf(r, net0.Get(1), "10.0.0.2");
        addIf(r, net1.Get(0), "10.0.1.1");
        r->GetObject<Ipv4>()->SetAttribute("IpForward", BooleanValue(true));
        Ipv4StaticRoutingHelper().GetStaticRouting(a->GetObject<Ipv4>())->SetDefaultRoute(
            Ipv4Address("10.0.0.2"), 1);

        IcmpSink sink;
        Ptr<SocketFactory> raw = a->GetObject<Ipv4RawSocketFactory>();
        Ptr<Socket> rx = raw->CreateSocket();
        rx->SetAttribute("Protocol", UintegerValue(1));
        rx->Bind(InetSocketAddress(Ipv4Address::GetAny(), 0));
        rx->SetRecvCallback(MakeCallback(&IcmpSink::Receive, &sink));
        Ptr<Socket> tx = raw->CreateSocket();
        tx->SetAttribute("Protocol", UintegerValue(1));
        tx->Bind(InetSocketAddress(Ipv4Address("10.0.0.1"), 0));

        Simulator::ScheduleWithContext(a->GetId(), Seconds(1), &SendIcmpOfType, tx, type);
        Simulator::Stop(Seconds(5));
        Simulator::Run();
        Simulator::Destroy();

        const IcmpErrorGuardCounters& k = guard.Counters();
        const bool echo = type == 8;
        const bool all = mode == IcmpNoRouteMode::VetoAll;
        const std::string what =
            std::string(IcmpNoRouteModeName(mode)) + " type " + std::to_string(type);
        NS_TEST_ASSERT_MSG_EQ(sink.unreach, (echo && !all && kIcmpNoRoute) ? 1u : 0u,
                              what << ": net unreachable messages A received");
        if (sink.unreach) {
            NS_TEST_ASSERT_MSG_EQ(sink.from, Ipv4Address("10.0.0.2"), "the error is R's");
        }
        // The guard sees the failure on every release; it has an error to stop
        // only where ns-3 builds one.
        NS_TEST_ASSERT_MSG_EQ(k.noRoute, 1u, what << ": one no-route failure");
        NS_TEST_ASSERT_MSG_EQ(k.allowed, echo ? 1u : 0u, what << ": what !3101 sends");
        NS_TEST_ASSERT_MSG_EQ(k.armed[IcmpErrorGuardCounters::ICMP_ERROR], echo ? 0u : 1u,
                              what << ": classified as an ICMP error");
        NS_TEST_ASSERT_MSG_EQ(k.armed[IcmpErrorGuardCounters::VETO_ALL], (echo && all) ? 1u : 0u,
                              what << ": vetoed by the mode alone");
        NS_TEST_ASSERT_MSG_EQ(k.Vetoed(), ((!echo || all) && kIcmpNoRoute) ? 1u : 0u,
                              what << ": errors the guard stopped");
    }
};

namespace {

// A partitioned AODV network, the NS3-001 trigger in miniature: nodes 0 and 1
// share one channel, node 2 is alone on its own, all in 10.1.1.0/24. Node 0
// sends 100 packets/s of UDP to node 1 (delivered) and as many to node 2 (no
// route ever): AODV's request queue fills, and on ns-3.49 each drop raises
// an ICMP error that AODV defers into the same full queue, at one instant.
// A sink on Ipv4L3Protocol's Drop trace stops the simulator once one
// instant has seen 10000 route-error drops (a livelock, as simulated time
// stands still), so the test ends either way.
struct PartitionRun {
    uint32_t delivered = 0;
    bool livelock = false;
    Time end;
    IcmpErrorGuardCounters counters;
};

struct LivelockWatch {
    Time at;
    uint32_t atNow = 0;
    bool fired = false;

    void Drop(const Ipv4Header&, Ptr<const Packet>, Ipv4L3Protocol::DropReason reason,
              Ptr<Ipv4>, uint32_t) {
        if (reason != Ipv4L3Protocol::DROP_ROUTE_ERROR) return;
        if (Simulator::Now() != at) {
            at = Simulator::Now();
            atNow = 0;
        }
        if (++atNow == 10000) {
            fired = true;
            Simulator::Stop();
        }
    }
};

void CountRx(uint32_t* n, Ptr<Socket> s) {
    while (s->Recv()) ++*n;
}

void SendUdp(Ptr<Socket> s, Ipv4Address to, uint32_t left) {
    s->SendTo(Create<Packet>(64), 0, InetSocketAddress(to, 9));
    if (left > 1) Simulator::Schedule(MilliSeconds(10), &SendUdp, s, to, left - 1);
}

PartitionRun RunPartition(bool guarded) {
    NodeContainer nodes;
    nodes.Create(3);
    SimpleNetDeviceHelper link;
    NetDeviceContainer devs = link.Install(NodeContainer(nodes.Get(0), nodes.Get(1)));
    devs.Add(link.Install(nodes.Get(2)));

    AodvHelper aodv;
    IcmpErrorGuardHelper guard{aodv};
    InternetStackHelper internet;
    if (guarded) {
        internet.SetRoutingHelper(guard);
    } else {
        internet.SetRoutingHelper(aodv);
    }
    internet.Install(nodes);
    Ipv4AddressHelper addresses("10.1.1.0", "255.255.255.0");
    Ipv4InterfaceContainer ifs = addresses.Assign(devs);
    for (uint32_t i = 0; i < nodes.GetN(); ++i) {
        nodes.Get(i)->GetObject<aodv::RoutingProtocol>()->AssignStreams(10 * i);
    }

    LivelockWatch watch;
    for (uint32_t i = 0; i < nodes.GetN(); ++i) {
        nodes.Get(i)->GetObject<Ipv4L3Protocol>()->TraceConnectWithoutContext(
            "Drop", MakeCallback(&LivelockWatch::Drop, &watch));
    }
    PartitionRun out;
    Ptr<Socket> rx = Socket::CreateSocket(nodes.Get(1), UdpSocketFactory::GetTypeId());
    rx->Bind(InetSocketAddress(Ipv4Address::GetAny(), 9));
    rx->SetRecvCallback(MakeBoundCallback(&CountRx, &out.delivered));
    Ptr<Socket> tx = Socket::CreateSocket(nodes.Get(0), UdpSocketFactory::GetTypeId());
    tx->Bind();
    for (uint32_t dst : {1u, 2u}) {
        Simulator::ScheduleWithContext(nodes.Get(0)->GetId(), Seconds(1), &SendUdp, tx,
                                       ifs.GetAddress(dst), 900u);
    }
    Simulator::Stop(Seconds(15));
    Simulator::Run();
    out.livelock = watch.fired;
    out.end = Simulator::Now();
    out.counters = guard.Counters();
    Simulator::Destroy();
    return out;
}

}  // namespace

class AodvPartitionGuardTest : public TestCase {
public:
    AodvPartitionGuardTest()
        : TestCase("icmp guard: partitioned AODV livelocks on ns-3.49 unguarded, runs guarded "
                   "(NS3-001)") {}

private:
    void DoRun() override {
        const PartitionRun bare = RunPartition(false);
        const PartitionRun guarded = RunPartition(true);
        const IcmpErrorGuardCounters& k = guarded.counters;
        std::clog << "NS3-001 partition: unguarded "
                  << (bare.livelock ? "livelocked" : "finished") << " at "
                  << bare.end.GetSeconds() << " s, delivered " << bare.delivered
                  << "; guarded finished at " << guarded.end.GetSeconds() << " s, delivered "
                  << guarded.delivered << ", no-route " << k.noRoute << ", vetoed "
                  << k.Vetoed() << " (source-own " << k.vetoed[IcmpErrorGuardCounters::SOURCE_OWN]
                  << "), unmatched " << k.unmatched << '\n';
#if defined(ROUTING_BENCH_NS3_MINOR) && ROUTING_BENCH_NS3_MINOR == 49
        // Strict, as sim-containers' XFAIL: if 3.49 stops livelocking, this
        // test no longer proves the guard.
        NS_TEST_ASSERT_MSG_EQ(bare.livelock, true, "unguarded AODV livelocks on ns-3.49");
#elif defined(ROUTING_BENCH_NS3_MINOR) && ROUTING_BENCH_NS3_MINOR < 49
        NS_TEST_ASSERT_MSG_EQ(bare.livelock, false, "no SendIcmpNoRoute, no livelock");
#endif
        // Later releases only report the unguarded run: a release with the
        // fix stops livelocking (then retire the guard, NS3-001).
        NS_TEST_ASSERT_MSG_EQ(guarded.livelock, false, "guarded AODV does not livelock");
        NS_TEST_ASSERT_MSG_EQ(guarded.end, Seconds(15), "guarded AODV runs to the end");
        NS_TEST_ASSERT_MSG_GT(guarded.delivered, 800u, "the reachable flow is delivered");
        NS_TEST_ASSERT_MSG_GT(k.noRoute, 0u, "the unreachable flow met no-route failures");
        NS_TEST_ASSERT_MSG_EQ(k.allowed, 0u, "!3101 sends none of them");
        if (kIcmpNoRoute) {
            NS_TEST_ASSERT_MSG_EQ(k.Vetoed(), k.noRoute, "each error stopped");
            NS_TEST_ASSERT_MSG_EQ(k.unmatched, 0u, "every veto met its error");
        } else {
            NS_TEST_ASSERT_MSG_EQ(k.Vetoed(), 0u, "no error to stop before ns-3.49");
        }
    }
};

namespace {

// NS3-008: AODV's relay drop, the error that floods. A chain 0 - 1 - 2 on two
// links (10.1.1.0/24, 10.1.2.0/24); node 0 sends 100 packets/s of UDP to node
// 2 from t = 1 s to 6 s, and node 1's link to node 2 goes down at t = 3 s. A
// packet node 1 can no longer forward makes AODV send its RERR to node 0 and
// return no route (RFC 3561 6.11); ns-3.49 then sends node 0 an ICMP net
// unreachable as well, which nsnam/ns-3-dev!3101's rules allow (the source is
// another host) and IcmpNoRouteMode::VetoAll stops.
struct RelayRun {
    uint32_t delivered = 0;
    uint32_t unreach = 0;  // ICMP Destination Unreachable at node 0
    IcmpErrorGuardCounters counters;
};

RelayRun RunRelayDrop(IcmpNoRouteMode mode) {
    NodeContainer nodes;
    nodes.Create(3);
    SimpleNetDeviceHelper link;
    NetDeviceContainer a = link.Install(NodeContainer(nodes.Get(0), nodes.Get(1)));
    NetDeviceContainer b = link.Install(NodeContainer(nodes.Get(1), nodes.Get(2)));
    IcmpErrorGuardHelper guard{AodvHelper(), mode};
    InternetStackHelper internet;
    internet.SetRoutingHelper(guard);
    internet.Install(nodes);
    Ipv4AddressHelper addresses("10.1.1.0", "255.255.255.0");
    addresses.Assign(a);
    addresses.SetBase("10.1.2.0", "255.255.255.0");
    Ipv4InterfaceContainer ifB = addresses.Assign(b);
    for (uint32_t i = 0; i < nodes.GetN(); ++i) {
        nodes.Get(i)->GetObject<aodv::RoutingProtocol>()->AssignStreams(10 * i);
    }

    RelayRun out;
    IcmpSink sink;
    Ptr<Socket> icmp = nodes.Get(0)->GetObject<Ipv4RawSocketFactory>()->CreateSocket();
    icmp->SetAttribute("Protocol", UintegerValue(1));
    icmp->Bind(InetSocketAddress(Ipv4Address::GetAny(), 0));
    icmp->SetRecvCallback(MakeCallback(&IcmpSink::Receive, &sink));
    Ptr<Socket> rx = Socket::CreateSocket(nodes.Get(2), UdpSocketFactory::GetTypeId());
    rx->Bind(InetSocketAddress(Ipv4Address::GetAny(), 9));
    rx->SetRecvCallback(MakeBoundCallback(&CountRx, &out.delivered));
    Ptr<Socket> tx = Socket::CreateSocket(nodes.Get(0), UdpSocketFactory::GetTypeId());
    tx->Bind();
    Simulator::ScheduleWithContext(nodes.Get(0)->GetId(), Seconds(1), &SendUdp, tx,
                                   ifB.GetAddress(1), 500u);
    Ptr<Ipv4> relay = nodes.Get(1)->GetObject<Ipv4>();
    const uint32_t toTwo = relay->GetInterfaceForDevice(b.Get(0));
    Simulator::Schedule(Seconds(3), &Ipv4::SetDown, relay, toTwo);
    Simulator::Stop(Seconds(8));
    Simulator::Run();
    out.unreach = sink.unreach;
    out.counters = guard.Counters();
    Simulator::Destroy();
    return out;
}

}  // namespace

class AodvRelayIcmpVetoTest : public TestCase {
public:
    AodvRelayIcmpVetoTest()
        : TestCase("icmp guard: AODV relay drops send no ICMP error under veto-all (NS3-008)") {}

private:
    void DoRun() override {
        const RelayRun rules = RunRelayDrop(IcmpNoRouteMode::Nsnam3101);
        const RelayRun all = RunRelayDrop(IcmpNoRouteMode::VetoAll);
        std::clog << "NS3-008 relay: nsnam-3101 unreach " << rules.unreach << " allowed "
                  << rules.counters.allowed << " delivered " << rules.delivered
                  << "; veto-all unreach " << all.unreach << " vetoed " << all.counters.Vetoed()
                  << " delivered " << all.delivered << '\n';
        NS_TEST_ASSERT_MSG_GT(rules.delivered, 150u, "the chain delivers before the break");
        NS_TEST_ASSERT_MSG_GT(rules.counters.allowed, 0u, "the relay drops another host's data");
        NS_TEST_ASSERT_MSG_EQ(all.counters.allowed, rules.counters.allowed,
                              "the same relay drops in both modes");
        NS_TEST_ASSERT_MSG_EQ(all.unreach, 0u, "veto-all: the source gets no ICMP error");
        if (kIcmpNoRoute) {
            NS_TEST_ASSERT_MSG_GT(rules.unreach, 0u, "nsnam-3101: the source gets ICMP errors");
            NS_TEST_ASSERT_MSG_EQ(all.counters.Vetoed(), all.counters.noRoute,
                                  "veto-all: every no-route error stopped");
            NS_TEST_ASSERT_MSG_EQ(all.counters.unmatched, 0u, "veto-all: every veto met its error");
        } else {
            // No error to stop: every veto goes unmet (the last may still be
            // armed when the run ends).
            NS_TEST_ASSERT_MSG_EQ(all.counters.Vetoed(), 0u, "nothing to stop before ns-3.49");
            NS_TEST_ASSERT_MSG_EQ(rules.unreach, 0u, "no SendIcmpNoRoute before ns-3.49");
            NS_TEST_ASSERT_MSG_EQ(all.delivered, rules.delivered,
                                  "before ns-3.49 the modes run the same simulation");
        }
    }
};

// NS3-008: the aodv arm names its mode on ##CONFIG## where ns-3 sends a
// no-route error (3.49 on), and only when it is listed; before 3.49 nothing
// is added, so every line is as before.
class AodvIcmpModeConfigTest : public TestCase {
public:
    AodvIcmpModeConfigTest()
        : TestCase("icmp guard: the aodv arm's mode on ##CONFIG## (NS3-008)") {}

private:
    void DoRun() override {
        if (!Registry().Has("aodv")) RegisterStockArms();
        const std::vector<std::vector<std::string>> runs{
            {"--nNodes=8", "--time=4", "--runs=1", "--perf=0", "--protocols=aodv"},
            {"--nNodes=8", "--time=4", "--runs=1", "--perf=0", "--protocols=dsdv"},
        };
        const std::vector<ChildRun> res = RunHarnessInChildren(runs, true);
        const std::string line = "##CONFIG## attr routing-bench::aodv::IcmpNoRoute=veto-all";
        for (std::size_t i = 0; i < res.size(); ++i) {
            NS_TEST_ASSERT_MSG_EQ(res[i].status, 0, "run " << i << ": " << res[i].errors);
        }
        NS_TEST_ASSERT_MSG_EQ(MarkerLines(res[0].output, line), kIcmpNoRoute ? line + "\n" : "",
                              "aodv listed: the mode where ns-3 sends the error");
        NS_TEST_ASSERT_MSG_EQ(MarkerLines(res[1].output, "##CONFIG## attr routing-bench::aodv"),
                              "", "aodv not listed: no line");
    }
};

// AntHocNet#1222: an ad-hoc MAC that takes one stream more than the stock
// one, as ns-3.49's AdhocWifiMac took two more than 3.48's (IBSS beacons).
class ExtraStreamAdhocMac : public AdhocWifiMac {
public:
    static TypeId GetTypeId() {
        static TypeId tid = TypeId("ns3::bench::ExtraStreamAdhocMac")
                                .SetParent<AdhocWifiMac>()
                                .SetGroupName("RoutingBench")
                                .AddConstructor<ExtraStreamAdhocMac>();
        return tid;
    }
    int64_t AssignStreams(int64_t stream) override {
        m_extra->SetStream(stream);
        return 1 + AdhocWifiMac::AssignStreams(stream + 1);
    }
    Ptr<UniformRandomVariable> m_extra = CreateObject<UniformRandomVariable>();
};
NS_OBJECT_ENSURE_REGISTERED(ExtraStreamAdhocMac);

// The devices' streams: the stock ad-hoc PHY and Txop keep the running
// counter's reserved range, a MAC's own streams go to the device sub-block,
// and a device set that needs another count goes there whole (#1222).
class DeviceStreamLayoutTest : public TestCase {
public:
    DeviceStreamLayoutTest()
        : TestCase("device streams: the reserved range, the MAC's own, the fallback "
                   "(AntHocNet#1222)") {}

private:
    static constexpr uint32_t kNodes = 8;
    static constexpr int64_t kStream = 1000;  // the running counter at the devices
    static constexpr int64_t kSpill = 5000;   // the device sub-block

    struct Layout {
        int64_t spilled = 0;      // streams the devices took from kSpill
        int64_t helperCount = 0;  // what WifiHelper::AssignStreams counts for them
        int64_t extraStream = -1;
    };

    static Layout Assign(const std::string& macType, bool qos) {
        NodeContainer nodes;
        nodes.Create(kNodes);
        WifiHelper wifi;
        wifi.SetStandard(WIFI_STANDARD_80211b);
        ApplyRateManager(wifi, "constant2", "80211b");
        YansWifiChannelHelper channel = YansWifiChannelHelper::Default();
        YansWifiPhyHelper phy;
        phy.SetChannel(channel.Create());
        WifiMacHelper mac;
        mac.SetType(macType, "QosSupported", BooleanValue(qos));
        NetDeviceContainer devices = wifi.Install(phy, mac, nodes);
        Layout l;
        l.spilled = AssignWifiDeviceStreams(devices, kStream, kSpill);
        Ptr<WifiNetDevice> d0 = DynamicCast<WifiNetDevice>(devices.Get(0));
        if (auto extra = DynamicCast<ExtraStreamAdhocMac>(d0->GetMac())) {
            l.extraStream = extra->m_extra->GetStream();
        }
        // Counted last: WifiHelper::AssignStreams re-pins the devices.
        l.helperCount = WifiHelper().AssignStreams(devices, kStream);
        Simulator::Destroy();
        return l;
    }

    void DoRun() override {
        const int64_t n = kNodes;
        const Layout stock = Assign("ns3::AdhocWifiMac", false);
        const Layout extra = Assign("ns3::bench::ExtraStreamAdhocMac", false);
        // The QoS MAC's four Txops need another count than the reserved one,
        // as a future release's devices might.
        const Layout qos = Assign("ns3::AdhocWifiMac", true);
        // Stock: the PHY and Txop stay on the reserved range; only the MAC's
        // own streams (none before ns-3.49, two per device on 3.49) spill.
        NS_TEST_ASSERT_MSG_EQ(stock.spilled + kAdhocDeviceStreams * n, stock.helperCount,
                              "stock ad-hoc devices: reserved range + the MAC's own");
        NS_TEST_ASSERT_MSG_EQ(extra.spilled, stock.spilled + n,
                              "the extra MAC stream comes from the device sub-block");
        NS_TEST_ASSERT_MSG_EQ(extra.extraStream, kSpill, "device 0's extra stream");
        NS_TEST_ASSERT_MSG_GT(qos.helperCount, stock.helperCount, "the QoS MAC takes more");
        NS_TEST_ASSERT_MSG_EQ(qos.spilled, qos.helperCount,
                              "another count: every device stream from the sub-block");
    }
};

// The harness's placement and movement do not follow the devices' stream
// count (#1222: ns-3.49's ad-hoc MAC took two more streams per device than
// 3.48's, and the same seed drew another field). The dummy consumer is the
// QoS ad-hoc MAC (four Txops instead of one), set through the command line;
// the node movement --dumpTrace writes must be the same with and without it.
class PlacementStreamTest : public TestCase {
public:
    PlacementStreamTest()
        : TestCase("placement: the field does not follow the device stream count "
                   "(AntHocNet#1222)") {}

private:
    void DoRun() override {
        if (!Registry().Has("aodv")) RegisterStockArms();
        const std::string stem = "/tmp/routing-bench-placement-" + std::to_string(getpid());
        const std::string stock = stem + "-stock.tcl";
        const std::string more = stem + "-qos.tcl";
        const std::vector<std::string> base{"--nNodes=10", "--time=20", "--runs=1",
                                            "--firstRun=2", "--perf=0", "--protocols=aodv"};
        std::vector<std::vector<std::string>> runs{base, base};
        runs[0].push_back("--dumpTrace=" + stock);
        runs[1].push_back("--dumpTrace=" + more);
        runs[1].push_back("--ns3::WifiMac::QosSupported=true");
        const std::vector<ChildRun> res = RunHarnessInChildren(runs);
        auto slurp = [](const std::string& path) {
            std::ifstream in(path);
            std::stringstream text;
            text << in.rdbuf();
            std::remove(path.c_str());
            return text.str();
        };
        const std::string a = slurp(stock);
        const std::string b = slurp(more);
        for (std::size_t i = 0; i < res.size(); ++i) {
            NS_TEST_ASSERT_MSG_EQ(res[i].status, 0, "run " << i << " exits cleanly");
        }
        NS_TEST_ASSERT_MSG_NE(a.find("$node_(9) set X_"), std::string::npos,
                              "the trace places every node");
        NS_TEST_ASSERT_MSG_EQ(a == b, true,
                              "the device stream count moved the placement or the movement");
    }
};

namespace {

void Record(std::vector<uint32_t>* order, uint32_t k) {
    order->push_back(k);
}

// 300 events at each of three instants, scheduled in a scrambled order; what
// ran, in which order, and what the watch saw.
struct SameInstantRun {
    std::vector<uint32_t> order;
    LivelockReport report;
};

SameInstantRun RunSameInstant(uint64_t limit) {
    SameInstantRun out;
    for (uint32_t k = 0; k < 900; ++k) {
        const uint32_t at = (k * 7) % 3;
        Simulator::Schedule(Seconds(1 + at), &Record, &out.order, k);
    }
    WatchForLivelock(limit);
    Simulator::Run();
    out.report = LivelockStatus();
    Simulator::Destroy();
    return out;
}

}  // namespace

// NS3-001 showed in CI only as job timeouts. The livelock watch fails a run
// once --livelockEvents events have run at one simulated instant: in the
// simulator alone; through the harness, isolated and not, with the message CI
// logs show; and a run it does not stop prints the same bytes as without it.
class LivelockWatchTest : public TestCase {
public:
    LivelockWatchTest()
        : TestCase("livelock watch: a zero-time storm fails fast; other runs are unchanged "
                   "(NS3-001)") {}

private:
    void DoRun() override {
        // The simulator alone: the watch stops the storm at its limit, at the
        // instant it began.
        Simulator::Schedule(Seconds(1), &ZeroTimeStorm);
        WatchForLivelock(5000);
        Simulator::Run();
        const LivelockReport storm = LivelockStatus();
        NS_TEST_ASSERT_MSG_EQ(storm.fired, true, "the storm is stopped");
        NS_TEST_ASSERT_MSG_EQ(storm.at, Seconds(1), "at the instant time stood still");
        NS_TEST_ASSERT_MSG_EQ(storm.events, 5000u, "after exactly --livelockEvents events");
        NS_TEST_ASSERT_MSG_EQ(Simulator::Now(), Seconds(1), "and no later");
        Simulator::Destroy();

        // Below the limit: same events, same order, nothing stopped.
        const SameInstantRun off = RunSameInstant(0);
        const SameInstantRun on = RunSameInstant(300 + 1);
        NS_TEST_ASSERT_MSG_EQ(off.order.size(), 900u, "every event ran without the watch");
        NS_TEST_ASSERT_MSG_EQ(on.order == off.order, true, "the watch keeps the event order");
        NS_TEST_ASSERT_MSG_EQ(on.report.fired, false, "300 events at one instant pass 301");
        NS_TEST_ASSERT_MSG_EQ(on.report.maxAtTs, 300u, "the watch counted each instant");
        NS_TEST_ASSERT_MSG_EQ(RunSameInstant(300).report.fired, true, "and stop at 300");

        // Through the harness.
        if (!Registry().Has("aodv")) RegisterStockArms();
        if (!Registry().Has("zero-time-storm")) {
            RegisterArm("zero-time-storm", "test: a zero-time event storm from t = 2 s",
                        &MakeZeroTimeStormArm);
        }
        const std::vector<std::string> small{"--nNodes=8", "--time=8", "--runs=2", "--perf=0"};
        auto with = [&small](std::vector<std::string> extra) {
            std::vector<std::string> a = small;
            a.insert(a.end(), extra.begin(), extra.end());
            return a;
        };
        const std::vector<std::vector<std::string>> runs{
            // 0: isolated (the default): the worker fails, the parent names the arm.
            with({"--protocols=aodv,zero-time-storm", "--livelockEvents=100000"}),
            // 1: in one process, at the default limit.
            with({"--protocols=zero-time-storm", "--isolateArms=0"}),
            // 2, 3: the stock arms with the watch at its default and off.
            with({"--scenario=paper", "--protocols=aodv,olsr,dsdv"}),
            with({"--scenario=paper", "--protocols=aodv,olsr,dsdv", "--livelockEvents=0"}),
        };
        const auto t0 = std::chrono::steady_clock::now();
        const std::vector<ChildRun> res = RunHarnessInChildren(runs, true);
        const double wallS =
            std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count();
        std::clog << "livelock watch: four harness runs in " << wallS << " s\n"
                  << res[0].errors << res[1].errors;

        const std::string line =
            "routing-bench: livelock: arm 'zero-time-storm' seed 1: simulated time stuck at "
            "2.000000000 s for ";
        NS_TEST_ASSERT_MSG_NE(res[0].status, 0, "isolated: the run fails");
        NS_TEST_ASSERT_MSG_NE(res[0].errors.find(line + "100000 events (--livelockEvents=100000)"),
                              std::string::npos, "isolated: the worker's line");
        NS_TEST_ASSERT_MSG_NE(res[0].errors.find("docs/ns3-bugs.md"), std::string::npos,
                              "isolated: the pointer to the bug register");
        NS_TEST_ASSERT_MSG_NE(
            res[0].errors.find("arm 'zero-time-storm' failed in its own process (exit " +
                               std::to_string(kLivelockExit)),
            std::string::npos, "isolated: the parent names the arm");
        NS_TEST_ASSERT_MSG_NE(res[0].output.find("##RUN## 1 aodv"), std::string::npos,
                              "isolated: the arm before it printed its rows");
        NS_TEST_ASSERT_MSG_EQ(WIFEXITED(res[1].status) &&
                                  WEXITSTATUS(res[1].status) == kLivelockExit,
                              true, "one process: exit " << kLivelockExit);
        NS_TEST_ASSERT_MSG_NE(
            res[1].errors.find(line + std::to_string(kDefaultLivelockEvents) + " events"),
            std::string::npos, "one process: the line, at the default limit");
        NS_TEST_ASSERT_MSG_EQ(res[1].output.find("##RUN## "), std::string::npos,
                              "one process: no row for the stopped run");

        NS_TEST_ASSERT_MSG_EQ(res[2].status, 0, "stock arms, watch on: clean exit");
        NS_TEST_ASSERT_MSG_EQ(res[3].status, 0, "stock arms, watch off: clean exit");
        NS_TEST_ASSERT_MSG_NE(res[2].output.find("##RUN## 2 dsdv"), std::string::npos,
                              "stock arms printed their rows");
        NS_TEST_ASSERT_MSG_EQ(res[2].output, res[3].output,
                              "a run the watch does not stop is byte-identical");
    }
};

namespace {

void WriteFile(const std::string& path, const std::string& text) {
    std::ofstream out(path, std::ios::binary);
    out << text;
}

// Flow 0's cumulative deliveries at each --seriesEvery sample of one arm.
std::map<long, uint64_t> SeriesRx(const std::string& output, const std::string& arm) {
    std::map<long, uint64_t> rx;
    std::istringstream in(output);
    std::string line;
    const std::string head = "# series " + arm + " ";
    while (std::getline(in, line)) {
        if (line.rfind(head, 0) != 0) continue;
        const std::size_t t = line.find(" t=");
        const std::size_t r = line.find(" rx=");
        if (t == std::string::npos || r == std::string::npos) continue;
        rx[std::lround(std::stod(line.substr(t + 3)))] = std::stoull(line.substr(r + 4));
    }
    return rx;
}

}  // namespace

// ns3-tools#128: --failures. A five-node chain 0-1-2-3-4 (100 m apart, a
// 150 m disk) carries one flow 0 -> 4. The relay 2 shuts down (or crashes)
// at 20 s and starts at 35 s, or the link 1-2 goes down and up at the same
// times: delivery stops while the chain is cut and recovers after, for aodv,
// olsr and dsdv. The same seed and schedule give the same bytes, in one process
// and isolated; an empty schedule changes nothing but its two ##CONFIG##
// keys; and a bad file is refused with its line.
//
// NS3-005 (swarm-routing/sim-tools#374): on an ns-3 whose AODV adds Now() to
// a route lifetime unchecked, a node start sets AODV's interface up after
// t=0 and overflows int64: a sanitized build aborts, any other runs on through
// undefined behaviour. There aodv is left out of the node shutdown and crash
// cases (its link case stays), and the test says so; on a tree with the NS3-005
// patch (ns3.yml's patched-sanitized job) every case runs for all three arms.
class FailuresTest : public TestCase {
public:
    FailuresTest()
        : TestCase("failures: scripted node and link failures stop and restore delivery "
                   "(ns3-tools#128)") {}

private:
    void DoRun() override {
        NS_TEST_ASSERT_MSG_EQ(Sha256Hex(""),
                              "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
                              "sha256 of nothing");
        NS_TEST_ASSERT_MSG_EQ(Sha256Hex("abc"),
                              "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
                              "sha256 of 'abc' (FIPS 180-4)");
        NS_TEST_ASSERT_MSG_EQ(
            Sha256Hex(std::string(1000, 'a')),
            "41edece42d63e8d9bf515a9ba6932e1c20cbc9f5a5d134645adb5db1b9737ea3",
            "sha256 over several blocks");

        if (!Registry().Has("aodv")) RegisterStockArms();
        const std::string stem = "/tmp/routing-bench-failures-" + std::to_string(getpid());
        const std::string trace = stem + "-chain.tcl";
        const std::string flows = stem + "-flows.txt";
        std::ostringstream chain;
        for (int i = 0; i < 5; ++i) {
            chain << "$node_(" << i << ") set X_ " << 100 * i << ".0\n"
                  << "$node_(" << i << ") set Y_ 0.0\n"
                  << "$node_(" << i << ") set Z_ 0.0\n";
        }
        WriteFile(trace, chain.str());
        WriteFile(flows, "0 4 1 59 2048\n");
        const std::string shutdown = stem + "-shutdown.txt";
        const std::string crash = stem + "-crash.txt";
        const std::string link = stem + "-link.txt";
        const std::string empty = stem + "-empty.txt";
        WriteFile(shutdown, "# the relay\n20 2 shutdown\n35 2 start\n");
        WriteFile(crash, "35 2 start   # file order does not matter\n20 2 crash\n");
        WriteFile(link, "20 2-1 down\n35 1-2 up\n");
        const std::string emptyText = "# no failures\n\n";
        WriteFile(empty, emptyText);
        // The refusals: what each file holds, and what its message must say.
        const std::vector<std::pair<std::string, std::string>> bad{
            {"10 2 shutdown\n10 2\n", ":2: expected '<time> <node>"},
            {"10 2 reboot\n", ":1: node op 'reboot' must be start, shutdown or crash"},
            {"# up\n10 2 start\n", ":2: start of node 2 at 10 s, which is already up"},
            {"10 1-1 down\n", ":1: link '1-1' must be two distinct node ids in [0, 5)"},
            {"10 5 crash\n", ":1: node '5' must be a node id in [0, 5)"},
            {"60 2 crash\n", ":1: time '60' must be a number of seconds in [0, --time=60)"},
            {"10 1-2 down\n20 2-1 down\n", ":2: down of link 1-2 at 20 s, which is already down"},
            {"", ":10001: more than 10000 events, the cap"},
        };
        std::vector<std::string> badPaths;
        for (std::size_t k = 0; k < bad.size(); ++k) {
            badPaths.push_back(stem + "-bad" + std::to_string(k) + ".txt");
            std::string text = bad[k].first;
            if (text.empty()) {
                for (std::size_t i = 0; i <= kMaxFailureEvents; ++i) text += "1 0-1 down\n";
            }
            WriteFile(badPaths.back(), text);
        }

        const std::vector<std::string> chainArgs{
            "--mobility=trace", "--traceFile=" + trace, "--flowsFile=" + flows, "--range=150",
            "--time=60",        "--runs=1",             "--perf=0",             "--diag",
            "--seriesEvery=5"};
        // The arms of the node restart cases: aodv only where NS3-005 is fixed.
        const std::vector<std::string> nodeArms =
            kNs3005 ? std::vector<std::string>{"olsr", "dsdv"}
                    : std::vector<std::string>{"aodv", "olsr", "dsdv"};
        std::string nodeList;
        for (const std::string& arm : nodeArms) nodeList += (nodeList.empty() ? "" : ",") + arm;
        if (kNs3005) {
            std::clog << "failures: NS3-005 (swarm-routing/sim-tools#374) is in this ns-3: "
                         "aodv's node shutdown and crash cases are not run (a restart "
                         "overflows its route lifetime); its link case is\n";
        }
        const std::string allArms = "aodv,olsr,dsdv";
        auto on = [&chainArgs](const std::string& file, const std::string& arms,
                               std::vector<std::string> extra = {}) {
            std::vector<std::string> a = chainArgs;
            a.push_back("--protocols=" + arms);
            if (!file.empty()) a.push_back("--failures=" + file);
            a.insert(a.end(), extra.begin(), extra.end());
            return a;
        };
        const std::vector<std::string> small{"--nNodes=8",  "--time=8", "--runs=2", "--perf=0",
                                             "--protocols=aodv,olsr,dsdv"};
        std::vector<std::string> smallEmpty = small;
        smallEmpty.push_back("--failures=" + empty);
        std::vector<std::vector<std::string>> runs{
            on("", allArms),                             // 0: no failures
            on(shutdown, nodeList),                      // 1
            on(crash, nodeList),                         // 2
            on(link, allArms),                           // 3
            on(shutdown, nodeList),                      // 4: 1 again
            on(shutdown, nodeList, {"--isolateArms=0"}), // 5: 1 in one process
            small,                             // 6: no file
            smallEmpty,                        // 7: an empty file
        };
        for (const std::string& p : badPaths) runs.push_back(on(p, allArms));  // 8..
        const auto t0 = std::chrono::steady_clock::now();
        const std::vector<ChildRun> res = RunHarnessInChildren(runs, true);
        const double wallS =
            std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count();
        std::clog << "failures: " << runs.size() << " harness runs in " << wallS << " s\n";
        for (const std::string& p :
             {trace, flows, shutdown, crash, link, empty}) {
            std::remove(p.c_str());
        }
        for (const std::string& p : badPaths) std::remove(p.c_str());

        for (std::size_t i = 0; i < 8; ++i) {
            NS_TEST_ASSERT_MSG_EQ(res[i].status, 0,
                                  "run " << i << " exits cleanly; stderr:\n" << res[i].errors);
        }
        const std::vector<std::pair<std::size_t, std::string>> cut{
            {1, "relay shutdown"}, {2, "relay crash"}, {3, "link 1-2 down"}};
        // Samples every 5 s up to 55 s: 10..20 before the failure, 25..35
        // while the chain is cut (after what was in flight at 20 s), 45..55
        // ten seconds after it heals.
        for (const std::string arm : {"aodv", "olsr", "dsdv"}) {
            const std::map<long, uint64_t> base = SeriesRx(res[0].output, arm);
            NS_TEST_ASSERT_MSG_EQ(base.count(55), 1u, arm << ": a sample at 55 s");
            NS_TEST_ASSERT_MSG_GT(base.at(35) - base.at(25), 0u, arm << ": the chain delivers");
            const bool nodeCases =
                std::find(nodeArms.begin(), nodeArms.end(), arm) != nodeArms.end();
            for (const auto& [run, what] : cut) {
                if (run != 3 && !nodeCases) continue;  // NS3-005: aodv's link case only
                const std::map<long, uint64_t> rx = SeriesRx(res[run].output, arm);
                NS_TEST_ASSERT_MSG_EQ(rx.count(55), 1u, arm << ", " << what << ": samples");
                NS_TEST_ASSERT_MSG_GT(rx.at(20) - rx.at(10), 0u,
                                      arm << ", " << what << ": delivers before the failure");
                NS_TEST_ASSERT_MSG_EQ(rx.at(35) - rx.at(25), 0u,
                                      arm << ", " << what << ": no delivery while cut");
                NS_TEST_ASSERT_MSG_GT(rx.at(55) - rx.at(45), 0u,
                                      arm << ", " << what << ": delivery recovers");
                NS_TEST_ASSERT_MSG_LT(rx.at(55), base.at(55),
                                      arm << ", " << what << ": the failure cost packets");
            }
        }
        // Same seed, same schedule: the same bytes; and in one process the
        // same rows.
        NS_TEST_ASSERT_MSG_EQ(res[1].output, res[4].output, "the same schedule twice");
        for (const std::string& arm : nodeArms) {
            NS_TEST_ASSERT_MSG_EQ(ArmRows(res[5].output, arm), ArmRows(res[1].output, arm),
                                  arm << ": the same rows with --isolateArms=0");
        }
        // The schedule names itself on ##CONFIG##, and an empty one changes
        // nothing else.
        const std::string keys = " failures=" + empty + " failuresSha256=" + Sha256Hex(emptyText);
        const std::string& without = res[6].output;
        const std::string& with = res[7].output;
        const std::size_t eol = without.find('\n');
        NS_TEST_ASSERT_MSG_EQ(without.rfind("##CONFIG## ", 0), 0u, "##CONFIG## comes first");
        NS_TEST_ASSERT_MSG_EQ(without.find(" failures="), std::string::npos,
                              "no failures keys without --failures");
        NS_TEST_ASSERT_MSG_EQ(with, without.substr(0, eol) + keys + without.substr(eol),
                              "an empty schedule adds its two keys and changes no other byte");
        NS_TEST_ASSERT_MSG_NE(res[1].output.find(" failures=" + shutdown + " failuresSha256="),
                              std::string::npos, "the schedule is named on ##CONFIG##");
        for (std::size_t k = 0; k < bad.size(); ++k) {
            const ChildRun& r = res[8 + k];
            NS_TEST_ASSERT_MSG_NE(r.status, 0, "bad file " << k << " is refused");
            NS_TEST_ASSERT_MSG_NE(r.errors.find(badPaths[k] + bad[k].second), std::string::npos,
                                  "bad file " << k << ": the message; stderr:\n" << r.errors);
            NS_TEST_ASSERT_MSG_EQ(r.output.find("##RUN## "), std::string::npos,
                                  "bad file " << k << ": nothing ran");
        }
    }
};

namespace {

// An arm's ##RUN## pdr on seed 1 (-1 when the row is missing).
double RunPdr(const std::string& output, const std::string& arm) {
    std::istringstream in(MarkerLines(output, "##RUN## 1 " + arm + " "));
    std::string m, seed, name;
    double pdr = -1.0;
    in >> m >> seed >> name >> pdr;
    return pdr;
}

// One key of an arm's seed-1 line `marker` (`key=value` fields), or -1.
long long MarkerKey(const std::string& output, const std::string& marker, const std::string& arm,
                    const std::string& key) {
    const std::string line = MarkerLines(output, marker + " 1 " + arm + " ");
    const std::size_t at = line.find(" " + key + "=");
    if (at == std::string::npos) return -1;
    return std::stoll(line.substr(at + key.size() + 2));
}

}  // namespace

// sim-tools#127: --blackhole and --grayhole, on the five-node chain of the
// failures case (one flow 0 -> 4, every packet relayed by node 2). A
// blackhole at the relay stops delivery for every stock arm, hwmp's layer-2
// relaying included, and books every lost packet under `attack`; a grayhole
// at p = 0.5 lowers delivery without stopping it; a blackhole at the flow's
// own endpoints is asked to forward nothing and changes no result. The same
// seed and attackers give the same bytes, in one process and isolated; an
// empty attacker set prints the bytes of no attacker at all; and a bad set is
// refused before anything runs. NST-004: on an arm that receives
// promiscuously, the frames an attacker overhears are not its to forward.
class AttackersTest : public TestCase {
public:
    AttackersTest()
        : TestCase("attackers: blackhole and grayhole relays drop the data they are asked to "
                   "forward, for every arm (sim-tools#127)") {}

private:
    void DoRun() override {
        if (!Registry().Has("aodv")) RegisterStockArms();
        if (!Registry().Has("overhear")) {
            RegisterArm("overhear", "test: own-header, every node listening promiscuously",
                        &MakeOverhearArm);
        }
        const std::string stem = "/tmp/routing-bench-attackers-" + std::to_string(getpid());
        const std::string trace = stem + "-chain.tcl";
        const std::string flows = stem + "-flows.txt";
        std::ostringstream chain;
        for (int i = 0; i < 5; ++i) {
            chain << "$node_(" << i << ") set X_ " << 100 * i << ".0\n"
                  << "$node_(" << i << ") set Y_ 0.0\n"
                  << "$node_(" << i << ") set Z_ 0.0\n";
        }
        WriteFile(trace, chain.str());
        WriteFile(flows, "0 4 1 59 2048\n");
        const std::vector<std::string> chainArgs{"--mobility=trace", "--traceFile=" + trace,
                                                 "--flowsFile=" + flows, "--range=150",
                                                 "--time=60", "--runs=1", "--perf=0"};
        auto on = [&chainArgs](const std::string& arms, std::vector<std::string> extra) {
            std::vector<std::string> a = chainArgs;
            a.push_back("--protocols=" + arms);
            a.insert(a.end(), extra.begin(), extra.end());
            return a;
        };
        const std::string ipArms = "aodv,olsr,dsdv";
        const std::vector<std::string> mesh{"--standard=80211a", "--rateManager=constant6"};
        std::vector<std::string> meshBlack = mesh;
        meshBlack.push_back("--blackhole=2");
        const std::vector<std::string> small{"--nNodes=8", "--time=8", "--runs=2", "--perf=0",
                                             "--protocols=aodv,olsr,dsdv"};
        std::vector<std::string> smallEmpty = small;
        smallEmpty.push_back("--blackhole=");
        smallEmpty.push_back("--grayhole=");
        // The refusals: the flags, and what the message must say.
        const std::vector<std::pair<std::string, std::string>> bad{
            {"--blackhole=5", "--blackhole='5': '5' must be a node id in [0, 5)"},
            {"--blackhole=1,x", "--blackhole='1,x': 'x' must be a node id in [0, 5)"},
            {"--blackhole=1,1", "--blackhole: node 1 is named twice"},
            {"--grayhole=2", "--grayhole='2': expected '<ids>,<dropProb>'"},
            {"--grayhole=2,1.5", "drop probability '1.5' must be a number in [0, 1]"},
            {"--grayhole=2, 0.5", "drop probability ' 0.5' must be a number in [0, 1]"},
            {"--blackhole=+2", "--blackhole='+2': '+2' must be a node id in [0, 5)"},
        };
        std::vector<std::vector<std::string>> runs{
            on(ipArms, {}),                                         // 0: no attacker
            on(ipArms, {"--blackhole=2"}),                          // 1
            on(ipArms, {"--grayhole=2,0.5"}),                       // 2
            on(ipArms, {"--grayhole=2,0.5"}),                       // 3: 2 again
            on(ipArms, {"--grayhole=2,0.5", "--isolateArms=0"}),    // 4: 2 in one process
            on("hwmp", mesh),                                       // 5: hwmp, no attacker
            on("hwmp", meshBlack),                                  // 6
            on(ipArms, {"--blackhole=0,4"}),                        // 7: the endpoints
            small,                                                  // 8: no flag
            smallEmpty,                                             // 9: empty sets
            on(ipArms, {"--blackhole=2", "--grayhole=2,0.5"}),      // 10: refused
        };
        for (const auto& [flag, msg] : bad) runs.push_back(on(ipArms, {flag}));  // 11..
        const std::size_t heard = runs.size();  // NST-004
        runs.push_back(on("overhear", {}));
        runs.push_back(on("overhear", {"--blackhole=2"}));
        runs.push_back(on("overhear", {"--grayhole=2,0.5"}));
        runs.push_back(on("overhear", {"--blackhole=0,4"}));
        const auto t0 = std::chrono::steady_clock::now();
        const std::vector<ChildRun> res = RunHarnessInChildren(runs, true);
        const double wallS =
            std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count();
        std::clog << "attackers: " << runs.size() << " harness runs in " << wallS << " s\n";
        std::remove(trace.c_str());
        std::remove(flows.c_str());

        for (std::size_t i = 0; i < 10; ++i) {
            NS_TEST_ASSERT_MSG_EQ(res[i].status, 0,
                                  "run " << i << " exits cleanly; stderr:\n" << res[i].errors);
        }
        auto checkArm = [this, &res](const std::string& arm, std::size_t base, std::size_t black,
                               std::size_t gray) {
            const double basePdr = RunPdr(res[base].output, arm);
            NS_TEST_ASSERT_MSG_GT(basePdr, 50.0, arm << ": the chain delivers");
            NS_TEST_ASSERT_MSG_EQ(MarkerLines(res[base].output, "##DIAG## "), "",
                                  arm << ": no ##DIAG## without an attacker");
            // The blackhole: nothing arrives, every relayed packet is dropped
            // and booked, and the books close.
            NS_TEST_ASSERT_MSG_EQ(RunPdr(res[black].output, arm), 0.0,
                                  arm << ": a blackhole relay stops delivery");
            NS_TEST_ASSERT_MSG_NE(
                MarkerLines(res[black].output, "##DIAG## 1 " + arm + " attack relayed="), "",
                arm << ": a '##DIAG## <seed> <arm> attack' line");
            const long long relayed = MarkerKey(res[black].output, "##DIAG##", arm, "relayed");
            NS_TEST_ASSERT_MSG_GT(relayed, 0, arm << ": the blackhole was asked to forward");
            NS_TEST_ASSERT_MSG_EQ(MarkerKey(res[black].output, "##DIAG##", arm, "dropped"),
                                  relayed, arm << ": a blackhole drops all it is asked to forward");
            NS_TEST_ASSERT_MSG_EQ(MarkerKey(res[black].output, "##DROPID##", arm, "attackDrops"),
                                  relayed, arm << ": ##DROPID## books the drops");
            const std::string drops = MarkerLines(res[black].output, "# drops " + arm + " ");
            NS_TEST_ASSERT_MSG_NE(drops.find(" sum=100.00 "), std::string::npos,
                                  arm << ": the drop identity closes: " << drops);
            NS_TEST_ASSERT_MSG_NE(drops.find("] attack="), std::string::npos,
                                  arm << ": `attack` is appended to '# drops': " << drops);
            if (gray == 0) return;
            const double grayPdr = RunPdr(res[gray].output, arm);
            NS_TEST_ASSERT_MSG_GT(grayPdr, 0.0, arm << ": a grayhole lets some through");
            NS_TEST_ASSERT_MSG_LT(grayPdr, basePdr, arm << ": a grayhole costs packets");
            const long long gDropped = MarkerKey(res[gray].output, "##DIAG##", arm, "dropped");
            NS_TEST_ASSERT_MSG_GT(gDropped, 0, arm << ": the grayhole drops");
            NS_TEST_ASSERT_MSG_LT(gDropped,
                                  MarkerKey(res[gray].output, "##DIAG##", arm, "relayed"),
                                  arm << ": the grayhole forwards some");
        };
        for (const std::string arm : {"aodv", "olsr", "dsdv"}) {
            checkArm(arm, 0, 1, 2);
            // The attacker's own flows are not attacked: at the endpoints it
            // relays nothing and every result row is unchanged.
            NS_TEST_ASSERT_MSG_EQ(MarkerKey(res[7].output, "##DIAG##", arm, "relayed"), 0,
                                  arm << ": a blackhole at the endpoints relays nothing");
            NS_TEST_ASSERT_MSG_EQ(ArmRows(res[7].output, arm), ArmRows(res[0].output, arm),
                                  arm << ": its own flows are not attacked");
            NS_TEST_ASSERT_MSG_EQ(ArmRows(res[4].output, arm) +
                                      MarkerLines(res[4].output, "##DIAG## 1 " + arm + " "),
                                  ArmRows(res[2].output, arm) +
                                      MarkerLines(res[2].output, "##DIAG## 1 " + arm + " "),
                                  arm << ": the same rows with --isolateArms=0");
        }
        checkArm("hwmp", 5, 6, 0);  // 802.11s relays below IP
        // NST-004: node 0 sends the flow and hears node 1 relay it. As a
        // blackhole it is asked to forward nothing, still hears all of it, and
        // changes no line but the attack's own.
        for (std::size_t i = heard; i < heard + 4; ++i) {
            NS_TEST_ASSERT_MSG_EQ(res[i].status, 0,
                                  "run " << i << " exits cleanly; stderr:\n" << res[i].errors);
        }
        checkArm("overhear", heard, heard + 1, heard + 2);
        const std::string hears = MarkerLines(res[heard].output, "# overhear 1 node=");
        NS_TEST_ASSERT_MSG_NE(hears, "", "the arm reports what it overheard");
        NS_TEST_ASSERT_MSG_EQ(hears.find("node=0 frames=0\n"), std::string::npos,
                              "node 0 overhears the relay: " << hears);
        NS_TEST_ASSERT_MSG_EQ(MarkerKey(res[heard + 3].output, "##DIAG##", "overhear", "relayed"),
                              0, "an overheard frame is not one to forward");
        NS_TEST_ASSERT_MSG_EQ(MarkerLines(res[heard + 3].output, "# overhear 1 node="), hears,
                              "an attacker still overhears");
        NS_TEST_ASSERT_MSG_EQ(ArmRows(res[heard + 3].output, "overhear"),
                              ArmRows(res[heard].output, "overhear"),
                              "a blackhole that only overhears changes no result");
        NS_TEST_ASSERT_MSG_EQ(res[2].output, res[3].output, "the same attackers twice");
        NS_TEST_ASSERT_MSG_NE(res[1].output.find(" isolateArms=1 blackhole=2\n"),
                              std::string::npos, "the blackholes are named on ##CONFIG##");
        NS_TEST_ASSERT_MSG_NE(res[2].output.find(" isolateArms=1 grayhole=2 grayholeDrop=0.5\n"),
                              std::string::npos, "the grayholes are named on ##CONFIG##");
        NS_TEST_ASSERT_MSG_EQ(res[9].output, res[8].output,
                              "an empty attacker set changes no byte");
        NS_TEST_ASSERT_MSG_EQ(res[8].output.find("##DIAG##"), std::string::npos,
                              "no ##DIAG## without an attacker");
        NS_TEST_ASSERT_MSG_EQ(res[8].output.find("attack"), std::string::npos,
                              "no attack key anywhere without an attacker");
        std::vector<std::pair<std::string, std::string>> refused{
            {"--blackhole=2 --grayhole=2,0.5", "node 2 is both a --blackhole and a --grayhole"}};
        refused.insert(refused.end(), bad.begin(), bad.end());
        for (std::size_t k = 0; k < refused.size(); ++k) {
            const ChildRun& r = res[10 + k];
            NS_TEST_ASSERT_MSG_NE(r.status, 0, refused[k].first << " is refused");
            NS_TEST_ASSERT_MSG_NE(r.errors.find(refused[k].second), std::string::npos,
                                  refused[k].first << ": the message; stderr:\n" << r.errors);
            NS_TEST_ASSERT_MSG_EQ(r.output.find("##RUN## "), std::string::npos,
                                  refused[k].first << ": nothing ran");
        }
    }
};

namespace {

// The value of `key` on an arm's line `marker` for `seed` (`key=value`
// fields), or "" when the line or the key is missing.
std::string MarkerValue(const std::string& output, const std::string& marker, uint32_t seed,
                        const std::string& arm, const std::string& key) {
    const std::string line =
        MarkerLines(output, marker + " " + std::to_string(seed) + " " + arm + " ");
    const std::size_t at = line.find(" " + key + "=");
    if (at == std::string::npos) return "";
    const std::size_t from = at + key.size() + 2;
    return line.substr(from, line.find_first_of(" \n", from) - from);
}

// The last field of an arm's ##ROUTE## line for `seed` (its hopsMean), or "".
std::string RouteHopsMean(const std::string& output, uint32_t seed, const std::string& arm) {
    std::string line =
        MarkerLines(output, "##ROUTE## " + std::to_string(seed) + " " + arm + " ");
    while (!line.empty() && line.back() == '\n') line.pop_back();
    const std::size_t at = line.rfind(' ');
    return at == std::string::npos ? "" : line.substr(at + 1);
}

}  // namespace

// #476: ##DROPID## ends in the seed's per-delivery hop mean (hopsMean), the
// deliveries it averages over (hopsN, duplicates included) and the duplicate
// deliveries (hopsDup). It equals ##ROUTE##'s hopsMean where that line is
// written, the seeds' values average to the job's '# paths ... hopsMean=' to
// its two decimals, and a duplicate at another hop count is counted in both.
class HopsPerSeedTest : public TestCase {
public:
    HopsPerSeedTest()
        : TestCase("hops per seed: ##DROPID## hopsMean/hopsN/hopsDup for every arm, "
                   "duplicates included (#476)") {}

private:
    void DoRun() override {
        if (!Registry().Has("aodv")) RegisterStockArms();
        if (!Registry().Has("dup-copy")) {
            RegisterArm("dup-copy", "test: static routing, one data packet delivered twice",
                        &MakeDupCopyArm);
        }
        const std::string stem = "/tmp/routing-bench-hops-" + std::to_string(getpid());
        const std::string trace = stem + "-pair.tcl";
        const std::string flows = stem + "-flows.txt";
        std::ostringstream pair;
        for (int i = 0; i < 2; ++i) {
            pair << "$node_(" << i << ") set X_ " << 100 * i << ".0\n"
                 << "$node_(" << i << ") set Y_ 0.0\n"
                 << "$node_(" << i << ") set Z_ 0.0\n";
        }
        WriteFile(trace, pair.str());
        WriteFile(flows, "0 1 1 19 2048\n");
        const std::vector<std::vector<std::string>> runs{
            {"--mobility=trace", "--traceFile=" + trace, "--flowsFile=" + flows, "--range=150",
             "--time=20", "--runs=1", "--perf=0", "--protocols=dup-copy"},
            {"--nNodes=8", "--time=8", "--runs=3", "--perf=0", "--protocols=aodv,olsr,dsdv"},
        };
        const std::vector<ChildRun> res = RunHarnessInChildren(runs, true);
        std::remove(trace.c_str());
        std::remove(flows.c_str());
        for (std::size_t i = 0; i < res.size(); ++i) {
            NS_TEST_ASSERT_MSG_EQ(res[i].status, 0,
                                  "run " << i << " exits cleanly; stderr:\n" << res[i].errors);
        }

        // The duplicate: n deliveries, one of them the 4-hop copy.
        const std::string& dup = res[0].output;
        NS_TEST_ASSERT_MSG_EQ(MarkerValue(dup, "##DROPID##", 1, "dup-copy", "hopsDup"), "1",
                              "one duplicate delivery: " << MarkerLines(dup, "##DROPID##"));
        const std::string nTok = MarkerValue(dup, "##DROPID##", 1, "dup-copy", "hopsN");
        NS_TEST_ASSERT_MSG_NE(nTok, "", "hopsN is written");
        const long long n = nTok.empty() ? 0 : std::stoll(nTok);
        NS_TEST_ASSERT_MSG_GT(n, 10, "the pair delivers");
        std::ostringstream want;
        want << std::fixed << std::setprecision(4)
             << (n ? static_cast<double>((n - 1) * 1 + 4) / static_cast<double>(n) : 0.0);
        NS_TEST_ASSERT_MSG_EQ(MarkerValue(dup, "##DROPID##", 1, "dup-copy", "hopsMean"),
                              want.str(), "the copy's 4 hops count in the mean");
        NS_TEST_ASSERT_MSG_EQ(RouteHopsMean(dup, 1, "dup-copy"), want.str(),
                              "##ROUTE## prints the same hopsMean");

        // Stock arms: equal to ##ROUTE##, and the job mean to '# paths'.
        const std::string& out = res[1].output;
        for (const std::string arm : {"aodv", "olsr", "dsdv"}) {
            double sum = 0.0;
            for (uint32_t s = 1; s <= 3; ++s) {
                const std::string v = MarkerValue(out, "##DROPID##", s, arm, "hopsMean");
                NS_TEST_ASSERT_MSG_NE(v, "", arm << " seed " << s << ": hopsMean is written");
                NS_TEST_ASSERT_MSG_NE(MarkerValue(out, "##DROPID##", s, arm, "hopsDup"), "",
                                      arm << " seed " << s << ": hopsDup is written");
                const std::string route = RouteHopsMean(out, s, arm);
                if (!route.empty()) {
                    NS_TEST_ASSERT_MSG_EQ(v, route, arm << " seed " << s << ": = ##ROUTE##");
                }
                sum += v.empty() ? 0.0 : std::stod(v);
            }
            const std::string line = MarkerLines(out, "# paths " + arm + " ");
            const std::size_t at = line.find(" hopsMean=");
            NS_TEST_ASSERT_MSG_NE(at, std::string::npos, arm << ": '# paths' has hopsMean");
            const double job = at == std::string::npos ? -1.0 : std::stod(line.substr(at + 10));
            // '# paths' rounds the mean to 2 decimals, the seeds to 4.
            NS_TEST_ASSERT_MSG_EQ_TOL(sum / 3.0, job, 0.005 + 0.00005,
                                      arm << ": the seeds average to '# paths' hopsMean");
        }
    }
};

// #5: isl-grid takes its arms from the registry. A 3x3 torus gives every
// satellite four links. The stock arms that can run there deliver; the same
// seed prints the same bytes; an arm's rows are the same alone and after
// another arm; and an arm that cannot run is refused before any run, with the
// reason: unknown, bringing its own radios, or DSDV on several links per node
// (AntHocNet#420).
class IslGridTest : public TestCase {
public:
    IslGridTest() : TestCase("isl-grid: arms from the registry, on wired links (#5)") {}

private:
    void DoRun() override {
        if (!Registry().Has("aodv")) RegisterStockArms();
        if (!Registry().Has("sat-probe")) {
            RegisterArm("sat-probe", "test: isl-grid's hooks", &MakeSatProbeArm);
        }
        if (!Registry().Has("zero-time-storm")) {
            RegisterArm("zero-time-storm", "test: a zero-time event storm",
                        &MakeZeroTimeStormArm);
        }
        const std::vector<std::string> torus{"--rows=3", "--cols=3", "--flows=2", "--time=20",
                                             "--runs=2"};
        const auto with = [&torus](std::vector<std::string> extra) {
            extra.insert(extra.begin(), torus.begin(), torus.end());
            return extra;
        };
        const std::vector<std::vector<std::string>> runs{
            with({"--protocols=aodv"}),                                          // 0
            with({"--protocols=aodv"}),                                          // 1
            with({"--protocols=olsr"}),                                          // 2
            with({"--protocols=olsr,aodv"}),                                     // 3
            {"--rows=1", "--cols=2", "--torus=0", "--flows=1", "--time=20",      // 4
             "--protocols=dsdv"},
            {"--rows=4", "--cols=4", "--flows=0", "--time=20", "--corridorLoad=1Mbps",  // 5
             "--corridorLoadAt=15", "--protocols=sat-probe"},
            with({"--protocols=no-such-arm"}),                                   // 6
            with({"--protocols=hwmp"}),                                          // 7
            with({"--protocols=aodv,dsdv"}),                                     // 8
            with({"--protocols=zero-time-storm", "--livelockEvents=1000"}),      // 9
            with({"--breakLink=0,0,1,1", "--breakAt=10", "--protocols=olsr"}),   // 10
            with({"--removeLinks=0,0,1,1", "--protocols=olsr"}),                 // 11
            {"--rows=4", "--cols=4", "--flows=8", "--time=60", "--breakLink=0,0,3,0",  // 12
             "--breakAt=30", "--protocols=olsr"},
            {"--rows=1", "--cols=2", "--torus=0", "--flows=1", "--time=30",      // 13
             "--breakLink=0,0,0,1", "--breakAt=15", "--protocols=olsr"},
            with({"--removeLinks=0,0,0,1", "--protocols=olsr", "--csv"}),        // 14
            // The 1x6 chain cut after its first node: 0->5 and 5->0 end there.
            {"--rows=1", "--cols=6", "--torus=0", "--flows=6", "--time=60",      // 15
             "--breakLink=0,0,0,1", "--breakAt=40", "--protocols=olsr"},
            {"--rows=4", "--cols=4", "--flows=0", "--time=20", "--corridorLoad=1Mbps",  // 16
             "--corridorLoadAt=15", "--removeLinks=0,0,0,1", "--protocols=sat-probe"},
            with({"--breakLink=0,0,0,1.5", "--breakAt=10", "--protocols=olsr"}),  // 17
            with({"--removeLinks=0,0,0,1x", "--protocols=olsr"}),                 // 18
            with({"--breakLink=0,0,0,1,", "--breakAt=10", "--protocols=olsr"}),   // 19
            with({"--ChecksumEnabled=1", "--protocols=aodv"}),                    // 20
        };
        const std::vector<ChildRun> res =
            RunHarnessInChildren(runs, true, &RunIslGrid, "isl-grid");
        for (std::size_t i = 0; i < 6; ++i) {
            NS_TEST_ASSERT_MSG_EQ(res[i].status, 0,
                                  "run " << i << " exits cleanly; stderr:\n" << res[i].errors);
        }
        const auto pdr = [](const std::string& out, const std::string& arm) {
            std::istringstream row(ArmRows(out, arm));
            std::string marker, seed, name;
            double v = -1.0;
            row >> marker >> seed >> name >> v;
            return v;
        };
        // Every packet arrives, those AODV queued before it had a route included
        // (NS3-009: it rewrites their source, and FlowMonitor alone skips them).
        NS_TEST_ASSERT_MSG_EQ(pdr(res[0].output, "aodv"), 100.0, "aodv delivers on the torus");
        // With checksums on UDP drops those packets, so none is counted.
        NS_TEST_ASSERT_MSG_EQ(res[20].status, 0, "run 20; stderr:\n" << res[20].errors);
        NS_TEST_ASSERT_MSG_LT(pdr(res[20].output, "aodv"), 100.0, "aodv with checksums on");
        NS_TEST_ASSERT_MSG_GT(pdr(res[20].output, "aodv"), 90.0, "aodv with checksums on");
        NS_TEST_ASSERT_MSG_GT(pdr(res[2].output, "olsr"), 50.0, "olsr delivers on the torus");
        NS_TEST_ASSERT_MSG_GT(pdr(res[4].output, "dsdv"), 0.0,
                              "dsdv runs with one link per satellite");
        NS_TEST_ASSERT_MSG_EQ(res[0].output, res[1].output, "a seed prints the same bytes");
        for (const auto& [i, arm] : {std::pair{0, "aodv"}, std::pair{2, "olsr"}}) {
            NS_TEST_ASSERT_MSG_EQ(ArmRows(res[3].output, arm), ArmRows(res[i].output, arm),
                                  arm << ": same rows alone and beside another arm");
        }
        NS_TEST_ASSERT_MSG_NE(res[3].output.find("+Grid torus 3x3 = 9 satellites, 18 ISLs"),
                              std::string::npos, "the topology line; got\n" << res[3].output);

        const std::string& probe = res[5].output;
        NS_TEST_ASSERT_MSG_NE(MarkerLines(probe, "# pher sat-probe "), "",
                              "an arm's next-hop scores reach the '# pher' lines");
        NS_TEST_ASSERT_MSG_EQ(MarkerLines(probe, "##ORACLE## "),
                              "##ORACLE## 1 sat-probe mode=x range=1 nrl=1\n",
                              "the line keeps the fields the committed cells have");
        NS_TEST_ASSERT_MSG_EQ(MarkerLines(probe, "# sat-probe "), "# sat-probe kept=1 whole=2\n",
                              "any other line is untouched");

        // The scripted break: the grid finds another way round, and with no
        // other way nothing arrives after it.
        for (std::size_t i = 12; i < 16; ++i) {
            NS_TEST_ASSERT_MSG_EQ(res[i].status, 0,
                                  "run " << i << " exits cleanly; stderr:\n" << res[i].errors);
        }
        const std::string cut = MarkerLines(res[12].output, "# failcell olsr seed=1 breakAt=30.0000 ");
        NS_TEST_ASSERT_MSG_NE(cut, "", "the break's line; got\n" << res[12].output);
        NS_TEST_ASSERT_MSG_EQ(cut.find("tReconverge=nan"), std::string::npos,
                              "the grid delivers again after the break: " << cut);
        const std::string split =
            MarkerLines(res[13].output, "# failcell olsr seed=1 breakAt=15.0000 ");
        NS_TEST_ASSERT_MSG_NE(split.find("tReconverge=nan"), std::string::npos,
                              "the only link is cut, so nothing arrives: " << split);
        // Flows that never recover are counted, not dropped from the line.
        NS_TEST_ASSERT_MSG_EQ(cut.find("unrecovered"), std::string::npos,
                              "every flow came back: " << cut);
        NS_TEST_ASSERT_MSG_NE(split.find(" unrecovered=1\n"), std::string::npos, split);
        const std::string chain =
            MarkerLines(res[15].output, "# failcell olsr seed=1 breakAt=40.0000 ");
        NS_TEST_ASSERT_MSG_EQ(chain.find("tReconverge=nan"), std::string::npos,
                              "the flows past the cut go on: " << chain);
        NS_TEST_ASSERT_MSG_NE(chain.find(" unrecovered=2\n"), std::string::npos,
                              "the first node's two flows end: " << chain);
        // --removeLinks builds one link less, and --csv says so.
        NS_TEST_ASSERT_MSG_NE(res[14].output.find("\nolsr,2,3,3,9,17,5.0,2,"), std::string::npos,
                              "the CSV row of a 3x3 torus without one link; got\n"
                                  << res[14].output);

        const std::array<std::pair<std::size_t, const char*>, 10> refused{{
            {6, "unknown protocol 'no-such-arm'"},
            {7, "'hwmp' brings its own wireless devices"},
            {8, "dsdv cannot run on this ISL topology"},
            {9, "livelock: arm 'zero-time-storm'"},
            {10, "--breakLink names no built ISL"},
            {11, "--removeLinks names no built ISL"},
            {16, "--removeLinks cuts a --corridorLoad corridor"},
            {17, "--breakLink expects r1,c1,r2,c2"},
            {18, "--removeLinks expects r1,c1,r2,c2"},
            {19, "--breakLink expects r1,c1,r2,c2"},
        }};
        for (const auto& [i, reason] : refused) {
            NS_TEST_ASSERT_MSG_NE(res[i].status, 0, "run " << i << " fails");
            NS_TEST_ASSERT_MSG_NE(res[i].errors.find(reason), std::string::npos,
                                  "run " << i << " says '" << reason << "'; stderr:\n"
                                         << res[i].errors);
            NS_TEST_ASSERT_MSG_EQ(MarkerLines(res[i].output, "##RUN## "), "",
                                  "run " << i << " prints no row");
        }
    }
};

#ifdef ROUTING_BENCH_LEO
// #5: leo-walker takes its arms from the registry. On an 8 x 8 shell with
// failing links and a mass failure: the stock arms deliver; a seed prints the
// same bytes, and an arm the same rows alone and beside another; the lines
// above the rows come once, whatever the arms; an arm that asks for the
// schedule gets the unpredicted failures by flood, counted as its control, and
// one that does not gets none; geo-greedy, the harness's own control, sends
// nothing; --sagin adds the air layer; and an arm that cannot run is refused.
class LeoWalkerTest : public TestCase {
public:
    LeoWalkerTest() : TestCase("leo-walker: arms from the registry, on a moving shell (#5)") {}

private:
    void DoRun() override {
        if (!Registry().Has("aodv")) RegisterStockArms();
        if (!Registry().Has("leo-probe")) {
            RegisterArm("leo-probe", "test: leo-walker's hooks", &MakeLeoProbeArm);
        }
        const auto with = [](std::vector<std::string> extra) {
            std::vector<std::string> a{"--planes=8",       "--sats=8",       "--altitude=2000",
                                       "--minElevation=5", "--time=16",      "--islDown=0.05",
                                       "--massFailAt=13",  "--massFailFrac=0.05"};
            a.insert(a.end(), extra.begin(), extra.end());
            return a;
        };
        const std::vector<std::vector<std::string>> runs{
            with({"--protocols=aodv"}),                                  // 0
            with({"--protocols=aodv"}),                                  // 1
            with({"--protocols=olsr"}),                                  // 2
            with({"--protocols=geo-greedy,aodv"}),                       // 3
            with({"--protocols=leo-probe", "--oracleInterval=3"}),       // 4
            with({"--protocols=leo-probe", "--sagin"}),                  // 5
            with({"--protocols=no-such-arm"}),                           // 6
            with({"--protocols=hwmp"}),                                  // 7
            with({"--protocols=dsdv"}),                                  // 8
            with({"--protocols=olsr", "--sagin", "--haps=0"}),           // 9
            with({"--protocols=olsr", "--timingProfile=lunar"}),         // 10
            // The product wraps to 65536 in 32 bits.
            with({"--protocols=olsr", "--planes=65536", "--sats=65537"}),  // 11
            with({"--protocols=olsr", "--sagin", "--haps=10"}),            // 12
            // #550: outages shorter than the floods' paths differ by.
            with({"--protocols=leo-probe", "--islDown=0.002", "--islMeanDown=0.005",
                  "--massFailAt=-1"}),  // 13
            {"--planes=8", "--sats=8", "--altitude=2000", "--minElevation=10",  // 14
             "--sagin", "--flows=4", "--time=40", "--delayUpdate=1000", "--clock=1000",
             "--clockOffset=1000", "--protocols=aodv"},
            {"--planes=8", "--sats=8", "--altitude=2000", "--minElevation=10",  // 15
             "--sagin", "--flows=4", "--time=40", "--delayUpdate=1000", "--clock=1000",
             "--clockOffset=1000", "--ChecksumEnabled=1", "--protocols=aodv"},
        };
        const std::vector<ChildRun> res =
            RunHarnessInChildren(runs, true, &RunLeoWalker, "leo-walker");
        for (std::size_t i = 0; i < 6; ++i) {
            NS_TEST_ASSERT_MSG_EQ(res[i].status, 0,
                                  "run " << i << " exits cleanly; stderr:\n" << res[i].errors);
        }
        const auto field = [](const std::string& out, const std::string& arm, int column) {
            std::istringstream row(ArmRows(out, arm));
            std::string word;
            for (int c = 0; c < column; ++c) row >> word;
            double v = -1.0;
            row >> v;
            return v;
        };
        constexpr int kPdr = 3, kNrl = 7;
        NS_TEST_ASSERT_MSG_GT(field(res[0].output, "aodv", kPdr), 0.0, "aodv delivers");
        NS_TEST_ASSERT_MSG_GT(field(res[2].output, "olsr", kPdr), 0.0, "olsr delivers");
        NS_TEST_ASSERT_MSG_EQ(res[1].output, res[0].output, "a seed prints the same bytes");
        NS_TEST_ASSERT_MSG_EQ(ArmRows(res[3].output, "aodv"), ArmRows(res[1].output, "aodv"),
                              "aodv: same rows alone and beside another arm");
        for (const char* line : {"# anchor shell ", "# anchor isl ", "# visibility "}) {
            NS_TEST_ASSERT_MSG_NE(MarkerLines(res[1].output, line), "", line << "is printed");
            NS_TEST_ASSERT_MSG_EQ(MarkerLines(res[3].output, line),
                                  MarkerLines(res[1].output, line), line << "comes once");
        }
        NS_TEST_ASSERT_MSG_EQ(field(res[3].output, "geo-greedy", kNrl), 0.0,
                              "geo-greedy sends no control packet");
        NS_TEST_ASSERT_MSG_NE(MarkerLines(res[3].output, "# geo geo-greedy "), "",
                              "geo-greedy's own line");

        // 64 satellites and six stations; --sagin adds three HAPS per city.
        NS_TEST_ASSERT_MSG_EQ(
            MarkerLines(res[4].output, "# leo-probe "),
            "# leo-probe nodes=70 addressed=70 positive=70 period=3 flooded=1 control=1 down=1 up=1\n",
            "a Scheduled arm is told of the failures by flood");
        NS_TEST_ASSERT_MSG_EQ(
            MarkerLines(res[5].output, "# leo-probe "),
            "# leo-probe nodes=88 addressed=88 positive=88 period=0.1 flooded=1 control=1 down=1 up=1\n",
            "the same through the air layer");
        NS_TEST_ASSERT_MSG_EQ(res[13].status, 0, "run 13 exits cleanly:\n" << res[13].errors);
        NS_TEST_ASSERT_MSG_EQ(MarkerLines(res[13].output, "# leo-probe-order "),
                              "# leo-probe-order down=1 wrong=0\n",
                              "#550: a repaired link is not reported down by an older flood");
        NS_TEST_ASSERT_MSG_NE(MarkerLines(res[5].output, "# anchor sagin "), "",
                              "the air layer's geometry line");

        // #534: a city's packets leave through several interfaces, so stock AODV
        // rewrites the source of those it queued (NS3-009): ##RUN## counts them
        // as the books do. With checksums on (run 15) UDP drops them: neither does.
        for (const std::size_t i : {14, 15}) {
            NS_TEST_ASSERT_MSG_EQ(res[i].status, 0,
                                  "run " << i << "; stderr:\n" << res[i].errors);
            double offered = 0.0, delivered = 0.0;
            std::istringstream books(MarkerLines(res[i].output, "# account aodv "));
            for (std::string word; books >> word;) {
                if (word.rfind("offered=", 0) == 0) offered += std::stod(word.substr(8));
                if (word.rfind("delivered=", 0) == 0) delivered += std::stod(word.substr(10));
            }
            NS_TEST_ASSERT_MSG_GT(delivered, 0.0, "the books of run " << i);
            NS_TEST_ASSERT_MSG_EQ_TOL(field(res[i].output, "aodv", kPdr),
                                      100.0 * delivered / offered, 0.005 + 1e-9,
                                      "run " << i << ": ##RUN## PDR = the # account books");
        }
        NS_TEST_ASSERT_MSG_LT(field(res[15].output, "aodv", kPdr),
                              field(res[14].output, "aodv", kPdr),
                              "checksums on: the packets AODV rewrote are lost");

        const std::array<std::pair<std::size_t, const char*>, 7> refused{{
            {6, "unknown protocol 'no-such-arm'"},
            {7, "'hwmp' brings its own wireless devices"},
            {8, "dsdv cannot run on this ISL topology"},
            {9, "--sagin needs --haps >= 1"},
            {10, "unknown --timingProfile 'lunar'"},
            {11, "satellites have ISL addresses"},
            {12, "60 access segments, but only 56 have addresses"},
        }};
        for (const auto& [i, reason] : refused) {
            NS_TEST_ASSERT_MSG_NE(res[i].status, 0, "run " << i << " fails");
            NS_TEST_ASSERT_MSG_NE(res[i].errors.find(reason), std::string::npos,
                                  "run " << i << " says '" << reason << "'; stderr:\n"
                                         << res[i].errors);
            NS_TEST_ASSERT_MSG_EQ(MarkerLines(res[i].output, "##RUN## "), "",
                                  "run " << i << " prints no row");
        }
    }
};
#endif

// #474: an arm that carries its own header between the UDP header and the
// application's SeqTsSizeHeader on every hop gets a ##ROUTE## row: the path
// hook reads (flow, seq) from the source's packet tag. On a four-node chain
// (flow 0 -> 3, every packet relayed by 1 and 2) the path is the three
// transmitters, and the TTL-based hop mean agrees.
class OwnHeaderRouteTest : public TestCase {
public:
    OwnHeaderRouteTest()
        : TestCase("route: ##ROUTE## for an arm with its own header after UDP (#474)") {}

private:
    void DoRun() override {
        if (!Registry().Has("own-header")) {
            RegisterArm("own-header", "test: static routing, its own header after UDP",
                        &MakeOwnHeaderArm);
        }
        const std::string stem = "/tmp/routing-bench-own-header-" + std::to_string(getpid());
        const std::string trace = stem + "-chain.tcl";
        const std::string flows = stem + "-flows.txt";
        std::ostringstream chain;
        for (int i = 0; i < 4; ++i) {
            chain << "$node_(" << i << ") set X_ " << 100 * i << ".0\n"
                  << "$node_(" << i << ") set Y_ 0.0\n"
                  << "$node_(" << i << ") set Z_ 0.0\n";
        }
        WriteFile(trace, chain.str());
        WriteFile(flows, "0 3 1 19 2048\n");
        const std::vector<std::vector<std::string>> runs{
            {"--mobility=trace", "--traceFile=" + trace, "--flowsFile=" + flows, "--range=150",
             "--time=20", "--runs=2", "--perf=0", "--protocols=own-header"},
        };
        const std::vector<ChildRun> res = RunHarnessInChildren(runs, true);
        std::remove(trace.c_str());
        std::remove(flows.c_str());
        NS_TEST_ASSERT_MSG_EQ(res[0].status, 0, "the run exits cleanly; stderr:\n" << res[0].errors);        const std::string& out = res[0].output;
        for (const std::string seed : {"1", "2"}) {
            const double pdr = [&out, &seed] {
                std::istringstream in(MarkerLines(out, "##RUN## " + seed + " own-header "));
                std::string m, s, name;
                double v = -1.0;
                in >> m >> s >> name >> v;
                return v;
            }();
            NS_TEST_ASSERT_MSG_GT(pdr, 50.0, "seed " << seed << ": the chain delivers");
            const std::string route = MarkerLines(out, "##ROUTE## " + seed + " own-header ");
            NS_TEST_ASSERT_MSG_NE(route, "", "seed " << seed << ": a ##ROUTE## row");
            std::istringstream f(route);
            std::vector<std::string> tok;
            for (std::string t; f >> t;) tok.push_back(t);
            NS_TEST_ASSERT_MSG_EQ(tok.size(), 11u, "seed " << seed << ": " << route);
            if (tok.size() != 11u) continue;
            NS_TEST_ASSERT_MSG_EQ(tok[9], "3.0000", "seed " << seed << ": pathHopsMean " << route);
            NS_TEST_ASSERT_MSG_EQ(tok[10], "3.0000", "seed " << seed << ": hopsMean " << route);
            NS_TEST_ASSERT_MSG_EQ(tok[5], "0", "seed " << seed << ": every flow delivered");
        }
    }
};

// sim-tools#475: every UDP arm's ##DROPID## carries the per-packet terminal-
// fate partition (#761), not only the arms that ask for it: the stock arms
// and an arm with its own header after UDP get it appended at the end of the
// line, it closes on the offered packets (delivered + term* + unseen, with
// unseen 0: every packet booked once), and an arm that asks keeps its layout
// (recovered=, the partition before hopsMean, written once).
class FateEveryArmTest : public TestCase {
public:
    FateEveryArmTest()
        : TestCase("fate: ##DROPID## terminal-fate partition for every UDP arm "
                   "(sim-tools#475)") {}

private:
    static const std::vector<std::string>& Keys() {
        static const std::vector<std::string> keys{
            "delivered", "termMac", "termRoute",  "termTtl",
            "termOther", "termTx",  "termAtNode", "unseen"};
        return keys;
    }
    // delivered + term* + unseen (+ termAttack when written), -1 if a key is
    // missing.
    static long long Partition(const std::string& out, uint32_t seed, const std::string& arm) {
        long long sum = 0;
        for (const std::string& k : Keys()) {
            const std::string v = MarkerValue(out, "##DROPID##", seed, arm, k);
            if (v.empty()) return -1;
            sum += std::stoll(v);
        }
        const std::string a = MarkerValue(out, "##DROPID##", seed, arm, "termAttack");
        return a.empty() ? sum : sum + std::stoll(a);
    }
    static std::string Diag(const std::string& out, uint32_t seed, const std::string& arm,
                            const std::string& key) {
        const std::string line =
            MarkerLines(out, "##DIAG## " + std::to_string(seed) + " " + arm + " attack ");
        const std::size_t at = line.find(" " + key + "=");
        if (at == std::string::npos) return "";
        const std::size_t from = at + key.size() + 2;
        return line.substr(from, line.find_first_of(" \n", from) - from);
    }

    void DoRun() override {
        if (!Registry().Has("aodv")) RegisterStockArms();
        if (!Registry().Has("own-header")) {
            RegisterArm("own-header", "test: static routing, its own header after UDP",
                        &MakeOwnHeaderArm);
        }
        if (!Registry().Has("fate-optin")) {
            RegisterArm("fate-optin", "test: own-header, asking for the fate book",
                        &MakeFateOptInArm);
        }
        const std::string stem = "/tmp/routing-bench-fate-" + std::to_string(getpid());
        const std::string trace = stem + "-chain.tcl";
        const std::string flows = stem + "-flows.txt";
        std::ostringstream chain;
        for (int i = 0; i < 4; ++i) {
            chain << "$node_(" << i << ") set X_ " << 100 * i << ".0\n"
                  << "$node_(" << i << ") set Y_ 0.0\n"
                  << "$node_(" << i << ") set Z_ 0.0\n";
        }
        WriteFile(trace, chain.str());
        WriteFile(flows, "0 3 1 19 2048\n");
        const std::vector<std::string> chainArgs{"--mobility=trace", "--traceFile=" + trace,
                                                 "--flowsFile=" + flows, "--range=150",
                                                 "--time=20", "--runs=2", "--perf=0"};
        std::vector<std::string> gray = chainArgs;
        gray.push_back("--protocols=aodv,own-header");
        gray.push_back("--grayhole=1,0.5");
        std::vector<std::string> optin = chainArgs;
        optin.push_back("--protocols=fate-optin");
        const std::vector<std::vector<std::string>> runs{
            {"--nNodes=20", "--time=20", "--runs=2", "--perf=0", "--protocols=aodv,olsr,dsdv"},
            gray,
            optin,
            {"--nNodes=8", "--time=8", "--runs=1", "--perf=0", "--protocols=aodv",
             "--transport=tcp"},
        };
        const std::vector<ChildRun> res = RunHarnessInChildren(runs, true);
        std::remove(trace.c_str());
        std::remove(flows.c_str());
        for (std::size_t i = 0; i < res.size(); ++i) {
            NS_TEST_ASSERT_MSG_EQ(res[i].status, 0,
                                  "run " << i << " exits cleanly; stderr:\n" << res[i].errors);
        }

        // The stock arms: every seed has the partition, at the end of the
        // line, after hopsMean, without the adaptive arms' recovered=. OLSR's
        // sends refused at the source (#510) are terminal-route; on the arms
        // with a pending queue the partition agrees with #229's books (a
        // queue drop is terminal-route, a silent shed or a packet still
        // queued sits at its node).
        const std::string& stock = res[0].output;
        for (const std::string arm : {"aodv", "olsr", "dsdv"}) {
            for (uint32_t s = 1; s <= 2; ++s) {
                if (arm != "olsr") {
                    NS_TEST_ASSERT_MSG_EQ(MarkerValue(stock, "##DROPID##", s, arm, "termAtNode"),
                                          MarkerValue(stock, "##DROPID##", s, arm, "pqSilent"),
                                          arm << " seed " << s << ": termAtNode = pqSilent");
                    NS_TEST_ASSERT_MSG_EQ(MarkerValue(stock, "##DROPID##", s, arm, "termRoute"),
                                          MarkerValue(stock, "##DROPID##", s, arm, "pqEcb"),
                                          arm << " seed " << s << ": termRoute = pqEcb");
                }
                const std::string line =
                    MarkerLines(stock, "##DROPID## " + std::to_string(s) + " " + arm + " ");
                NS_TEST_ASSERT_MSG_GT(Partition(stock, s, arm), 0,
                                      arm << " seed " << s << ": the partition: " << line);
                NS_TEST_ASSERT_MSG_EQ(MarkerValue(stock, "##DROPID##", s, arm, "unseen"), "0",
                                      arm << " seed " << s << ": every packet booked: " << line);
                NS_TEST_ASSERT_MSG_LT(line.find(" hopsMean="), line.find(" delivered="),
                                      arm << " seed " << s << ": appended after hopsMean");
                NS_TEST_ASSERT_MSG_EQ(line.find(" recovered="), std::string::npos,
                                      arm << " seed " << s << ": no recovered=");
            }
        }

        // The chain under a grayhole: ##DIAG## names the offered packets, so
        // the partition closes on them, the attacked ones included.
        const std::string& g = res[1].output;
        for (const std::string arm : {"aodv", "own-header"}) {
            for (uint32_t s = 1; s <= 2; ++s) {
                const std::string offered = Diag(g, s, arm, "offered");
                NS_TEST_ASSERT_MSG_NE(offered, "", arm << " seed " << s << ": ##DIAG## offered");
                if (offered.empty()) continue;
                const std::string line =
                    MarkerLines(g, "##DROPID## " + std::to_string(s) + " " + arm + " ");
                NS_TEST_ASSERT_MSG_EQ(Partition(g, s, arm), std::stoll(offered),
                                      arm << " seed " << s << ": closes on offered: " << line);
                NS_TEST_ASSERT_MSG_EQ(MarkerValue(g, "##DROPID##", s, arm, "unseen"), "0",
                                      arm << " seed " << s << ": every packet booked: " << line);
                NS_TEST_ASSERT_MSG_GT(std::stoll(MarkerValue(g, "##DROPID##", s, arm, "delivered")),
                                      0, arm << " seed " << s << ": some delivered: " << line);
                NS_TEST_ASSERT_MSG_EQ(MarkerValue(g, "##DROPID##", s, arm, "termAttack"),
                                      Diag(g, s, arm, "dropped"),
                                      arm << " seed " << s << ": the attacker's drops: " << line);
            }
        }

        // An arm that asks keeps the #761 layout: recovered= first, the
        // partition before hopsMean, written once.
        const std::string& o = res[2].output;
        for (uint32_t s = 1; s <= 2; ++s) {
            const std::string line =
                MarkerLines(o, "##DROPID## " + std::to_string(s) + " fate-optin ");
            const std::size_t first = line.find(" delivered=");
            NS_TEST_ASSERT_MSG_NE(line.find(" recovered="), std::string::npos,
                                  "seed " << s << ": recovered= " << line);
            NS_TEST_ASSERT_MSG_LT(first, line.find(" hopsMean="),
                                  "seed " << s << ": before hopsMean " << line);
            NS_TEST_ASSERT_MSG_EQ(line.find(" delivered=", first + 1), std::string::npos,
                                  "seed " << s << ": written once " << line);
            NS_TEST_ASSERT_MSG_EQ(MarkerValue(o, "##DROPID##", s, "fate-optin", "unseen"), "0",
                                  "seed " << s << ": every packet booked " << line);
        }

        // TCP: no ##DROPID## at all, as before.
        NS_TEST_ASSERT_MSG_EQ(MarkerLines(res[3].output, "##DROPID##"), "",
                              "no ##DROPID## under TCP");
    }
};

// sim-tools#501: an arm books a packet's terminal fate itself
// (Measurement::BookPacketFate). On the own-header chain with a hop limit of
// one, every packet reaching the third node is dropped there through the
// error callback: unbooked (`own-ttl`) the partition reads it termRoute;
// booked as TTL, before or after the error callback, it reads termTtl,
// counted once (unseen=0, termRoute 0). Booking writes the book only: every
// other line of the three arms is byte-identical, and every other
// ##DROPID## field too.
class ArmBookedFateTest : public TestCase {
public:
    ArmBookedFateTest()
        : TestCase("fate: an arm books a packet's terminal fate with a reason "
                   "(sim-tools#501)") {}

private:
    // Every output line naming `arm` as a token but `skip`, with the arm's
    // name replaced, in order.
    static std::string ArmRows(const std::string& out, const std::string& arm,
                               const std::string& skip) {
        std::istringstream in(out);
        std::string rows;
        for (std::string line; std::getline(in, line);) {
            if (line.rfind(skip, 0) == 0) continue;
            std::istringstream f(line);
            std::string row;
            bool named = false;
            for (std::string t; f >> t;) {
                if (t == arm) {
                    named = true;
                    t = "ARM";
                }
                row += t + " ";
            }
            if (named) rows += row + "\n";
        }
        return rows;
    }

    void DoRun() override {
        const std::vector<std::pair<std::string, ArmFactory>> arms{
            {"own-ttl", &MakeOwnTtlArm},
            {"own-ttl-book", &MakeOwnTtlBookArm},
            {"own-ttl-book-after", &MakeOwnTtlBookAfterArm}};
        for (const auto& a : arms) {
            if (!Registry().Has(a.first)) {
                RegisterArm(a.first, "test: own-header chain with a hop limit (sim-tools#501)",
                            a.second);
            }
        }
        const std::string stem = "/tmp/routing-bench-armfate-" + std::to_string(getpid());
        const std::string trace = stem + "-chain.tcl";
        const std::string flows = stem + "-flows.txt";
        std::ostringstream chain;
        for (int i = 0; i < 4; ++i) {
            chain << "$node_(" << i << ") set X_ " << 100 * i << ".0\n"
                  << "$node_(" << i << ") set Y_ 0.0\n"
                  << "$node_(" << i << ") set Z_ 0.0\n";
        }
        WriteFile(trace, chain.str());
        WriteFile(flows, "0 3 1 19 2048\n");
        const std::vector<std::vector<std::string>> runs{
            {"--mobility=trace", "--traceFile=" + trace, "--flowsFile=" + flows, "--range=150",
             "--time=20", "--runs=2", "--perf=0",
             "--protocols=own-ttl,own-ttl-book,own-ttl-book-after"},
        };
        const std::vector<ChildRun> res = RunHarnessInChildren(runs, true);
        std::remove(trace.c_str());
        std::remove(flows.c_str());
        NS_TEST_ASSERT_MSG_EQ(res[0].status, 0, "the run exits cleanly; stderr:\n" << res[0].errors);
        const std::string& out = res[0].output;

        const std::string base = ArmRows(out, "own-ttl", "##DROPID##");
        NS_TEST_ASSERT_MSG_NE(base, "", "own-ttl prints its rows");
        for (const std::string arm : {"own-ttl-book", "own-ttl-book-after"}) {
            NS_TEST_ASSERT_MSG_EQ(ArmRows(out, arm, "##DROPID##"), base,
                                  arm << ": every line but ##DROPID## as own-ttl's");
        }
        for (uint32_t s = 1; s <= 2; ++s) {
            const std::string plain = MarkerValue(out, "##DROPID##", s, "own-ttl", "termRoute");
            NS_TEST_ASSERT_MSG_NE(plain, "", "seed " << s << ": own-ttl has the partition");
            if (plain.empty()) continue;
            NS_TEST_ASSERT_MSG_GT(std::stoll(plain), 0,
                                  "seed " << s << ": the hop-limit drops read termRoute unbooked");
            NS_TEST_ASSERT_MSG_EQ(MarkerValue(out, "##DROPID##", s, "own-ttl", "termTtl"), "0",
                                  "seed " << s << ": no termTtl unbooked");
            for (const std::string arm : {"own-ttl-book", "own-ttl-book-after"}) {
                const std::string line =
                    MarkerLines(out, "##DROPID## " + std::to_string(s) + " " + arm + " ");
                NS_TEST_ASSERT_MSG_EQ(MarkerValue(out, "##DROPID##", s, arm, "termTtl"), plain,
                                      arm << " seed " << s << ": booked TTL drops: " << line);
                NS_TEST_ASSERT_MSG_EQ(MarkerValue(out, "##DROPID##", s, arm, "termRoute"), "0",
                                      arm << " seed " << s << ": none left termRoute: " << line);
                NS_TEST_ASSERT_MSG_EQ(MarkerValue(out, "##DROPID##", s, arm, "unseen"), "0",
                                      arm << " seed " << s << ": counted once: " << line);
                // Every other field, the event books included, as own-ttl's.
                std::vector<std::string> ta, tb;
                std::istringstream a(line);
                std::istringstream b(
                    MarkerLines(out, "##DROPID## " + std::to_string(s) + " own-ttl "));
                for (std::string t; a >> t;) ta.push_back(t);
                for (std::string t; b >> t;) tb.push_back(t);
                NS_TEST_ASSERT_MSG_EQ(ta.size(), tb.size(),
                                      arm << " seed " << s << ": the same fields: " << line);
                for (std::size_t i = 3; i < std::min(ta.size(), tb.size()); ++i) {
                    if (ta[i].rfind("termTtl=", 0) == 0 || ta[i].rfind("termRoute=", 0) == 0) {
                        continue;
                    }
                    NS_TEST_ASSERT_MSG_EQ(ta[i], tb[i], arm << " seed " << s << ": " << line);
                }
            }
        }
    }
};

namespace {

// The `key` field of every `# energy-probe <seed>` line, in node order.
std::vector<std::string> ProbeValues(const std::string& output, uint32_t seed,
                                     const std::string& key) {
    std::istringstream in(MarkerLines(output, "# energy-probe " + std::to_string(seed) + " "));
    std::vector<std::string> values;
    for (std::string line; std::getline(in, line);) {
        const std::size_t at = line.find(" " + key + "=");
        if (at == std::string::npos) continue;
        const std::size_t from = at + key.size() + 2;
        values.push_back(line.substr(from, line.find(' ', from) - from));
    }
    return values;
}

// Column `col` (0-based, after "##RUN##") of an arm's ##RUN## row for `seed`.
double RunField(const std::string& output, uint32_t seed, const std::string& arm, int col) {
    std::istringstream in(MarkerLines(output, "##RUN## " + std::to_string(seed) + " " + arm + " "));
    std::string m;
    in >> m;
    std::string tok;
    for (int i = 0; i <= col && in >> tok; ++i) {
    }
    return tok.empty() ? -1.0 : std::stod(tok);
}

}  // namespace

// #453: --energySource gives every node an ns-3 EnergySource an arm can read,
// a battery the arm sees fall below full; without it no node has one. Until a
// source depletes the run is the run without it (the stock arms' rows and the
// energy markers byte-identical, only ##CONFIG## and ##PERF## differ); a
// battery that depletes mid-run turns the radios off and costs delivery; the
// option is refused without an initial energy.
class EnergySourceTest : public TestCase {
public:
    EnergySourceTest()
        : TestCase("energy: --energySource installs a battery an arm reads (#453)") {}

private:
    void DoRun() override {
        if (!Registry().Has("aodv")) RegisterStockArms();
        if (!Registry().Has("energy-probe")) {
            RegisterArm("energy-probe", "test: the own-header chain, reading each node's battery",
                        &MakeEnergyProbeArm);
        }
        const std::string stem = "/tmp/routing-bench-energy-" + std::to_string(getpid());
        const std::string trace = stem + "-chain.tcl";
        const std::string flows = stem + "-flows.txt";
        std::ostringstream chain;
        for (int i = 0; i < 4; ++i) {
            chain << "$node_(" << i << ") set X_ " << 100 * i << ".0\n"
                  << "$node_(" << i << ") set Y_ 0.0\n"
                  << "$node_(" << i << ") set Z_ 0.0\n";
        }
        WriteFile(trace, chain.str());
        WriteFile(flows, "0 3 1 19 2048\n");
        const std::vector<std::string> probe{"--mobility=trace",      "--traceFile=" + trace,
                                             "--flowsFile=" + flows,  "--range=150",
                                             "--time=20",             "--runs=1",
                                             "--perf=0",              "--protocols=energy-probe"};
        const std::vector<std::string> stock{"--nNodes=8", "--time=8", "--runs=2", "--perf=0",
                                             "--protocols=aodv,olsr,dsdv"};
        auto with = [](std::vector<std::string> v, const std::vector<std::string>& more) {
            v.insert(v.end(), more.begin(), more.end());
            return v;
        };
        const std::vector<std::vector<std::string>> runs{
            with(probe, {"--energySource=1"}),
            probe,
            with(probe, {"--energySource=1", "--energyJ=10"}),
            with(probe, {"--energySource=1", "--energyJ=0"}),
            with(stock, {"--energySource=1"}),
            stock,
        };
        const std::vector<ChildRun> res = RunHarnessInChildren(runs, true);
        std::remove(trace.c_str());
        std::remove(flows.c_str());
        for (std::size_t i : {0, 1, 2, 4, 5}) {
            NS_TEST_ASSERT_MSG_EQ(res[i].status, 0,
                                  "run " << i << " exits cleanly; stderr:\n" << res[i].errors);
        }

        // On: every node has a source, and its arm reads a fraction below 1.
        const std::vector<std::string> on = ProbeValues(res[0].output, 1, "fraction");
        NS_TEST_ASSERT_MSG_EQ(on.size(), 4u, "one probe line per node:\n" << res[0].output);
        for (std::size_t i = 0; i < on.size(); ++i) {
            NS_TEST_ASSERT_MSG_EQ(ProbeValues(res[0].output, 1, "source")[i], "1",
                                  "node " << i << " has a source");
            const double f = std::stod(on[i]);
            NS_TEST_ASSERT_MSG_EQ(std::isnan(f), false, "node " << i << ": not NaN");
            NS_TEST_ASSERT_MSG_GT(f, 0.9, "node " << i << ": 5000 J lasts the run");
            NS_TEST_ASSERT_MSG_LT(f, 1.0, "node " << i << ": the radio drew from it");
            // The source drains what the accounting books, ahead of it by at
            // most the span the PHY has not logged yet (< 1 s idle of 5000 J).
            const double h = std::stod(ProbeValues(res[0].output, 1, "harness")[i]);
            NS_TEST_ASSERT_MSG_LT_OR_EQ(f, h + 1e-12, "node " << i << ": never behind the books");
            NS_TEST_ASSERT_MSG_GT(f, h - 2e-4, "node " << i << ": the battery is the accounting's");
        }
        NS_TEST_ASSERT_MSG_NE(MarkerLines(res[0].output, "##CONFIG## scenario=")
                                  .find(" energySource=1 energyJ=5000 voltageV=3 txCurrentA=0.38 "
                                        "rxCurrentA=0.313 idleCurrentA=0.273\n"),
                              std::string::npos, "##CONFIG## names the battery");

        // Off: no source, and the same rows.
        for (const std::string& s : ProbeValues(res[1].output, 1, "source")) {
            NS_TEST_ASSERT_MSG_EQ(s, "0", "no source without --energySource");
        }
        NS_TEST_ASSERT_MSG_EQ(MarkerLines(res[1].output, "##CONFIG## scenario=").find("energySource"),
                              std::string::npos, "##CONFIG## unchanged without it");
        // #478: with the battery, ##ENERGY## ends in one more field (the
        // residual mean); the fields before it are the run's without it.
        auto energyHead = [](const std::string& out) {
            std::istringstream in(MarkerLines(out, "##ENERGY## "));
            std::string lines;
            for (std::string line; std::getline(in, line);) {
                lines += line.substr(0, line.rfind(' ')) + "\n";
            }
            return lines;
        };
        NS_TEST_ASSERT_MSG_EQ(energyHead(res[0].output), MarkerLines(res[1].output, "##ENERGY## "),
                              "##ENERGY## identical while no battery depletes, but its residual mean");
        for (const char* m : {"##RUN## ", "##AIR## ", "##ROUTE## "}) {
            NS_TEST_ASSERT_MSG_EQ(MarkerLines(res[0].output, m), MarkerLines(res[1].output, m),
                                  m << "identical while no battery depletes");
        }
        for (const std::string arm : {"aodv", "olsr", "dsdv"}) {
            NS_TEST_ASSERT_MSG_EQ(ArmRows(res[4].output, arm), ArmRows(res[5].output, arm),
                                  arm << ": rows identical with and without --energySource");
        }
        NS_TEST_ASSERT_MSG_EQ(energyHead(res[4].output), MarkerLines(res[5].output, "##ENERGY## "),
                              "stock arms' ##ENERGY## identical, but the residual mean");
        for (const char* m : {"##AIR## ", "##DROPID## "}) {
            NS_TEST_ASSERT_MSG_EQ(MarkerLines(res[4].output, m), MarkerLines(res[5].output, m),
                                  m << "stock arms identical with and without --energySource");
        }

        // Depleted: 10 J at ~0.8 W reaches the 10% threshold near 11 s of the
        // 20 s run; the radios turn off, the arm reads the floor, and the
        // chain delivers less than with a battery that lasts.
        NS_TEST_ASSERT_MSG_EQ(ProbeValues(res[2].output, 1, "fraction").size(), 4u,
                              "one probe line per node of the depleted chain");
        for (const std::string& v : ProbeValues(res[2].output, 1, "fraction")) {
            NS_TEST_ASSERT_MSG_LT(std::stod(v), 0.11,
                                  "a depleted battery reads its floor:\n"
                                      << MarkerLines(res[2].output, "# energy"));
        }
        NS_TEST_ASSERT_MSG_LT(RunField(res[2].output, 1, "energy-probe", 2),
                              RunField(res[1].output, 1, "energy-probe", 2) - 20.0,
                              "a depleted chain delivers less");

        // Refused without an initial energy.
        NS_TEST_ASSERT_MSG_NE(res[3].status, 0, "--energySource with --energyJ=0 is refused");
    }
};

// #478, the WSN convergecast family: with --sink, --flows >= nNodes makes
// every node but the sink a source (before, a sink below n-1 left the last
// node out), and a smaller --flows keeps nodes 0..flows-1; ##ENERGY## ends in
// the residual mean only with --energySource, so every other cell keeps its
// four fields.
class WsnConvergecastTest : public TestCase {
public:
    WsnConvergecastTest()
        : TestCase("wsn convergecast: every other node a source; ##ENERGY## residual mean (#478)") {}

private:
    // The sources of a --dumpFlows file, sorted, and its destinations.
    static std::pair<std::vector<uint32_t>, std::set<uint32_t>> Flows(const std::string& path) {
        std::ifstream in(path);
        std::vector<uint32_t> src;
        std::set<uint32_t> dst;
        for (std::string line; std::getline(in, line);) {
            if (line.empty() || line[0] == '#') continue;
            std::istringstream f(line);
            uint32_t s = 0, d = 0;
            if (f >> s >> d) {
                src.push_back(s);
                dst.insert(d);
            }
        }
        std::sort(src.begin(), src.end());
        std::remove(path.c_str());
        return {src, dst};
    }

    void DoRun() override {
        if (!Registry().Has("aodv")) RegisterStockArms();
        const std::string stem = "/tmp/routing-bench-wsn-" + std::to_string(getpid());
        const std::vector<std::string> field{"--nNodes=5", "--areaX=24",   "--areaY=24",
                                             "--range=35", "--time=10",    "--pause=10",
                                             "--sink=0",   "--cbrBps=512", "--runs=1",
                                             "--perf=0",   "--protocols=aodv"};
        auto with = [](std::vector<std::string> v, const std::vector<std::string>& more) {
            v.insert(v.end(), more.begin(), more.end());
            return v;
        };
        const std::vector<std::vector<std::string>> runs{
            with(field, {"--flows=5", "--dumpTrace=" + stem + "-a.tcl",
                         "--dumpFlows=" + stem + "-a.flows"}),
            with(field, {"--flows=3", "--dumpTrace=" + stem + "-b.tcl",
                         "--dumpFlows=" + stem + "-b.flows"}),
            with(field, {"--flows=5", "--energySource=1", "--energyJ=20"}),
            with(field, {"--flows=5", "--energyJ=20"}),
            with(field, {"--flows=5", "--energySource=1", "--energyJ=0.5"}),
        };
        const std::vector<ChildRun> res = RunHarnessInChildren(runs, true);
        std::remove((stem + "-a.tcl").c_str());
        std::remove((stem + "-b.tcl").c_str());
        for (std::size_t i = 0; i < res.size(); ++i) {
            NS_TEST_ASSERT_MSG_EQ(res[i].status, 0,
                                  "run " << i << " exits cleanly; stderr:\n" << res[i].errors);
        }
        const auto all = Flows(stem + "-a.flows");
        NS_TEST_ASSERT_MSG_EQ((all.first == std::vector<uint32_t>{1, 2, 3, 4}), true,
                              "--flows=nNodes: every node but the sink sends");
        NS_TEST_ASSERT_MSG_EQ((all.second == std::set<uint32_t>{0}), true, "all to the sink");
        const auto few = Flows(stem + "-b.flows");
        NS_TEST_ASSERT_MSG_EQ((few.first == std::vector<uint32_t>{1, 2}), true,
                              "--flows=3: nodes 0..2, the sink among them sending nothing");

        // ##ENERGY##: <seed> <arm> and four fields, a fifth with the battery,
        // which is the residual mean '# energy' averages.
        auto fields = [](const std::string& out) {
            std::istringstream f(MarkerLines(out, "##ENERGY## 1 aodv "));
            std::vector<std::string> tok;
            for (std::string t; f >> t;) tok.push_back(t);
            return tok;
        };
        const std::vector<std::string> on = fields(res[2].output);
        NS_TEST_ASSERT_MSG_EQ(on.size(), 8u, "with --energySource: " << res[2].output);
        NS_TEST_ASSERT_MSG_EQ(fields(res[3].output).size(), 7u, "without: the four fields");
        if (on.size() == 8u) {
            const std::string line = MarkerLines(res[2].output, "# energy aodv ");
            const std::size_t at = line.find(" resMeanJ=");
            NS_TEST_ASSERT_MSG_NE(at, std::string::npos, "'# energy' has resMeanJ");
            const double job = at == std::string::npos ? -1.0 : std::stod(line.substr(at + 10));
            // '# energy' rounds to 1 dp, ##ENERGY## to 3.
            NS_TEST_ASSERT_MSG_EQ_TOL(std::stod(on[7]), job, 0.05 + 0.0005,
                                      "the residual mean is '# energy''s");
        }
        // Depleted batteries (0.5 J, gone in about half a second): the energy
        // left is floored at nothing, though the books ran past it.
        const std::vector<std::string> dead = fields(res[4].output);
        NS_TEST_ASSERT_MSG_EQ(dead.size(), 8u, "depleted: " << res[4].output);
        if (dead.size() == 8u) {
            NS_TEST_ASSERT_MSG_GT(std::stod(dead[3]), 0.5, "the books ran past the battery");
            NS_TEST_ASSERT_MSG_GT_OR_EQ(std::stod(dead[7]), 0.0, "the residual mean is >= 0");
        }
        const std::string dline = MarkerLines(res[4].output, "# energy aodv ");
        const std::size_t dmin = dline.find(" resMinJ=");
        NS_TEST_ASSERT_MSG_NE(dmin, std::string::npos, "'# energy' has resMinJ");
        if (dmin != std::string::npos) {
            NS_TEST_ASSERT_MSG_GT_OR_EQ(std::stod(dline.substr(dmin + 9)), 0.0,
                                        "no node holds less than nothing: " << dline);
        }
    }
};

// Set the Buildings attribute to argv[1] and nothing else: a malformed list
// aborts, so the test runs this in a child process.
int SetBuildingsMain(int, char** argv) {
    CreateObject<UrbanObstacleShadowingLossModel>()->SetAttribute("Buildings",
                                                                  StringValue(argv[1]));
    return 0;
}

// --propagation=urban's building loss against hand-computed lines (#164). The
// lines on a street grid are in urban-obstacle-cases.txt, which the preflight's
// copy of the model is tested on too (python/tests/test_scenario_check.py).
class UrbanObstacleLossTest : public TestCase {
public:
    UrbanObstacleLossTest()
        : TestCase("urban: the building loss of hand-computed lines, both ways, and the "
                   "building list's parser (#164)") {}

private:
    static constexpr double kTol = 1e-9;

    // The loss of a -> b, and that b -> a and the received power agree with it.
    double Loss(Ptr<UrbanObstacleShadowingLossModel> model, const Vector& a, const Vector& b) {
        const double loss = model->ObstacleLossDb(a, b);
        NS_TEST_EXPECT_MSG_EQ_TOL(model->ObstacleLossDb(b, a), loss, kTol,
                                  "the loss is the same both ways: " << a << " " << b);
        auto na = CreateObject<ConstantPositionMobilityModel>();
        auto nb = CreateObject<ConstantPositionMobilityModel>();
        na->SetPosition(a);
        nb->SetPosition(b);
        NS_TEST_EXPECT_MSG_EQ_TOL(model->CalcRxPower(16.0, na, nb), 16.0 - loss, kTol,
                                  "the loss comes off the received power: " << a << " " << b);
        return loss;
    }

    void DoRun() override {
        const std::string path = std::string(NS_TEST_SOURCEDIR) + "/urban-obstacle-cases.txt";
        std::ifstream in(path);
        NS_TEST_ASSERT_MSG_EQ(in.is_open(), true, "cannot read " << path);
        // The file's defaults must be the attributes' own; then every line again
        // with other losses, so a constant in the code cannot pass for an attribute.
        double dbPerCut = -1.0, dbPerMeter = -1.0;
        const double otherCut = 2.5, otherMeter = 0.125;
        std::size_t cases = 0;
        std::string line;
        while (std::getline(in, line)) {
            if (line.empty() || line[0] == '#') continue;
            std::istringstream f(line);
            if (line.rfind("defaults ", 0) == 0) {
                std::string word;
                f >> word >> dbPerCut >> dbPerMeter;
                continue;
            }
            double areaX, areaY, street, walls, metres;
            uint32_t blocksX, blocksY;
            Vector a, b;
            f >> areaX >> areaY >> blocksX >> blocksY >> street >> a.x >> a.y >> b.x >> b.y >>
                walls >> metres;
            NS_TEST_ASSERT_MSG_EQ(f.fail(), false, "malformed case: " << line);
            auto model = CreateObject<UrbanObstacleShadowingLossModel>();
            model->SetAttribute("AreaX", DoubleValue(areaX));
            model->SetAttribute("AreaY", DoubleValue(areaY));
            model->SetAttribute("BlocksX", UintegerValue(blocksX));
            model->SetAttribute("BlocksY", UintegerValue(blocksY));
            model->SetAttribute("StreetWidth", DoubleValue(street));
            NS_TEST_EXPECT_MSG_EQ_TOL(Loss(model, a, b), walls * dbPerCut + metres * dbPerMeter,
                                      kTol, "default losses: " << line);
            model->SetAttribute("DbPerCut", DoubleValue(otherCut));
            model->SetAttribute("DbPerMeter", DoubleValue(otherMeter));
            NS_TEST_EXPECT_MSG_EQ_TOL(Loss(model, a, b), walls * otherCut + metres * otherMeter,
                                      kTol, "DbPerCut 2.5, DbPerMeter 0.125: " << line);
            ++cases;
        }
        NS_TEST_ASSERT_MSG_GT(cases, 0u, "no case in " << path);

        // An explicit list replaces the grid. Two buildings, 100..200 and 300..350 m
        // along x: the line at y = 50 cuts four walls and runs 150 m inside.
        auto model = CreateObject<UrbanObstacleShadowingLossModel>();
        const Vector west(0, 50, 0), east(400, 50, 0);
        const double grid = Loss(model, west, east);
        const std::string two = "100,0,200,100; 300,0,350,100;";
        model->SetAttribute("Buildings", StringValue(two));
        NS_TEST_EXPECT_MSG_EQ_TOL(Loss(model, west, east), 4 * dbPerCut + 150 * dbPerMeter, kTol,
                                  "two listed buildings");
        NS_TEST_EXPECT_MSG_EQ_TOL(Loss(model, Vector(150, 50, 0), Vector(250, 50, 0)),
                                  dbPerCut + 50 * dbPerMeter, kTol, "from inside one, out");
        NS_TEST_EXPECT_MSG_EQ_TOL(Loss(model, Vector(0, 150, 0), Vector(400, 150, 0)), 0.0, kTol,
                                  "past both: the grid's own blocks are gone");
        StringValue back;
        model->GetAttribute("Buildings", back);
        NS_TEST_EXPECT_MSG_EQ(back.Get(), two, "the attribute reads back as given");
        for (const std::string empty : {"", " ; "}) {
            model->SetAttribute("Buildings", StringValue(empty));
            NS_TEST_EXPECT_MSG_EQ_TOL(Loss(model, west, east), grid, kTol,
                                      "an empty list is the street grid: '" << empty << "'");
        }

        // Each malformed list stops the run and names the building at fault.
        const std::vector<std::pair<std::string, std::string>> bad{
            {"100,0,200", "100 0 200"},
            {"100,0,200,x", "100 0 200 x"},
            {"200,0,100,100", "200 0 100 100"},
            {"100,100,200,100", "100 100 200 100"},
            {"100,0,200,100;300,0,250,100", "300 0 250 100"},
        };
        std::vector<std::vector<std::string>> runs{{two}};
        for (const auto& [spec, item] : bad) runs.push_back({spec});
        const std::vector<ChildRun> res =
            RunHarnessInChildren(runs, true, &SetBuildingsMain, "set-buildings");
        NS_TEST_EXPECT_MSG_EQ(res[0].status, 0, "a valid list is accepted: " << res[0].errors);
        for (std::size_t i = 0; i < bad.size(); ++i) {
            NS_TEST_EXPECT_MSG_NE(res[i + 1].status, 0, "refused: " << bad[i].first);
            NS_TEST_EXPECT_MSG_NE(
                res[i + 1].errors.find("--buildings: '" + bad[i].second +
                                       "' is not 'xmin,ymin,xmax,ymax'"),
                std::string::npos,
                "the message names the building: " << bad[i].first << ": " << res[i + 1].errors);
        }
    }
};

class RoutingBenchTestSuite : public TestSuite {
public:
    RoutingBenchTestSuite() : TestSuite("routing-bench", BENCH_TEST_TYPE_UNIT) {
        AddTestCase(new RegistryRulesTest, BENCH_TEST_QUICK);
        AddTestCase(new DefaultHooksTest, BENCH_TEST_QUICK);
        AddTestCase(new StockArmsTest, BENCH_TEST_QUICK);
        AddTestCase(new ArmIsolationTest, BENCH_TEST_QUICK);
        AddTestCase(new IcmpNoRouteGuardTest, BENCH_TEST_QUICK);
        AddTestCase(new AodvPartitionGuardTest, BENCH_TEST_QUICK);
        AddTestCase(new AodvRelayIcmpVetoTest, BENCH_TEST_QUICK);
        AddTestCase(new AodvIcmpModeConfigTest, BENCH_TEST_QUICK);
        AddTestCase(new DeviceStreamLayoutTest, BENCH_TEST_QUICK);
        AddTestCase(new PlacementStreamTest, BENCH_TEST_QUICK);
        AddTestCase(new LivelockWatchTest, BENCH_TEST_QUICK);
        AddTestCase(new FailuresTest, BENCH_TEST_QUICK);
        AddTestCase(new AttackersTest, BENCH_TEST_QUICK);
        AddTestCase(new HopsPerSeedTest, BENCH_TEST_QUICK);
        AddTestCase(new IslGridTest, BENCH_TEST_QUICK);
#ifdef ROUTING_BENCH_LEO
        AddTestCase(new LeoWalkerTest, BENCH_TEST_QUICK);
#endif
        AddTestCase(new OwnHeaderRouteTest, BENCH_TEST_QUICK);
        AddTestCase(new FateEveryArmTest, BENCH_TEST_QUICK);
        AddTestCase(new ArmBookedFateTest, BENCH_TEST_QUICK);
        AddTestCase(new EnergySourceTest, BENCH_TEST_QUICK);
        AddTestCase(new WsnConvergecastTest, BENCH_TEST_QUICK);
        AddTestCase(new UrbanObstacleLossTest, BENCH_TEST_QUICK);
    }
};

static RoutingBenchTestSuite g_routingBenchTestSuite;

}  // namespace bench
}  // namespace ns3
