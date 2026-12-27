// Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
// SPDX-License-Identifier: GPL-2.0-only

/*
 * leo-walker: a time-varying LEO constellation on the arm registry
 * (sim-tools#5), moved from AntHocNet's ns3/anthocnet/examples/leo-walker.cc
 * (issues #192, #297). Bare issue numbers below are AntHocNet's. The program
 * is examples/leo-walker.cc; every arm of the registry runs here, and nothing
 * in this file names one: what an arm needs from this topology it asks for
 * through its hooks (Arm::Links, Arm::LearnLinkState, RunContext::position,
 * RunContext::linkDelayPeriod).
 *
 * The substrate is stock ns-3 (#193 decision): ns-3.48's
 * LeoCircularOrbitMobilityModel, installed as a Walker-delta shell by
 * LeoOrbitNodeHelper. This harness therefore builds only on ns-3 >= 3.48
 * (CMakeLists.txt guards it on the header).
 *
 * What moves, and how:
 *  - Satellites fly circular orbits. Each keeps its +grid ISLs (two in-plane,
 *    two to the neighbouring planes), whose propagation delay is re-read from
 *    the satellites' positions every --delayUpdate seconds.
 *  - Ground stations at real city coordinates are served by ONE satellite at
 *    a time over a ground-satellite link (GSL). The GSL is re-assigned on a
 *    scheduler clock (default every 15 s at second 12, the reconfiguration
 *    clock measured on Starlink, WWW 2024) to the highest-elevation
 *    satellite, and forced off-clock if the serving satellite drops below
 *    --minElevation. Each station has one stable interface on its own CSMA
 *    segment, which every satellite ever visible from it also joins; only the
 *    serving satellite's device can send or receive on it. A handover flips
 *    the satellite side only, so the station keeps one address that never
 *    goes down -- the identity a routing protocol answers for (with one p2p
 *    link per candidate the station's address sat on a downed interface and
 *    AODV never replied to the route requests for it).
 *  - Links are gated at the device, never at IP, for every routing arm (see
 *    SetLink): a protocol learns of a handover or a failure only from its
 *    own signalling. Only an arm that asks for more (Arm::Links: a
 *    global-knowledge bound, a schedule-driven protocol) also sees
 *    Ipv4::SetDown.
 *  - An unplanned-failure overlay takes ISLs down and up independently
 *    (unavailability --islDown, mean outage --islMeanDown s), and an optional
 *    mass failure (--massFailAt, --massFailFrac) switches off a fraction of
 *    the satellites at once -- the storm case adaptive routing should win.
 *
 * Traffic runs between ground stations (#211: endpoints are on the ground, so
 * GSL handover is endpoint churn the routing must absorb).
 *
 * --sagin (#581, the space-air-ground family): a HAPS relay layer between the
 * ground and the shell. Each city gets --haps high-altitude platforms at
 * --hapsAltitude km on a ring of --hapsRing km around it, each linked to the
 * city's station and to its ring neighbours by point-to-point links. The
 * platforms, not the stations, reach the shell: each holds the access segment
 * a station holds without --sagin (elevation-gated, handed over on the same
 * clock), and the station reaches space only through its platforms. Every
 * arm routes end to end over the three layers.
 *
 * Output: the isl-grid / routing-compare row format (PDR, delays, NRL, ...)
 * and ##RUN## per-seed rows, plus the handover metric family (#297 item 3):
 *   # handover   scheduled/forced GSL handovers, ISL failure events
 *   # outage     runs of >= 3 consecutive lost send attempts per flow (the
 *                sender's timeline), classified by the event that preceded
 *                them (startup / scheduled handover / unplanned failure /
 *                mass failure / other), with count, packets lost, median,
 *                90th percentile and max -- the classes are different claims
 *                and are never pooled
 *   # account    per flow: offered (send attempts) = delivered + outageLost +
 *                scatteredLost, with refused-at-source and duplicates shown
 *   # churn      hop-count changes per flow per minute (a lower bound on path
 *                changes: an equal-length reroute is invisible to it)
 *   # anchor     geometry checks: in-plane ISL length vs 2(R+h)sin(pi/S), and
 *                the orbital period vs 2*pi*sqrt(a^3/mu)
 *   # series     (--series) per-second one-way delay of flow 0 against the
 *                geodesic and fiber (2c/3) baselines, for RTT-over-time plots
 *
 * Each arm runs in its own process by default (--isolateArms,
 * arm-isolation.h): stock AODV's draws follow the heap on a node with several
 * interfaces (NS3-002), which every satellite here has.
 */

#include "arm-isolation.h"
#include "leo-geo-greedy.h"
#include "satellite-common.h"

#include "ns3/applications-module.h"
#include "ns3/core-module.h"
#include "ns3/csma-module.h"
#include "ns3/flow-monitor-module.h"
#include "ns3/geocentric-constant-position-mobility-model.h"
#include "ns3/internet-module.h"
#include "ns3/ipv4-flow-classifier.h"
#include "ns3/ipv4-l3-protocol.h"
#include "ns3/leo-orbit-node-helper.h"
#include "ns3/livelock-watch.h"
#include "ns3/network-module.h"
#include "ns3/point-to-point-module.h"
#include "ns3/satellite-harness.h"

#include <algorithm>
#include <cmath>
#include <iomanip>
#include <iostream>
#include <map>
#include <set>
#include <sstream>
#include <type_traits>
#include <utility>
#include <vector>

using namespace ns3;
using namespace routing_bench_detail;

