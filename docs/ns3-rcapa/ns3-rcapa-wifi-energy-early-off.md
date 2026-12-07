# NS3-006: WifiRadioEnergyModel switches itself OFF before its BasicEnergySource depletes

## Summary

| | |
|---|---|
| ID | NS3-006 |
| RCAPA ticket | [swarm-routing/sim-tools#480](https://github.com/swarm-routing/sim-tools/issues/480): `[rcapa] NS3-006 WifiRadioEnergyModel switches itself OFF before its BasicEnergySource depletes; the PHY keeps running` |
| Status | upstream not checked (ns-3-dev `master` not run or read); not yet reported; worked around |
| Found | 2026-12-07, in [swarm-routing/sim-tools#453](https://github.com/swarm-routing/sim-tools/issues/453) (a battery the arms read, `routing-compare --energySource`) |
| Last checked | 2026-12-07: the standalone reproducer run on ns-3.49 (`ns3-dev:latest-debug`, reproduced); root cause read in ns-3.49's source. Not run or read on ns-3-dev `master` yet |
| ns-3 versions | run: 3.49; read: 3.49; others not checked |
| Modules | `wifi` (`WifiRadioEnergyModel`: `ChangeState`, `HandleEnergyChanged`, `GetMaximumTimeInState`), `energy` (`BasicEnergySource::GetRemainingEnergy`, `UpdateEnergySource`, `EnergySource::NotifyEnergyChanged`) |
| Impact on our repositories | none since [swarm-routing/sim-tools#482](https://github.com/swarm-routing/sim-tools/pull/482): `routing-bench --energySource` drains its `BasicEnergySource` with its own device energy model and never installs `WifiRadioEnergyModel`. Any other user of `WifiRadioEnergyModelHelper` (an arm module's own example or test) gets a battery that stops draining and a radio that never turns off |
| Upstream | not yet reported |

Every PHY state change leaves one live, uncancelled switch-to-off event
behind, computed for the state being left. The earliest of them (the
battery's horizon at transmit current, from the first transmission) fires
long before the source depletes: the model switches itself OFF without the
depletion callback, so the PHY keeps working while the model draws 0 A, and
the battery never depletes.

## Problem and detection

**Symptom.** On a four-node static chain (AODV, one CBR flow, 10 J per node at
3 V, TX 0.38 A, RX 0.313 A, idle, CCA-busy and switching 0.273 A), every
node's `WifiRadioEnergyModel` logs `Switching to state: OFF` at 8.779–8.798 s
while its `BasicEnergySource` still holds about 2.8 J (above the 10%
low-battery threshold, 1 J). From then on the source stops falling (node 0:
2.78105 J from 9.0 s on), the depletion callback never runs, and the PHY
keeps sending and receiving (PDR 100%). The harness's own accounting of the
same PHY states reaches the threshold at 11.0 s.

**How it was detected.** While adding `--energySource` to routing-bench
([swarm-routing/sim-tools#453](https://github.com/swarm-routing/sim-tools/issues/453)),
first with `BasicEnergySourceHelper` and `WifiRadioEnergyModelHelper`: the
new test's depleted battery never read its floor.

## Reproduction

The minimal program uses stock ns-3 models only:
[`wifi-energy-early-off.cc`](wifi-energy-early-off.cc), next to this page.
Two static nodes 10 m apart, 802.11b ad hoc at a constant 1 Mbit/s
(`YansWifiChannelHelper::Default()`), node 0 sending one 64-byte UDP packet
every 0.1 s to node 1 from 1 s on. Each node has a `BasicEnergySource` (10 J,
3 V) and a `WifiRadioEnergyModel` with ns-3's default currents (TX 0.38 A,
RX 0.313 A, idle, CCA-busy and switching 0.273 A); the depletion callback
only records the time, so the program does not depend on NS3-007. Every
0.1 s it reads each model's state (`GetCurrentState()`, a getter).

```bash
# in an ns-3 tree (3.49 at /opt/ns-3 in the image)
cp wifi-energy-early-off.cc scratch/
./ns3 build scratch/wifi-energy-early-off
./ns3 run --no-build scratch/wifi-energy-early-off

# the same in the image, with this repository checked out at $PWD
docker run --rm --cpus 2 -v "$PWD/docs/ns3-rcapa:/repro:ro" ghcr.io/swarm-routing/ns3-dev:latest-debug bash -c \
    'cd /opt/ns-3 && cp /repro/wifi-energy-early-off.cc scratch/ && ./ns3 build -j2 scratch/wifi-energy-early-off && ./ns3 run --no-build scratch/wifi-energy-early-off'
```

| Build | node 0: OFF at, energy then, depletion | node 1 | Verdict |
|---|---|---|---|
| ns-3.49, stock | 9.1 s, 2.52919 J, never | 9.1 s, 2.54381 J, never | reproduced |
| ns-3.49, stock, `--energyJ=1000` (nothing depletes in 20 s) | never | never | not-reproduced |

- Image: `ghcr.io/swarm-routing/ns3-dev:latest-debug@sha256:40d4fd195c090a5b8da6065840e07d4feee3da005e6731db1ffad7fe4ec9b294` (ns-3.49)
- Seed / RngRun: 1 (the default)
- Expected: each source falls to 1 J (10%), and then the depletion callback runs
- Actual: each model switches to OFF at 9.1 s with about 2.5 J left; no depletion callback; the source stops falling

The first sighting was a four-node AODV chain in routing-compare, at a state
of the swarm-routing/sim-tools#453 work that installed the two helpers and was
never committed: every model OFF at 8.779–8.798 s with about 2.8 J left, PDR
100% ([log](https://github.com/swarm-routing/sim-tools/issues/480#issuecomment-7492418274)).

## Root cause: five whys

1. **Why does the model go OFF with energy left?** A switch-to-off event fires
   at 8.78 s. That time is 10 J / (0.38 A × 3 V) = 8.77 s after the first
   transmission: the horizon of the transmit state computed with the full
   battery (evidence: the run above; the arithmetic).
2. **Why is an event that old still live?** `ChangeState` cancels
   `m_switchToOffEvent` (`src/wifi/model/wifi-radio-energy-model.cc:295`,
   ns-3.49) and then computes the new horizon with `GetMaximumTimeInState`
   (`:266`), which calls `m_source->GetRemainingEnergy()`.
   `BasicEnergySource::GetRemainingEnergy` updates the source first
   (`src/energy/model/basic-energy-source.cc:126`), and an update that changes
   the remaining energy calls `NotifyEnergyChanged` (`:166`) →
   `WifiRadioEnergyModel::HandleEnergyChanged` (`:365`). With
   `m_currentState` still the *old* state, that schedules a new off event into
   `m_switchToOffEvent` (`:371–373`). Back in `ChangeState`, `:297` assigns
   another `Schedule` to `m_switchToOffEvent` without cancelling the one just
   scheduled. One event per state change escapes every later `Cancel`.
3. **Why is the earliest escaped event the transmit one?** Each escaped event
   is the old state's horizon, `remaining / (I_old × V)`: leaving TX (the
   highest current) early in the run, with nearly the full battery, gives the
   nearest one (evidence: why 1).
4. **Why does the PHY keep running?** The off event calls `ChangeState(OFF)`,
   which only sets the model's state; the depletion callback (the helper's
   default, `WifiPhy::SetOffMode`) runs only from `HandleEnergyDepletion`,
   which the source calls at its own threshold. The source never gets there.
5. **Why does the source stop falling?** Once `m_currentState` is OFF,
   `ChangeState` no longer leaves it (`if (m_nPendingChangeState <= 1 &&
   m_currentState != WifiPhyState::OFF)`, `:324`), and OFF draws 0 A, so the
   source's total current is 0 from then on.

routing-bench stopped using this model for its energy accounting because of
memory growth (about 1e5 events per simulated second on a 50-node field;
`ns3/routing-bench/model/routing-bench-run.cc`, the energy block), which it
attributes to the *cancelled* off events, held in the scheduler until their
time. The escaped events found here are live ones held the same way; how much
of that measured growth they were was not measured.

## Diagrams

### Failing call chain

```mermaid
sequenceDiagram
    participant L as WifiRadioEnergyModelPhyListener
    participant M as WifiRadioEnergyModel
    participant S as BasicEnergySource
    participant Q as Simulator
    L->>M: ChangeState(IDLE) (old state TX)
    M->>Q: m_switchToOffEvent.Cancel()
    M->>M: GetMaximumTimeInState(IDLE)
    M->>S: GetRemainingEnergy()
    S->>S: UpdateEnergySource()
    S->>M: HandleEnergyChanged() (state still TX)
    M->>Q: Cancel(); m_switchToOffEvent = Schedule(R/(I_tx V), OFF)  [E1]
    M->>Q: m_switchToOffEvent = Schedule(R/(I_idle V), OFF)  [E2; E1 escapes]
    Q-->>M: E1 fires: ChangeState(OFF), no depletion callback
```

### ns-3 types involved

```mermaid
classDiagram
    class DeviceEnergyModel {
      +ChangeState(int)
      +HandleEnergyChanged()
      +HandleEnergyDepletion()
    }
    class WifiRadioEnergyModel {
      -EventId m_switchToOffEvent
      -WifiPhyState m_currentState
      +GetMaximumTimeInState(state) Time
    }
    class BasicEnergySource {
      +GetRemainingEnergy() double
      +UpdateEnergySource()
    }
    class EnergySource {
      #NotifyEnergyChanged()
    }
    DeviceEnergyModel <|-- WifiRadioEnergyModel
    EnergySource <|-- BasicEnergySource
    WifiRadioEnergyModel --> BasicEnergySource : m_source
    BasicEnergySource --> WifiRadioEnergyModel : HandleEnergyChanged
```

## Source excerpts

`src/wifi/model/wifi-radio-energy-model.cc:292–301` and `:365–378`, ns-3.49:

```cpp
    if (newPhyState != WifiPhyState::OFF)
    {
        m_switchToOffEvent.Cancel();
        const auto durationToOff = GetMaximumTimeInState(newPhyState);   // re-enters HandleEnergyChanged
        m_switchToOffEvent = Simulator::Schedule(durationToOff, ...);   // overwrites, never cancels
    }
...
WifiRadioEnergyModel::HandleEnergyChanged()
{
    if (m_currentState != WifiPhyState::OFF)
    {
        m_switchToOffEvent.Cancel();
        const auto durationToOff = GetMaximumTimeInState(m_currentState);
        m_switchToOffEvent = Simulator::Schedule(durationToOff, ...);
    }
}
```

## Corrective actions (ours)

| Action | Where | Status |
|--------|-------|--------|
| `routing-bench --energySource` drains its `BasicEnergySource` with its own device energy model (`BenchRadioEnergyModel`), not `WifiRadioEnergyModel` | [swarm-routing/sim-tools#482](https://github.com/swarm-routing/sim-tools/pull/482) | done |

## Preventive actions

| Action | Where | Status |
|--------|-------|--------|
| routing-bench's `EnergySourceTest`: a battery that depletes reads its floor (below 11%) on every node the test arm reports, and costs delivery | [swarm-routing/sim-tools#482](https://github.com/swarm-routing/sim-tools/pull/482) | done |
| The standalone reproducer, which prints a `VERDICT` line: re-run it on every new `latest` | [`wifi-energy-early-off.cc`](wifi-energy-early-off.cc), [swarm-routing/sim-tools#480](https://github.com/swarm-routing/sim-tools/issues/480) | done (the program); re-runs open with the ticket |
| Run it on ns-3-dev `master` before any upstream report | [swarm-routing/sim-tools#480](https://github.com/swarm-routing/sim-tools/issues/480) | open |

## Upstream report

Status: not yet reported. A report goes through
[swarm-routing/ns3-upstream-report](https://github.com/swarm-routing/ns3-upstream-report)
once the standalone reproducer has run on ns-3-dev `master`. The likely fix
is to cancel `m_switchToOffEvent` after `GetMaximumTimeInState` in
`ChangeState` (or to compute the horizon from a remaining energy read without
the update's callbacks).

## Timeline

| Date | Event |
|------|-------|
| 2026-12-07 | Reproduced on the four-node chain, ns-3.49: every model OFF at about 8.78 s with about 2.8 J left ([log](https://github.com/swarm-routing/sim-tools/issues/480#issuecomment-7492418274)) |
| 2026-12-07 | Workaround merged with `--energySource` ([swarm-routing/sim-tools#482](https://github.com/swarm-routing/sim-tools/pull/482); [log](https://github.com/swarm-routing/sim-tools/issues/480#issuecomment-7489956971)) |
| 2026-12-07 | Root cause read in ns-3.49's source: the off event `HandleEnergyChanged` schedules from inside `ChangeState` escapes ([log](https://github.com/swarm-routing/sim-tools/issues/480#issuecomment-7492422958)) |
| 2026-12-07 | Standalone reproducer `wifi-energy-early-off.cc` run on ns-3.49: both models OFF at 9.1 s with about 2.5 J left, no depletion callback ([log](https://github.com/swarm-routing/sim-tools/issues/480#issuecomment-7493683732)) |

## Links

- [swarm-routing/sim-tools#480](https://github.com/swarm-routing/sim-tools/issues/480) (the RCAPA ticket)
- [swarm-routing/sim-tools#453](https://github.com/swarm-routing/sim-tools/issues/453), [swarm-routing/sim-tools#482](https://github.com/swarm-routing/sim-tools/pull/482)
- `ns3/routing-bench/README.md` "A battery an arm reads (`--energySource`)"
