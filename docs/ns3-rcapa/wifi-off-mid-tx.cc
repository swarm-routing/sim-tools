// Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
// SPDX-License-Identifier: GPL-2.0-only
//
// NS3-007 reproducer (swarm-routing/sim-tools#481, ns3-rcapa-wifi-off-mid-tx.md):
// WifiPhy::SetOffMode during a transmission that expects no acknowledgment
// (a broadcast) aborts: FrameExchangeManager's end-of-TX event reads the MPDU
// that NotifyOffNow -> Reset has set to null.
//
// Two static nodes 10 m apart, 802.11b ad hoc (YansWifiChannelHelper::Default,
// constant 1 Mbit/s DSSS), node 0 broadcasting one 64-byte UDP packet every
// 0.1 s from 1 s on. At the first PHY transmission node 0 begins after
// --offAt (2 s), the program turns node 0's PHY off 100 us into it
// (WifiPhy::SetOffMode, what WifiRadioEnergyModelHelper's default depletion
// callback calls), well before the frame ends (about 1 ms at 1 Mbit/s).
//
//   OFF node=0 t=T          the PHY was turned off mid-transmission
//   VERDICT not-reproduced  the run reached its end
//
// A debug build (NS_ASSERT on) with the bug aborts before the verdict:
//   NS_ASSERT failed, cond="m_ptr", msg="Attempted to dereference zero pointer"
// from the lambda FrameExchangeManager::SendMpdu schedules: that abort is the
// reproduction. An optimized build has no assert and reads freed state.
//
// Stock ns-3 only (core, network, internet, wifi, mobility, applications):
//   cp wifi-off-mid-tx.cc <ns-3>/scratch/
//   ./ns3 build scratch/wifi-off-mid-tx
//   ./ns3 run scratch/wifi-off-mid-tx

#include "ns3/applications-module.h"
#include "ns3/core-module.h"
#include "ns3/internet-module.h"
#include "ns3/mobility-module.h"
#include "ns3/network-module.h"
#include "ns3/wifi-module.h"

#include <iostream>

using namespace ns3;

namespace
{

Ptr<WifiPhy> g_phy;
double g_offAt = 2.0;
bool g_done = false;

void
TurnOff()
{
    std::cout << "OFF node=0 t=" << Simulator::Now().GetSeconds() << std::endl;
    g_phy->SetOffMode();
}

void
TxBegin(Ptr<const Packet>, double)
{
    if (g_done || Simulator::Now().GetSeconds() < g_offAt)
    {
        return;
    }
    g_done = true;
    Simulator::Schedule(MicroSeconds(100), &TurnOff);
}

} // namespace

int
main(int argc, char* argv[])
{
    double time = 5.0;
    CommandLine cmd(__FILE__);
    cmd.AddValue("offAt", "turn node 0 off in its first transmission after this time (s)", g_offAt);
    cmd.AddValue("time", "run length (s)", time);
    cmd.Parse(argc, argv);

    NodeContainer nodes;
    nodes.Create(2);
    MobilityHelper mobility;
    Ptr<ListPositionAllocator> pos = CreateObject<ListPositionAllocator>();
    pos->Add(Vector(0, 0, 0));
    pos->Add(Vector(10, 0, 0));
    mobility.SetPositionAllocator(pos);
    mobility.SetMobilityModel("ns3::ConstantPositionMobilityModel");
    mobility.Install(nodes);

    WifiHelper wifi;
    wifi.SetStandard(WIFI_STANDARD_80211b);
    wifi.SetRemoteStationManager("ns3::ConstantRateWifiManager",
                                 "DataMode",
                                 StringValue("DsssRate1Mbps"),
                                 "ControlMode",
                                 StringValue("DsssRate1Mbps"));
    YansWifiPhyHelper phy;
    phy.SetChannel(YansWifiChannelHelper::Default().Create());
    WifiMacHelper mac;
    mac.SetType("ns3::AdhocWifiMac");
    NetDeviceContainer devices = wifi.Install(phy, mac, nodes);
    g_phy = DynamicCast<WifiNetDevice>(devices.Get(0))->GetPhy();
    g_phy->TraceConnectWithoutContext("PhyTxBegin", MakeCallback(&TxBegin));

    InternetStackHelper internet;
    internet.Install(nodes);
    Ipv4AddressHelper address;
    address.SetBase("10.0.0.0", "255.255.255.0");
    address.Assign(devices);

    PacketSinkHelper sink("ns3::UdpSocketFactory", InetSocketAddress(Ipv4Address::GetAny(), 9));
    sink.Install(nodes.Get(1));
    OnOffHelper onoff("ns3::UdpSocketFactory",
                      InetSocketAddress(Ipv4Address("10.0.0.255"), 9));
    onoff.SetConstantRate(DataRate("5120bps"), 64);
    onoff.SetAttribute("StartTime", TimeValue(Seconds(1.0)));
    onoff.Install(nodes.Get(0));

    Simulator::Stop(Seconds(time));
    Simulator::Run();
    std::cout << "VERDICT not-reproduced" << std::endl;
    Simulator::Destroy();
    return 0;
}