namespace {

constexpr double kLightSpeed = 299792458.0;
constexpr double kEarthRadiusM = 6371000.0;
constexpr double kMuEarth = 3.986004418e14;  // m^3/s^2
constexpr uint8_t kInitialTtl = 64;

struct City {
    const char* name;
    double lat, lon;
};
// Fixed city pairs (#297 item 1). London-Tokyo is the long pair where an ISL
// path beats terrestrial fiber; the others cross oceans of different widths.
const City kCities[] = {
    {"NewYork", 40.7128, -74.0060},   {"London", 51.5074, -0.1278},
    {"SaoPaulo", -23.5505, -46.6333}, {"Johannesburg", -26.2041, 28.0473},
    {"Tokyo", 35.6762, 139.6503},     {"Sydney", -33.8688, 151.2093},
};
const std::pair<int, int> kPairs[] = {{0, 1}, {1, 4}, {2, 3}, {4, 5}};
// --pairs=hypatia: the one city pair whose RTT range Hypatia publishes on
// Starlink's first shell (Kassing et al., IMC 2020, Fig. 13: Paris-Luanda
// varies between 85 and 117 ms over 200 s) -- the #297 item 5 calibration.
const City kHypatiaCities[] = {{"Paris", 48.8566, 2.3522}, {"Luanda", -8.8390, 13.2894}};
const std::pair<int, int> kHypatiaPairs[] = {{0, 1}};
// The stations and pairs in force (the default set unless --pairs=hypatia).
std::vector<City> g_cities(std::begin(kCities), std::end(kCities));
std::vector<std::pair<int, int>> g_pairs(std::begin(kPairs), std::end(kPairs));

struct Params {
    uint32_t planes = 12, sats = 12, phasing = 1;
    double altKm = 550, incDeg = 53;
    double simTime = 300;
    uint32_t runs = 1, firstRun = 1, nFlows = 4;
    std::string protocols = "aodv,olsr";
    std::string islRate = "10Mbps", gslRate = "10Mbps";
    double cbrBps = 2048;
    double minElevDeg = 25;
    double clock = 15, clockOffset = 12;
    double islDown = 0.0, islMeanDown = 2.0;
    double massFailAt = -1, massFailFrac = 0.1;
    double delayUpdate = 0.1;
    double oracleInterval = 0;  ///< RunContext::linkDelayPeriod (s); 0 = --delayUpdate
    bool csv = false, series = false;
    std::string shell;
    std::string pairs = "default";
    /// #205: "terrestrial" keeps each protocol's own defaults. "propagation" sets
    /// the HopTime attribute, where a protocol has one, to this shell's mean
    /// ISL propagation delay at t = 0, the unloaded per-hop time of a link
    /// whose delay is propagation, not contention.
    std::string timingProfile = "terrestrial";
    std::string vizTrace;  ///< #641: the first run of an arm that records one
    double vizStep = 1.0;
    /// #581: the SAGIN air layer (see the file comment).
    bool sagin = false;
    uint32_t haps = 3;
    double hapsAltKm = 20, hapsRingKm = 150;
    uint64_t livelockEvents = bench::kDefaultLivelockEvents;
};

struct Result {
    uint64_t txPackets = 0, rxPackets = 0;
    double pdr = 0, meanDelayMs = 0, delay99Ms = 0, throughputKbps = 0;
    double nrl = 0, nrlBytes = 0, jitterMs = 0;
};

// --- per-run globals (the harness is single-threaded; reset in RunOne) ----------
WiredMeasurement g_meas;
std::vector<std::vector<double>> g_rxTimes;  // per flow: delivery times
std::vector<std::vector<int>> g_rxHops;      // per flow: hop count per delivery
std::vector<std::vector<double>> g_rxDelay;  // per flow: one-way delay per delivery
std::vector<std::pair<double, int>>
    g_events;  // (time, kind): 1 scheduled HO, 2 forced HO, 3 ISL fail, 4 mass fail
std::vector<std::vector<int>> g_flowGs;  // per flow: its two ground-station indices
std::vector<int> g_eventGs;              // per event: the ground station (handovers), else -1
std::vector<int> g_eventLink;            // per event: the ISL index (ISL failures), else -1
std::set<uint32_t> g_massVictimIds;      // node ids of the satellites the mass failure took
/// Forwarding path (node ids that forwarded it) of every data packet in
/// flight, by packet UID, and per flow (send time, path) of every delivered
/// one. An outage is blamed on an ISL failure or the mass failure only if it
/// touched the flow's last delivered path: with ~5 ISL failures a second
/// across a shell, "some failure in the last second" is always true and
/// would class every outage as unplanned.
std::map<uint64_t, std::vector<uint32_t>> g_pktPath;
std::vector<std::vector<std::pair<double, std::vector<uint32_t>>>> g_rxPath;
uint32_t g_scheduledHo = 0, g_forcedHo = 0, g_islFailures = 0;
uint32_t g_clockTicks = 0;                // HandoverClock firings (coherence rule)
std::vector<std::set<uint32_t>> g_rxSeq;  // per flow: distinct sequence numbers received
std::vector<uint64_t> g_rxDup;            // per flow: duplicate deliveries
/// One send attempt by a flow's UdpClient: when, and the sequence number it
/// went out with, or -1 if the source's stack refused it (no route). UdpClient
/// itself counts and numbers only ACCEPTED sends -- GetTotalTx() and the
/// SeqTs sequence never see a refused one -- so an offered load read from the
/// client drops exactly the packets an arm refuses at its origin and inflates
/// that arm's PDR (the #464 / #510 defect class). Attempts are counted here
/// instead, from the client's Tx trace, which fires before every Send.
struct Attempt {
    double t;
    int64_t seq;
};
std::vector<std::vector<Attempt>> g_attempts;

void OnClientTx(uint32_t f, Ptr<UdpClient> c, Ptr<const Packet>) {
    const uint64_t before = c->GetTotalTx();
    g_attempts[f].push_back({Simulator::Now().GetSeconds(), -1});
    const size_t idx = g_attempts[f].size() - 1;
    // Send() has returned by the time this runs: TotalTx grew iff accepted.
    Simulator::ScheduleNow([f, c, before, idx] {
        if (c->GetTotalTx() > before) g_attempts[f][idx].seq = static_cast<int64_t>(before / 64);
    });
}

/// Elevation angle (degrees) of satellite position `sat` seen from ground `gs`.
double ElevationDeg(const Vector& gs, const Vector& sat) {
    const Vector d(sat.x - gs.x, sat.y - gs.y, sat.z - gs.z);
    const double dn = std::sqrt(d.x * d.x + d.y * d.y + d.z * d.z);
    const double gn = std::sqrt(gs.x * gs.x + gs.y * gs.y + gs.z * gs.z);
    const double s = (d.x * gs.x + d.y * gs.y + d.z * gs.z) / (dn * gn);
    return std::asin(std::max(-1.0, std::min(1.0, s))) * 180.0 / M_PI;
}

/// Great-circle distance between two ground points (m).
double GreatCircle(double lat1, double lon1, double lat2, double lon2) {
    const double r = M_PI / 180.0;
    const double a = std::sin((lat2 - lat1) * r / 2), b = std::sin((lon2 - lon1) * r / 2);
    const double h = a * a + std::cos(lat1 * r) * std::cos(lat2 * r) * b * b;
    return 2 * kEarthRadiusM * std::asin(std::sqrt(h));
}

/// An ErrorModel that drops every frame: a failed ISL goes silent.
class DropAll : public ErrorModel {
public:
    static TypeId GetTypeId() {
        static TypeId tid = TypeId("ns3::RoutingBenchDropAll")
                                .SetParent<ErrorModel>()
                                .SetGroupName("Network")
                                .AddConstructor<DropAll>();
        return tid;
    }

private:
    bool DoCorrupt(Ptr<Packet>) override { return true; }
    void DoReset() override {}
};
NS_OBJECT_ENSURE_REGISTERED(DropAll);

struct Link {
    uint32_t a, b;
    Ptr<Channel> channel;
    Ptr<Ipv4> ipA, ipB;
    uint32_t ifA, ifB;
    Ptr<NetDevice> devA, devB;
    bool up = true;
    bool satSideOnly = false;  ///< GSL: the station side is never gated
};

/// How a link change reaches the routing. Every arm gets the same physical
/// gate at the device: a down ISL drops every frame at both ends, a GSL to a
/// non-serving satellite has that satellite's CSMA device unable to send or
/// receive. IP interfaces stay up, so each protocol learns of the change only
/// from its own signalling (hello loss, failed forwarding) -- the realistic
/// case, and the same for all of them. An arm that asks for
/// LinkKnowledge::Interface additionally gets Ipv4::SetDown/SetUp: reading link
/// state directly IS a global-knowledge bound. One that asks for
/// LinkKnowledge::Scheduled gets it for PREDICTED changes only (the GSL
/// handovers, which the orbit schedule and the station's own reassignment make
/// known); unpredicted ISL failures reach it through the LSA flood instead
/// (FloodLsa below, #707). (Interface-down for every arm also crashed stock
/// AODV: a hello or RERR it had already scheduled, with up to 10 ms of jitter,
/// on a socket whose interface went down meanwhile hits the "Valid AODV source
/// address not found" assertion in LoopbackRoute.)
bench::LinkKnowledge g_links = bench::LinkKnowledge::Signalled;
Ptr<DropAll> g_dropAll;

/// `predicted` false: a failure, which a Scheduled arm must not see at IP.
void SetLink(Link& l, bool up, bool predicted = true) {
    if (l.up == up) return;
    l.up = up;
    if (l.satSideOnly) {
        Ptr<CsmaNetDevice> d = DynamicCast<CsmaNetDevice>(l.devB);
        d->SetSendEnable(up);
        d->SetReceiveEnable(up);
    } else {
        DynamicCast<PointToPointNetDevice>(l.devA)->SetReceiveErrorModel(up ? nullptr : g_dropAll);
        DynamicCast<PointToPointNetDevice>(l.devB)->SetReceiveErrorModel(up ? nullptr : g_dropAll);
    }
    if (g_links == bench::LinkKnowledge::Signalled ||
        (g_links == bench::LinkKnowledge::Scheduled && !predicted)) {
        return;
    }
    if (up) {
        if (!l.satSideOnly) l.ipA->SetUp(l.ifA);
        l.ipB->SetUp(l.ifB);
    } else {
        if (!l.satSideOnly) l.ipA->SetDown(l.ifA);
        l.ipB->SetDown(l.ifB);
    }
}

struct World {
    NodeContainer sats, ground;
    /// #581: the access nodes, which hold the space segment: the stations
    /// themselves, or with --sagin the HAPS layer (air). accessCity maps an
    /// access index to its city.
    NodeContainer air, access;
    std::vector<uint32_t> accessCity;
    /// #581: the air layer's fixed links (station-HAPS, HAPS-HAPS); a/b are
    /// global indices: satellites, then access nodes, then stations.
    std::vector<Link> airLinks;
    std::vector<Link> isls;
    // gsl[g] = links from ground station g to its candidate satellites
    std::vector<std::vector<Link>> gsl;
    std::vector<int> serving;  // per station: index into gsl[g], -1 none
    std::vector<bool> satUp;
    bool sagin = false;
    Ptr<bench::Arm> arm;
    bench::RunContext* run = nullptr;
    /// #550: the unpredicted link events so far, and per ISL that had one the
    /// newest each node has been told of (by FloodLsa's node index).
    uint32_t linkEvents = 0;
    std::map<Ptr<Channel>, std::vector<uint32_t>> heard;
};

/// RunContext::position (#581). Greedy forwarding on raw Earth-centred
/// positions never leaves the ground: the chord between two cities runs
/// through the Earth, so every satellite is farther from the destination than
/// the source station is (measured: 0 % delivered on walker16). A position-based
/// protocol here therefore sees each node at its latitude and longitude on one
/// common sphere of radius kSphereM -- distance becomes angular separation, as
/// seen from the Earth's centre, and climbing to the shell costs nothing. The
/// 10 000 km shift on every axis keeps the coordinates positive (a header may
/// carry them unsigned); a translation changes no distance.
constexpr double kOffsetM = 1.0e7;
constexpr double kSphereM = 7.0e6;
Vector AngularPosition(Ptr<Node> n) {
    const Vector p = EcefPosition(n);
    const double r = std::sqrt(p.x * p.x + p.y * p.y + p.z * p.z);
    const double k = r > 0 ? kSphereM / r : 0.0;
    return Vector(p.x * k + kOffsetM, p.y * k + kOffsetM, p.z * k + kOffsetM);
}

void UpdateDelays(World* w, double every) {
    for (Link& l : w->isls) {
        const double d = Dist(EcefPosition(w->sats.Get(l.a)), EcefPosition(w->sats.Get(l.b)));
        l.channel->SetAttribute("Delay", TimeValue(Seconds(d / kLightSpeed)));
    }
    for (uint32_t g = 0; g < w->gsl.size(); ++g) {
        for (Link& l : w->gsl[g]) {
            if (!l.up) continue;
            const double d = Dist(EcefPosition(w->access.Get(g)), EcefPosition(w->sats.Get(l.b)));
            l.channel->SetAttribute("Delay", TimeValue(Seconds(d / kLightSpeed)));
        }
    }
    Simulator::Schedule(Seconds(every), &UpdateDelays, w, every);
}

/// Best visible serving satellite for station g (index into gsl[g]), or -1.
int BestGsl(World* w, uint32_t g, double minElev) {
    const Vector gs = EcefPosition(w->access.Get(g));
    int best = -1;
    double bestEl = minElev;
    for (uint32_t k = 0; k < w->gsl[g].size(); ++k) {
        const uint32_t s = w->gsl[g][k].b;
        if (!w->satUp[s]) continue;
        const double el = ElevationDeg(gs, EcefPosition(w->sats.Get(s)));
        if (el >= bestEl) {
            bestEl = el;
            best = static_cast<int>(k);
        }
    }
    return best;
}

/// #581: after a city's HAPS change service, refresh what the location
/// service says: the station's serving satellite is its first
/// served HAPS's, and each node's uplink (LeoLocations).
void SaginService(World* w, uint32_t city) {
    const uint32_t n = static_cast<uint32_t>(w->access.GetN());
    Ptr<Node> station = w->ground.Get(city), firstHaps, firstSat;
    for (uint32_t g = 0; g < n; ++g) {
        if (w->accessCity[g] != city || w->serving[g] < 0) continue;
        firstHaps = w->access.Get(g);
        firstSat = w->sats.Get(w->gsl[g][w->serving[g]].b);
        break;
    }
    Locations().serving[station->GetId()] = firstSat;
    Locations().uplink[station->GetId()] = firstHaps;
    for (uint32_t g = 0; g < n; ++g) {
        if (w->accessCity[g] != city) continue;
        Locations().uplink[w->access.Get(g)->GetId()] =
            w->serving[g] >= 0 ? w->sats.Get(w->gsl[g][w->serving[g]].b) : firstHaps;
    }
}

void Handover(World* w, uint32_t g, int to, int kind) {
    const int from = w->serving[g];
    if (from == to) return;
    if (from >= 0) SetLink(w->gsl[g][from], false);
    if (to >= 0) SetLink(w->gsl[g][to], true);
    w->serving[g] = to;
    Locations().serving[w->access.Get(g)->GetId()] =
        to >= 0 ? w->sats.Get(w->gsl[g][to].b) : nullptr;
    if (w->sagin) SaginService(w, w->accessCity[g]);
    g_events.emplace_back(Simulator::Now().GetSeconds(), kind);
    g_eventGs.push_back(static_cast<int>(w->accessCity[g]));
    g_eventLink.push_back(-1);
    (kind == 1 ? g_scheduledHo : g_forcedHo)++;
}

void HandoverClock(World* w, const Params* P) {
    ++g_clockTicks;
    for (uint32_t g = 0; g < w->access.GetN(); ++g) Handover(w, g, BestGsl(w, g, P->minElevDeg), 1);
    Simulator::Schedule(Seconds(P->clock), &HandoverClock, w, P);
}

/// Between clock ticks: if the serving satellite sets (or fails), hand over now.
void VisibilityWatch(World* w, const Params* P) {
    for (uint32_t g = 0; g < w->access.GetN(); ++g) {
        const int k = w->serving[g];
        bool lost = k < 0;
        if (k >= 0) {
            const uint32_t s = w->gsl[g][k].b;
            lost = !w->satUp[s] ||
                   ElevationDeg(EcefPosition(w->access.Get(g)), EcefPosition(w->sats.Get(s))) <
                       P->minElevDeg;
        }
        if (lost) {
            const int best = BestGsl(w, g, P->minElevDeg);
            if (best != k) Handover(w, g, best, 2);
        }
    }
    Simulator::Schedule(Seconds(0.5), &VisibilityWatch, w, P);
}

/// #707: one OSPF Link State Update carrying one router-LSA (RFC 2328):
/// IP 20 + OSPF header 24 + LSA count 4 + LSA header 20 + router-LSA fields
/// 4 + 12 per link for a satellite's 4 ISLs = 120 bytes.
constexpr uint32_t kLsaBytes = 120;

/// #707: a Scheduled arm learns an unpredicted ISL change from a flood. The
/// surviving endpoint `origin` detects it at once (link-layer loss of
/// carrier; no hello, so no dead interval -- the optimistic case for the
/// arm) and floods a router-LSA. The flood travels over the links that are
/// physically up, so each node learns at origin + the propagation delay of
/// its fastest path; each node that receives it forwards it once on every
/// other up link, and every one of those transmissions is counted as this
/// arm's routing control (NRL, NRL bytes). `event` orders the changes: after a
/// short outage the repair's flood can overtake the failure's, and a node that
/// knows the newer state ignores the older LSA (RFC 2328, 13.1; #550).
void FloodLsa(World* w, uint32_t event, uint32_t origin, std::vector<Ptr<Channel>> channels,
              bool down) {
    const uint32_t nSat = w->sats.GetN();
    const uint32_t nAcc = w->access.GetN();
    // Satellites, access nodes, then (with --sagin) the stations behind them.
    const uint32_t n = nSat + nAcc + (w->sagin ? w->ground.GetN() : 0);
    // Up adjacency over satellites and stations, with each link's delay.
    std::vector<std::vector<std::pair<uint32_t, double>>> adj(n);
    auto delayOf = [](const Link& l) {
        TimeValue d;
        l.channel->GetAttribute("Delay", d);
        return d.Get().GetSeconds();
    };
    for (const Link& l : w->isls) {
        if (!l.up || !w->satUp[l.a] || !w->satUp[l.b]) continue;
        const double d = delayOf(l);
        adj[l.a].emplace_back(l.b, d);
        adj[l.b].emplace_back(l.a, d);
    }
    for (uint32_t g = 0; g < nAcc; ++g) {
        const int k = w->serving[g];
        if (k < 0) continue;
        const Link& l = w->gsl[g][k];
        const double d = delayOf(l);
        adj[nSat + g].emplace_back(l.b, d);
        adj[l.b].emplace_back(nSat + g, d);
    }
    for (const Link& l : w->airLinks) {  // #581: fixed, always up
        const double d = delayOf(l);
        adj[l.a].emplace_back(l.b, d);
        adj[l.b].emplace_back(l.a, d);
    }
    std::vector<double> at(n, -1.0);
    std::set<std::pair<double, uint32_t>> q;
    at[origin] = 0;
    q.emplace(0.0, origin);
    while (!q.empty()) {
        const auto [t, u] = *q.begin();
        q.erase(q.begin());
        for (const auto& [v, d] : adj[u]) {
            if (at[v] < 0 || t + d < at[v]) {
                if (at[v] >= 0) q.erase({at[v], v});
                at[v] = t + d;
                q.emplace(at[v], v);
            }
        }
    }
    for (const Ptr<Channel>& ch : channels) w->heard[ch].resize(n);
    g_meas.AddLinkStateFlood();
    for (uint32_t u = 0; u < n; ++u) {
        if (at[u] < 0) continue;
        // The originator sends on every up link; every other node forwards
        // on all but the one it heard the LSA on first.
        const uint64_t tx = adj[u].size() - (u == origin ? 0 : 1);
        g_meas.AddControl(tx, tx * kLsaBytes);
        Ptr<Node> node = u < nSat          ? w->sats.Get(u)
                         : u < nSat + nAcc ? w->access.Get(u - nSat)
                                           : w->ground.Get(u - nSat - nAcc);
        Simulator::Schedule(Seconds(at[u]), [w, event, u, node, channels, down] {
            for (const Ptr<Channel>& ch : channels) {
                uint32_t& newest = w->heard[ch][u];
                if (event < newest) continue;
                newest = event;
                w->arm->LearnLinkState(*w->run, node, ch, down);
            }
        });
    }
}

void IslFail(World* w, uint32_t i, bool down, double meanDown, double meanUp,
             Ptr<ExponentialRandomVariable> downVar, Ptr<ExponentialRandomVariable> upVar) {
    Link& l = w->isls[i];
    // #707: unpredicted, so a Scheduled arm learns it from both endpoints'
    // floods rather than at IP.
    const bool live = w->satUp[l.a] && w->satUp[l.b];
    const uint32_t event = ++w->linkEvents;
    if (down) {
        if (live) SetLink(l, false, false);
        if (g_links == bench::LinkKnowledge::Scheduled && live) {
            FloodLsa(w, event, l.a, {l.channel}, true);
            FloodLsa(w, event, l.b, {l.channel}, true);
        }
        g_events.emplace_back(Simulator::Now().GetSeconds(), 3);
        g_eventGs.push_back(-1);
        g_eventLink.push_back(static_cast<int>(i));
        ++g_islFailures;
        Simulator::Schedule(Seconds(downVar->GetValue(meanDown, 0)), &IslFail, w, i, false,
                            meanDown, meanUp, downVar, upVar);
    } else {
        if (live) SetLink(l, true, false);
        if (g_links == bench::LinkKnowledge::Scheduled && live) {
            FloodLsa(w, event, l.a, {l.channel}, false);
            FloodLsa(w, event, l.b, {l.channel}, false);
        }
        Simulator::Schedule(Seconds(upVar->GetValue(meanUp, 0)), &IslFail, w, i, true, meanDown,
                            meanUp, downVar, upVar);
    }
}

void MassFail(World* w, std::vector<uint32_t> victims) {
    for (uint32_t s : victims) {
        w->satUp[s] = false;
        g_massVictimIds.insert(w->sats.Get(s)->GetId());
    }
    // #707: each surviving neighbour of a victim floods one router-LSA
    // listing every ISL it lost.
    std::map<uint32_t, std::vector<Ptr<Channel>>> lost;
    for (Link& l : w->isls) {
        if (!w->satUp[l.a] || !w->satUp[l.b]) {
            if (l.up) {
                if (w->satUp[l.a]) lost[l.a].push_back(l.channel);
                if (w->satUp[l.b]) lost[l.b].push_back(l.channel);
            }
            SetLink(l, false, false);
        }
    }
    if (g_links == bench::LinkKnowledge::Scheduled) {
        const uint32_t event = ++w->linkEvents;
        for (const auto& [origin, channels] : lost) FloodLsa(w, event, origin, channels, true);
    }
    g_events.emplace_back(Simulator::Now().GetSeconds(), 4);
    g_eventGs.push_back(-1);
    g_eventLink.push_back(-1);
}

/// Per-delivery bookkeeping at the destination's IP layer: time, hop count
/// (initial TTL minus the arriving TTL), one-way delay (from the FlowMonitor-
/// independent timestamp the source wrote into the packet payload).
std::map<uint32_t, uint32_t> g_dstAddrToFlow;
void LocalDeliver(const Ipv4Header& ip, Ptr<const Packet> p, uint32_t) {
    auto it = g_dstAddrToFlow.find(ip.GetDestination().Get());
    if (it == g_dstAddrToFlow.end() || ip.GetProtocol() != 17) return;  // UDP only (not ICMP)
    Ptr<Packet> c = p->Copy();
    UdpHeader udp;
    if (Node::ChecksumEnabled()) {
        udp.EnableChecksums();
        udp.InitializeChecksum(ip.GetSource(), ip.GetDestination(), ip.GetProtocol());
    }
    if (!c->RemoveHeader(udp) || udp.GetDestinationPort() != kSatDataPort) return;
    // UDP drops it, as it does one whose source was rewritten (NS3-009).
    if (!udp.IsChecksumOk()) return;
    SeqTsHeader ts;
    if (c->GetSize() < ts.GetSerializedSize()) return;
    c->RemoveHeader(ts);
    const uint32_t f = it->second;
    const double now = Simulator::Now().GetSeconds();
    g_rxTimes[f].push_back(now);
    g_rxHops[f].push_back(kInitialTtl - ip.GetTtl());
    g_rxDelay[f].push_back(now - ts.GetTs().GetSeconds());
    if (!g_rxSeq[f].insert(ts.GetSeq()).second) ++g_rxDup[f];
    auto path = g_pktPath.find(p->GetUid());
    g_rxPath[f].emplace_back(ts.GetTs().GetSeconds(),
                             path == g_pktPath.end() ? std::vector<uint32_t>{} : path->second);
    if (path != g_pktPath.end()) g_pktPath.erase(path);
}

/// Every forwarding hop of a data packet (UnicastForward at each node).
void OnForward(uint32_t node, const Ipv4Header& ip, Ptr<const Packet> p, uint32_t) {
    if (ip.GetProtocol() != 17 || !g_dstAddrToFlow.count(ip.GetDestination().Get())) return;
    g_pktPath[p->GetUid()].push_back(node);
}

/// #581: one access site (where a node holds the space segment): a station,
/// or with --sagin one of its city's HAPS.
struct Site {
    double lat, lon, altM;
    uint32_t city;
};

/// The point `distM` from (lat, lon) along initial bearing `bearingDeg`, on
/// the sphere of radius kEarthRadiusM (degrees in, degrees out).
std::pair<double, double> Destination(double lat, double lon, double bearingDeg, double distM) {
    const double r = M_PI / 180.0, d = distM / kEarthRadiusM, th = bearingDeg * r;
    const double p1 = lat * r, l1 = lon * r;
    const double p2 =
        std::asin(std::sin(p1) * std::cos(d) + std::cos(p1) * std::sin(d) * std::cos(th));
    const double l2 = l1 + std::atan2(std::sin(th) * std::sin(d) * std::cos(p1),
                                      std::cos(d) - std::sin(p1) * std::sin(p2));
    return {p2 / r, l2 / r};
}

std::vector<Site> AccessSites(const Params& P) {
    std::vector<Site> out;
    for (uint32_t c = 0; c < g_cities.size(); ++c) {
        if (!P.sagin) {
            out.push_back({g_cities[c].lat, g_cities[c].lon, 0.0, c});
            continue;
        }
        for (uint32_t k = 0; k < P.haps; ++k) {
            const auto [la, lo] = Destination(g_cities[c].lat, g_cities[c].lon, 360.0 * k / P.haps,
                                              P.hapsRingKm * 1000);
            out.push_back({la, lo, P.hapsAltKm * 1000, c});
        }
    }
    return out;
}

Vector SitePosition(const Site& s) {
    Ptr<GeocentricConstantPositionMobilityModel> m =
        CreateObject<GeocentricConstantPositionMobilityModel>();
    m->SetGeographicPosition(Vector(s.lat, s.lon, s.altM));
    return m->GetGeocentricPosition();
}

/// The shell's +grid ISLs and their mean lengths at t = 0 (km).
struct IslPlan {
    std::vector<std::pair<uint32_t, uint32_t>> links;
    uint32_t shift = 0;
    double crossKm = 0, sameSlotKm = 0, inPlaneKm = 0;
    double meanM = 0;  ///< over every link (#205)
};

/// +grid ISLs. Node i is plane i / S, slot i % S (LeoCircularOrbitAllocator
/// order). In-plane: slot s <-> s+1. Cross-plane: plane p slot s <-> plane
/// p+1 slot (s + shift) % S, one constant shift for the whole shell (a
/// pairing that never changes, as on a real +grid), chosen as the shift
/// that minimises the mean cross-link length over every (p, s) at t=0 --
/// the slots of a plane sample the whole orbit, so that mean is the
/// orbit average. It is NOT simply "same slot": the Walker phasing F and
/// the RAAN rotation between neighbouring planes both move the along-track
/// position of the nearest partner. Same-slot pairing wired Starlink S1's
/// cross links at a median 1470 km instead of ~640 km and put
/// Paris-Luanda at ~270 ms RTT against Hypatia's 85-117 ms; on the 16 x 16
/// shell it chose a mean 2527 km over 1838 km. Across the seam (last plane
/// -> plane 0) the offset wraps through the whole shell, so the partner is
/// the nearest plane-0 satellite at t=0.
IslPlan PlanIsls(const NodeContainer& sats, const Params& P) {
    IslPlan plan;
    const uint32_t S = P.sats, Pn = P.planes;
    auto crossMeanKm = [&](uint32_t k) {
        double sum = 0;
        uint32_t n = 0;
        for (uint32_t p = 0; p + 1 < Pn; ++p) {
            for (uint32_t s = 0; s < S; ++s) {
                sum += Dist(EcefPosition(sats.Get(p * S + s)),
                            EcefPosition(sats.Get((p + 1) * S + (s + k) % S)));
                ++n;
            }
        }
        return n ? sum / n / 1000.0 : 0.0;
    };
    uint32_t shift = 0;
    double bestMean = 1e300;
    for (uint32_t k = 0; k < S; ++k) {
        const double m = crossMeanKm(k);
        if (m < bestMean - 1e-9) {
            bestMean = m;
            shift = k;
        }
    }
    for (uint32_t p = 0; p < Pn; ++p) {
        for (uint32_t s = 0; s < S; ++s) {
            const uint32_t i = p * S + s;
            plan.links.emplace_back(i, p * S + (s + 1) % S);
            uint32_t j;
            if (p + 1 < Pn) {
                j = (p + 1) * S + (s + shift) % S;
            } else {
                j = 0;
                double best = 1e30;
                for (uint32_t k = 0; k < S; ++k) {
                    const double d = Dist(EcefPosition(sats.Get(i)), EcefPosition(sats.Get(k)));
                    if (d < best) {
                        best = d;
                        j = k;
                    }
                }
            }
            if (Pn == 2 && p == 1) continue;  // two planes: one cross link per slot
            plan.links.emplace_back(i, j);
        }
    }
    const double inPlaneM = Dist(EcefPosition(sats.Get(0)), EcefPosition(sats.Get(1)));
    const double nIn = static_cast<double>(S) * Pn;
    const double nCross = Pn == 2 ? S : static_cast<double>(S) * Pn;
    plan.shift = shift;
    plan.crossKm = bestMean;
    plan.sameSlotKm = crossMeanKm(0);
    plan.inPlaneKm = inPlaneM / 1000.0;
    plan.meanM = (nIn * inPlaneM + nCross * (bestMean * 1000.0)) / (nIn + nCross);
    return plan;
}

/// What every run of the process shares: the ISLs, and per access site the
/// satellites it ever sees.
struct Geometry {
    IslPlan isls;
    std::vector<std::set<uint32_t>> cand;
};

/// Probe pass: build the shell and the stations alone, sample which
/// satellites each station sees above the minimum elevation at every second of
/// the run, and tear the probe down. Orbits are deterministic, so the real run
/// (a fresh shell from a fresh helper) flies exactly the same positions.
///
/// The same probe shell gives the ISLs (PlanIsls), so the header lines come
/// from the parent once, whatever the arms (--isolateArms).
Geometry ProbeShell(const Params& P) {
    LeoOrbitNodeHelper orbit;
    NodeContainer sats = orbit.CreateNodesAndInstallMobility(
        LeoOrbitalShell(P.altKm, P.incDeg, P.planes, P.sats, P.phasing, 360.0));
    Geometry geo;
    geo.isls = PlanIsls(sats, P);
    // #581: the access sites: the stations, or with --sagin their HAPS.
    const std::vector<Site> sites = AccessSites(P);
    const uint32_t nGs = static_cast<uint32_t>(sites.size());
    std::vector<Vector> gs(nGs);
    for (uint32_t g = 0; g < nGs; ++g) gs[g] = SitePosition(sites[g]);
    std::vector<std::set<uint32_t>>& cand = geo.cand;
    cand.resize(nGs);
    for (double t = 0; t <= P.simTime; t += 1.0) {
        Simulator::Schedule(Seconds(t), [&] {
            for (uint32_t s = 0; s < sats.GetN(); ++s) {
                const Vector sp = EcefPosition(sats.Get(s));
                for (uint32_t g = 0; g < nGs; ++g) {
                    if (ElevationDeg(gs[g], sp) >= P.minElevDeg) cand[g].insert(s);
                }
            }
        });
    }
    Simulator::Stop(Seconds(P.simTime + 0.5));
    Simulator::Run();
    Simulator::Destroy();
    return geo;
}

/// Geometry anchors (#237 discipline): checks a wrong substrate cannot pass.
///  - every satellite's distance from the Earth's centre is constant and the
///    same for all (a circular shell), and the in-plane neighbour distance
///    equals the chord 2 r sin(pi/S) for that radius;
///  - the shell is rigid: the in-plane chord is unchanged half an orbital
///    period later, where the period is 2 pi sqrt(r^3 / mu).
void Anchors(const Params& P) {
    LeoOrbitNodeHelper orbit;
    NodeContainer sats = orbit.CreateNodesAndInstallMobility(
        LeoOrbitalShell(P.altKm, P.incDeg, P.planes, P.sats, P.phasing, 360.0));
    double rMin = 1e30, rMax = 0, chordErr0 = 0, chordErrHalf = 0, r0 = 0, period = 0;
    auto sample = [&](double* chordErr) {
        for (uint32_t i = 0; i < sats.GetN(); ++i) {
            const Vector p = EcefPosition(sats.Get(i));
            const double r = std::sqrt(p.x * p.x + p.y * p.y + p.z * p.z);
            rMin = std::min(rMin, r);
            rMax = std::max(rMax, r);
        }
        r0 = rMax;
        const double chord = 2 * r0 * std::sin(M_PI / P.sats);
        for (uint32_t pl = 0; pl < P.planes; ++pl) {
            for (uint32_t s = 0; s < P.sats; ++s) {
                const double d = Dist(EcefPosition(sats.Get(pl * P.sats + s)),
                                      EcefPosition(sats.Get(pl * P.sats + (s + 1) % P.sats)));
                *chordErr = std::max(*chordErr, std::fabs(d - chord));
            }
        }
    };
    Simulator::Schedule(Seconds(0), [&] {
        sample(&chordErr0);
        period = 2 * M_PI * std::sqrt(r0 * r0 * r0 / kMuEarth);
        Simulator::Schedule(Seconds(period / 2), [&] { sample(&chordErrHalf); });
    });
    Simulator::Run();
    Simulator::Destroy();
    std::cout << std::fixed << std::setprecision(3) << "# anchor shell radiusKm=" << r0 / 1000
              << " altitudeKm(sphere)=" << (r0 - kEarthRadiusM) / 1000
              << " radiusSpreadM=" << (rMax - rMin)
              << " chordKm=" << 2 * r0 * std::sin(M_PI / P.sats) / 1000
              << " chordErrM(t=0)=" << chordErr0 << " chordErrM(t=T/2)=" << chordErrHalf
              << " periodMin=" << period / 60 << "\n";
}

double Quantile(std::vector<double> v, double q) {
    if (v.empty()) return std::nan("");
    std::sort(v.begin(), v.end());
    return v[std::min(v.size() - 1, static_cast<size_t>(q * v.size()))];
}

Result RunOne(const std::string& proto, const Params& P, const bench::RunContext& scenario,
              uint32_t seed, const Geometry& geo) {
    const std::vector<std::set<uint32_t>>& cand = geo.cand;
    RngSeedManager::SetSeed(1);
    RngSeedManager::SetRun(seed);
    const int64_t streamBase = static_cast<int64_t>(seed) * kSatStreamStride;
    int64_t stream = streamBase;
    int64_t appStream = streamBase + kSatAppStreamOffset;
    g_meas.Reset();
    LeoLocations& loc = Locations();
    loc.byAddress.clear();
    loc.serving.clear();
    // #581: before this run schedules anything, so the last run's nodes it
    // held are released while their timers' events still belong to it.
    loc.uplink.clear();
    g_events.clear();
    g_eventGs.clear();
    g_eventLink.clear();
    g_massVictimIds.clear();
    g_pktPath.clear();
    g_scheduledHo = g_forcedHo = g_islFailures = 0;
    g_clockTicks = 0;
    g_dstAddrToFlow.clear();

    World w;
    LeoOrbitNodeHelper orbit;
    w.sats = orbit.CreateNodesAndInstallMobility(
        LeoOrbitalShell(P.altKm, P.incDeg, P.planes, P.sats, P.phasing, 360.0));
    const uint32_t nSat = w.sats.GetN();
    w.satUp.assign(nSat, true);
    const uint32_t nGs = static_cast<uint32_t>(g_cities.size());
    w.ground.Create(nGs);
    for (uint32_t g = 0; g < nGs; ++g) {
        Ptr<GeocentricConstantPositionMobilityModel> m =
            CreateObject<GeocentricConstantPositionMobilityModel>();
        m->SetGeographicPosition(Vector(g_cities[g].lat, g_cities[g].lon, 0));
        w.ground.Get(g)->AggregateObject(m);
    }
    // #581: the access nodes. Without --sagin they are the stations.
    const std::vector<Site> sites = AccessSites(P);
    if (P.sagin) {
        w.air.Create(static_cast<uint32_t>(sites.size()));
        for (uint32_t h = 0; h < sites.size(); ++h) {
            Ptr<GeocentricConstantPositionMobilityModel> m =
                CreateObject<GeocentricConstantPositionMobilityModel>();
            m->SetGeographicPosition(Vector(sites[h].lat, sites[h].lon, sites[h].altM));
            w.air.Get(h)->AggregateObject(m);
        }
        w.access = w.air;
    } else {
        w.access = w.ground;
    }
    for (const Site& site : sites) w.accessCity.push_back(site.city);
    const uint32_t nAcc = w.access.GetN();
    w.sagin = loc.sagin = P.sagin;

    // Routing on every node (satellites and stations alike), by a fresh arm for
    // every run, so no state leaks from one into the next.
    NodeContainer all(w.sats, w.ground);
    if (P.sagin) all.Add(w.air);
    Ptr<bench::Arm> arm = bench::Registry().Make(proto);
    NS_ABORT_MSG_IF(!arm, "unknown protocol '" << proto << "'");
    bench::RunContext run = scenario;
    run.nodes = all;
    run.seed = seed;
    w.arm = arm;
    w.run = &run;
    InternetStackHelper internet;
    arm->InstallRouting(internet, run);
    internet.Install(all);
    TakeSatStreams(stream, streamBase, internet.AssignStreams(all, stream),
                   "internet stack (arp request jitter)");
    TakeSatStreams(stream, streamBase, arm->AssignStreams(run, stream), proto.c_str());
    arm->AfterStack(run);
    // #205: before any interface is up, so a protocol builds its state with it.
    if (P.timingProfile == "propagation") SetHopTime(all, geo.isls.meanM / kLightSpeed);

    g_links = arm->Links();
    g_dropAll = CreateObject<DropAll>();
    PointToPointHelper isl;
    isl.SetDeviceAttribute("DataRate", StringValue(P.islRate));
    Ipv4AddressHelper addr;
    addr.SetBase("10.0.0.0", "255.255.255.252");
    auto build = [&](PointToPointHelper& h, Ptr<Node> a, Ptr<Node> b, uint32_t ia, uint32_t ib) {
        NetDeviceContainer d = h.Install(a, b);
        Ipv4InterfaceContainer ifc = addr.Assign(d);
        addr.NewNetwork();
        Link l;
        l.a = ia;
        l.b = ib;
        l.channel = d.Get(0)->GetChannel();
        l.ipA = ifc.Get(0).first;
        l.ifA = ifc.Get(0).second;
        l.ipB = ifc.Get(1).first;
        l.ifB = ifc.Get(1).second;
        l.devA = d.Get(0);
        l.devB = d.Get(1);
        return l;
    };

    for (const auto& [i, j] : geo.isls.links) {
        w.isls.push_back(build(isl, w.sats.Get(i), w.sats.Get(j), i, j));
    }

    // #581: the air layer's fixed links, each city's station to every one of
    // its HAPS and each HAPS to its ring neighbours, at the access rate, with
    // the propagation delay of their (constant) length. Built before the
    // access segments, so a station's first interface is its first HAPS link.
    if (P.sagin) {
        PointToPointHelper airH;
        airH.SetDeviceAttribute("DataRate", StringValue(P.gslRate));
        auto fixed = [&](Ptr<Node> a, Ptr<Node> b, uint32_t ia, uint32_t ib) {
            Link l = build(airH, a, b, ia, ib);
            const double d = Dist(EcefPosition(a), EcefPosition(b));
            l.channel->SetAttribute("Delay", TimeValue(Seconds(d / kLightSpeed)));
            w.airLinks.push_back(l);
        };
        for (uint32_t h = 0; h < nAcc; ++h) {
            const uint32_t c = w.accessCity[h];
            fixed(w.ground.Get(c), w.air.Get(h), nSat + nAcc + c, nSat + h);
        }
        for (uint32_t c = 0; c < nGs; ++c) {
            for (uint32_t k = 0; k < P.haps && P.haps > 1; ++k) {
                if (P.haps == 2 && k == 1) break;  // two HAPS: one ring link
                const uint32_t h = c * P.haps + k, h2 = c * P.haps + (k + 1) % P.haps;
                fixed(w.air.Get(h), w.air.Get(h2), nSat + h, nSat + h2);
            }
        }
    }

    // GSL candidates (from the probe pass -- it must run before any
    // run builds nodes, because Simulator::Destroy disposes every node in the
    // global NodeList): one link per (station, satellite ever visible), all
    // down until a handover raises it.
    w.gsl.resize(nAcc);
    w.serving.assign(nAcc, -1);
    CsmaHelper gsl;
    gsl.SetChannelAttribute("DataRate", StringValue(P.gslRate));
    for (uint32_t g = 0; g < nAcc; ++g) {
        if (cand[g].empty()) continue;
        NodeContainer seg(w.access.Get(g));
        for (uint32_t s : cand[g]) seg.Add(w.sats.Get(s));
        NetDeviceContainer d = gsl.Install(seg);
        // CSMA backoff draws randomness: pin it, or the auto-assigned streams
        // shift with every earlier run in this process and an arm's result
        // depends on which arms ran before it (#352).
        TakeSatStreams(stream, streamBase, gsl.AssignStreams(d, stream), "ground-satellite links");
        Ipv4AddressHelper ga;
        std::ostringstream net;
        net << "10." << (200 + g) << ".0.0";
        ga.SetBase(net.str().c_str(), "255.255.0.0");
        Ipv4InterfaceContainer ifc = ga.Assign(d);
        uint32_t k = 1;
        for (uint32_t s : cand[g]) {
            Link l;
            l.a = g;
            l.b = s;
            l.channel = d.Get(0)->GetChannel();
            l.ipA = ifc.Get(0).first;
            l.ifA = ifc.Get(0).second;
            l.ipB = ifc.Get(k).first;
            l.ifB = ifc.Get(k).second;
            l.devA = d.Get(0);
            l.devB = d.Get(k);
            l.satSideOnly = true;
            ++k;
            SetLink(l, false);
            w.gsl[g].push_back(l);
        }
    }

    // Every assigned address -> its node (the location service).
    for (uint32_t i = 0; i < all.GetN(); ++i) {
        Ptr<Ipv4> ip = all.Get(i)->GetObject<Ipv4>();
        for (uint32_t k = 1; k < ip->GetNInterfaces(); ++k) {
            for (uint32_t a = 0; a < ip->GetNAddresses(k); ++a) {
                loc.byAddress[ip->GetAddress(k, a).GetLocal().Get()] = all.Get(i);
            }
        }
    }

    // Entry i is node i's interface: its first one here.
    Ipv4InterfaceContainer first;
    for (uint32_t i = 0; i < all.GetN(); ++i) {
        Ptr<Ipv4> ip = all.Get(i)->GetObject<Ipv4>();
        if (ip->GetNInterfaces() > 1) first.Add(ip, 1);
    }
    arm->AfterAddresses(run, first);

    // Overhead counted at the IP layer, as the other harnesses do.
    g_meas.Connect(all);
    arm->ConnectTraces(run, g_meas);
    for (uint32_t i = 0; i < all.GetN(); ++i) {
        Ptr<Ipv4L3Protocol> l3 = all.Get(i)->GetObject<Ipv4L3Protocol>();
        if (l3) {
            l3->TraceConnectWithoutContext("UnicastForward",
                                           MakeBoundCallback(&OnForward, all.Get(i)->GetId()));
        }
    }

    // Dynamics: delays follow positions; the handover clock and the
    // visibility watch drive the GSLs; the failure overlay and the mass
    // failure draw from the application sub-block, so every arm sees the same
    // events on the same seed (#517).
    UpdateDelays(&w, P.delayUpdate);
    Simulator::Schedule(Seconds(0), [&w, &P, &loc] {
        for (uint32_t g = 0; g < w.access.GetN(); ++g) {
            const int best = BestGsl(&w, g, P.minElevDeg);
            if (best >= 0) SetLink(w.gsl[g][best], true);
            w.serving[g] = best;
            loc.serving[w.access.Get(g)->GetId()] =
                best >= 0 ? w.sats.Get(w.gsl[g][best].b) : nullptr;
        }
        if (w.sagin) {
            for (uint32_t c = 0; c < w.ground.GetN(); ++c) SaginService(&w, c);
        }
    });
    const double firstTick = std::fmod(P.clockOffset, P.clock);
    Simulator::Schedule(Seconds(firstTick > 0 ? firstTick : P.clock), &HandoverClock, &w, &P);
    Simulator::Schedule(Seconds(0.5), &VisibilityWatch, &w, &P);
    if (P.islDown > 0) {
        const double meanUp = P.islMeanDown * (1 - P.islDown) / P.islDown;
        Ptr<ExponentialRandomVariable> downVar = CreateObject<ExponentialRandomVariable>();
        Ptr<ExponentialRandomVariable> upVar = CreateObject<ExponentialRandomVariable>();
        downVar->SetStream(appStream++);
        upVar->SetStream(appStream++);
        for (uint32_t i = 0; i < w.isls.size(); ++i) {
            Simulator::Schedule(Seconds(upVar->GetValue(meanUp, 0)), &IslFail, &w, i, true,
                                P.islMeanDown, meanUp, downVar, upVar);
        }
    }
    if (P.massFailAt > 0) {
        Ptr<UniformRandomVariable> pick = CreateObject<UniformRandomVariable>();
        pick->SetStream(appStream++);
        std::vector<uint32_t> victims;
        for (uint32_t s = 0; s < nSat; ++s) {
            if (pick->GetValue() < P.massFailFrac) victims.push_back(s);
        }
        Simulator::Schedule(Seconds(P.massFailAt), &MassFail, &w, victims);
    }

    // Flows between ground stations; each station is addressed by its first
    // GSL interface (its canonical address to the core, #218).
    std::ostringstream rate;
    rate << static_cast<uint64_t>(P.cbrBps) << "bps";
    Ptr<UniformRandomVariable> startVar = CreateObject<UniformRandomVariable>();
    startVar->SetAttribute("Min", DoubleValue(1.0));
    startVar->SetAttribute("Max", DoubleValue(5.0));
    startVar->SetStream(appStream++);
    const uint32_t nPairs = static_cast<uint32_t>(g_pairs.size());
    const uint32_t nFlows = std::min(P.nFlows, nPairs);
    g_rxTimes.assign(nFlows, {});
    g_rxHops.assign(nFlows, {});
    g_rxDelay.assign(nFlows, {});
    g_flowGs.assign(nFlows, {});
    g_rxSeq.assign(nFlows, {});
    g_rxDup.assign(nFlows, 0);
    g_attempts.assign(nFlows, {});
    g_rxPath.assign(nFlows, {});
    ApplicationContainer apps;
    for (uint32_t f = 0; f < nFlows; ++f) {
        const uint32_t src = g_pairs[f].first, dst = g_pairs[f].second;
        // #581: a city reaches space through any of its access sites.
        auto served = [&](uint32_t c) {
            for (uint32_t g = 0; g < nAcc; ++g) {
                if (w.accessCity[g] == c && !w.gsl[g].empty()) return true;
            }
            return false;
        };
        NS_ABORT_MSG_IF(!served(src) || !served(dst),
                        "station " << g_cities[!served(src) ? src : dst].name
                                   << " never sees a satellite above " << P.minElevDeg
                                   << " deg: lower --minElevation or densify the shell");
        // A station's canonical address: its first interface (its first GSL,
        // or with --sagin its first HAPS link).
        const Ipv4Address dstAddr =
            P.sagin ? w.ground.Get(dst)->GetObject<Ipv4>()->GetAddress(1, 0).GetLocal()
                    : w.gsl[dst][0].ipA->GetAddress(w.gsl[dst][0].ifA, 0).GetLocal();
        g_dstAddrToFlow[dstAddr.Get()] = f;
        g_flowGs[f] = {static_cast<int>(src), static_cast<int>(dst)};
        // UdpClient stamps a SeqTsHeader into every packet, which gives the
        // per-delivery one-way delay without FlowMonitor's per-flow aggregation.
        const double interval = 64.0 * 8.0 / P.cbrBps;
        UdpClientHelper client(InetSocketAddress(dstAddr, kSatDataPort));
        client.SetAttribute("Interval", TimeValue(Seconds(interval)));
        client.SetAttribute("PacketSize", UintegerValue(64));
        client.SetAttribute("MaxPackets", UintegerValue(0));
        ApplicationContainer a = client.Install(w.ground.Get(src));
        a.Start(Seconds(startVar->GetValue()));
        Ptr<UdpClient> uc = DynamicCast<UdpClient>(a.Get(0));
        uc->TraceConnectWithoutContext("Tx", MakeBoundCallback(&OnClientTx, f, uc));
        a.Stop(Seconds(P.simTime - 1.0));
        apps.Add(a);
        UdpServerHelper server(kSatDataPort);
        ApplicationContainer srv = server.Install(w.ground.Get(dst));
        srv.Start(Seconds(0));
        Ptr<Ipv4L3Protocol> l3 = w.ground.Get(dst)->GetObject<Ipv4L3Protocol>();
        static std::set<uint32_t> hooked;
        if (f == 0) hooked.clear();
        if (!hooked.count(dst)) {
            l3->TraceConnectWithoutContext("LocalDeliver", MakeCallback(&LocalDeliver));
            hooked.insert(dst);
        }
    }
    NS_ABORT_MSG_IF(appStream - streamBase >= kSatStreamStride,
                    "application RNG sub-block full (#517)");

    FlowMonitorHelper fmHelper;
    Ptr<FlowMonitor> monitor = fmHelper.InstallAll();
    CountRewrittenSources(monitor);
    // #641: positions are Earth-centred metres; written in km (scale 1000).
    bool vizThisRun = false;
    if (!P.vizTrace.empty()) {
        std::ostringstream h;
        h << "\"seed\":" << seed << ",\"coords\":\"ecef\",\"planes\":" << P.planes
          << ",\"sats\":" << P.sats << ",\"altKm\":" << P.altKm
          << ",\"ground\":" << w.ground.GetN();
        vizThisRun = arm->StartReplay(
            run, {P.vizTrace, h.str(), P.vizStep, kSatDataPort, "leo-walker", 1000.0}, monitor,
            fmHelper.GetClassifier());
    }
    Simulator::Stop(Seconds(P.simTime));
    RunWatched(P.livelockEvents, proto, seed);

    monitor->CheckForLostPackets();
    Result r;
    double totalDelay = 0, totalRxBytes = 0, totalJitter = 0, binWidth = 0;
    uint64_t jitterSamples = 0;
    std::map<uint32_t, uint64_t> bins;
    Ptr<Ipv4FlowClassifier> classifier = DynamicCast<Ipv4FlowClassifier>(fmHelper.GetClassifier());
    for (auto& kv : monitor->GetFlowStats()) {
        if (classifier->FindFlow(kv.first).destinationPort != kSatDataPort) continue;
        r.txPackets += kv.second.txPackets;
        r.rxPackets += kv.second.rxPackets;
        totalDelay += kv.second.delaySum.GetSeconds();
        totalRxBytes += kv.second.rxBytes;
        totalJitter += kv.second.jitterSum.GetSeconds();
        if (kv.second.rxPackets > 0) jitterSamples += kv.second.rxPackets - 1;
        Histogram h = kv.second.delayHistogram;
        for (uint32_t b = 0; b < h.GetNBins(); ++b) {
            if (binWidth == 0) binWidth = h.GetBinWidth(b);
            bins[b] += h.GetBinCount(b);
        }
    }
    // Sends a station refused because its stack had no route at all (a
    // global-knowledge arm with no path, a table before convergence) never
    // reach FlowMonitor, and UdpClient does not count them either: the offered
    // load is the attempts counted from the client's Tx trace (OnClientTx),
    // which is why Arm::AdjustCounts is not called: it would count them twice.
    uint64_t offered = 0;
    for (const auto& a : g_attempts) offered += a.size();
    if (offered > r.txPackets) r.txPackets = offered;
    r.pdr = r.txPackets ? 100.0 * r.rxPackets / r.txPackets : 0;
    if (vizThisRun) arm->FinishReplay(r.txPackets, r.rxPackets, r.pdr);
    r.meanDelayMs = r.rxPackets ? 1000.0 * totalDelay / r.rxPackets : 0;
    r.throughputKbps = totalRxBytes * 8.0 / 1000.0 / P.simTime;
    r.nrl = r.rxPackets ? static_cast<double>(g_meas.ControlPackets()) / r.rxPackets : 0;
    r.nrlBytes = totalRxBytes > 0 ? g_meas.ControlBytes() / totalRxBytes : 0;
    r.jitterMs = jitterSamples ? 1000.0 * totalJitter / jitterSamples : 0;
    if (r.rxPackets && binWidth > 0) {
        const uint64_t target = static_cast<uint64_t>(0.99 * r.rxPackets);
        uint64_t cum = 0;
        for (const auto& b : bins) {
            cum += b.second;
            if (cum >= target) {
                r.delay99Ms = 1000.0 * (b.first + 1) * binWidth;
                break;
            }
        }
    }

    // --- handover metric family (#297 item 3) ---------------------------------
    std::cout << std::fixed << std::setprecision(3);
    std::cout << "# handover " << proto << " seed=" << seed << " scheduled=" << g_scheduledHo
              << " forced=" << g_forcedHo << " islFailures=" << g_islFailures
              << " ticks=" << g_clockTicks << "\n";
    const double interval = 64.0 * 8.0 / P.cbrBps;
    // Outages on the SENDER's timeline, from the sequence numbers UdpClient
    // stamps (the Starlink / LENS measurement convention: a run of lost
    // probes). An outage is a run of >= kOutageRun consecutive lost sequence
    // numbers; its duration is run x interval. The run that starts at a
    // flow's first packet is class "startup" (initial route acquisition, a
    // different claim from losing an established path); every other run is
    // classed by the most recent event in the 1 s before its first lost
    // packet was sent: a GSL handover at one of the flow's own stations
    // (scheduled or forced), an ISL failure, a mass failure, or "other".
    // Every offered packet is accounted for exactly once:
    //   offered = delivered + outageLost + scatteredLost
    // (# account per flow; scenario_check.py re-checks the identity).
    constexpr uint32_t kOutageRun = 3;
    std::map<std::string, std::vector<double>> outages;
    std::map<std::string, uint64_t> lostByClass;
    for (uint32_t f = 0; f < g_rxSeq.size(); ++f) {
        const auto& at = g_attempts[f];
        const uint64_t offeredF = at.size();
        auto lost = [&](uint64_t i) {
            return at[i].seq < 0 || !g_rxSeq[f].count(static_cast<uint32_t>(at[i].seq));
        };
        uint64_t outageLost = 0, scatteredLost = 0, refused = 0, delivered = 0;
        for (const Attempt& x : at) {
            refused += x.seq < 0;
            delivered += x.seq >= 0 && g_rxSeq[f].count(static_cast<uint32_t>(x.seq));
        }
        uint64_t k = 0;
        while (k < offeredF) {
            if (!lost(k)) {
                ++k;
                continue;
            }
            uint64_t e = k;
            while (e < offeredF && lost(e)) ++e;
            const uint64_t lostRun = e - k;
            if (lostRun < kOutageRun) {
                scatteredLost += lostRun;
                k = e;
                continue;
            }
            outageLost += lostRun;
            const double begin = at[k].t;
            std::string cls = k == 0 ? "startup" : "other";
            // The path the flow was using: that of the latest-sent delivered
            // packet sent before the outage began.
            const std::vector<uint32_t>* lastPath = nullptr;
            double lastSend = -1;
            for (const auto& rp : g_rxPath[f]) {
                if (rp.first < begin && rp.first > lastSend) {
                    lastSend = rp.first;
                    lastPath = &rp.second;
                }
            }
            auto onPath = [&](int kind, int ev) {
                if (!lastPath) return false;
                const auto& pth = *lastPath;
                if (kind == 4) {
                    for (uint32_t n : pth)
                        if (g_massVictimIds.count(n)) return true;
                    return false;
                }
                const Link& l = w.isls[static_cast<size_t>(g_eventLink[ev])];
                const uint32_t a = w.sats.Get(l.a)->GetId(), b = w.sats.Get(l.b)->GetId();
                for (size_t h = 1; h < pth.size(); ++h) {
                    if ((pth[h - 1] == a && pth[h] == b) || (pth[h - 1] == b && pth[h] == a))
                        return true;
                }
                return false;
            };
            double bestT = -1;
            for (size_t ev = 0; k > 0 && ev < g_events.size(); ++ev) {
                const double et = g_events[ev].first;
                if (et < begin - 1.0 || et > begin + interval || et < bestT) continue;
                const int kind = g_events[ev].second;
                const int gs = g_eventGs[ev];
                if ((kind == 1 || kind == 2) && gs != g_flowGs[f][0] && gs != g_flowGs[f][1])
                    continue;
                if ((kind == 3 || kind == 4) && !onPath(kind, static_cast<int>(ev))) continue;
                bestT = et;
                cls = kind <= 2 ? "scheduled" : kind == 3 ? "unplanned" : "massfail";
            }
            outages[cls].push_back(static_cast<double>(lostRun) * interval);
            lostByClass[cls] += lostRun;
            k = e;
        }
        std::cout << "# account " << proto << " seed=" << seed << " flow=" << f
                  << " offered=" << offeredF << " refused=" << refused << " delivered=" << delivered
                  << " received=" << g_rxSeq[f].size() << " dup=" << g_rxDup[f]
                  << " outageLost=" << outageLost << " scatteredLost=" << scatteredLost << "\n";
    }
    for (const char* cls : {"startup", "scheduled", "unplanned", "massfail", "other"}) {
        const auto& v = outages[cls];
        std::cout << "# outage " << proto << " seed=" << seed << " class=" << cls
                  << " n=" << v.size() << " lost=" << lostByClass[cls]
                  << " p50=" << Quantile(v, 0.5) << " p90=" << Quantile(v, 0.9)
                  << " max=" << (v.empty() ? std::nan("") : *std::max_element(v.begin(), v.end()))
                  << "\n";
    }
    for (uint32_t f = 0; f < g_rxHops.size(); ++f) {
        uint32_t changes = 0;
        for (size_t k = 1; k < g_rxHops[f].size(); ++k)
            changes += g_rxHops[f][k] != g_rxHops[f][k - 1];
        const double span =
            g_rxTimes[f].size() > 1 ? g_rxTimes[f].back() - g_rxTimes[f].front() : 0;
        double meanHops = 0;
        for (int h : g_rxHops[f]) meanHops += h;
        if (!g_rxHops[f].empty()) meanHops /= g_rxHops[f].size();
        std::cout << "# churn " << proto << " seed=" << seed << " flow=" << f << " "
                  << g_cities[g_pairs[f].first].name << "-" << g_cities[g_pairs[f].second].name
                  << " hopChangesPerMin=" << (span > 0 ? 60.0 * changes / span : 0)
                  << " meanHops=" << meanHops << " delivered=" << g_rxTimes[f].size() << "\n";
    }
    if (P.series && !g_rxTimes.empty()) {
        const City& a = g_cities[g_pairs[0].first];
        const City& b = g_cities[g_pairs[0].second];
        const double geodesic = GreatCircle(a.lat, a.lon, b.lat, b.lon);
        std::map<int, std::pair<double, int>> perSec;
        for (size_t k = 0; k < g_rxTimes[0].size(); ++k) {
            auto& e = perSec[static_cast<int>(g_rxTimes[0][k])];
            e.first += g_rxDelay[0][k];
            e.second++;
        }
        for (const auto& kv : perSec) {
            std::cout << "# series " << proto << " seed=" << seed << " t=" << kv.first
                      << " delayMs=" << 1000.0 * kv.second.first / kv.second.second
                      << " geodesicMs=" << 1000.0 * geodesic / kLightSpeed
                      << " fiberMs=" << 1000.0 * geodesic / (2.0 / 3.0 * kLightSpeed) << "\n";
        }
    }
    g_meas.SetDeliveredDataBytes(totalRxBytes);
    arm->Check(run, g_meas);
    arm->EmitRunNote(run, g_meas, std::cout);
    std::ostringstream diagnostics;
    arm->EmitDiagnostics(run, g_meas, r.nrl, diagnostics);
    std::cout << KeepMarkerFields(
        diagnostics.str(), "##ORACLE##",
        {"mode", "approx", "nodes", "edges", "recomputes", "changes", "noRoute"});
    Simulator::Destroy();
    return r;
}

/// #581: the air layer's geometry, checked before any run. A HAPS ring link
/// must clear the Earth's limb (both ends at the HAPS altitude: distance
/// below 2 sqrt(2 R h)), or the layer would be wired through the ground.
void SaginAnchor(const Params& P) {
    const std::vector<Site> sites = AccessSites(P);
    const Site gs{g_cities[0].lat, g_cities[0].lon, 0.0, 0};
    const double up = Dist(SitePosition(gs), SitePosition(sites[0])) / 1000.0;
    const double ring =
        P.haps > 1 ? Dist(SitePosition(sites[0]), SitePosition(sites[1])) / 1000.0 : 0.0;
    const double limb = 2 * std::sqrt(2 * kEarthRadiusM * P.hapsAltKm * 1000) / 1000.0;
    std::cout << std::fixed << std::setprecision(3) << "# anchor sagin haps=" << P.haps
              << " stationHapsKm=" << up << " hapsHapsKm=" << ring << " limbKm=" << limb << "\n";
    NS_ABORT_MSG_IF(ring > limb, "--sagin: a HAPS ring link ("
                                     << ring << " km) is beyond the limb (" << limb << " km)");
}

/// The most non-loopback interfaces one node of the topology holds
/// (RunContext::maxInterfaces): a satellite's ISLs and the access segments it
/// ever joins, a station's HAPS links, a HAPS's station, ring and access links.
uint32_t MaxInterfaces(const Geometry& geo, const Params& P) {
    std::vector<uint32_t> sats(std::size_t{P.planes} * P.sats, 0);
    for (const auto& [a, b] : geo.isls.links) {
        ++sats[a];
        ++sats[b];
    }
    for (const auto& seen : geo.cand) {
        for (uint32_t s : seen) ++sats[s];
    }
    const uint32_t most = *std::max_element(sats.begin(), sats.end());
    return P.sagin ? std::max({most, P.haps, std::min(P.haps - 1, 2u) + 2}) : most;
}

// What an --isolateArms worker runs.
int LeoWalkerEntry(int argc, char* argv[], void*) {
    return bench::RunLeoWalker(argc, argv);
}

}  // namespace

