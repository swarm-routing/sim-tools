// Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
// SPDX-License-Identifier: GPL-2.0-only
//
// NS3-008 reproducer (swarm-routing/sim-tools#510, ns3-rcapa-aodv-icmp-flood.md):
// since ns-3.49 a forwarding node answers every no-route failure with an ICMP
// Destination Unreachable (Ipv4L3Protocol::SendIcmpNoRoute). Under AODV a
// relay that cannot forward another host's data packet already sends a RERR
// (RFC 3561 6.11); the ICMP error on top of it needs a route back to the
// source, and the route discoveries it causes cost delivery.
//
// A near-static MANET: --nNodes nodes placed uniformly in --areaX x --areaY m,
// random waypoint at U(0, --speed) m/s with a --pause s pause (1000 s: each
// node makes one leg and stops), 802.11b ad hoc at a constant 2 Mbit/s,
// two-ray ground propagation (or a --range m disk), stock AODV
// (AodvHelper defaults). --flows CBR flows, node i to node nNodes-1-i, 64-byte
// UDP datagrams every 0.25 s (2048 bit/s) from a random start in [1, 2) s,
// for --time s. The program prints one line:
//
//   NS3-008 sent=S delivered=D pdr=P noRoute=N icmpUnreach=U livelock=0|1
//
// noRoute: no-route drops on Ipv4L3Protocol's "Drop" trace (DROP_NO_ROUTE
// and DROP_ROUTE_ERROR); icmpUnreach: ICMP Destination Unreachable messages
// a node originated ("SendOutgoing"). On ns-3.48 icmpUnreach is 0.
//
// Stock ns-3.49 AODV livelocks on such a topology (NS3-001, nsnam/ns-3-dev#1408):
// apply nsnam/ns-3-dev!3101 first (sim-tools ns3/patches/apply.sh <tree> NS3-001),
// which stops the livelocking errors and keeps the ones this program
// measures. A watch stops the run if 10000 route-error drops happen at one
// simulated instant and prints livelock=1.
//
// Stock ns-3 only (core, network, internet, wifi, mobility, propagation, aodv):
//   cp aodv-icmp-flood.cc <ns-3>/scratch/
//   ./ns3 build scratch/aodv-icmp-flood
//   ./ns3 run --no-build "scratch/aodv-icmp-flood --RngRun=1"

#include "ns3/aodv-module.h"
#include "ns3/core-module.h"
#include "ns3/icmpv4.h"
#include "ns3/internet-module.h"
#include "ns3/mobility-module.h"
#include "ns3/network-module.h"
#include "ns3/propagation-module.h"
#include "ns3/wifi-module.h"

#include <iomanip>
#include <iostream>
#include <sstream>

using namespace ns3;

namespace
{

constexpr uint16_t kPort = 9;

uint64_t g_sent = 0;
uint64_t g_delivered = 0;
uint64_t g_noRoute = 0;
uint64_t g_icmpUnreach = 0;
Time g_instant;
uint32_t g_atInstant = 0;
bool g_livelock = false;

void
Drop(const Ipv4Header&,
     Ptr<const Packet>,
     Ipv4L3Protocol::DropReason reason,
     Ptr<Ipv4>,
     uint32_t)
{
    if (reason != Ipv4L3Protocol::DROP_NO_ROUTE && reason != Ipv4L3Protocol::DROP_ROUTE_ERROR)
    {
        return;
    }
    ++g_noRoute;
    if (Simulator::Now() != g_instant)
    {
        g_instant = Simulator::Now();
        g_atInstant = 0;
    }
    if (++g_atInstant == 10000)
    {
        g_livelock = true;
        Simulator::Stop();
    }
}

// The originator's hand-over to IP: the packet starts with the ICMP header.
void
SendOutgoing(const Ipv4Header& ip, Ptr<const Packet> p, uint32_t)
{
    if (ip.GetProtocol() != Icmpv4L4Protocol::PROT_NUMBER || p->GetSize() == 0)
    {
        return;
    }
    uint8_t type = 0;
    p->CopyData(&type, 1);
    if (type == Icmpv4Header::ICMPV4_DEST_UNREACH)
    {
        ++g_icmpUnreach;
    }
}

void
Receive(Ptr<Socket> s)
{
    while (s->Recv())
    {
        ++g_delivered;
    }
}

void
Send(Ptr<Socket> s, Ipv4Address to, Time stop)
{
    if (Simulator::Now() >= stop)
    {
        return;
    }
    s->SendTo(Create<Packet>(64), 0, InetSocketAddress(to, kPort));
    ++g_sent;
    Simulator::Schedule(Seconds(0.25), &Send, s, to, stop);
}

} // namespace

