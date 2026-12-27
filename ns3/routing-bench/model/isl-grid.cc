// Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
// SPDX-License-Identifier: GPL-2.0-only

/*
 * isl-grid: the ISL-grid scenario on the arm registry (sim-tools#5), moved
 * from AntHocNet's ns3/anthocnet/examples/isl-grid.cc (issue #214, satellite
 * track #192). Bare issue numbers below are AntHocNet's. The program is
 * examples/isl-grid.cc; every arm of the registry runs here, and nothing in
 * this file names one.
 *
 * A LEO inter-satellite-link mesh is conventionally abstracted as a **+Grid
 * torus**: each satellite holds two intra-plane links (fore/aft, near-constant
 * length) and two cross-plane links (port/starboard, length varying with
 * latitude). Frozen at one instant that is simply a static torus of
 * point-to-point links, which stock ns-3 can build today — no orbital
 * mechanics, no third-party satellite module, and therefore no dependency on
 * the substrate decision in #193.
 *
 * That is deliberately enough to answer the questions the satellite track is
 * actually blocked on:
 *   - does a protocol route a 4-degree, high-diameter, non-random topology?
 *   - does it hold on a node with exactly 4 ISLs, each on its own subnet?
 *   - how does control-plane cost scale with n (#207)?
 *
 * This is a *scenario*, not a module. It adds no net devices and no mobility;
 * if it ever grows either, it belongs in #195 instead.
 *
 * Issue #260: one scripted ISL break is supported (--breakLink=r1,c1,r2,c2
 * --breakAt=<s>), cutting that link's two interfaces via Ipv4::SetDown at
 * breakAt and reporting the detect/reconverge split as a "# failcell" line —
 * see the comment at the failcell globals below for exactly what each number
 * measures (and what the reconverge proxy does NOT measure).
 *
 * Issue #216 cell 1: the asymmetric-congestion cell (--corridorLoad=<rate>
 * [--corridorLoadAt=<s>]) offers background load over one of two equal-length
 * row corridors between a probe pair, and reports per run how the probe's
 * traffic split across the corridors plus the probe's own PDR/delay as a
 * "# corridor" line — see the comment at the corridor globals below for the
 * exact construction and what each number means.
 *
 * Issue #432 item 3: static irregularity (--removeLinks=r1,c1,r2,c2[;...]).
 * The named ISLs are never built — absent from t=0, both directions (a p2p
 * link IS both directions) — so the constellation has non-uniform degree and
 * genuine path-length asymmetry, unlike the 4-regular torus where every
 * alternative is equal-cost and the base cell ties every arm at the oracle
 * bound. Each quadruple must name a grid-adjacent pair (same rules as
 * --breakLink), no ISL may be removed twice, and the remaining graph must
 * stay connected — a disconnecting removal makes PDR measure connectivity,
 * not routing, so it aborts up front.
 *
 * Metrics mirror routing-compare's definitions (PDR, mean and 99th-pct delay,
 * throughput, NRL as routing-control packets over delivered data packets, plus
 * #132 byte-NRL and #57 jitter) so numbers are comparable across the two
 * harnesses. The offered-load percentiles (dOff50/dOff90) are NOT computed
 * here: they exist to expose survivorship bias under mobility-driven route
 * loss, which this static topology does not have. They are omitted rather than
 * emitted as a placeholder so nothing downstream mistakes a filler for a
 * measurement.
 *
 * Each arm runs in its own process by default (--isolateArms,
 * arm-isolation.h): stock AODV's draws follow the heap on a node with several
 * interfaces (NS3-002), which every satellite here has.
 *
 *   ./ns3 run "isl-grid --rows=10 --cols=10 --protocols=aodv,olsr"
 */

#include "arm-isolation.h"
#include "satellite-common.h"

#include "ns3/applications-module.h"
#include "ns3/core-module.h"
#include "ns3/flow-monitor-module.h"
#include "ns3/internet-module.h"
#include "ns3/ipv4-flow-classifier.h"
#include "ns3/livelock-watch.h"
#include "ns3/network-module.h"
#include "ns3/point-to-point-module.h"
#include "ns3/satellite-harness.h"
#include "ns3/udp-header.h"

#include <algorithm>
#include <cstdint>
#include <iomanip>
#include <iostream>
#include <set>
#include <sstream>
#include <type_traits>
#include <utility>
#include <vector>

using namespace ns3;
using namespace routing_bench_detail;

