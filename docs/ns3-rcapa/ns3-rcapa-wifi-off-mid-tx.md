# NS3-007: WifiPhy::SetOffMode during a no-ack transmission aborts on a null MPDU

## Summary

| | |
|---|---|
| ID | NS3-007 |
| RCAPA ticket | [swarm-routing/sim-tools#481](https://github.com/swarm-routing/sim-tools/issues/481): `[rcapa] NS3-007 WifiPhy::SetOffMode during a broadcast transmission: FrameExchangeManager's end-of-TX lambda dereferences a null MPDU` |
| Status | upstream not checked (ns-3-dev `master` not run or read); not yet reported; worked around |
| Found | 2026-12-07, in [swarm-routing/sim-tools#453](https://github.com/swarm-routing/sim-tools/issues/453) (a battery the arms read, `routing-compare --energySource`) |
| Last checked | 2026-12-07: the standalone reproducer run on ns-3.49 (`ns3-dev:latest-debug`, reproduced); root cause read in ns-3.49's source. Not run or read on ns-3-dev `master` yet |
| ns-3 versions | run: 3.49; read: 3.49; others not checked |
| Modules | `wifi` (`WifiPhy::SetOffMode`, `ChannelAccessManager::NotifyOffNow`, `FrameExchangeManager::NotifyOffNow`, `Reset`, `SendMpdu`) |
| Impact on our repositories | none since [swarm-routing/sim-tools#482](https://github.com/swarm-routing/sim-tools/pull/482): `routing-bench --energySource` turns a depleted radio off only outside a transmission. Anything that turns a Wi-Fi PHY off at an arbitrary time (`WifiRadioEnergyModelHelper`'s default depletion callback is `WifiPhy::SetOffMode`) can abort a debug run, or read freed state in an optimized one, when the radio is sending a broadcast |
| Upstream | not yet reported |

Turning a Wi-Fi PHY off while it transmits an MPDU that expects no
acknowledgment (a broadcast) resets the frame exchange manager, which sets
its current MPDU to null; the end-of-transmission callback the manager had
scheduled for that MPDU is not an event it keeps, so it still runs, and
dereferences the null pointer.

## Problem and detection

**Symptom.** `NS_ASSERT failed, cond="m_ptr", msg="Attempted to dereference
zero pointer", +11.021914000s 2`: `Ptr<WifiMpdu>::operator->` from the lambda
at `frame-exchange-manager.cc:636`, called from `Simulator::Run`, on node 2 of
a four-node AODV chain.

**How it was detected.** While adding `--energySource` to routing-bench
([swarm-routing/sim-tools#453](https://github.com/swarm-routing/sim-tools/issues/453)):
an intermediate version turned a depleted radio off as soon as its source
reached the low-battery threshold (`Simulator::ScheduleNow(&WifiPhy::SetOffMode,
phy)`), as `WifiRadioEnergyModelHelper`'s default depletion callback does. The
first node to deplete while sending an AODV broadcast aborted the run.

## Reproduction

The minimal program uses stock ns-3 models only:
[`wifi-off-mid-tx.cc`](wifi-off-mid-tx.cc), next to this page. Two static
nodes 10 m apart, 802.11b ad hoc at a constant 1 Mbit/s
(`YansWifiChannelHelper::Default()`), node 0 broadcasting one 64-byte UDP
packet every 0.1 s from 1 s on. At the first transmission node 0 begins
after 2 s, the program calls `WifiPhy::SetOffMode` on its PHY 100 µs in,
well before the frame ends (about 1 ms at 1 Mbit/s).

```bash
# in an ns-3 tree (3.49 at /opt/ns-3 in the image)
cp wifi-off-mid-tx.cc scratch/
./ns3 build scratch/wifi-off-mid-tx
./ns3 run --no-build scratch/wifi-off-mid-tx

# the same in the image, with this repository checked out at $PWD
docker run --rm --cpus 2 -v "$PWD/docs/ns3-rcapa:/repro:ro" ghcr.io/swarm-routing/ns3-dev:latest-debug bash -c \
    'cd /opt/ns-3 && cp /repro/wifi-off-mid-tx.cc scratch/ && ./ns3 build -j2 scratch/wifi-off-mid-tx && ./ns3 run --no-build scratch/wifi-off-mid-tx'
```

| Build | Output | Verdict |
|---|---|---|
| ns-3.49, stock (debug) | `OFF node=0 t=2.00015`, then `NS_ASSERT failed, cond="m_ptr" ... +2.001266000s 0`, `Ptr<WifiMpdu>::operator->` from `frame-exchange-manager.cc:636` | reproduced (the abort) |

- Image: `ghcr.io/swarm-routing/ns3-dev:latest-debug@sha256:40d4fd195c090a5b8da6065840e07d4feee3da005e6731db1ffad7fe4ec9b294` (ns-3.49)
- Seed / RngRun: 1 (the default)
- Expected: the radio turns off; the broadcast in flight is lost; the run reaches `VERDICT not-reproduced`
- Actual: `NS_ASSERT` on a null `Ptr<WifiMpdu>` at the end of the aborted transmission

The first sighting was a four-node AODV chain in routing-compare, at a state
of the swarm-routing/sim-tools#453 work whose depletion handler called
`SetOffMode` at once and was never committed: the abort at 11.02 s on node 2
([log](https://github.com/swarm-routing/sim-tools/issues/481#issuecomment-7492427129)).

## Root cause: five whys

1. **Why is a null MPDU dereferenced?** For an MPDU sent without
   acknowledgment, `FrameExchangeManager::SendMpdu`
   (`src/wifi/model/frame-exchange-manager.cc:571`, ns-3.49) schedules a
   lambda at `txDuration` (`:634`) that reads `m_mpdu`
   (`m_mpdu->GetHeader()`, `DequeueMpdu(m_mpdu)`), then calls
   `TransmissionSucceeded()` and clears `m_mpdu`.
2. **Why is `m_mpdu` null when the lambda runs?** `WifiPhy::SetOffMode`
   (`src/wifi/model/wifi-phy.cc:1450`) notifies the channel access manager
   (`channel-access-manager.cc:1284`, `NotifyOffNow`), which calls
   `FrameExchangeManager::NotifyOffNow` (`:1356`) → `Reset` (`:69`), which
   sets `m_mpdu = nullptr`.
3. **Why does the lambda still run?** `Reset` cancels the events it keeps
   (`m_txTimer`, `m_navResetEvent`, `m_sendCtsEvent`), but the
   end-of-transmission lambda is a plain `Simulator::Schedule` with no
   `EventId` kept, so nothing can cancel it.
4. **Why only for a broadcast?** An acknowledged MPDU waits on `m_txTimer`
   (normal-ack timeout), which `Reset` cancels; only the no-ack branch uses
   the uncancellable lambda (evidence: `SendMpdu`'s no-ack and normal-ack
   branches, from `:571`).
5. **Why does it matter in practice?** The energy framework's documented way
   to model a dead battery is to turn the PHY off from the depletion callback
   (`WifiRadioEnergyModelHelper` installs `WifiPhy::SetOffMode` by default),
   and a depletion can be detected at any instant, including mid-broadcast.

## Diagrams

### Failing call chain

```mermaid
sequenceDiagram
    participant F as FrameExchangeManager
    participant P as WifiPhy
    participant C as ChannelAccessManager
    participant Q as Simulator
    F->>P: Send(broadcast MPDU)
    F->>Q: Schedule(txDuration, lambda reading m_mpdu)
    Note over P: battery depleted mid-transmission
    P->>C: SetOffMode() -> NotifyOffNow()
    C->>F: NotifyOffNow() -> Reset(): m_mpdu = nullptr
    Q-->>F: lambda at txDuration: m_mpdu->GetHeader()  (null: NS_ASSERT)
```

### ns-3 types involved

```mermaid
classDiagram
    class WifiPhy {
      +SetOffMode()
    }
    class ChannelAccessManager {
      +NotifyOffNow()
    }
    class FrameExchangeManager {
      -Ptr~WifiMpdu~ m_mpdu
      -WifiTxTimer m_txTimer
      +SendMpdu()
      +NotifyOffNow()
      +Reset()
    }
    WifiPhy --> ChannelAccessManager : off listener
    ChannelAccessManager --> FrameExchangeManager : m_feManager
```

## Source excerpts

`src/wifi/model/frame-exchange-manager.cc:634–645` and `:69–76`, ns-3.49:

```cpp
            Simulator::Schedule(txDuration, [=, this]() {
                if ((!m_apMac || !m_apMac->UseGcr(m_mpdu->GetHeader())) && ...)
                {
                    DequeueMpdu(m_mpdu);
                }
                TransmissionSucceeded();
                m_mpdu = nullptr;
            });
...
FrameExchangeManager::Reset()
{
    m_txTimer.Cancel();
    m_navResetEvent.Cancel();
    m_sendCtsEvent.Cancel();
    m_navEnd = Simulator::Now();
    m_mpdu = nullptr;
```

## Corrective actions (ours)

| Action | Where | Status |
|--------|-------|--------|
| `routing-bench --energySource` turns a depleted radio off only outside a transmission: mid-TX it waits for the transmission's end, after the frame exchange's own event (`BenchRadioEnergyModel::TurnOffIfDepleted`) | [swarm-routing/sim-tools#482](https://github.com/swarm-routing/sim-tools/pull/482) | done |

## Preventive actions

| Action | Where | Status |
|--------|-------|--------|
| routing-bench's `EnergySourceTest` depletes every node of a chain mid-traffic, and the run must exit cleanly | [swarm-routing/sim-tools#482](https://github.com/swarm-routing/sim-tools/pull/482) | done |
| The standalone reproducer (`SetOffMode` during a broadcast): re-run it on every new `latest` | [`wifi-off-mid-tx.cc`](wifi-off-mid-tx.cc), [swarm-routing/sim-tools#481](https://github.com/swarm-routing/sim-tools/issues/481) | done (the program); re-runs open with the ticket |
| Run it on ns-3-dev `master` before any upstream report | [swarm-routing/sim-tools#481](https://github.com/swarm-routing/sim-tools/issues/481) | open |

## Upstream report

Status: not yet reported. A report goes through
[swarm-routing/ns3-upstream-report](https://github.com/swarm-routing/ns3-upstream-report)
once the standalone reproducer has run on ns-3-dev `master`. The likely fix
is to keep the lambda's `EventId` and cancel it in `Reset`, or to capture the
MPDU by value and return early when `m_mpdu` no longer is it.

## Timeline

| Date | Event |
|------|-------|
| 2026-12-07 | Reproduced on the four-node chain, ns-3.49: `NS_ASSERT` on a null MPDU at 11.02 s ([log](https://github.com/swarm-routing/sim-tools/issues/481#issuecomment-7492427129)) |
| 2026-12-07 | Workaround merged with `--energySource` ([swarm-routing/sim-tools#482](https://github.com/swarm-routing/sim-tools/pull/482); [log](https://github.com/swarm-routing/sim-tools/issues/481#issuecomment-7489960951)) |
| 2026-12-07 | Root cause read in ns-3.49's source: `Reset` clears `m_mpdu` but cannot cancel the no-ack end-of-TX lambda ([log](https://github.com/swarm-routing/sim-tools/issues/481#issuecomment-7492431532)) |
| 2026-12-07 | Standalone reproducer `wifi-off-mid-tx.cc` run on ns-3.49: the abort at 2.001266 s, 1.1 ms after `SetOffMode` ([log](https://github.com/swarm-routing/sim-tools/issues/481#issuecomment-7493686298)) |

## Links

- [swarm-routing/sim-tools#481](https://github.com/swarm-routing/sim-tools/issues/481) (the RCAPA ticket)
- [swarm-routing/sim-tools#480](https://github.com/swarm-routing/sim-tools/issues/480) (NS3-006, found in the same work)
- [swarm-routing/sim-tools#453](https://github.com/swarm-routing/sim-tools/issues/453), [swarm-routing/sim-tools#482](https://github.com/swarm-routing/sim-tools/pull/482)
