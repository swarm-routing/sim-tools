# Install sim-tools

What a user installs from this repository: the `routing-bench` ns-3 module
(the comparison harness, `routing-compare`) and the `ns3-tool` Python CLI.
There is no simulator-free C++ `core/` here. Each section below says which
part it installs, and which commands this document's author ran and which
come from CI.

## Supported platforms

| Part | Platform | Compiler, C++ standard | CMake | Simulator |
|------|----------|------------------------|-------|-----------|
| `routing-bench` ns-3 module | Linux x64 (the `ns3-dev` container images CI builds in) | as the ns-3 release | as the ns-3 release | ns-3.49 (`latest`, what CI builds on every change); an older release only on demand (3.48 and earlier) |
| `ns3-tool` (Python) | any platform with Python 3.11+ | none | none | none (the readers need no simulator) |

## Linux through vcpkg (manifest mode)

The module is the `sim-tools-ns3` port in the org's registry,
[swarm-routing/vcpkg-registry](https://github.com/swarm-routing/vcpkg-registry)
(`sim-tools-ns3` 1.2.0, landed in swarm-routing/vcpkg-registry#110; every
release opens its port bump, `vcpkg-ports` of the release workflow). It is
built on the registry's `ns3` port, takes its source from the release asset
`routing-bench-<version>.tar.gz`, and supports x64 Linux only.

> **Not run in this document's session:** the vcpkg commands below come from
> the port's own `usage` file, `vcpkg.json` and `portfile.cmake`; the
> registry's `registry.yml` (install job, x64-linux) and its `test/consumer/`
> are where they run. Building the `ns3` port takes long.

Install vcpkg once:

```bash
git clone https://github.com/microsoft/vcpkg.git "$HOME/vcpkg"
"$HOME/vcpkg/bootstrap-vcpkg.sh" -disableMetrics
export VCPKG_ROOT="$HOME/vcpkg"
```

Then, in your project, declare the dependency. `vcpkg.json`:

```json
{
  "name": "my-simulation",
  "version": "0.1.0",
  "dependencies": ["sim-tools-ns3"]
}
```

`vcpkg-configuration.json` takes the port from the org's registry and
vcpkg's helper ports from the builtin one; each `baseline` is a commit of
that registry (`git -C "$VCPKG_ROOT" rev-parse HEAD` for the builtin one,
`git ls-remote https://github.com/swarm-routing/vcpkg-registry main` for
ours, which must be at or after the commit that added the version you want):

```json
{
  "default-registry": {
    "kind": "builtin",
    "baseline": "<output of git -C $VCPKG_ROOT rev-parse HEAD>"
  },
  "registries": [
    {
      "kind": "git",
      "repository": "https://github.com/swarm-routing/vcpkg-registry",
      "baseline": "<commit printed by git ls-remote ... main>",
      "packages": ["ns3", "sim-tools-ns3", "swarm-core"]
    }
  ]
}
```

`CMakeLists.txt`:

```cmake
cmake_minimum_required(VERSION 3.28)
project(my-simulation CXX)
set(CMAKE_CXX_STANDARD 23)  # ns-3.49's headers need C++23; its exported targets do not say so
find_package(sim-tools-ns3 CONFIG REQUIRED)
add_executable(my-simulation main.cc)
target_link_libraries(my-simulation PRIVATE ns3::routing-bench)
```

Configure with the vcpkg toolchain, which installs the manifest's ports
first:

```bash
cmake -S . -B build -DCMAKE_TOOLCHAIN_FILE="$VCPKG_ROOT/scripts/buildsystems/vcpkg.cmake"
cmake --build build -j
```

In `main.cc`, `#include "ns3/routing-bench-module.h"`. The harness programs
(`routing-compare`, run it with `--PrintHelp`) are installed under
`tools/sim-tools-ns3/` in the port's package directory.

## Python: `ns3-tool`

The readers, statistics and CLI are published on PyPI as `swarm-sim-tools`
(`ns3-tools` up to v1.1.2; see the README's "Moving from `ns3-tools`" before
installing over it). Run here, from a checkout of this repository:

```bash
pip install ./python        # installs swarm-sim-tools; or: pip install swarm-sim-tools
ns3-tool --help             # compare, sweep, diagnose, scaffold
fail=0; for t in python/tests/test_*.py; do python3 "$t" || fail=1; done; test $fail -eq 0   # the self-tests: exit status 0 only if all pass
```

## ns-3

One subsection per ns-3 release this repository's CI builds on. The
automatic CI (`.github/workflows/ns3.yml`, which calls the org's
`reusable-ns3-ci.yml`) builds on `ns3-dev:latest-{debug,sanitized}`, the
release ns-3 supports (3.49 today). An older release runs only on demand,
through a manual `workflow_dispatch` with `ns3-versions` set to a JSON list
such as `["3.48"]`. The register of upstream ns-3 bugs, with what this
repository does about each, is
[docs/ns3-bugs.md](ns3-bugs.md); the block "Known simulator bugs" below is
generated from it.

### ns-3.49 (`latest`)

- **Required tools**: Docker. The module builds inside the `ns3-dev`
  image, which has a warm ns-3 tree, the compiler, CMake and Ninja
  preinstalled; only the module compiles.
- **Optional tools**: `ccache`, `gdb` and NetAnim, none of which CI uses.
- **Install**: the command CI's `module` job runs in the container
  (`reusable-ns3-ci.yml` runs `ns3-build-contrib` in
  `ns3-dev:<version>-<profile>`), as in AGENTS.md "Build & verify". It
  builds the module, runs its `test.py` suites, then runs the stock-arm
  delivery check. *Not run in this document's session (no Docker daemon
  here); run by CI's `module` job.*