namespace {

// #216 cell 1: the corridor cell's background load rides this port. It is
// offered load, not traffic under measurement and not routing control, so it
// is excluded from both the data metrics (the FlowMonitor loop keeps kSatDataPort
// only) and the control counter below.
constexpr uint16_t kLoadPort = 10;

WiredMeasurement g_meas;
bool g_diag = false;

// --- scripted ISL break, detect/reconverge split (#260) ----------------------
// tDetect: break -> the protocol's first neighbour-loss event for the severed
// peer at either endpoint, observed via the protocol's RouteChanged trace
// source (destination, neighbour, added). tDetect prints "nan" for a protocol
// without that trace. For AntHocNet, with the #260
// interface-down fast path this is ~0 by construction for a SetDown-scripted
// break; disabling it (EnableMacFailureDetector=false) makes the same number
// read the detector-A hello timeout instead — the instrumentation measures
// whichever detector actually fired.
// tReconverge: break -> the LAST of the per-flow first deliveries after the
// break, maximised over all flows. This is a PROXY, not path truth: the
// harness does not know which flows crossed the broken ISL, so an unaffected
// flow contributes roughly one CBR inter-packet gap (~125 ms at the default
// 64 B / 4096 bps) and the maximum is dominated by the slowest genuinely
// re-routed flow. If no flow crossed the broken ISL, the number degenerates to
// about that gap — read it as an upper bound on re-convergence, meaningful
// only when it clearly exceeds the inter-packet gap. A flow with no delivery
// after the break has no such time and is outside the maximum: the line then
// ends in ` unrecovered=<flows>`, absent when every flow recovered.
double g_breakAt = 0.0;                  // s; 0 = no scripted break this run
double g_tDetect = -1.0;                 // s after the break; -1 = never fired
std::set<uint32_t> g_breakPeerAddrs;     // every Ipv4 address of both endpoints
std::vector<double> g_flowFirstRxAfter;  // abs time; -1 = nothing after break

void FailcellRouteChanged(Ipv4Address /*dest*/, Ipv4Address neighbor, bool added) {
    if (added || g_tDetect >= 0.0 || g_breakAt <= 0.0) return;
    const double now = Simulator::Now().GetSeconds();
    if (now < g_breakAt) return;
    if (g_breakPeerAddrs.count(neighbor.Get())) g_tDetect = now - g_breakAt;
}

void FailcellSinkRx(uint32_t flow, Ptr<const Packet>, const Address&) {
    const double now = Simulator::Now().GetSeconds();
    if (g_breakAt <= 0.0 || now < g_breakAt) return;
    if (flow < g_flowFirstRxAfter.size() && g_flowFirstRxAfter[flow] < 0.0) {
        g_flowFirstRxAfter[flow] = now;
    }
}

/// Cut one ISL: both endpoint interfaces go administratively down, which is
/// the event the adapter's non-wifi fast path (#260) keys on. A p2p device has
/// no other failure surface — its link never reports down and IP drops packets
/// to a down interface before any device trace fires.
void BreakIsl(Ptr<Ipv4> a, uint32_t ifA, Ptr<Ipv4> b, uint32_t ifB) {
    a->SetDown(ifA);
    b->SetDown(ifB);
}

// --- asymmetric-congestion cell, #216 cell 1 ---------------------------------
// "Congestion the precomputed control cannot see": two equal-length row
// corridors between probe src (0,0) and probe dst (0,cols/2) on the torus —
// east (0,0)->(0,1)->...->(0,cols/2) and west (0,0)->(0,cols-1)->...->
// (0,cols/2), each cols/2 hops. Any path leaving row 0 is at least 2 hops
// longer, so with cols even and >= 4 the shortest paths are EXACTLY the two
// corridors; a hop-count control is indifferent between them. A background
// OnOff flow (0,1) -> (0,2) on kLoadPort loads the east corridor's second
// link from corridorLoadAt onward (after route discovery has settled on the
// quiet net, so a reactive baseline has already committed).
// The path-shift signal is counted at the probe source's IP Tx trace: every
// probe data packet is classified by the interface it leaves (0,0) on —
// viaLoaded (toward (0,1)), viaClean (toward (0,cols-1)), viaOther (off-row)
// — from corridorLoadAt onward, so the pre-load phase does not dilute the
// steady-state read. Caveat: the background flow is itself routed by the
// protocol under test (real cross-traffic is), so an adaptive arm may spread
// the load as well as dodge it; the probe's counters and its own PDR/delay
// (probePdr/probeDelayMs on the "# corridor" line, whole-run) are the cell's
// verdict, not the background's path.
double g_corridorLoadAt = 0.0;  // s; counters gate on this
Ipv4Address g_corridorDst;      // probe dst canonical (first-interface) addr
uint32_t g_ifLoaded = 0;        // src interface entering the east corridor
uint32_t g_ifClean = 0;         // src interface entering the west corridor
uint64_t g_viaLoaded = 0, g_viaClean = 0, g_viaOther = 0;
uint64_t g_probeTx = 0, g_probeRx = 0;
double g_probeDelay = 0.0;  // s, summed over delivered probe packets

// #216 mechanism sampler: while the corridor cell is on, print how the arm
// scores each corridor's first hop at the probe source for the probe
// destination, every 30 s: "# pher" diagnostic lines, invisible to the results
// parsers like "# corridor". On an arm that fails to shift, they show whether a
// gradient toward the clean corridor ever forms at the source, and whether
// diffusion (the virtual column) feeds it. No line for an arm that keeps no
// such scores (Arm::NextHopScores).
Ipv4Address g_pherEast, g_pherWest;

void PherSample(bench::Arm* arm, bench::RunContext* run, uint32_t src) {
    double er = 0, ev = 0, wr = 0, wv = 0;
    if (!arm->NextHopScores(*run, src, g_corridorDst, g_pherEast, er, ev) ||
        !arm->NextHopScores(*run, src, g_corridorDst, g_pherWest, wr, wv)) {
        return;
    }
    std::cout << std::fixed << std::setprecision(4) << "# pher " << arm->Name()
              << " seed=" << run->seed << " t=" << Simulator::Now().GetSeconds() << " eastR=" << er
              << " eastV=" << ev << " westR=" << wr << " westV=" << wv << std::endl;
}

void CorridorTx(Ptr<const Packet> p, Ptr<Ipv4>, uint32_t iface) {
    if (Simulator::Now().GetSeconds() < g_corridorLoadAt) return;
    Ptr<Packet> c = p->Copy();
    Ipv4Header ip;
    if (c->RemoveHeader(ip) == 0) return;
    if (ip.GetProtocol() != 17) return;
    // Same fragmentation guard as CountControlTx (#432): a continuation
    // fragment has no UDP header to peek, and probe data (64 B) never
    // fragments, so it cannot be a probe packet.
    if (ip.GetFragmentOffset() != 0) return;
    if (ip.GetDestination() != g_corridorDst) return;
    UdpHeader udp;
    if (c->PeekHeader(udp) == 0) return;
    if (udp.GetDestinationPort() != kSatDataPort) return;  // probe data only
    if (iface == g_ifLoaded)
        ++g_viaLoaded;
    else if (iface == g_ifClean)
        ++g_viaClean;
    else
        ++g_viaOther;
}

struct Params {
    uint32_t rows;
    uint32_t cols;
    double simTime;
    double islDelayMs;
    std::string islRate;
    uint32_t nFlows;
    double cbrBps;
    bool torus;
    double breakAt;            // #260: 0 = no scripted break
    uint32_t breakA;           // node index of one break endpoint
    uint32_t breakB;           // node index of the other
    std::string corridorLoad;  // #216 cell 1: background rate; "" = cell off
    double corridorLoadAt;     // s; when the background load switches on
    // #432 item 3: ISLs absent from t=0, as normalized (min,max) node-index
    // pairs in --removeLinks order. Empty = the full +Grid.
    std::vector<std::pair<uint32_t, uint32_t>> removed;
    double hopTime = 0.0;      // #205: s; 0 = every protocol's own timing
    uint64_t livelockEvents = bench::kDefaultLivelockEvents;
    std::string vizTrace;  // #641: the first run of an arm that records one
    double vizStep = 1.0;
};

struct Result {
    uint64_t txPackets = 0;
    uint64_t rxPackets = 0;
    uint32_t links = 0;
    double pdr = 0.0;
    double meanDelayMs = 0.0;
    double delay99Ms = 0.0;
    double throughputKbps = 0.0;
    double nrl = 0.0;
    double nrlBytes = 0.0;
    double jitterMs = 0.0;
};

/// Grid index -> node index. Row = orbital plane, column = position in plane.
inline uint32_t Idx(uint32_t r, uint32_t c, const Params& P) { return r * P.cols + c; }

/// The four integers of an ISL written `r1,c1,r2,c2`; empty when `text` is
/// anything else, a partly numeric field such as `1.5` or a trailing comma
/// included.
std::vector<uint32_t> ParseIsl(const std::string& text) {
    if (!text.empty() && text.back() == ',') return {};  // getline drops it
    std::vector<uint32_t> rc;
    std::stringstream in(text);
    std::string tok;
    while (std::getline(in, tok, ',')) {
        std::stringstream ts(tok);
        uint32_t v = 0;
        if (!(ts >> v) || !(ts >> std::ws).eof()) return {};
        rc.push_back(v);
    }
    return rc.size() == 4 ? rc : std::vector<uint32_t>{};
}

/// Links laid along one axis of length n: none for a single element, a ring
/// (n links) when the torus wraps it, a path (n-1) otherwise. An axis of
/// length 2 is never wrapped — the wrap would duplicate the forward link — so
/// it is a path. This is the closed form CheckTopology validates GridLinks
/// against; the two are written independently on purpose.
uint32_t AxisLinks(uint32_t n, bool torus) {
    if (n < 2) return 0;
    return (torus && n > 2) ? n : n - 1;
}

/// Link (r,c) to its +1 neighbour in each dimension, wrapping when torus is on.
/// Only the two "forward" directions are walked, so every link is created once
/// and each node ends up with degree 4 on a full torus. A dimension of size 2
/// is not wrapped even in torus mode: the forward and wrapped links would be
/// the same pair of nodes, and a duplicate parallel link is not a torus.
std::vector<std::pair<uint32_t, uint32_t>> GridLinks(const Params& P) {
    std::vector<std::pair<uint32_t, uint32_t>> links;
    for (uint32_t r = 0; r < P.rows; ++r) {
        for (uint32_t c = 0; c < P.cols; ++c) {
            // Intra-plane (along a row): the c -> c+1 link, or the wrap-around
            // that closes the ring at the last column when the torus is on.
            if (c + 1 < P.cols) {
                links.emplace_back(Idx(r, c, P), Idx(r, c + 1, P));
            } else if (P.torus && P.cols > 2) {
                links.emplace_back(Idx(r, c, P), Idx(r, 0, P));
            }
            // Cross-plane (along a column): same construction.
            if (r + 1 < P.rows) {
                links.emplace_back(Idx(r, c, P), Idx(r + 1, c, P));
            } else if (P.torus && P.rows > 2) {
                links.emplace_back(Idx(r, c, P), Idx(0, c, P));
            }
        }
    }
    return links;
}

/// #432 item 3: erase the --removeLinks ISLs from the built link list. Runs
/// AFTER CheckTopology — the closed form and the degree-4 regularity claim
/// are properties of the +Grid construction, and the removals then make the
/// built constellation deliberately irregular. main() validates every pair
/// (in-grid, distinct, adjacent, no duplicates, remainder connected) before
/// any run, so the abort here fires only if the two walks ever disagree.
std::vector<std::pair<uint32_t, uint32_t>> RemoveIsls(
    std::vector<std::pair<uint32_t, uint32_t>> links, const Params& P) {
    for (const auto& rm : P.removed) {
        const auto it =
            std::find_if(links.begin(), links.end(), [&rm](const std::pair<uint32_t, uint32_t>& l) {
                return std::min(l.first, l.second) == rm.first &&
                       std::max(l.first, l.second) == rm.second;
            });
        NS_ABORT_MSG_IF(it == links.end(), "--removeLinks names no built ISL: nodes "
                                               << rm.first << " and " << rm.second
                                               << " are not adjacent");
        links.erase(it);
    }
    return links;
}

/// Issue #226: assert the built graph *is* the topology claimed, before any
/// packet is sent.
///
/// Without this, changing the wrap logic silently changes the network being
/// measured and nothing fails — a slightly-wrong torus is still well connected,
/// so PDR keeps reading ~100% and the run emits a plausible CSV row for the
/// wrong graph. That is the harness-vs-algorithm confusion that cost several
/// benchmark cycles in #19/#43 vs #51, in a place where it is nearly free to
/// foreclose. Runs on every invocation, including the CI smoke on all five ns-3
/// matrix legs.
void CheckTopology(const std::vector<std::pair<uint32_t, uint32_t>>& links, const Params& P) {
    const uint32_t n = P.rows * P.cols;
    const uint32_t expected =
        P.rows * AxisLinks(P.cols, P.torus) + P.cols * AxisLinks(P.rows, P.torus);
    NS_ABORT_MSG_UNLESS(links.size() == expected, "isl-grid topology: built "
                                                      << links.size() << " links, expected "
                                                      << expected << " for " << P.rows << "x"
                                                      << P.cols << " torus=" << P.torus);

    std::set<std::pair<uint32_t, uint32_t>> seen;
    std::vector<uint32_t> degree(n, 0);
    for (const auto& l : links) {
        NS_ABORT_MSG_IF(l.first == l.second, "isl-grid topology: self-loop at node " << l.first);
        const uint32_t a = std::min(l.first, l.second);
        const uint32_t b = std::max(l.first, l.second);
        NS_ABORT_MSG_UNLESS(seen.insert(std::make_pair(a, b)).second,
                            "isl-grid topology: duplicate link "
                                << a << "-" << b << " (a parallel link is not a torus)");
        degree[l.first]++;
        degree[l.second]++;
    }

    // A full torus is regular: every satellite holds exactly 4 ISLs (fore/aft
    // intra-plane, port/starboard cross-plane). Smaller or open grids are not
    // regular, so the check applies only where the claim does.
    if (P.torus && P.rows > 2 && P.cols > 2) {
        for (uint32_t i = 0; i < n; ++i) {
            NS_ABORT_MSG_UNLESS(degree[i] == 4, "isl-grid topology: node "
                                                    << i << " has degree " << degree[i]
                                                    << ", expected 4 on a full torus");
        }
    }
}

Result RunOne(const std::string& proto, const Params& P, const bench::RunContext& scenario,
              uint32_t seed) {
    RngSeedManager::SetSeed(1);
    RngSeedManager::SetRun(seed);
    // #352: pin this run's stream indices into the seed's own block, so the
    // realisation is a function of the seed alone (kSatStreamStride).
    const int64_t streamBase = static_cast<int64_t>(seed) * kSatStreamStride;
    int64_t stream = streamBase;
    g_meas.Reset(kLoadPort);
    g_breakAt = P.breakAt;
    g_tDetect = -1.0;
    g_breakPeerAddrs.clear();
    g_flowFirstRxAfter.clear();
    g_corridorLoadAt = 0.0;
    g_viaLoaded = g_viaClean = g_viaOther = 0;
    g_probeTx = g_probeRx = 0;
    g_probeDelay = 0.0;

    const uint32_t nNodes = P.rows * P.cols;
    NodeContainer nodes;
    nodes.Create(nNodes);

    // A fresh arm for every run, so no state leaks from one into the next.
    Ptr<bench::Arm> arm = bench::Registry().Make(proto);
    NS_ABORT_MSG_IF(!arm, "unknown protocol '" << proto << "'");
    bench::RunContext run = scenario;
    run.nodes = nodes;
    run.seed = seed;
    InternetStackHelper internet;
    arm->InstallRouting(internet, run);
    internet.Install(nodes);
    // Point-to-point links do not use ARP, so its request jitter draws nothing
    // here; pinned all the same, to keep every harness's stream order identical.
    TakeSatStreams(stream, streamBase, internet.AssignStreams(nodes, stream),
                   "internet stack (arp request jitter)");
    TakeSatStreams(stream, streamBase, arm->AssignStreams(run, stream), proto.c_str());
    arm->AfterStack(run);
    // #205: before any interface is up, so a protocol builds its state with it.
    if (P.hopTime > 0.0) SetHopTime(nodes, P.hopTime);

    // One point-to-point link per ISL, each on its own /30: the addressing a
    // real ISL mesh has.
    PointToPointHelper p2p;
    p2p.SetDeviceAttribute("DataRate", StringValue(P.islRate));
    // Seconds(), not MilliSeconds(): the latter takes an integer count, so a
    // fractional ISL delay would be silently truncated.
    p2p.SetChannelAttribute("Delay", TimeValue(Seconds(P.islDelayMs / 1000.0)));

    Ipv4AddressHelper address;
    address.SetBase("10.1.0.0", "255.255.255.252");
    // #226: check the full +Grid first (fail loudly rather than measure a
    // wrong graph), then apply the #432 removals — from here on `links` is the
    // irregular constellation actually built, and everything downstream
    // (interfaces, addresses, break lookup, the summary's link count and mean
    // degree) describes it.
    const std::vector<std::pair<uint32_t, uint32_t>> grid = GridLinks(P);
    CheckTopology(grid, P);
    const std::vector<std::pair<uint32_t, uint32_t>> links = RemoveIsls(grid, P);
    std::vector<Ipv4InterfaceContainer> ifs;
    ifs.reserve(links.size());
    for (const auto& l : links) {
        NetDeviceContainer devs =
            p2p.Install(NodeContainer(nodes.Get(l.first), nodes.Get(l.second)));
        ifs.push_back(address.Assign(devs));
        address.NewNetwork();
    }

    // #260 scripted break: locate the named ISL among the built links and
    // schedule both of its interfaces down at breakAt.
    if (P.breakAt > 0.0) {
        int breakIdx = -1;
        for (std::size_t k = 0; k < links.size(); ++k) {
            if ((links[k].first == P.breakA && links[k].second == P.breakB) ||
                (links[k].first == P.breakB && links[k].second == P.breakA)) {
                breakIdx = static_cast<int>(k);
                break;
            }
        }
        NS_ABORT_MSG_IF(breakIdx < 0, "--breakLink names no built ISL: nodes "
                                          << P.breakA << " and " << P.breakB
                                          << " are not adjacent");
        std::pair<Ptr<Ipv4>, uint32_t> endA = ifs[breakIdx].Get(0);
        std::pair<Ptr<Ipv4>, uint32_t> endB = ifs[breakIdx].Get(1);
        Simulator::Schedule(Seconds(P.breakAt), &BreakIsl, endA.first, endA.second, endB.first,
                            endB.second);
        // Every address of both endpoint satellites: the core may name the lost
        // neighbour by its canonical (first-interface) address or by the
        // link-local one its hellos arrive from, and a removal at either
        // endpoint identifies the break.
        for (uint32_t nodeIdx : {P.breakA, P.breakB}) {
            Ptr<Ipv4> ip = nodes.Get(nodeIdx)->GetObject<Ipv4>();
            for (uint32_t i = 0; ip && i < ip->GetNInterfaces(); ++i) {
                for (uint32_t j = 0; j < ip->GetNAddresses(i); ++j) {
                    g_breakPeerAddrs.insert(ip->GetAddress(i, j).GetLocal().Get());
                }
            }
            // tDetect from the RouteChanged trace at the two endpoints. The
            // connect quietly fails for a protocol without this trace source,
            // and tDetect stays -1 (printed as nan).
            Ptr<Ipv4RoutingProtocol> rp = ip ? ip->GetRoutingProtocol() : nullptr;
            if (rp) {
                rp->TraceConnectWithoutContext("RouteChanged", MakeCallback(&FailcellRouteChanged));
            }
        }
    }

    // Routing overhead, counted at the IP layer as routing-compare does, so NRL
    // means the same thing in both harnesses.
    g_meas.Connect(nodes);
    arm->ConnectTraces(run, g_meas);

    // Flows span the grid (i -> n-1-i), the pairing routing-compare uses; on a
    // torus that is a genuinely multi-hop path rather than a neighbour exchange.
    // Every node is addressed by its FIRST interface, its canonical identity
    // (#218), as a real deployment would do.
    std::vector<Ipv4Address> nodeAddr(nNodes);
    std::vector<bool> haveAddr(nNodes, false);
    for (std::size_t k = 0; k < links.size(); ++k) {
        if (!haveAddr[links[k].first]) {
            nodeAddr[links[k].first] = ifs[k].GetAddress(0);
            haveAddr[links[k].first] = true;
        }
        if (!haveAddr[links[k].second]) {
            nodeAddr[links[k].second] = ifs[k].GetAddress(1);
            haveAddr[links[k].second] = true;
        }
    }
    // As in routing-compare, entry i is node i's interface: its first one here.
    Ipv4InterfaceContainer first;
    for (uint32_t i = 0; i < nNodes; ++i) {
        if (haveAddr[i]) first.Add(nodes.Get(i)->GetObject<Ipv4>(), 1);
    }
    arm->AfterAddresses(run, first);

    // #216 cell 1: resolve the corridor endpoints and the source's two row
    // interfaces (construction and counter semantics at the corridor globals).
    const bool corridor = !P.corridorLoad.empty();
    uint32_t corridorDstIdx = 0;
    if (corridor) {
        corridorDstIdx = Idx(0, P.cols / 2, P);
        g_corridorDst = nodeAddr[corridorDstIdx];
        g_corridorLoadAt = P.corridorLoadAt;
        const uint32_t east = Idx(0, 1, P);           // first hop, loaded corridor
        const uint32_t west = Idx(0, P.cols - 1, P);  // first hop, clean corridor
        for (std::size_t k = 0; k < links.size(); ++k) {
            // The east link is built as (src, east); the west one is the row's
            // wrap link, built as (west, src) — see GridLinks.
            if (links[k].first == Idx(0, 0, P) && links[k].second == east) {
                g_ifLoaded = ifs[k].Get(0).second;
            }
            if (links[k].first == west && links[k].second == Idx(0, 0, P)) {
                g_ifClean = ifs[k].Get(1).second;
            }
        }
        Ptr<Ipv4L3Protocol> l3 = nodes.Get(Idx(0, 0, P))->GetObject<Ipv4L3Protocol>();
        if (l3) l3->TraceConnectWithoutContext("Tx", MakeCallback(&CorridorTx));

        // #216 mechanism sampler (see the globals above): every 30 s from the
        // load start, read the source's score of each corridor.
        g_pherEast = nodeAddr[east];
        g_pherWest = nodeAddr[west];
        for (double t = P.corridorLoadAt + 0.5; t < P.simTime - 1.0; t += 30.0) {
            Simulator::Schedule(Seconds(t), &PherSample, PeekPointer(arm), &run,
                                Idx(0, 0, P));
        }
    }

    std::ostringstream rate;
    rate << static_cast<uint64_t>(P.cbrBps) << "bps";
    Ptr<UniformRandomVariable> startVar = CreateObject<UniformRandomVariable>();
    startVar->SetAttribute("Min", DoubleValue(1.0));
    startVar->SetAttribute("Max", DoubleValue(11.0));
    // #352: pinned before the flow loop reads it (start times are drawn there).
    // The point-to-point devices and channels configured above carry no error
    // model and draw no random numbers, so there is nothing to pin below IP.
    // #517: pinned at the fixed application offset, not the running counter,
    // so every arm draws the same start times on the same seed.
    int64_t appStream = streamBase + kSatAppStreamOffset;
    startVar->SetStream(appStream);
    TakeSatAppStreams(appStream, streamBase, 1, "flow start times");

    ApplicationContainer apps, sinks;
    for (uint32_t i = 0; i < P.nFlows && i < nNodes; ++i) {
        const uint32_t src = i;
        const uint32_t dst = nNodes - 1 - i;
        if (src == dst) continue;
        OnOffHelper onoff("ns3::UdpSocketFactory", InetSocketAddress(nodeAddr[dst], kSatDataPort));
        onoff.SetAttribute("DataRate", StringValue(rate.str()));
        onoff.SetAttribute("PacketSize", UintegerValue(64));
        // #521: constant bit rate, like the background load below. ns-3's
        // OnOff default is 1 s on / 1 s off, which halves the offered rate.
        onoff.SetAttribute("OnTime", StringValue("ns3::ConstantRandomVariable[Constant=1]"));
        onoff.SetAttribute("OffTime", StringValue("ns3::ConstantRandomVariable[Constant=0]"));
        onoff.SetAttribute("StartTime", TimeValue(Seconds(startVar->GetValue())));
        onoff.SetAttribute("StopTime", TimeValue(Seconds(P.simTime - 1.0)));
        apps.Add(onoff.Install(nodes.Get(src)));

        PacketSinkHelper sink("ns3::UdpSocketFactory",
                              InetSocketAddress(Ipv4Address::GetAny(), kSatDataPort));
        sinks.Add(sink.Install(nodes.Get(dst)));
    }

    // #216 cell 1: the probe flow (a normal data flow, same rate/size as the
    // standard ones) plus the background load on kLoadPort.
    if (corridor) {
        OnOffHelper probe("ns3::UdpSocketFactory",
                          InetSocketAddress(nodeAddr[corridorDstIdx], kSatDataPort));
        probe.SetAttribute("DataRate", StringValue(rate.str()));
        probe.SetAttribute("PacketSize", UintegerValue(64));
        // #521: constant bit rate, like the background load below. ns-3's
        // OnOff default is 1 s on / 1 s off, which halves the offered rate.
        probe.SetAttribute("OnTime", StringValue("ns3::ConstantRandomVariable[Constant=1]"));
        probe.SetAttribute("OffTime", StringValue("ns3::ConstantRandomVariable[Constant=0]"));
        probe.SetAttribute("StartTime", TimeValue(Seconds(startVar->GetValue())));
        probe.SetAttribute("StopTime", TimeValue(Seconds(P.simTime - 1.0)));
        apps.Add(probe.Install(nodes.Get(Idx(0, 0, P))));
        PacketSinkHelper probeSink("ns3::UdpSocketFactory",
                                   InetSocketAddress(Ipv4Address::GetAny(), kSatDataPort));
        sinks.Add(probeSink.Install(nodes.Get(corridorDstIdx)));

        // Background: deterministic start (the load is scripted, like the #260
        // break), 1000 B packets so the loaded link's queue fills in bytes the
        // way real cross-traffic does.
        OnOffHelper load("ns3::UdpSocketFactory",
                         InetSocketAddress(nodeAddr[Idx(0, 2, P)], kLoadPort));
        load.SetAttribute("DataRate", StringValue(P.corridorLoad));
        load.SetAttribute("PacketSize", UintegerValue(1000));
        // Constant duty: the OnOff DEFAULT is 1 s on / 1 s off, under which a
        // 12 Mbps load on a 10 Mbps ISL oscillates the queue empty->full->empty
        // every 2 s — a probe sampling in the off-phase reads zero backlog, and
        // the first cell-1 dispatches measured exactly that (mac-metric arm
        // shifted only 2/5 seeds; see #216). Sustained congestion IS the cell,
        // so the background transmits continuously at corridorLoad.
        load.SetAttribute("OnTime", StringValue("ns3::ConstantRandomVariable[Constant=1]"));
        load.SetAttribute("OffTime", StringValue("ns3::ConstantRandomVariable[Constant=0]"));
        load.SetAttribute("StartTime", TimeValue(Seconds(P.corridorLoadAt)));
        load.SetAttribute("StopTime", TimeValue(Seconds(P.simTime - 1.0)));
        apps.Add(load.Install(nodes.Get(Idx(0, 1, P))));
        PacketSinkHelper loadSink("ns3::UdpSocketFactory",
                                  InetSocketAddress(Ipv4Address::GetAny(), kLoadPort));
        // Not in `sinks`: the failcell per-flow tracing is about data flows.
        ApplicationContainer loadSinkApp = loadSink.Install(nodes.Get(Idx(0, 2, P)));
        loadSinkApp.Start(Seconds(0.0));
    }
    sinks.Start(Seconds(0.0));

    // #352: the OnOff sources' on/off variables (constant here, pinned anyway so
    // a duty cycle added later cannot reintroduce the position dependence).
    for (uint32_t i = 0; i < apps.GetN(); ++i) {
        Ptr<OnOffApplication> onoffApp = DynamicCast<OnOffApplication>(apps.Get(i));
        if (onoffApp) {
            TakeSatAppStreams(appStream, streamBase, onoffApp->AssignStreams(appStream),
                              "onoff application");
        }
    }

    // #260: per-flow first delivery after the break, for the tReconverge proxy
    // (see the failcell comment above for what the maximum over flows means).
    if (P.breakAt > 0.0) {
        g_flowFirstRxAfter.assign(sinks.GetN(), -1.0);
        for (uint32_t f = 0; f < sinks.GetN(); ++f) {
            sinks.Get(f)->TraceConnectWithoutContext("Rx", MakeBoundCallback(&FailcellSinkRx, f));
        }
    }

    FlowMonitorHelper fmHelper;
    Ptr<FlowMonitor> monitor = fmHelper.InstallAll();
    CountRewrittenSources(monitor);
    // #641: no mobility here; the header names the torus so the player lays
    // out node r*cols+c on a grid.
    bool vizThisRun = false;
    if (!P.vizTrace.empty()) {
        std::ostringstream h;
        h << "\"seed\":" << seed << ",\"layout\":\"grid\",\"rows\":" << P.rows
          << ",\"cols\":" << P.cols << ",\"torus\":" << (P.torus ? "true" : "false");
        vizThisRun = arm->StartReplay(run,
                                      {P.vizTrace, h.str(), P.vizStep, kSatDataPort, "isl-grid"},
                                      monitor, fmHelper.GetClassifier());
    }

    Simulator::Stop(Seconds(P.simTime));
    RunWatched(P.livelockEvents, proto, seed);

    monitor->CheckForLostPackets();
    Result r;
    r.links = static_cast<uint32_t>(links.size());
    double totalDelay = 0.0, totalRxBytes = 0.0, totalJitter = 0.0, binWidth = 0.0;
    uint64_t rxForDelay = 0, jitterSamples = 0;
    std::map<uint32_t, uint64_t> delayBins;
    Ptr<Ipv4FlowClassifier> classifier = DynamicCast<Ipv4FlowClassifier>(fmHelper.GetClassifier());
    for (auto& kv : monitor->GetFlowStats()) {
        Ipv4FlowClassifier::FiveTuple t = classifier->FindFlow(kv.first);
        if (t.destinationPort != kSatDataPort) continue;  // data flows only
        if (corridor && t.destinationAddress == g_corridorDst) {
            g_probeTx += kv.second.txPackets;
            g_probeRx += kv.second.rxPackets;
            g_probeDelay += kv.second.delaySum.GetSeconds();
        }
        r.txPackets += kv.second.txPackets;
        r.rxPackets += kv.second.rxPackets;
        totalDelay += kv.second.delaySum.GetSeconds();
        rxForDelay += kv.second.rxPackets;
        totalRxBytes += kv.second.rxBytes;
        totalJitter += kv.second.jitterSum.GetSeconds();
        if (kv.second.rxPackets > 0) jitterSamples += kv.second.rxPackets - 1;
        // Copy: Histogram's accessors are non-const in older ns-3 (<=3.36).
        Histogram h = kv.second.delayHistogram;
        for (uint32_t b = 0; b < h.GetNBins(); ++b) {
            if (binWidth == 0.0) binWidth = h.GetBinWidth(b);
            delayBins[b] += h.GetBinCount(b);
        }
    }
    // #513: sends an arm refused at their source are offered packets too.
    bench::RunCounts counts;
    counts.txPackets = r.txPackets;
    arm->AdjustCounts(run, counts);
    r.txPackets = counts.txPackets;
    r.pdr = r.txPackets ? 100.0 * r.rxPackets / r.txPackets : 0.0;
    if (vizThisRun) arm->FinishReplay(r.txPackets, r.rxPackets, r.pdr);
    r.meanDelayMs = rxForDelay ? 1000.0 * totalDelay / rxForDelay : 0.0;
    r.throughputKbps = (totalRxBytes * 8.0 / 1000.0) / P.simTime;
    r.nrl = r.rxPackets ? static_cast<double>(g_meas.ControlPackets()) / r.rxPackets : 0.0;
    r.nrlBytes =
        totalRxBytes > 0.0 ? static_cast<double>(g_meas.ControlBytes()) / totalRxBytes : 0.0;
    r.jitterMs = jitterSamples ? 1000.0 * totalJitter / jitterSamples : 0.0;
    if (rxForDelay && binWidth > 0.0) {
        const uint64_t target = static_cast<uint64_t>(0.99 * rxForDelay);
        uint64_t cum = 0;
        for (const auto& b : delayBins) {
            cum += b.second;
            if (cum >= target) {
                r.delay99Ms = 1000.0 * (b.first + 1) * binWidth;
                break;
            }
        }
    }

    g_meas.SetDeliveredDataBytes(totalRxBytes);
    arm->Check(run, g_meas);
    arm->EmitRunNote(run, g_meas, std::cout);
    std::ostringstream diagnostics;
    arm->EmitDiagnostics(run, g_meas, r.nrl, diagnostics);
    std::cout << KeepMarkerFields(diagnostics.str(), "##ORACLE##",
                                  {"mode", "approx", "nodes", "edges", "recomputes", "changes",
                                   "range", "noRoute", "nrl"});

    Simulator::Destroy();
    return r;
}

// What an --isolateArms worker runs.
int IslGridEntry(int argc, char* argv[], void*) {
    return bench::RunIslGrid(argc, argv);
}

}  // namespace

