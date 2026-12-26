# routing-bench: the protocol-agnostic comparison harness (ADR-0027, epic
# #764): the arm contract and registry (#766), the harness itself -- scenario,
# traffic, measurement, drop book, markers (#767) -- and the arms of stock
# ns-3 (aodv, olsr, dsdv, hwmp). It links only stock ns-3 and names no other
# arm: arm modules depend on routing-bench, never the reverse. The aodv arm
# runs behind the ICMP no-route guard (NS3-001, nsnam/ns-3-dev!3101). The programs
# (routing-compare, and the anthocnet-compare alias) are in examples/.
#
# Lives in swarm-routing/ns3-tools (ns3/routing-bench/, moved from AntHocNet,
# ns3-tools#2); install it as contrib/routing-bench, beside the arm modules.
#
# Adapt to ns-3 API drift by release, as the other modules do. NS3_VER is set
# by ns-3 (e.g. "3.41"); anything non-numeric (e.g. "3-dev") falls through to
# the modern defaults.
#  - RouteInput callbacks went from by-value to const-reference in ns-3.37.
#  - TestSuite/TestCase enums became scoped (enum class) in ns-3.42, and the
#    deprecated unscoped aliases were removed in ns-3.47.
#  - The test suite asserts that unguarded AODV livelocks on exactly ns-3.49
#    (NS3-001, docs/ns3-rcapa/ns3-rcapa-aodv-icmp-livelock.md) and never before;
#    on a later release it only reports, so it needs the minor version.
if(NS3_VER MATCHES "^3\\.([0-9]+)")
  add_compile_definitions(ROUTING_BENCH_NS3_MINOR=${CMAKE_MATCH_1})
  if(CMAKE_MATCH_1 LESS 37)
    add_compile_definitions(ROUTING_BENCH_NS3_ROUTEINPUT_BYVALUE)
  endif()
  if(CMAKE_MATCH_1 GREATER_EQUAL 42)
    add_compile_definitions(ROUTING_BENCH_NS3_SCOPED_TEST_ENUMS)
  endif()
else()
  add_compile_definitions(ROUTING_BENCH_NS3_SCOPED_TEST_ENUMS)
endif()

# NS3-005 (swarm-routing/sim-tools#374, docs/ns3-bugs.md): does this ns-3's
# AODV add Now() to a route lifetime unchecked? Then an AODV interface set up
# after t=0 overflows int64 (UB; a sanitized build aborts), which is what the
# suite's --failures node restarts do. Decided from the source, as
# ns3/patches/NS3-005/apply.sh decides: the bug's own signature, never the
# version. The suite then leaves aodv out of its node shutdown/crash cases and
# says so; on a patched tree (ns3.yml's patched-sanitized job) it runs them.
set(_rb_aodv_rtable "${CMAKE_SOURCE_DIR}/src/aodv/model/aodv-rtable")
if(EXISTS "${_rb_aodv_rtable}.cc" AND EXISTS "${_rb_aodv_rtable}.h")
  file(READ "${_rb_aodv_rtable}.cc" _rb_rtable_cc)
  file(READ "${_rb_aodv_rtable}.h" _rb_rtable_h)
  if(_rb_rtable_cc MATCHES "m_lifeTime *\\( *lifetime *\\+ *Simulator::Now *\\("
     OR _rb_rtable_h MATCHES "m_lifeTime *= *lt *\\+ *Simulator::Now *\\(")
    add_compile_definitions(ROUTING_BENCH_NS3_005)
    message(STATUS "routing-bench: NS3-005 present in this ns-3 (unsaturated AODV route lifetime)")
  endif()
endif()

# A --coverage build (ns3-build-contrib --coverage with this module among its
# quality modules: swarm-quality.cmake's cache variables) must write the
# counters of the forked --isolateArms workers, which end with _exit (#202):
# the define turns on a strong reference to libgcov's __gcov_dump. Only when
# this module is instrumented: built as a dependency, it has no libgcov to
# resolve it against.
if(SWARM_COVERAGE AND "routing-bench" IN_LIST SWARM_CONTRIB_MODULES)
  add_compile_definitions(ROUTING_BENCH_GCOV_DUMP)
endif()

# leo-walker (sim-tools#5) flies stock ns-3's LeoCircularOrbitMobilityModel, new
# in ns-3.48: decided by the header's presence, not by the version.
set(rb_leo_sources)
if(EXISTS ${PROJECT_SOURCE_DIR}/src/mobility/model/leo-circular-orbit-mobility-model.h)
  set(rb_leo_sources model/leo-geo-greedy.cc model/leo-walker.cc)
  add_compile_definitions(ROUTING_BENCH_LEO)
endif()

build_lib(
  LIBNAME routing-bench
  SOURCE_FILES
    model/routing-bench-arm.cc
    model/arm-isolation.cc
    model/routing-bench-harness.cc
    model/routing-bench-run.cc
    model/urban-obstacle-loss-model.cc
    model/source-refusal-counter.cc
    model/icmp-error-guard-routing.cc
    model/livelock-watch.cc
    model/failure-schedule.cc
    model/packet-dropper.cc
    model/satellite-common.cc
    model/isl-grid.cc
    ${rb_leo_sources}
    helper/icmp-error-guard-helper.cc
    helper/stock-arms.cc
  HEADER_FILES
    model/routing-bench-arm.h
    model/urban-obstacle-loss-model.h
    model/source-refusal-counter.h
    model/icmp-error-guard-routing.h
    model/livelock-watch.h
    model/failure-schedule.h
    model/packet-dropper.h
    model/satellite-harness.h
    helper/icmp-error-guard-helper.h
    helper/stock-arms.h
  LIBRARIES_TO_LINK
    ${libcore}
    ${libnetwork}
    ${libinternet}
    ${libwifi}
    ${libpropagation}
    ${libmobility}
    ${libapplications}
    ${libflow-monitor}
    # energy (#209): wifi depends on it in every ns-3 from 3.36 to 3.48; named
    # for the harness's direct use.
    ${libenergy}
    ${libaodv}
    ${libolsr}
    ${libdsdv}
    # #708: stock 802.11s (MeshHelper, Dot11sStack) for the hwmp arm.
    ${libmesh}
    # sim-tools#5: the satellite harnesses' inter-satellite links, and
    # leo-walker's ground-satellite ones.
    ${libpoint-to-point}
    ${libcsma}
  TEST_SOURCES
    test/routing-bench-test-suite.cc
)