```bash
docker run --rm -v "$PWD:/src:ro" ghcr.io/swarm-routing/ns3-dev:latest-debug bash -c \
    'ns3-build-contrib --strict-warnings --test routing-bench=/src/ns3/routing-bench &&
     bash /src/tools/checks/check-stock-arms.sh /opt/ns-3 "aodv olsr dsdv hwmp"'
```

- **Run the harness**: CI's determinism gate runs this inside the same
  image after the build (`ns3.yml`'s `determinism:` input): `routing-compare
  --scenario=paper --nNodes=20 --time=30 --runs=1 --protocols=olsr --perf=0
  --firstRun=1`. Its output is the `##CONFIG##`/`##RUN##` marker lines
  ([markers.md](markers.md)).
- **Known bugs on this release**: NS3-001 (stock AODV livelocks; the `aodv`
  arm runs behind the harness's ICMP no-route guard) and NS3-005 (AODV
  lifetime overflow; patched in the `-patched` images). Details in the table
  below and in [ns3-bugs.md](ns3-bugs.md).

### Older releases

On demand only (see above); there is no automatic CI on them, so this guide
gives no install for one. NS3-001 does not affect 3.48.

## OMNeT++

Not supported yet: swarm-adapter-omnet adds it. This section gets one
subsection per OMNeT++ release once a release of this repository supports it.

## Known simulator bugs

<!-- org-sync:begin known-bugs -->
<!-- Generated from swarm-routing/sim-tools docs/ns3-bugs.md by swarm-routing/.github
     cmd/ns3-bugs (swarm-routing/.github#884); never edit by hand: a change goes to the register. -->
Upstream ns-3 defects our repositories meet, from the org's [ns-3 bug register](https://github.com/swarm-routing/sim-tools/blob/main/docs/ns3-bugs.md).
Each ID links its RCAPA (the reproduction, the root cause, the upstream report).

| ID | What breaks | ns-3 versions | Status | Our fix or workaround |
|----|-------------|---------------|--------|-----------------------|
| [NS3-001](https://github.com/swarm-routing/sim-tools/blob/main/docs/ns3-rcapa/ns3-rcapa-aodv-icmp-livelock.md) | AODV livelocks in a zero-time ICMP "net unreachable" storm | 3.49 and ns-3-dev `master` `8ec9b4a1` (run); not 3.48 | open upstream; reported, fix proposed (not ours); worked around | AODV-family arms on `ns3-dev:3.48` (AntHocNet CI) until the harness guard reaches them: `routing-bench` wraps the `aodv` arm in a guard ([swarm-routing/sim-tools#322](https://github.com/swarm-routing/sim-tools/pull/322)) applying [nsnam/ns-3-dev!3101](https://gitlab.com/nsnam/ns-3-dev/-/merge_requests/3101)'s rules (maintainer decision 2026-11-23, swarm-routing/sim-tools#238); strict XFAIL `3.49 sparse-aodv` in swarm-routing/sim-containers `test/known-failures.txt`; the patch `ns3/patches/NS3-001/` ([nsnam/ns-3-dev!3101](https://gitlab.com/nsnam/ns-3-dev/-/merge_requests/3101) at `d3fbcacb`; `apply.sh` applies it only to a source with the bug, [swarm-routing/sim-tools#378](https://github.com/swarm-routing/sim-tools/issues/378)), which the vcpkg `ns3` port applies by the same rule (maintainer decision 2026-11-25, [swarm-routing/vcpkg-registry#81](https://github.com/swarm-routing/vcpkg-registry/pull/81); its own copy until it takes the released asset, [swarm-routing/sim-tools#380](https://github.com/swarm-routing/sim-tools/issues/380)) |
| [NS3-002](https://github.com/swarm-routing/sim-tools/blob/main/docs/ns3-rcapa/ns3-rcapa-socket-map-heap-order.md) | AODV and DSDV order per-interface sockets by heap address | 3.42, 3.48, 3.49 and ns-3-dev `master` `8ec9b4a1`, `a150de8f` (run); 3.42, 3.48, 3.49 (read) | open upstream; reported; worked around | `--isolateArms` (default since v1.1.0); AntHocNet: its own maps ordered, stock `aodv` in its own process, the order gate on `anthocnet` rows only |
| [NS3-003](https://github.com/swarm-routing/sim-tools/blob/main/docs/ns3-rcapa/ns3-rcapa-dsdv-null-route.md) | DSDV sends on a route with a null output device (assert, or a silent SIGSEGV when optimized) | 3.36–3.48 and ns-3-dev 2026-08 (run); 3.49 (read) | open upstream; reported, fix proposed; worked around | AntHocNet's `isl-grid` refuses `dsdv` on multi-interface topologies, checked by its satellite arm smoke |
| [NS3-004](https://github.com/swarm-routing/sim-tools/blob/main/docs/ns3-rcapa/ns3-rcapa-aodv-hello-restart.md) | AODV never restarts its hello timer when an interface comes back up (a restarted node sends no HELLO for the rest of the run) | 3.49 and ns-3-dev `master` `8a06b457` (run); 3.49, `master` (read) | open upstream; draft ready | none: `--failures` is opt-in; `ns3/routing-bench/README.md` "Scripted failures" names the limit ([swarm-routing/sim-tools#361](https://github.com/swarm-routing/sim-tools/pull/361), open) |
| [NS3-005](https://github.com/swarm-routing/sim-tools/blob/main/docs/ns3-rcapa/ns3-rcapa-aodv-lifetime-overflow.md) | AODV route lifetime overflows int64 when an interface comes up after t=0 (`GetMaximumSimulationTime() + Now()`: UBSan aborts; undefined behaviour otherwise) | 3.49 and ns-3-dev `master` `d07400ba` (run); 3.7–3.49, `master` (read) | open upstream; reported; patch kept here and in the patched images | the patch `ns3/patches/NS3-005/` (`apply.sh` applies it only to a source with the bug), applied in swarm-routing/sim-containers `ns3-dev:3.49-{debug,sanitized}-patched-5c58dfa` (publish run 45712453689, the patch at sim-tools `1b36c739`); `--failures` AODV restarts ([swarm-routing/sim-tools#361](https://github.com/swarm-routing/sim-tools/pull/361)) abort on sanitized stock builds: the suite leaves them out where the source has the bug and runs them on the patched sanitized image (`ns3.yml` `failures-patched`) |
| [NS3-006](https://github.com/swarm-routing/sim-tools/blob/main/docs/ns3-rcapa/ns3-rcapa-wifi-energy-early-off.md) | WifiRadioEnergyModel switches itself OFF before its BasicEnergySource depletes (the battery stops draining; the PHY never turns off) | 3.49 (run, read) | upstream not checked; worked around | `routing-bench --energySource` drains its `BasicEnergySource` with its own device energy model, never `WifiRadioEnergyModel` ([swarm-routing/sim-tools#482](https://github.com/swarm-routing/sim-tools/pull/482)) |
| [NS3-007](https://github.com/swarm-routing/sim-tools/blob/main/docs/ns3-rcapa/ns3-rcapa-wifi-off-mid-tx.md) | `WifiPhy::SetOffMode` during a no-ack (broadcast) transmission: the frame exchange's end-of-TX lambda dereferences a null MPDU | 3.49 (run, read) | upstream not checked; worked around | `routing-bench --energySource` turns a depleted radio off only outside a transmission ([swarm-routing/sim-tools#482](https://github.com/swarm-routing/sim-tools/pull/482)) |
| [NS3-008](https://github.com/swarm-routing/sim-tools/blob/main/docs/ns3-rcapa/ns3-rcapa-aodv-icmp-flood.md) | No-route ICMP errors flood route discoveries under AODV: a relay's no-route drop of another host's data gets an RFC 1812 net unreachable on top of AODV's RERR, each needing a route back to the source (26 pp PDR, 3.4× NRL on a near-static cell) | 3.49 (run, read); not 3.48 (run); ns-3-dev `master` not checked | upstream not checked; draft in progress; worked around | `routing-bench`'s `aodv` arm vetoes every no-route ICMP error (`IcmpNoRouteMode::VetoAll`, named on `##CONFIG##` as `routing-bench::aodv::IcmpNoRoute=veto-all`; ns-3.48 and earlier unchanged); RFC 3561 6.11 (AODV reports by RERR); maintainer decision 2026-12-10 on [swarm-routing/sim-tools#510](https://github.com/swarm-routing/sim-tools/issues/510) |
| [NS3-009](https://github.com/swarm-routing/sim-tools/blob/main/docs/ns3-rcapa/ns3-rcapa-aodv-queued-source.md) | AODV and DSDV rewrite a queued packet's source address when its route is found: on a node with several interfaces UDP loses the packet and TCP never connects when checksums are on, and FlowMonitor never counts the delivery | 3.42, 3.48, 3.49 and `master` `da109f02` (run); 3.19, 3.36, 3.42, 3.48, 3.49 and `master` `da109f02` (read); not 3.10 (read) | open upstream; worked around | `isl-grid` and `leo-walker` report the skipped deliveries to FlowMonitor (`CountRewrittenSources`); `routing-compare`'s nodes have one interface |
| [NS3-010](https://github.com/swarm-routing/sim-tools/blob/main/docs/ns3-rcapa/ns3-rcapa-aodv-reply-seqno.md) | AODV's destination raises its sequence number only for a request exactly one ahead: suspected refused replies, which cannot occur in stock `aodv` | 3.49 and `master` `da109f02` (run); 3.42, 3.48, 3.49 and the same `master` (read) | **not a bug**: no request is ever ahead (0 of 26,495 on 3.49, 0 of 26,524 on `master`); RFC 3561 6.1 and 6.6.1 contradict each other, ns-3 follows 6.6.1 | none needed |
| [NS3-011](https://github.com/swarm-routing/sim-tools/blob/main/docs/ns3-rcapa/ns3-rcapa-aodv-stale-route.md) | AODV does not raise a lost destination's sequence number when a route breaks (RFC 3561 6.11, step 1), so a node can accept a stale route and a loop can close | 3.49 and `master` `da109f02` (run); 3.20, 3.30, 3.42, 3.48, 3.49 and the same `master` (read) | open upstream | none; step 1 gives the `aodv` arm about 4 points more PDR at less than half the routing load (20 seeds, two cells) |
| [NS3-012](https://github.com/swarm-routing/sim-tools/blob/main/docs/ns3-rcapa/ns3-rcapa-aodv-bound-queue.md) | AODV stops sending the packets queued for a destination at the first one bound to another interface than the route's; those behind it wait for the next route discovery or are lost | 3.49 and `master` `da109f02` (run); since 3.8 (`git tag --contains`) | open upstream | none needed: `routing-compare`'s nodes have one interface |

Fixed upstream, but present in an older ns-3 release you may still pin:

| What breaks | ns-3 versions | Fixed in | Our fix or workaround |
|-------------|---------------|----------|-----------------------|
| 802.11b HR/DSSS (5.5, 11 Mb/s) frames dropped as an unsupported modulation: `GetModulationClassForStandard(WIFI_STANDARD_80211b)` returns `WIFI_MOD_CLASS_DSSS`, and since 3.41 `WifiPhy::StartReceivePreamble` refuses any class above it | 3.42 (run); 3.41, 3.42 (read); not 3.40 or earlier (no gate, read) | 3.43 (`da9fcebe`) | strict XFAIL `3.41`/`3.42` `dsdv-manet`, `dense-{aodv,olsr,dsdv}` (`no-packets-delivered`) in swarm-routing/sim-containers `test/known-failures.txt` ([swarm-routing/sim-containers#250](https://github.com/swarm-routing/sim-containers/pull/250)); [swarm-routing/AntHocNet#923](https://github.com/swarm-routing/AntHocNet/issues/923) to check for 802.11b above 2 Mb/s on 3.42 |
| Four wifi unit suites (`wifi-txop`, `wifi-mlo`, `wifi-gcr`, `wifi-emlsr-basic-exchanges`) fail when `test-runner` is built without the `test` module: the tests match frames by packet UID, which needs packet metadata on, and 3.48 turns it on only through `src/test`'s `ns3tcp` suites (a test bug; `wifi-txop` then reads past its frame list) | 3.48 (run) | 3.49 (the tests use the MPDU's own UID) | strict XFAIL `3.48 unit:<suite>` in swarm-routing/sim-containers `test/known-failures.txt` |
<!-- org-sync:end known-bugs -->


## Troubleshooting

- **vcpkg cannot find `sim-tools-ns3`**: `vcpkg-configuration.json` must list
  it (and `ns3`) under the registry's `packages`, and the registry `baseline`
  must be at or after the commit that added the version you ask for.
- **vcpkg refuses the port on another platform**: the port supports x64
  Linux only.
- **`ns3-tool` or its console scripts misbehave after upgrading from
  `ns3-tools`**: both distributions install the same package, so follow the
  README's "Moving from `ns3-tools`" (uninstall the old one first).
- **A stock `aodv` run on ns-3.49 hangs**: NS3-001; use the harness's
  `aodv` arm, which installs the guard (see the table above).
- **The module build fails on an older ns-3 image**: automatic CI builds
  `latest` only; an older release is on demand and may predate
  `--strict-warnings`, which `ns3.yml` leaves off for it.
