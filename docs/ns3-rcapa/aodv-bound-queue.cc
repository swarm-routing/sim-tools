// Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
// SPDX-License-Identifier: GPL-2.0-only
//
// NS3-012 reproducer (swarm-routing/sim-tools#585, ns3-rcapa-aodv-bound-queue.md):
// AODV and DSDV stop sending the packets queued for a destination at the first
// one that is bound to another interface than the route's.
//
//    X --- S --- R --- D
//
// S has two interfaces and D is two hops behind the second. While S has no
// route to D, a socket bound to the interface towards X sends one packet to D,
// then an ordinary socket sends four. The bound packet cannot go out. The four
// others should arrive as soon as the route is found.
//
//   VERDICT reproduced|not-reproduced
//
// "reproduced" means that some of the four did not arrive within 2 s. The exit
// status is 0 either way. --bound=0 is the control: the first socket is not
// bound, and its packet arrives as well. --later=1 sends one more packet from
// the ordinary socket at 10 s, which can release those still in the queue.
//
// Stock ns-3 only (core, network, internet, aodv, dsdv):
//   cp aodv-bound-queue.cc <ns-3>/scratch/
//   cd <ns-3>
//   ./ns3 build scratch/aodv-bound-queue
//   ./ns3 run "scratch/aodv-bound-queue --bound=1"

#include "ns3/aodv-module.h"
#include "ns3/core-module.h"
#include "ns3/dsdv-module.h"
#include "ns3/internet-module.h"
#include "ns3/network-module.h"

#include <iostream>
#include <string>

using namespace ns3;

int
main(int argc, char* argv[])
{
    std::string protocol = "aodv";
    bool bound = true;
    bool later = false;
    CommandLine cmd(__FILE__);
    cmd.AddValue("protocol", "aodv | dsdv", protocol);
    cmd.AddValue("bound", "bind the first socket to the interface towards X", bound);
    cmd.AddValue("later", "send one more packet at 10 s", later);
    cmd.Parse(argc, argv);
    // Keep the whole burst while ARP resolves the next hop (the default keeps 3).
    Config::SetDefault("ns3::ArpCache::PendingQueueSize", UintegerValue(100));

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
    address.SetBase("10.0.1.0", "255.255.255.0");
    NetDeviceContainer toX = link.Install(NodeContainer(s, x));
    address.Assign(toX);
    address.SetBase("10.0.2.0", "255.255.255.0");
    address.Assign(link.Install(NodeContainer(s, r)));
    address.SetBase("10.0.3.0", "255.255.255.0");
    const Ipv4Address dst = address.Assign(link.Install(NodeContainer(r, d))).GetAddress(1);

    const uint16_t port = 5000;
    uint32_t fromFirst = 0;
    uint32_t fromSecond = 0;
    uint32_t inTime = 0; // of the second socket's four, within 2 s
    Ptr<Socket> sink = Socket::CreateSocket(d, UdpSocketFactory::GetTypeId());
    sink->Bind(InetSocketAddress(Ipv4Address::GetAny(), port));
    sink->SetRecvCallback(Callback<void, Ptr<Socket>>([&](Ptr<Socket> socket) {
        while (Ptr<Packet> p = socket->Recv())
        {
            // The first socket's packet has 200 bytes, the second's have 100.
            ++(p->GetSize() == 200 ? fromFirst : fromSecond);
            inTime += p->GetSize() == 100 && Simulator::Now() < Seconds(3);
            std::cout << Simulator::Now().As(Time::S) << " D received " << p->GetSize()
                      << " bytes\n";
        }
    }));

    Ptr<Socket> first = Socket::CreateSocket(s, UdpSocketFactory::GetTypeId());
    first->Bind();
    if (bound)
    {
        first->BindToNetDevice(toX.Get(0));
    }
    Ptr<Socket> second = Socket::CreateSocket(s, UdpSocketFactory::GetTypeId());
    second->Bind();
    auto send = [&](Ptr<Socket> from, uint32_t size) {
        from->SendTo(Create<Packet>(size), 0, InetSocketAddress(dst, port));
    };
    // DSDV: before the first update reaches S, or nothing is queued.
    const Time start = protocol == "dsdv" ? MilliSeconds(1) : Seconds(1);
    Simulator::Schedule(start, [&]() { send(first, 200); });
    for (int i = 0; i < 4; ++i)
    {
        Simulator::Schedule(start + MicroSeconds(i + 1), [&]() { send(second, 100); });
    }
    if (later)
    {
        Simulator::Schedule(Seconds(10), [&]() { send(second, 100); });
    }
    Simulator::Stop(Seconds(60));
    Simulator::Run();
    std::cout << protocol << " bound=" << bound << " later=" << later << ": D received "
              << fromFirst << " of 1 packet from the first socket, " << fromSecond << " of "
              << (later ? 5 : 4) << " from the second, " << inTime << " of its first 4 in time"
              << "\nVERDICT " << (inTime < 4 ? "reproduced" : "not-reproduced") << "\n";
    Simulator::Destroy();
    return 0;
}
