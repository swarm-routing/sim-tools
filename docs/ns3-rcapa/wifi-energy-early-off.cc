// Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
// SPDX-License-Identifier: GPL-2.0-only
//
// NS3-006 reproducer (swarm-routing/sim-tools#480, ns3-rcapa-wifi-energy-early-off.md):
// WifiRadioEnergyModel switches itself OFF before its BasicEnergySource
// reaches the low-battery threshold, so no depletion callback runs and the
// source stops draining.
//
// Two static nodes 10 m apart, 802.11b ad hoc (YansWifiChannelHelper::Default,
// constant 1 Mbit/s DSSS), node 0 sending one 64-byte UDP packet every 0.1 s
// to node 1 from 1 s on. Each node has a BasicEnergySource (--energyJ, 10 J,
// at 3 V) and a WifiRadioEnergyModel (TX 0.38 A, RX 0.313 A, idle, CCA-busy
// and switching 0.273 A: ns-3's defaults). The depletion callback only
// records the time, so this program does not depend on NS3-007.
//
// The source's "RemainingEnergy" trace gives the energy left; every 0.1 s the
// program reads each model's state (WifiRadioEnergyModel::GetCurrentState, a
// getter). It prints, per node, when the model went OFF, the energy its
// source held then, and when the source called the depletion callback:
//
//   NODE n=N off=T remainingAtOff=J depleted=T|never finalJ=J
//   VERDICT reproduced|not-reproduced
//
// "reproduced" means some model went OFF while its source held more than
// the low-battery threshold (10%) and the source never called the depletion
// callback; the exit status is 0 either way.
//
// Stock ns-3 only (core, network, internet, wifi, mobility, energy, applications):
//   cp wifi-energy-early-off.cc <ns-3>/scratch/
//   ./ns3 build scratch/wifi-energy-early-off
//   ./ns3 run scratch/wifi-energy-early-off

#include "ns3/applications-module.h"
#include "ns3/core-module.h"
#include "ns3/energy-module.h"
#include "ns3/internet-module.h"
#include "ns3/mobility-module.h"
#include "ns3/network-module.h"
#include "ns3/wifi-module.h"

#include <iostream>
#include <vector>

using namespace ns3;

namespace
{

struct NodeRecord
{
    double remainingJ = 0.0;
    double offAt = -1.0;
    double remainingAtOff = -1.0;
    double depletedAt = -1.0;
};

std::vector<NodeRecord> g_nodes;
std::vector<Ptr<WifiRadioEnergyModel>> g_models;

void
Poll()
{
    for (std::size_t i = 0; i < g_models.size(); ++i)
    {
        if (g_nodes[i].offAt < 0 && g_models[i]->GetCurrentState() == WifiPhyState::OFF)
        {
            g_nodes[i].offAt = Simulator::Now().GetSeconds();
            g_nodes[i].remainingAtOff = g_nodes[i].remainingJ;
        }
    }
    Simulator::Schedule(Seconds(0.1), &Poll);
}

} // namespace

int
main(int argc, char* argv[])
{
    double energyJ = 10.0;
    double time = 20.0;
    CommandLine cmd(__FILE__);
    cmd.AddValue("energyJ", "initial energy per node (J)", energyJ);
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

    BasicEnergySourceHelper sourceHelper;
    sourceHelper.Set("BasicEnergySourceInitialEnergyJ", DoubleValue(energyJ));
    sourceHelper.Set("BasicEnergySupplyVoltageV", DoubleValue(3.0));
    auto sources = sourceHelper.Install(nodes);
    WifiRadioEnergyModelHelper radioHelper;
    g_nodes.resize(2);
    for (uint32_t i = 0; i < 2; ++i)
    {
        g_nodes[i].remainingJ = energyJ;
        auto models = radioHelper.Install(devices.Get(i), sources.Get(i));
        g_models.push_back(DynamicCast<WifiRadioEnergyModel>(models.Get(0)));
        sources.Get(i)->TraceConnectWithoutContext(
            "RemainingEnergy",
            Callback<void, double, double>([i](double, double now) {
                g_nodes[i].remainingJ = now;
            }));
        // Depletion, recorded as it happens: a per-node callback on the model.
        g_models[i]->SetEnergyDepletionCallback(Callback<void>([i]() {
            if (g_nodes[i].depletedAt < 0)
            {
                g_nodes[i].depletedAt = Simulator::Now().GetSeconds();
            }
        }));
    }

    InternetStackHelper internet;
    internet.Install(nodes);
    Ipv4AddressHelper address;
    address.SetBase("10.0.0.0", "255.255.255.0");
    Ipv4InterfaceContainer ifs = address.Assign(devices);

    PacketSinkHelper sink("ns3::UdpSocketFactory", InetSocketAddress(Ipv4Address::GetAny(), 9));
    sink.Install(nodes.Get(1));
    OnOffHelper onoff("ns3::UdpSocketFactory", InetSocketAddress(ifs.GetAddress(1), 9));
    onoff.SetConstantRate(DataRate("5120bps"), 64);
    onoff.SetAttribute("StartTime", TimeValue(Seconds(1.0)));
    onoff.Install(nodes.Get(0));

    Simulator::Schedule(Seconds(0.1), &Poll);
    Simulator::Stop(Seconds(time));
    Simulator::Run();

    bool reproduced = false;
    for (uint32_t i = 0; i < 2; ++i)
    {
        const NodeRecord& n = g_nodes[i];
        std::cout << "NODE n=" << i << " off=" << n.offAt << " remainingAtOff=" << n.remainingAtOff
                  << " depleted=";
        if (n.depletedAt < 0)
        {
            std::cout << "never";
        }
        else
        {
            std::cout << n.depletedAt;
        }
        std::cout << " finalJ=" << n.remainingJ << '\n';
        if (n.offAt >= 0 && n.remainingAtOff > 0.1 * energyJ && n.depletedAt < 0)
        {
            reproduced = true;
        }
    }
    std::cout << "VERDICT " << (reproduced ? "reproduced" : "not-reproduced") << '\n';
    Simulator::Destroy();
    return 0;
}