int
main(int argc, char* argv[])
{
    uint32_t nNodes = 100;
    uint32_t flows = 20;
    double time = 300;
    double areaX = 3000;
    double areaY = 1000;
    double range = 0;
    double speed = 10;
    double pause = 1000;
    CommandLine cmd(__FILE__);
    cmd.AddValue("speed", "Random-waypoint maximum speed (m/s); speeds are U(0, speed)", speed);
    cmd.AddValue("pause", "Random-waypoint pause (s)", pause);
    cmd.AddValue("nNodes", "Number of nodes", nNodes);
    cmd.AddValue("flows", "Number of CBR flows (node i to node nNodes-1-i)", flows);
    cmd.AddValue("time", "Simulated time (s)", time);
    cmd.AddValue("areaX", "Field width (m)", areaX);
    cmd.AddValue("areaY", "Field height (m)", areaY);
    cmd.AddValue("range", "Disk radio range (m); 0 (default): two-ray ground", range);
    cmd.Parse(argc, argv);

    NodeContainer nodes;
    nodes.Create(nNodes);

    MobilityHelper mobility;
    Ptr<RandomRectanglePositionAllocator> place = CreateObject<RandomRectanglePositionAllocator>();
    Ptr<UniformRandomVariable> x = CreateObject<UniformRandomVariable>();
    x->SetAttribute("Max", DoubleValue(areaX));
    Ptr<UniformRandomVariable> y = CreateObject<UniformRandomVariable>();
    y->SetAttribute("Max", DoubleValue(areaY));
    place->SetX(x);
    place->SetY(y);
    mobility.SetPositionAllocator(place);
    std::ostringstream speedVar;
    speedVar << "ns3::UniformRandomVariable[Min=0|Max=" << speed << "]";
    std::ostringstream pauseVar;
    pauseVar << "ns3::ConstantRandomVariable[Constant=" << pause << "]";
    mobility.SetMobilityModel("ns3::RandomWaypointMobilityModel",
                              "Speed",
                              StringValue(speedVar.str()),
                              "Pause",
                              StringValue(pauseVar.str()),
                              "PositionAllocator",
                              PointerValue(place));
    mobility.Install(nodes);

    WifiHelper wifi;
    wifi.SetStandard(WIFI_STANDARD_80211b);
    wifi.SetRemoteStationManager("ns3::ConstantRateWifiManager",
                                 "DataMode",
                                 StringValue("DsssRate2Mbps"),
                                 "ControlMode",
                                 StringValue("DsssRate1Mbps"));
    YansWifiChannelHelper channel;
    channel.SetPropagationDelay("ns3::ConstantSpeedPropagationDelayModel");
    if (range > 0)
    {
        channel.AddPropagationLoss("ns3::RangePropagationLossModel",
                                   "MaxRange",
                                   DoubleValue(range));
    }
    else
    {
        // Two-ray ground at 2.4 GHz, antennas 1.5 m up: the range follows the
        // PHY's default transmit power and sensitivity, and links near its
        // edge are lossy.
        channel.AddPropagationLoss("ns3::TwoRayGroundPropagationLossModel",
                                   "Frequency",
                                   DoubleValue(2.4e9),
                                   "HeightAboveZ",
                                   DoubleValue(1.5));
    }
    YansWifiPhyHelper phy;
    phy.SetChannel(channel.Create());
    WifiMacHelper mac;
    mac.SetType("ns3::AdhocWifiMac");
    NetDeviceContainer devices = wifi.Install(phy, mac, nodes);

    AodvHelper aodv;
    InternetStackHelper internet;
    internet.SetRoutingHelper(aodv);
    internet.Install(nodes);
    Ipv4AddressHelper addresses("10.0.0.0", "255.255.0.0");
    Ipv4InterfaceContainer ifs = addresses.Assign(devices);

    for (uint32_t i = 0; i < nNodes; ++i)
    {
        Ptr<Ipv4L3Protocol> l3 = nodes.Get(i)->GetObject<Ipv4L3Protocol>();
        l3->TraceConnectWithoutContext("Drop", MakeCallback(&Drop));
        l3->TraceConnectWithoutContext("SendOutgoing", MakeCallback(&SendOutgoing));
    }

    Ptr<UniformRandomVariable> start = CreateObject<UniformRandomVariable>();
    start->SetAttribute("Min", DoubleValue(1.0));
    start->SetAttribute("Max", DoubleValue(2.0));
    for (uint32_t f = 0; f < flows && f < nNodes / 2; ++f)
    {
        const uint32_t dst = nNodes - 1 - f;
        Ptr<Socket> rx = Socket::CreateSocket(nodes.Get(dst), UdpSocketFactory::GetTypeId());
        rx->Bind(InetSocketAddress(Ipv4Address::GetAny(), kPort));
        rx->SetRecvCallback(MakeCallback(&Receive));
        Ptr<Socket> tx = Socket::CreateSocket(nodes.Get(f), UdpSocketFactory::GetTypeId());
        tx->Bind();
        Simulator::ScheduleWithContext(nodes.Get(f)->GetId(),
                                       Seconds(start->GetValue()),
                                       &Send,
                                       tx,
                                       ifs.GetAddress(dst),
                                       Seconds(time));
    }

    Simulator::Stop(Seconds(time + 5));
    Simulator::Run();
    Simulator::Destroy();

    const double pdr = g_sent ? 100.0 * static_cast<double>(g_delivered) / g_sent : 0.0;
    std::cout << "NS3-008 sent=" << g_sent << " delivered=" << g_delivered << " pdr=" << std::fixed
              << std::setprecision(1) << pdr << " noRoute=" << g_noRoute
              << " icmpUnreach=" << g_icmpUnreach << " livelock=" << (g_livelock ? 1 : 0)
              << std::endl;
    return 0;
}