int ns3::bench::RunLeoWalker(int argc, char* argv[]) {
    // First thing, before anything allocates (arm-isolation.h).
    ArmIsolation isolation;
    if (ArmIsolation::Requested(argc, argv)) {
        isolation.Start(argc, argv, &LeoWalkerEntry, nullptr);
    }
    RegisterGeoGreedyArm();
    Params P;
    bool isolateArms = true;
    CommandLine cmd(__FILE__);
    cmd.AddValue("planes", "orbital planes", P.planes);
    cmd.AddValue("sats", "satellites per plane", P.sats);
    cmd.AddValue("phasing", "Walker-delta phasing factor F", P.phasing);
    cmd.AddValue("altitude", "shell altitude (km)", P.altKm);
    cmd.AddValue("inclination", "inclination (degrees)", P.incDeg);
    cmd.AddValue("shell", "preset: 'starlink1' = 72 x 22 at 550 km, 53 deg (overrides the above)",
                 P.shell);
    cmd.AddValue("pairs",
                 "ground stations and flows: 'default' (six cities, four pairs) or 'hypatia' "
                 "(Paris-Luanda only: Hypatia's published Starlink-S1 RTT range, "
                 "AntHocNet#297 calibration)",
                 P.pairs);
    cmd.AddValue("time", "simulated seconds", P.simTime);
    cmd.AddValue("runs", "seeds per protocol", P.runs);
    cmd.AddValue("firstRun", "first seed", P.firstRun);
    cmd.AddValue("flows", "ground-station flows (city pairs, max 4)", P.nFlows);
    cmd.AddValue("protocols",
                 "Comma-separated list (" + RegisteredArms() +
                     "). The arms installed beside routing-bench, and geo-greedy, this harness's "
                     "own idealised greedy geographic control; one that cannot run on this "
                     "topology is refused before any run.",
                 P.protocols);
    cmd.AddValue("islRate", "ISL data rate", P.islRate);
    cmd.AddValue("gslRate", "GSL data rate", P.gslRate);
    cmd.AddValue("cbrBps", "per-flow CBR rate (bit/s), 64 B packets", P.cbrBps);
    cmd.AddValue("minElevation", "minimum elevation for a GSL (degrees)", P.minElevDeg);
    cmd.AddValue("clock", "GSL reconfiguration clock (s)", P.clock);
    cmd.AddValue("clockOffset", "first reconfiguration (s past the clock)", P.clockOffset);
    cmd.AddValue("islDown", "ISL unavailability fraction of the failure overlay (0 = off)",
                 P.islDown);
    cmd.AddValue("islMeanDown", "mean ISL outage (s)", P.islMeanDown);
    cmd.AddValue("massFailAt", "mass satellite failure at this time (s; <0 = off)", P.massFailAt);
    cmd.AddValue("massFailFrac", "fraction of satellites lost in the mass failure", P.massFailFrac);
    cmd.AddValue("delayUpdate", "propagation-delay refresh period (s)", P.delayUpdate);
    cmd.AddValue("oracleInterval",
                 "How often (s) an arm that routes on the links' propagation delay reads them "
                 "again; 0 = --delayUpdate. Its all-pairs solve dominates the run time on a "
                 "1584-satellite shell; a longer period bounds its staleness by that period",
                 P.oracleInterval);
    cmd.AddValue("series", "print the per-second delay series of flow 0", P.series);
    cmd.AddValue("timingProfile",
                 "Protocol timing (AntHocNet#205): terrestrial (each protocol's own defaults) | "
                 "propagation (the HopTime attribute, where a protocol has one, = this shell's "
                 "mean ISL propagation delay)",
                 P.timingProfile);
    cmd.AddValue("vizTrace",
                 "AntHocNet#641: write the first run of an arm that records one as a replay trace",
                 P.vizTrace);
    cmd.AddValue("vizStep", "AntHocNet#641: --vizTrace sampling interval (s)", P.vizStep);
    cmd.AddValue("sagin",
                 "AntHocNet#581: the space-air-ground layer: HAPS between the stations and the "
                 "shell",
                 P.sagin);
    cmd.AddValue("haps", "AntHocNet#581: HAPS per city (--sagin)", P.haps);
    cmd.AddValue("hapsAltitude", "AntHocNet#581: HAPS altitude (km, --sagin)", P.hapsAltKm);
    cmd.AddValue("hapsRing", "AntHocNet#581: HAPS ring radius around each city (km, --sagin)",
                 P.hapsRingKm);
    cmd.AddValue("csv",
                 "Accepted for AntHocNet's committed command lines and ignored: the ##RUN## "
                 "lines are the machine-readable rows, always printed",
                 P.csv);
    cmd.AddValue("isolateArms",
                 "Run each arm in its own process, so an arm's rows do not depend on the arms "
                 "listed before it (NS3-002); 0 = all arms in one process",
                 isolateArms);
    cmd.AddValue("livelockEvents",
                 "Stop a run after this many events at one simulated instant (NS3-001); 0 = off",
                 P.livelockEvents);
    cmd.Parse(argc, argv);
    NS_ABORT_MSG_IF(!ArmIsolation::InWorker() && isolateArms != isolation.Active(),
                    "--isolateArms: spell it --isolateArms=0 or --isolateArms=1");
    NS_ABORT_MSG_IF(P.runs == 0, "--runs must be at least 1");
    NS_ABORT_MSG_UNLESS(P.timingProfile == "terrestrial" || P.timingProfile == "propagation",
                        "unknown --timingProfile '" << P.timingProfile
                                                    << "' (terrestrial, propagation)");
    NS_ABORT_MSG_UNLESS(!P.sagin || (P.haps >= 1 && P.hapsAltKm > 0 && P.hapsRingKm > 0),
                        "--sagin needs --haps >= 1, --hapsAltitude > 0 and --hapsRing > 0");
    if (P.shell == "starlink1") {
        P.planes = 72;
        P.sats = 22;
        P.altKm = 550;
        P.incDeg = 53;
        P.phasing = 39;
    }
    NS_ABORT_MSG_IF(P.planes < 2 || P.sats < 3, "need >= 2 planes and >= 3 satellites per plane");
    if (P.pairs == "hypatia") {
        g_cities.assign(std::begin(kHypatiaCities), std::end(kHypatiaCities));
        g_pairs.assign(std::begin(kHypatiaPairs), std::end(kHypatiaPairs));
    } else {
        NS_ABORT_MSG_IF(P.pairs != "default", "--pairs must be 'default' or 'hypatia'");
    }
    // The addresses RunOne gives out, in 64 bits so that no product wraps. An
    // access segment is a /16, 10.200 to 10.255; below them each satellite has
    // two ISLs and each HAPS at most two links, a /30 each.
    constexpr uint64_t kFirstAccess = 200, kMaxAccess = 256 - kFirstAccess;
    const uint64_t nAccess = uint64_t{P.sagin ? P.haps : 1} * g_cities.size();
    NS_ABORT_MSG_IF(nAccess > kMaxAccess, "--haps: " << nAccess << " access segments, but only "
                                                     << kMaxAccess << " have addresses");
    constexpr uint64_t kMaxSats = ((kFirstAccess << 16) / 4 - 2 * kMaxAccess) / 2;
    NS_ABORT_MSG_IF(uint64_t{P.planes} * P.sats > kMaxSats,
                    "--planes x --sats: at most " << kMaxSats << " satellites have ISL addresses");

    const Geometry geo = ProbeShell(P);
    const std::vector<std::string> protos = SplitArms(P.protocols);
    RunContext scenario;
    scenario.scenario = "leo-walker";
    scenario.transport = "udp";
    scenario.simTime = P.simTime;
    // The box around the shell: a protocol that refuses a 3-D field refuses here.
    scenario.areaX = scenario.areaY = scenario.areaZ = 2 * (kEarthRadiusM + P.altKm * 1000);
    scenario.maxInterfaces = MaxInterfaces(geo, P);
    scenario.position = &AngularPosition;
    scenario.linkDelayPeriod = P.oracleInterval > 0 ? P.oracleInterval : P.delayUpdate;
    scenario.args.assign(argv + 1, argv + argc);
    PrepareArms(protos, scenario, "leo-walker");

    std::cout << "##CONFIG## harness=leo-walker planes=" << P.planes << " sats=" << P.sats
              << " phasing=" << P.phasing << " altitude=" << P.altKm << " inclination=" << P.incDeg
              << " time=" << P.simTime << " runs=" << P.runs << " firstRun=" << P.firstRun
              << " flows=" << P.nFlows << " cbrBps=" << P.cbrBps << " minElevation=" << P.minElevDeg
              << " clock=" << P.clock << " clockOffset=" << P.clockOffset
              << " islDown=" << P.islDown << " islMeanDown=" << P.islMeanDown
              << " massFailAt=" << P.massFailAt << " massFailFrac=" << P.massFailFrac
              << " delayUpdate=" << P.delayUpdate << " oracleInterval=" << P.oracleInterval
              << " protocols=" << P.protocols << (P.pairs == "default" ? "" : " pairs=" + P.pairs);
    // #581: named only with --sagin, so every other row stays byte-identical.
    if (P.sagin) {
        std::cout << " sagin=1 haps=" << P.haps << " hapsAltitude=" << P.hapsAltKm
                  << " hapsRing=" << P.hapsRingKm;
    }
    std::cout << "\n";
    for (const std::string& name : protos) Registry().Make(name)->EmitConfig(std::cout);
    if (P.sagin) SaginAnchor(P);
    Anchors(P);
    {
        std::cout << "# visibility minElevation=" << P.minElevDeg;
        const std::vector<Site> sites = AccessSites(P);
        for (uint32_t g = 0; g < geo.cand.size(); ++g) {
            std::cout << ' ' << g_cities[sites[g].city].name;
            if (P.sagin) std::cout << '#' << g % P.haps;
            std::cout << '=' << geo.cand[g].size();
        }
        std::cout << "\n";
    }

    std::cout << std::left << std::setw(12) << "protocol" << std::right << std::setw(8) << "PDR%"
              << std::setw(11) << "delay(ms)" << std::setw(13) << "delay99(ms)" << std::setw(14)
              << "thrput(kbps)" << std::setw(9) << "NRL" << std::setw(11) << "NRLbytes"
              << std::setw(12) << "jitter(ms)" << "\n";
    if (P.timingProfile == "propagation") {
        std::cout << std::fixed << std::setprecision(3)
                  << "# anchor timing profile=propagation meanIslKm=" << geo.isls.meanM / 1000.0
                  << " hopTimeMs=" << 1000.0 * (geo.isls.meanM / kLightSpeed) << "\n";
    }
    if (P.planes > 2) {
        std::cout << std::fixed << std::setprecision(3)
                  << "# anchor isl crossShiftSlots=" << geo.isls.shift
                  << " crossMeanKm=" << geo.isls.crossKm
                  << " sameSlotMeanKm=" << geo.isls.sameSlotKm
                  << " inPlaneKm=" << geo.isls.inPlaneKm << "\n";
    }

    static_assert(std::is_trivially_copyable_v<Result>, "Result travels as bytes (--isolateArms)");
    if (ArmIsolation::InWorker()) {
        NS_ABORT_MSG_UNLESS(protos.size() == 1, "--isolateArms: a worker runs one arm");
        ArmIsolation::WorkerBeginOutput();
    }
    for (const std::string& proto : protos) {
        if (isolation.Active()) {
            // The worker prints this arm's lines, its summary row included.
            isolation.RunArm(proto);
            continue;
        }
        Result sum;
        for (uint32_t k = 0; k < P.runs; ++k) {
            const uint32_t seed = P.firstRun + k;
            Result r = RunOne(proto, P, scenario, seed, geo);
            std::cout << std::fixed << std::setprecision(2) << "##RUN## " << seed << ' ' << proto
                      << ' ' << r.pdr << ' ' << r.meanDelayMs << ' ' << r.delay99Ms << ' '
                      << r.throughputKbps << ' ' << r.nrl << ' ' << r.nrlBytes << ' ' << r.jitterMs
                      << "\n";
            sum.pdr += r.pdr / P.runs;
            sum.meanDelayMs += r.meanDelayMs / P.runs;
            sum.delay99Ms += r.delay99Ms / P.runs;
            sum.throughputKbps += r.throughputKbps / P.runs;
            sum.nrl += r.nrl / P.runs;
            sum.nrlBytes += r.nrlBytes / P.runs;
            sum.jitterMs += r.jitterMs / P.runs;
        }
        std::cout << std::fixed << std::setprecision(2) << std::left << std::setw(12) << proto
                  << std::right << std::setw(8) << sum.pdr << std::setw(11) << sum.meanDelayMs
                  << std::setw(13) << sum.delay99Ms << std::setw(14) << sum.throughputKbps
                  << std::setw(9) << sum.nrl << std::setw(11) << sum.nrlBytes << std::setw(12)
                  << sum.jitterMs << "\n";
        if (ArmIsolation::InWorker()) {
            std::string payload;
            Put(payload, sum);
            ArmIsolation::WorkerFinish(payload);
        }
    }
    return 0;
}
