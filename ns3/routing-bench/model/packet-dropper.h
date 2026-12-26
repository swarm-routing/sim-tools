// Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
// SPDX-License-Identifier: GPL-2.0-only

/*
 * Packet-dropping adversaries (--blackhole, --grayhole; sim-tools#127, step 3
 * of the security epic swarm-routing/.github#272): named nodes that take part
 * in routing as any node of their arm does, and drop the data they are asked
 * to forward, all of it (blackhole) or each packet with a given probability
 * (grayhole). The same attacker for every arm, on stock ns-3 only, no arm
 * named (golden rule 12).
 *
 * Where it acts. Every wifi data frame a node receives leaves the MAC through
 * WifiMac's forward-up callback, which WifiNetDevice points at its own
 * ForwardUp; on an attacker the harness points it at a tap instead. The tap
 * reads the frame's LLC/SNAP and IPv4 headers; a data packet (the harness's
 * IsDataIp: UDP or TCP to the data port) whose IPv4 destination is not one of
 * the attacker's own addresses is a packet the attacker is asked to forward.
 * A dropped one goes no further; anything else is handed to
 * WifiNetDevice::ForwardUp exactly as before. So:
 *  - the attacker's MAC has already acknowledged the frame, as a real
 *    blackhole's would: the previous hop sees a delivered hop, not a broken
 *    link, and its routing keeps the attacker on the path;
 *  - routing control is never touched (it is not data), so the attacker
 *    advertises, answers and forwards control as its arm does;
 *  - it is below IP and above the MAC, so it holds for an arm that routes at
 *    IP (aodv, olsr, dsdv, ...) and for one that relays at layer 2 (hwmp's
 *    802.11s mesh points: the HWMP plugin has stripped the mesh header by
 *    then, and the frame is not yet handed to the mesh point);
 *  - an attacker's own flows (source or sink) are not dropped;
 *  - a frame addressed to another node, which an arm that receives
 *    promiscuously overhears, is not a packet to forward: it is neither
 *    counted nor dropped, and the arm still hears it (NST-004).
 *
 * Determinism. A blackhole draws nothing. A grayhole draws one uniform per
 * packet it is asked to forward, from one stream pinned at a fixed index of
 * the seed's block (kAttackStreamOffset in routing-bench-run.cc), so adding
 * the attack moves no other draw of the run. The state is the attacker sets
 * (sorted vectors) and the counters below; nothing is iterated into an
 * output.
 *
 * Without an attacker nothing is installed, and the output is byte-identical
 * to the harness before the option.
 */
#ifndef ROUTING_BENCH_PACKET_DROPPER_H
#define ROUTING_BENCH_PACKET_DROPPER_H

#include "ns3/node-container.h"
#include "ns3/packet.h"
#include "ns3/ptr.h"

#include <cstddef>
#include <cstdint>
#include <functional>
#include <string>
#include <vector>

namespace ns3 {
namespace bench {

/// The most distinct data packets one run tracks as relayed by an attacker
/// (golden rule 7); a run past it aborts rather than undercount.
constexpr std::size_t kMaxAttackTracked = std::size_t{1} << 24;

/// The attackers of a run, from --blackhole and --grayhole.
struct AttackerSet {
    std::vector<uint32_t> blackhole;  ///< node ids, sorted, distinct
    std::vector<uint32_t> grayhole;   ///< node ids, sorted, distinct
    double grayholeDrop = 0.0;        ///< a grayhole's drop probability, in [0, 1]
    std::string grayholeDropText;     ///< the probability as given, for ##CONFIG##

    bool Empty() const { return blackhole.empty() && grayhole.empty(); }
};

/// Reads --blackhole=<ids> and --grayhole=<ids>,<dropProb> (comma-separated
/// node ids; a grayhole's last field is its drop probability) against the
/// node count. An empty string is no attacker of that kind. Aborts with a
/// message naming the option on: an id outside [0, nNodes), an id twice, a
/// node in both sets, a grayhole without ids or probability, or a probability
/// outside [0, 1].
AttackerSet ParseAttackers(const std::string& blackhole, const std::string& grayhole,
                           uint32_t nNodes);

/// The keys appended to the first ##CONFIG## line: " blackhole=<ids>" when
/// there are blackholes, " grayhole=<ids> grayholeDrop=<p>" when there are
/// grayholes; "" without attackers.
std::string AttackerConfigKeys(const AttackerSet& set);

/// What a run's attackers did.
struct AttackCounts {
    uint64_t relayed = 0;       ///< data packets an attacker was asked to forward (events)
    uint64_t dropped = 0;       ///< of those, dropped
    uint64_t relayedPkts = 0;   ///< distinct data packets that reached an attacker as a relay
};

/// The run's data predicate (a whole IPv4 packet, header first) and what to
/// do with a dropped one (the harness books its fate); both from RunOne.
struct AttackHooks {
    std::function<bool(Ptr<const Packet>)> isData;
    std::function<void(Ptr<const Packet>)> onDrop;
};

/// Installs the taps on every WifiNetDevice of every attacker node, after the
/// devices and the internet stack exist, and resets the counts. A grayhole
/// draws from `stream`; a set with no grayhole assigns no stream.
void InstallAttackers(const AttackerSet& set, const NodeContainer& nodes, int64_t stream,
                      const AttackHooks& hooks);

/// The counts of the run since InstallAttackers.
AttackCounts AttackStatus();

}  // namespace bench
}  // namespace ns3

#endif  // ROUTING_BENCH_PACKET_DROPPER_H
