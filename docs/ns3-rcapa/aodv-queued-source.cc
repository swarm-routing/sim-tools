// Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
// SPDX-License-Identifier: GPL-2.0-only
//
// NS3-009 reproducer (swarm-routing/sim-tools#570, ns3-rcapa-aodv-queued-source.md):
// AODV and DSDV rewrite the source address of a packet they queued while they
// had no route, once the route is found.
//
//    X --- S --- R --- D
//
// S has two interfaces and D is two hops behind the second, so no hello gives S
// the route beforehand. S's first packet waits for the route with the source
// address of its first interface (LoopbackRoute's guess, for which UDP or TCP
// built it) and leaves with that of the second. The program sends 1000 bytes in
// 100-byte packets and prints what D's application received, how many packets
// arrived with another source address than they were sent with, and what
// FlowMonitor counted, then a verdict:
//
//   VERDICT reproduced|not-reproduced
//
// The exit status is 0 either way. --oneInterface=1 is the control: without X
// the guess is always right. --checksum=1 turns on the IPv4, UDP and TCP
// checksums (ns-3 leaves them off). With --protocol=dsdv --transport=tcp ns-3
// may abort first, on NS3-003.
//
// Stock ns-3 only (core, network, internet, applications, flow-monitor, aodv, dsdv):
//   cp aodv-queued-source.cc <ns-3>/scratch/
//   ./ns3 build scratch/aodv-queued-source
//   ./ns3 run "scratch/aodv-queued-source --transport=tcp --checksum=1"

#include "ns3/aodv-module.h"
#include "ns3/applications-module.h"
#include "ns3/core-module.h"
#include "ns3/dsdv-module.h"
#include "ns3/flow-monitor-module.h"
#include "ns3/internet-module.h"
#include "ns3/network-module.h"

#include <iostream>
#include <map>
#include <string>

using namespace ns3;

int
main(int argc, char* argv[])
{
    std::string protocol = "aodv";
    std::string transport = "udp";
    bool checksum = false;
    bool oneInterface = false; // the control: S has the link to R only
    CommandLine cmd(__FILE__);
    cmd.AddValue("protocol", "aodv | dsdv", protocol);
    cmd.AddValue("transport", "udp | tcp", transport);
    cmd.AddValue("checksum", "compute and check IPv4/UDP/TCP checksums", checksum);
    cmd.AddValue("oneInterface", "control: S has one interface", oneInterface);
    cmd.Parse(argc, argv);
    GlobalValue::Bind("ChecksumEnabled", BooleanValue(checksum));

    Ptr<Node> s = CreateObject<Node>();
    Ptr<Node> x = CreateObject<Node>();
    Ptr<Node> r = CreateObject<Node>();
    Ptr<Node> d = CreateObject<Node>();
    InternetStackHelper stack;
    AodvHelper aodv;
    DsdvHelper dsdv;
    if (protocol == "dsdv")
    {
        stack.SetRoutingHelper(dsdv);
    }
    else
    {
        stack.SetRoutingHelper(aodv);
    }
    stack.Install(NodeContainer(NodeContainer(s, x, r), d));
    SimpleNetDeviceHelper link;
    link.SetChannel("ns3::SimpleChannel", "Delay", TimeValue(MilliSeconds(1)));
    Ipv4AddressHelper address;
    if (!oneInterface)
    {
        address.SetBase("10.0.1.0", "255.255.255.0");
        address.Assign(link.Install(NodeContainer(s, x)));
    }
    address.SetBase("10.0.2.0", "255.255.255.0");
    address.Assign(link.Install(NodeContainer(s, r)));
    address.SetBase("10.0.3.0", "255.255.255.0");
    const Ipv4Address dst = address.Assign(link.Install(NodeContainer(r, d))).GetAddress(1);

    uint32_t received = 0;
    Time first; // the first arrival at the application
    std::map<uint64_t, Ipv4Address> sentFrom; // packet uid -> source at the first send
    uint32_t rewritten = 0;
    auto ours = [&](const Ipv4Header& ip) { return ip.GetDestination() == dst; };
    const uint8_t proto = transport == "tcp" ? 6 : 17;
    s->GetObject<Ipv4L3Protocol>()->TraceConnectWithoutContext(
        "SendOutgoing",
        Callback<void, const Ipv4Header&, Ptr<const Packet>, uint32_t>(
            [&](const Ipv4Header& ip, Ptr<const Packet> p, uint32_t) {
                if (ours(ip) && ip.GetProtocol() == proto)
                {
                    sentFrom.emplace(p->GetUid(), ip.GetSource());
                }
            }));
    d->GetObject<Ipv4L3Protocol>()->TraceConnectWithoutContext(
        "LocalDeliver",
        Callback<void, const Ipv4Header&, Ptr<const Packet>, uint32_t>(
            [&](const Ipv4Header& ip, Ptr<const Packet> p, uint32_t) {
                auto it = sentFrom.find(p->GetUid());
                if (it != sentFrom.end() && it->second != ip.GetSource())
                {
                    ++rewritten;
                    std::cout << Simulator::Now().As(Time::S) << " uid " << p->GetUid()
                              << " sent from " << it->second << " arrives from "
                              << ip.GetSource() << "\n";
                }
            }));

    const uint16_t port = 5000;
    const uint32_t packets = 10;
    const std::string factory =
        transport == "tcp" ? "ns3::TcpSocketFactory" : "ns3::UdpSocketFactory";
    PacketSinkHelper sinkHelper(factory, InetSocketAddress(Ipv4Address::GetAny(), port));
    ApplicationContainer sink = sinkHelper.Install(d);
    sink.Get(0)->TraceConnectWithoutContext(
        "Rx",
        Callback<void, Ptr<const Packet>, const Address&>(
            [&](Ptr<const Packet> p, const Address&) {
                first = received ? first : Simulator::Now();
                received += p->GetSize();
            }));
    OnOffHelper source(factory, InetSocketAddress(dst, port));
    source.SetAttribute("OnTime", StringValue("ns3::ConstantRandomVariable[Constant=1]"));
    source.SetAttribute("OffTime", StringValue("ns3::ConstantRandomVariable[Constant=0]"));
    source.SetAttribute("PacketSize", UintegerValue(100));
    source.SetAttribute("DataRate", StringValue("8kbps")); // 10 packets/s
    source.SetAttribute("MaxBytes", UintegerValue(100 * packets));
    // DSDV: before the first update reaches S, or nothing is queued.
    source.Install(s).Start(protocol == "dsdv" ? MilliSeconds(1) : Seconds(1));

    FlowMonitorHelper fm;
    Ptr<FlowMonitor> monitor = fm.InstallAll();
    Simulator::Stop(Seconds(60));
    Simulator::Run();
    uint32_t fmRx = 0;
    auto classifier = DynamicCast<Ipv4FlowClassifier>(fm.GetClassifier());
    for (const auto& [id, st] : monitor->GetFlowStats())
    {
        if (classifier->FindFlow(id).destinationPort == port)
        {
            fmRx += st.rxPackets;
        }
    }
    std::cout << protocol << " " << transport << " checksum=" << checksum
              << " interfaces=" << (oneInterface ? 1 : 2) << ": application received "
              << received / 100 << " of " << packets << " packets, rewritten " << rewritten
              << ", FlowMonitor received " << fmRx << ", first arrival "
              << (received ? first.GetSeconds() : -1) << " s"
              << "\nVERDICT " << (rewritten ? "reproduced" : "not-reproduced") << "\n";
    Simulator::Destroy();
    return 0;
}