int ns3::bench::RunIslGrid(int argc, char* argv[]) {
    // First thing, before anything allocates (arm-isolation.h).
    ArmIsolation isolation;
    if (ArmIsolation::Requested(argc, argv)) {
        isolation.Start(argc, argv, &IslGridEntry, nullptr);
    }
    uint32_t rows = 6, cols = 6, nFlows = 4, runs = 1;
    double simTime = 60.0, islDelayMs = 5.0, cbrBps = 4096;
    bool torus = true, csv = false;
    std::string islRate = "10Mbps";
    std::string protocols = "aodv";
    bool isolateArms = true;
    uint64_t livelockEvents = kDefaultLivelockEvents;
    std::string breakLink;
    double breakAt = 0.0;
    std::string corridorLoad;
    double corridorLoadAt = 15.0;
    std::string vizTrace;
    double vizStep = 1.0;
    std::string removeLinks;
    std::string timingProfile = "terrestrial";

    CommandLine cmd(__FILE__);
    cmd.AddValue("rows", "Orbital planes (grid rows)", rows);
    cmd.AddValue("cols", "Satellites per plane (grid columns)", cols);
    cmd.AddValue("vizTrace",
                 "AntHocNet#641: write the first run of an arm that records one as a replay trace",
                 vizTrace);
    cmd.AddValue("vizStep", "AntHocNet#641: --vizTrace sampling interval (s)", vizStep);
    cmd.AddValue("torus", "Wrap the grid edges (+Grid torus); false = open grid", torus);
    cmd.AddValue("islDelayMs",
                 "One-way ISL propagation delay (ms). LEO ISLs are "
                 "3-18 ms depending on separation",
                 islDelayMs);
    cmd.AddValue("islRate", "ISL data rate", islRate);
    cmd.AddValue("time", "Simulation time (s)", simTime);
    cmd.AddValue("flows", "Number of CBR flows", nFlows);
    cmd.AddValue("cbrBps", "Per-flow CBR rate (bits/s)", cbrBps);
    cmd.AddValue("runs", "Number of RNG runs to average (seeds 1..runs)", runs);
    cmd.AddValue("protocols",
                 "Comma-separated list (" + RegisteredArms() +
                     "). The arms installed beside routing-bench; one that cannot run on this "
                     "topology is refused before any run.",
                 protocols);
    cmd.AddValue("csv", "Emit machine-readable CSV instead of a table", csv);
    cmd.AddValue("timingProfile",
                 "Protocol timing (AntHocNet#205): terrestrial (each protocol's own defaults) | "
                 "propagation (the HopTime attribute, where a protocol has one, = "
                 "--islDelayMs, the unloaded per-hop time of a propagation-dominated link)",
                 timingProfile);
    cmd.AddValue("diag",
                 "Emit a per-run '# diag' line (control messages by type) for an arm that "
                 "reports them",
                 g_diag);
    cmd.AddValue("breakLink",
                 "Scripted ISL break (#260): endpoints as r1,c1,r2,c2 "
                 "(must be adjacent); requires --breakAt",
                 breakLink);
    cmd.AddValue("breakAt",
                 "Time (s) to cut --breakLink's ISL (both interfaces "
                 "down via Ipv4::SetDown); 0 = no break",
                 breakAt);
    cmd.AddValue("corridorLoad",
                 "Asymmetric-congestion cell (#216 cell 1): "
                 "background rate (e.g. 12Mbps) offered over one of "
                 "two equal-length row corridors; needs a torus with "
                 "even cols >= 4; empty = cell off",
                 corridorLoad);
    cmd.AddValue("corridorLoadAt",
                 "Time (s) the corridor background load starts "
                 "(after route discovery settles)",
                 corridorLoadAt);
    cmd.AddValue("removeLinks",
                 "Static ISL removals (#432 item 3): semicolon-"
                 "separated r1,c1,r2,c2 endpoint quadruples, each "
                 "adjacent on the grid (same rules as --breakLink). "
                 "The named ISLs are never built, making the "
                 "constellation deliberately irregular; the "
                 "remaining graph must stay connected",
                 removeLinks);
    cmd.AddValue("isolateArms",
                 "Run each arm in its own process, so an arm's rows do not depend on the arms "
                 "listed before it (NS3-002); 0 = all arms in one process",
                 isolateArms);
    cmd.AddValue("livelockEvents",
                 "Stop a run after this many events at one simulated instant (NS3-001); 0 = off",
                 livelockEvents);
    cmd.Parse(argc, argv);
    NS_ABORT_MSG_IF(!ArmIsolation::InWorker() && isolateArms != isolation.Active(),
                    "--isolateArms: spell it --isolateArms=0 or --isolateArms=1");
    NS_ABORT_MSG_IF(runs == 0, "--runs must be at least 1");

    // Same 1 ms delay bin as routing-compare, so delay99 is comparable.
    Config::SetDefault("ns3::FlowMonitor::DelayBinWidth", DoubleValue(0.001));

    // #205: every ISL here has the same propagation delay, so the
    // propagation profile's T_hop is that delay exactly.
    double hopTime = 0.0;
    if (timingProfile == "propagation") {
        hopTime = islDelayMs / 1000.0;
        std::cout << "# anchor timing profile=propagation hopTimeMs=" << islDelayMs << "\n";
    } else if (timingProfile != "terrestrial") {
        NS_ABORT_MSG("unknown --timingProfile '" << timingProfile
                                                 << "' (terrestrial, propagation)");
    }

    Params P;
    P.rows = rows;
    P.cols = cols;
    P.simTime = simTime;
    P.islDelayMs = islDelayMs;
    P.islRate = islRate;
    P.nFlows = nFlows;
    P.cbrBps = cbrBps;
    P.torus = torus;
    P.breakAt = 0.0;
    P.breakA = P.breakB = 0;
    P.corridorLoad = corridorLoad;
    P.corridorLoadAt = corridorLoadAt;
    P.vizTrace = vizTrace;
    P.vizStep = vizStep;
    P.hopTime = hopTime;
    P.livelockEvents = livelockEvents;

    // #216 cell 1: validate the corridor construction before any run.
    if (!corridorLoad.empty()) {
        NS_ABORT_MSG_IF(!torus || cols < 4 || cols % 2 != 0,
                        "--corridorLoad needs a torus with an even number of columns "
                        ">= 4 (two equal-length row corridors)");
        NS_ABORT_MSG_IF(corridorLoadAt <= 0.0 || corridorLoadAt >= simTime - 1.0,
                        "--corridorLoadAt must fall inside the run");
        // The probe flow is identified in FlowMonitor by destination address +
        // kSatDataPort; a standard flow targeting the probe destination would be
        // counted into the probe's numbers unnoticed.
        const uint32_t dstIdx = cols / 2;  // Idx(0, cols/2)
        for (uint32_t i = 0; i < nFlows && i < rows * cols; ++i) {
            NS_ABORT_MSG_IF(rows * cols - 1 - i == dstIdx,
                            "--corridorLoad: standard flow "
                                << i
                                << " also targets "
                                   "the probe destination; lower --flows or grow the grid");
        }
    }

    // #260: parse and validate the scripted break before any run.
    if (!breakLink.empty() || breakAt > 0.0) {
        NS_ABORT_MSG_IF(breakLink.empty() || breakAt <= 0.0,
                        "--breakLink and --breakAt must be given together");
        NS_ABORT_MSG_IF(breakAt >= simTime, "--breakAt is past --time");
        const std::vector<uint32_t> rc = ParseIsl(breakLink);
        NS_ABORT_MSG_IF(rc.empty(), "--breakLink expects r1,c1,r2,c2, got '" << breakLink << "'");
        NS_ABORT_MSG_IF(rc[0] >= rows || rc[2] >= rows || rc[1] >= cols || rc[3] >= cols,
                        "--breakLink endpoint outside the " << rows << "x" << cols << " grid");
        P.breakA = Idx(rc[0], rc[1], P);
        P.breakB = Idx(rc[2], rc[3], P);
        NS_ABORT_MSG_IF(P.breakA == P.breakB, "--breakLink endpoints are the same node");
        P.breakAt = breakAt;
    }

    // #432 item 3: parse and validate the static removals before any run. The
    // per-pair rules mirror --breakLink's; the two extra ones are its own —
    // no ISL is removed twice, and the remaining constellation is connected
    // (a disconnecting removal makes PDR measure connectivity, not routing).
    if (!removeLinks.empty()) {
        const std::vector<std::pair<uint32_t, uint32_t>> grid = GridLinks(P);
        std::set<std::pair<uint32_t, uint32_t>> built;
        for (const auto& l : grid) {
            built.insert(std::make_pair(std::min(l.first, l.second), std::max(l.first, l.second)));
        }
        std::stringstream rs(removeLinks);
        std::string quad;
        while (std::getline(rs, quad, ';')) {
            const std::vector<uint32_t> rc = ParseIsl(quad);
            NS_ABORT_MSG_IF(rc.empty(),
                            "--removeLinks expects r1,c1,r2,c2[;...], got '" << quad << "'");
            NS_ABORT_MSG_IF(rc[0] >= rows || rc[2] >= rows || rc[1] >= cols || rc[3] >= cols,
                            "--removeLinks endpoint outside the " << rows << "x" << cols
                                                                  << " grid: '" << quad << "'");
            const uint32_t ra = Idx(rc[0], rc[1], P);
            const uint32_t rb = Idx(rc[2], rc[3], P);
            NS_ABORT_MSG_IF(ra == rb,
                            "--removeLinks endpoints are the same node: '" << quad << "'");
            const std::pair<uint32_t, uint32_t> key(std::min(ra, rb), std::max(ra, rb));
            NS_ABORT_MSG_IF(!built.count(key), "--removeLinks names no built ISL: ("
                                                   << rc[0] << "," << rc[1] << ") and (" << rc[2]
                                                   << "," << rc[3]
                                                   << ") are not adjacent on this grid");
            NS_ABORT_MSG_IF(std::find(P.removed.begin(), P.removed.end(), key) != P.removed.end(),
                            "--removeLinks removes the ISL '" << quad << "' twice");
            // Both corridors of --corridorLoad run along row 0, end to end.
            NS_ABORT_MSG_IF(!corridorLoad.empty() && rc[0] == 0 && rc[2] == 0,
                            "--removeLinks cuts a --corridorLoad corridor: '" << quad << "'");
            P.removed.push_back(key);
        }
        // Connectivity of the remainder, checked once up front: BFS over the
        // surviving ISLs must reach every satellite.
        const std::vector<std::pair<uint32_t, uint32_t>> left = RemoveIsls(grid, P);
        const uint32_t n = rows * cols;
        std::vector<std::vector<uint32_t>> adj(n);
        for (const auto& l : left) {
            adj[l.first].push_back(l.second);
            adj[l.second].push_back(l.first);
        }
        std::vector<bool> seen(n, false);
        std::vector<uint32_t> queue{0};
        seen[0] = true;
        uint32_t reached = 1;
        for (std::size_t q = 0; q < queue.size(); ++q) {
            for (uint32_t v : adj[queue[q]]) {
                if (!seen[v]) {
                    seen[v] = true;
                    ++reached;
                    queue.push_back(v);
                }
            }
        }
        NS_ABORT_MSG_IF(reached != n, "--removeLinks disconnects the constellation: only "
                                          << reached << " of " << n
                                          << " satellites reachable — "
                                             "PDR would measure connectivity, not routing (#432)");
    }

    const std::vector<std::string> list = SplitArms(protocols);
    // The most links one satellite of the graph actually built holds (#432: the
    // removals apply): an arm whose protocol drives one interface only refuses
    // here (Arm::Validate), not by dying mid-run (#420).
    std::vector<uint32_t> degree(rows * cols, 0);
    uint32_t maxDegree = 0;
    for (const auto& l : RemoveIsls(GridLinks(P), P)) {
        maxDegree = std::max({maxDegree, ++degree[l.first], ++degree[l.second]});
    }
    RunContext scenario;
    scenario.scenario = "isl-grid";
    scenario.transport = "udp";
    scenario.simTime = simTime;
    scenario.diag = g_diag;
    scenario.maxInterfaces = maxDegree;
    scenario.args.assign(argv + 1, argv + argc);
    PrepareArms(list, scenario, "isl-grid");
    for (const std::string& name : list) Registry().Make(name)->EmitConfig(std::cout);

    static_assert(std::is_trivially_copyable_v<Result>, "Result travels as bytes (--isolateArms)");
    if (ArmIsolation::InWorker()) {
        NS_ABORT_MSG_UNLESS(list.size() == 1, "--isolateArms: a worker runs one arm");
        ArmIsolation::WorkerBeginOutput();
    }
    std::vector<Result> agg(list.size());
    for (std::size_t i = 0; i < list.size(); ++i) {
        if (isolation.Active()) {
            // The worker prints this arm's per-seed lines itself.
            const std::string payload = isolation.RunArm(list[i]);
            PayloadReader reader(payload);
            reader.Get(agg[i]);
            NS_ABORT_MSG_UNLESS(reader.Done(), "--isolateArms: a worker sent more than one arm");
            continue;
        }
        for (uint32_t s = 1; s <= runs; ++s) {
            Result r = RunOne(list[i], P, scenario, s);
            agg[i].links = r.links;
            agg[i].pdr += r.pdr;
            agg[i].meanDelayMs += r.meanDelayMs;
            agg[i].delay99Ms += r.delay99Ms;
            agg[i].throughputKbps += r.throughputKbps;
            agg[i].nrl += r.nrl;
            agg[i].nrlBytes += r.nrlBytes;
            agg[i].jitterMs += r.jitterMs;
            std::cout << std::fixed << std::setprecision(2) << "##RUN## " << s << ' ' << list[i]
                      << ' ' << r.pdr << ' ' << r.meanDelayMs << ' ' << r.delay99Ms << ' '
                      << r.throughputKbps << ' ' << r.nrl << ' ' << r.nrlBytes << ' ' << r.jitterMs
                      << std::endl;
            if (g_diag && !g_meas.TypedTx().empty()) {
                std::cout << "# diag " << list[i] << " seed=" << s
                          << " ctrlTx=" << g_meas.ControlPackets() << " antTx[";
                for (const auto& kv : g_meas.TypedTx()) {
                    std::cout << static_cast<int>(kv.first) << '=' << kv.second << ',';
                }
                std::cout << "] antRx[";
                for (const auto& kv : g_meas.TypedRx()) {
                    std::cout << static_cast<int>(kv.first) << '=' << kv.second << ',';
                }
                std::cout << ']' << std::endl;
            }
            // #260 detect/reconverge split for the scripted break (definitions
            // and proxy caveats at the failcell globals above). "nan" = the
            // event was never observed (no RouteChanged trace /
            // no delivery after the break).
            if (P.breakAt > 0.0) {
                double tReconv = -1.0;
                uint32_t unrecovered = 0;
                for (double t : g_flowFirstRxAfter) {
                    if (t >= 0.0)
                        tReconv = std::max(tReconv, t - P.breakAt);
                    else
                        ++unrecovered;
                }
                std::cout << std::fixed << std::setprecision(4) << "# failcell " << list[i]
                          << " seed=" << s << " breakAt=" << P.breakAt << " tDetect=";
                if (g_tDetect >= 0.0)
                    std::cout << g_tDetect;
                else
                    std::cout << "nan";
                std::cout << " tReconverge=";
                if (tReconv >= 0.0)
                    std::cout << tReconv;
                else
                    std::cout << "nan";
                if (unrecovered) std::cout << " unrecovered=" << unrecovered;
                std::cout << std::endl;
            }
            // #216 cell 1: the corridor split (counted from loadStart onward)
            // plus the probe flow's own whole-run PDR/delay — semantics at the
            // corridor globals in RunOne's file scope.
            if (!corridorLoad.empty()) {
                const double probePdr = g_probeTx ? 100.0 * g_probeRx / g_probeTx : 0.0;
                const double probeDelayMs = g_probeRx ? 1000.0 * g_probeDelay / g_probeRx : 0.0;
                std::cout << std::fixed << std::setprecision(2) << "# corridor " << list[i]
                          << " seed=" << s << " loadStart=" << corridorLoadAt
                          << " viaLoaded=" << g_viaLoaded << " viaClean=" << g_viaClean
                          << " viaOther=" << g_viaOther << " probePdr=" << probePdr
                          << " probeDelayMs=" << probeDelayMs << std::endl;
            }
        }
        agg[i].pdr /= runs;
        agg[i].meanDelayMs /= runs;
        agg[i].delay99Ms /= runs;
        agg[i].throughputKbps /= runs;
        agg[i].nrl /= runs;
        agg[i].nrlBytes /= runs;
        agg[i].jitterMs /= runs;
    }

    if (ArmIsolation::InWorker()) {
        std::string payload;
        Put(payload, agg[0]);
        ArmIsolation::WorkerFinish(payload);
    }

    const uint32_t nNodes = rows * cols;
    if (csv) {
        std::cout << "protocol,runs,rows,cols,nodes,links,isl_delay_ms,flows,"
                     "pdr_pct,delay_ms,delay99_ms,throughput_kbps,nrl,nrl_bytes,"
                     "jitter_ms\n";
        for (std::size_t i = 0; i < agg.size(); ++i) {
            const Result& a = agg[i];
            std::cout << std::fixed << list[i] << ',' << runs << ',' << rows << ',' << cols << ','
                      << nNodes << ',' << a.links << ',' << std::setprecision(1) << islDelayMs
                      << ',' << nFlows << ',' << std::setprecision(1) << a.pdr << ','
                      << a.meanDelayMs << ',' << a.delay99Ms << ',' << std::setprecision(2)
                      << a.throughputKbps << ',' << std::setprecision(3) << a.nrl << ','
                      << a.nrlBytes << ',' << std::setprecision(2) << a.jitterMs << '\n';
        }
        return 0;
    }

    // Print the mean degree alongside the link count (#226): a wrong topology is
    // visible here to anyone reading a run by eye, not only to the assertions.
    std::cout << std::fixed << std::setprecision(2) << "+Grid " << (torus ? "torus" : "open") << ' '
              << rows << 'x' << cols << " = " << nNodes << " satellites, " << agg.front().links
              << " ISLs (mean degree " << (nNodes ? 2.0 * agg.front().links / nNodes : 0.0) << ")"
              << " @ " << islDelayMs << " ms " << islRate << ", " << nFlows << " flows, " << simTime
              << " s, mean of " << runs << " run(s)\n\n";
    std::cout << std::setw(14) << std::left << "protocol" << std::right << std::setw(8) << "PDR%"
              << std::setw(11) << "delay(ms)" << std::setw(13) << "delay99(ms)" << std::setw(14)
              << "thrput(kbps)" << std::setw(8) << "NRL" << std::setw(11) << "NRLbytes"
              << std::setw(12) << "jitter(ms)" << '\n';
    std::cout << std::string(91, '-') << '\n';
    for (std::size_t i = 0; i < agg.size(); ++i) {
        const Result& a = agg[i];
        std::cout << std::fixed << std::setw(14) << std::left << list[i] << std::right
                  << std::setw(8) << std::setprecision(1) << a.pdr << std::setw(11) << a.meanDelayMs
                  << std::setw(13) << a.delay99Ms << std::setw(14) << std::setprecision(2)
                  << a.throughputKbps << std::setw(8) << std::setprecision(2) << a.nrl
                  << std::setw(11) << a.nrlBytes << std::setw(12) << a.jitterMs << '\n';
    }
    return 0;
}
