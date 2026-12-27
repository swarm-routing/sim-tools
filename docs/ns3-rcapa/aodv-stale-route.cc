// Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
// SPDX-License-Identifier: GPL-2.0-only
//
// NS3-011 reproducer (swarm-routing/sim-tools#577, ns3-rcapa-aodv-stale-route.md):
// stock AODV leaves a lost destination's sequence number as it is when a route
// breaks, so the node that lost the route can accept an older one, and a
// routing loop closes.
//
// Five ad hoc Wi-Fi nodes with a fixed loss per pair, stock AODV:
//
//   A -- B -- C -- D     E comes into range of A and C at 8 s
//
// A sends to D from 5 s. At 10 s the link C-D breaks; every RERR that would
// reach B is lost (--lose=0: received). C sends to D from 13 s. The program
// prints the routing tables of A, B, C and E at 9.9 s and 14.5 s, then
//
//   RESULT packets=N most_times_C_sent_one_packet=M ttl_expired=T
//   VERDICT reproduced|not-reproduced
//
// "reproduced" means that a packet C originated came back and C sent it again
// (M > 1). The exit status is 0 either way.
//
// Stock ns-3 only (core, network, internet, applications, wifi, mobility,
// propagation, aodv):
//   cp aodv-stale-route.cc <ns-3>/scratch/
//   cd <ns-3>
//   ./ns3 build scratch/aodv-stale-route
//   ./ns3 run scratch/aodv-stale-route

#include "ns3/aodv-module.h"
#include "ns3/applications-module.h"
#include "ns3/core-module.h"
#include "ns3/internet-module.h"
#include "ns3/mobility-module.h"
#include "ns3/network-module.h"
#include "ns3/propagation-module.h"
#include "ns3/wifi-module.h"
#include <iostream>
#include <map>
using namespace ns3;
enum { A, B, C, D, E, N };
static Ptr<MatrixPropagationLossModel> loss;
static NodeContainer n;
static void Link(int x, int y, bool up)
{
    loss->SetLoss(n.Get(x)->GetObject<MobilityModel>(), n.Get(y)->GetObject<MobilityModel>(), up ? 50 : 300);
}
class DropRerr : public ErrorModel
{
  public:
    static TypeId GetTypeId()
    {
        static TypeId t = TypeId("DropRerr").SetParent<ErrorModel>().AddConstructor<DropRerr>();
        return t;
    }
  private:
    bool DoCorrupt(Ptr<Packet> p) override
    {
        uint8_t f[63];
        auto got = p->CopyData(f, 63); // [MAC header 24 or 26,] LLC 8, IP 20, UDP 8, AODV type
        bool rerr = false;
        for (uint32_t h : {8, 32, 34}) // ns-3.49 passes the frame body
        {
            const uint8_t* b = f + h;
            rerr = rerr || (got > h + 28 && b[0] == 0x45 && b[9] == 17 && b[22] == 0x02 && b[23] == 0x8e && b[28] == 3);
        }
        if (!rerr)
            return false;
        std::cout << Simulator::Now().GetSeconds() << " s: a RERR to B is lost\n";
        return true;
    }
    void DoReset() override {}
};
static std::map<uint64_t, int> visits; // times C sends one packet of its own
static int ttlDrops = 0;
static void Tx(Ptr<const Packet> p, Ptr<Ipv4>, uint32_t)
{
    Ipv4Header h; auto q = p->Copy(); q->RemoveHeader(h);
    UdpHeader u; q->PeekHeader(u);
    if (h.GetProtocol() == 17 && u.GetDestinationPort() == 10) visits[p->GetUid()]++;
}
static void Drop(const Ipv4Header&, Ptr<const Packet>, Ipv4L3Protocol::DropReason r, Ptr<Ipv4>, uint32_t)
{
    if (r == Ipv4L3Protocol::DROP_TTL_EXPIRED) ttlDrops++;
}
int main(int argc, char** argv)
{
    bool lose = true; CommandLine cmd; cmd.AddValue("lose", "lose C's RERR to B", lose); cmd.Parse(argc, argv);
    n.Create(N);
    MobilityHelper().Install(n);
    loss = CreateObject<MatrixPropagationLossModel>();
    auto ch = CreateObject<YansWifiChannel>();
    ch->SetPropagationLossModel(loss);
    ch->SetPropagationDelayModel(CreateObject<ConstantSpeedPropagationDelayModel>());
    YansWifiPhyHelper phy; phy.SetChannel(ch);
    WifiMacHelper mac; mac.SetType("ns3::AdhocWifiMac");
    WifiHelper wifi; wifi.SetStandard(WIFI_STANDARD_80211a);
    wifi.SetRemoteStationManager("ns3::ConstantRateWifiManager", "DataMode", StringValue("OfdmRate6Mbps"));
    auto nd = wifi.Install(phy, mac, n);
    for (int i = 0; i < N; i++) for (int j = i + 1; j < N; j++) Link(i, j, false);
    Link(A, B, true); Link(B, C, true); Link(C, D, true);
    AodvHelper aodv; InternetStackHelper in; in.SetRoutingHelper(aodv); in.Install(n);
    Ipv4AddressHelper ip("10.0.0.0", "255.255.255.0"); auto ifs = ip.Assign(nd);
    auto cbr = [&](int from, int port, double a, double b) {
        OnOffHelper o("ns3::UdpSocketFactory", InetSocketAddress(ifs.GetAddress(D), port));
        o.SetConstantRate(DataRate("4096bps"), 64);
        auto x = o.Install(n.Get(from)); x.Start(Seconds(a)); x.Stop(Seconds(b)); };
    cbr(A, 9, 5, 16); // keeps A's and B's routes in use
    cbr(C, 10, 13, 16);
    Simulator::Schedule(Seconds(8), [] { Link(A, E, true); Link(E, C, true); });
    auto err = CreateObject<DropRerr>();
    if (lose) DynamicCast<WifiNetDevice>(nd.Get(B))->GetPhy()->SetPostReceptionErrorModel(err);
    Simulator::Schedule(Seconds(10), [] { std::cout << "10 s: C-D breaks\n"; Link(C, D, false); });
    n.Get(C)->GetObject<Ipv4L3Protocol>()->TraceConnectWithoutContext("Tx", MakeCallback(&Tx));
    Config::ConnectWithoutContext("/NodeList/*/$ns3::Ipv4L3Protocol/Drop", MakeCallback(&Drop));
    auto out = Create<OutputStreamWrapper>(&std::cout);
    for (int i : {A, B, C, E}) for (double t : {9.9, 14.5})
        aodv.PrintRoutingTableAt(Seconds(t), n.Get(i), out);
    Simulator::Stop(Seconds(20)); Simulator::Run();
    int most = 0; for (auto [u, c] : visits) most = std::max(most, c);
    std::cout << "RESULT packets=" << visits.size() << " most_times_C_sent_one_packet=" << most
              << " ttl_expired=" << ttlDrops << "\n"
              << "VERDICT " << (most > 1 ? "reproduced" : "not-reproduced") << "\n";
    Simulator::Destroy();
}
