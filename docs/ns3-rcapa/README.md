# RCAPAs: one root-cause record per upstream ns-3 bug

An **RCAPA** (root cause analysis with corrective and preventive actions) is
the full record of one defect in upstream ns-3 that the org found. The
register, [`../ns3-bugs.md`](../ns3-bugs.md), is the index: one row per bug,
with its status and a link to its RCAPA here. This directory holds the detail
(maintainer decision 2026-11-16, [swarm-routing/ns3-tools#233](https://github.com/swarm-routing/ns3-tools/issues/233)).

This register is for upstream ns-3 bugs (`NS3-NNN`) and for defects in how we
carry a report upstream (`PROC-NNN`). A regression in a published release of
ns3-tools' **own** code is an `NST-NNN` RCAPA in
[`../rcapa/README.md`](../rcapa/README.md), which holds that flow
(swarm-routing/.github ADR-0003). An upstream OMNeT++ or INET bug is an
`OMNET-NNN` in [`../omnet-rcapa/`](../omnet-rcapa/README.md), the same
format.

| RCAPA | Register row | RCAPA ticket |
|-------|--------------|--------------|
| [`ns3-rcapa-aodv-icmp-livelock.md`](ns3-rcapa-aodv-icmp-livelock.md) | NS3-001: ns-3.49 AODV livelocks in a zero-time ICMP "net unreachable" storm | [swarm-routing/ns3-tools#238](https://github.com/swarm-routing/ns3-tools/issues/238) |
| [`ns3-rcapa-socket-map-heap-order.md`](ns3-rcapa-socket-map-heap-order.md) | NS3-002: AODV and DSDV order per-interface sockets by heap address | [swarm-routing/ns3-tools#239](https://github.com/swarm-routing/ns3-tools/issues/239) |
| [`ns3-rcapa-dsdv-null-route.md`](ns3-rcapa-dsdv-null-route.md) | NS3-003: DSDV sends on a route with a null output device | [swarm-routing/ns3-tools#240](https://github.com/swarm-routing/ns3-tools/issues/240) |
| [`ns3-rcapa-aodv-hello-restart.md`](ns3-rcapa-aodv-hello-restart.md) | NS3-004: AODV never restarts its hello timer when an interface comes back up | [swarm-routing/sim-tools#362](https://github.com/swarm-routing/sim-tools/issues/362) |
| [`ns3-rcapa-aodv-lifetime-overflow.md`](ns3-rcapa-aodv-lifetime-overflow.md) | NS3-005: AODV route lifetime overflows int64 when an interface comes up after t=0 | [swarm-routing/sim-tools#374](https://github.com/swarm-routing/sim-tools/issues/374) |
| [`ns3-rcapa-wifi-energy-early-off.md`](ns3-rcapa-wifi-energy-early-off.md) | NS3-006: WifiRadioEnergyModel switches itself OFF before its BasicEnergySource depletes | [swarm-routing/sim-tools#480](https://github.com/swarm-routing/sim-tools/issues/480) |
| [`ns3-rcapa-wifi-off-mid-tx.md`](ns3-rcapa-wifi-off-mid-tx.md) | NS3-007: `WifiPhy::SetOffMode` during a no-ack transmission aborts on a null MPDU | [swarm-routing/sim-tools#481](https://github.com/swarm-routing/sim-tools/issues/481) |
| [`ns3-rcapa-aodv-icmp-flood.md`](ns3-rcapa-aodv-icmp-flood.md) | NS3-008: ns-3.49's no-route ICMP errors flood route discoveries under AODV | [swarm-routing/sim-tools#510](https://github.com/swarm-routing/sim-tools/issues/510) |
| [`ns3-rcapa-aodv-queued-source.md`](ns3-rcapa-aodv-queued-source.md) | NS3-009: AODV and DSDV rewrite a queued packet's source address when its route is found | [swarm-routing/sim-tools#570](https://github.com/swarm-routing/sim-tools/issues/570) |
| [`ns3-rcapa-aodv-reply-seqno.md`](ns3-rcapa-aodv-reply-seqno.md) | NS3-010: AODV's destination raises its sequence number only for a request exactly one ahead (not a bug) | [swarm-routing/sim-tools#576](https://github.com/swarm-routing/sim-tools/issues/576) |
| [`ns3-rcapa-aodv-stale-route.md`](ns3-rcapa-aodv-stale-route.md) | NS3-011: AODV does not raise a lost destination's sequence number when a route breaks | [swarm-routing/sim-tools#577](https://github.com/swarm-routing/sim-tools/issues/577) |
| [`ns3-rcapa-aodv-bound-queue.md`](ns3-rcapa-aodv-bound-queue.md) | NS3-012: AODV stops sending its queue at the first packet bound to another interface | [swarm-routing/sim-tools#585](https://github.com/swarm-routing/sim-tools/issues/585) |
| [`ns3-rcapa-upstream-report-tracking.md`](ns3-rcapa-upstream-report-tracking.md) | PROC-001 (process, ours): upstream reports have no owner after filing | [swarm-routing/ns3-tools#247](https://github.com/swarm-routing/ns3-tools/issues/247) |

## What an RCAPA answers

1. **What happened, and where did we see it?** The symptom, the run or job
   that showed it, the issue that recorded it.
2. **How do I see it myself?** Exact commands, the image by tag and digest,
   seeds, expected against actual, and the minimal program linked at a commit.
3. **Why did it happen?** Five whys. Each answer cites its evidence: an ns-3
   source line at a named release (`src/…/file.cc:NNN`, ns-3.49), or our own
   evidence (a run, a comment, a measured count). An answer without a source
   is a hypothesis and says so.
4. **What does it look like?** Mermaid diagrams: the failing call chain as a
   sequence diagram, the ns-3 types involved as a class diagram, and, where it
   helps, the infrastructure (images, CI legs, harness processes).
5. **What did we do about it?** Corrective actions (the workarounds in our
   repositories, each with its PR) and preventive actions (tests, expected
   failures, canaries, checks that catch a recurrence). An action not done yet
   is an open issue, linked.
6. **What goes upstream?** The report and its status. Reports go out only
   through the upstream bridge,
   [swarm-routing/ns3-upstream-report](https://github.com/swarm-routing/ns3-upstream-report)
   (swarm-routing/ns3-upstream-report#2): the report is a file there
   (`reports/NS3-NNN.md`), merged by pull request, verified on ns-3-dev
   `master` by its CI, and sent to the
   [nsnam GitLab](https://gitlab.com/nsnam/ns-3-dev/-/issues) after a veto
   window announced on the item's mirror ticket (the `hold` label stops it).
   A session drafts and records; it never posts upstream any other way.
7. **When?** A dated timeline and every link.

## Adding a bug: the ticket first

Every ns-3 bug, and every investigation of one, has its own **RCAPA ticket**
(maintainer rule 2026-11-16). The ticket stays open until the fix is in an
ns-3 release we run: filing upstream is a step, not the end (PROC-001). A
defect in how we carry a report (not in ns-3) gets a `PROC-NNN` RCAPA in the
same format. The full procedure is in the register's
["Adding a bug"](../ns3-bugs.md#adding-a-bug); in short:

1. **Open the RCAPA ticket first**: an issue in swarm-routing/ns3-tools titled
   `[rcapa] NS3-NNN <short description>` (labels `verification`, `ns3`,
   `benchmark`, a priority, a model suggestion, and `rcapa` once it reaches
   this repository). Its acceptance criteria: this document written, the five
   whys cited, the reproducer verified on the latest image and on ns-3-dev
   `master`, corrective and preventive actions linked, the upstream report
   sent through the bridge or the decision not to send recorded.
2. Copy [`_template.md`](_template.md) to `ns3-rcapa-<short-description>.md`
   (lowercase, hyphens: what breaks, not where it was found). Its summary links
   the ticket.
3. Add its row to the register and to the table above, in the same pull
   request.
   **Log every investigation step on the ticket as it happens**, with
   `rcapa.py log` (swarm-routing/.github `tools/rcapa/rcapa.py`; `rcapa.py
   steps` prints a ticket's logged steps). Each row of the document's
   Timeline links the ticket comment that recorded it
   (`https://github.com/swarm-routing/sim-tools/issues/N#issuecomment-ID`).
4. To report it upstream: a pull request to swarm-routing/ns3-upstream-report
   adds the item to its `tracked.toml` (id, title, RCAPA ticket, the
   reproducer P1 verify runs, the workarounds to remove once it is fixed)
   and its `reports/NS3-NNN.md`. The bridge opens the mirror ticket; link it
   from the RCAPA ticket. The RCAPA ticket stays open until the bridge
   reports the fix in an ns-3 release and the workaround issues it opens are
   closed.

## The ticket-first check

`tools/checks/check-rcapa-tickets.py` (swarm-routing/.github#952; `make check`
runs it when a `GITHUB_TOKEN` or `GH_TOKEN` is set, CI's `rcapa-tickets.yml`
on every pull request) reads the GitHub API, from the pull request's merge
base, for each `NS3-NNN` or `PROC-NNN` whose RCAPA document, register row or
`ns3/patches/<ID>/` the change adds or changes (and each `OMNET-NNN` of the
OMNeT++ register, [`../omnet-rcapa/README.md`](../omnet-rcapa/README.md)). It
fails when:

- no issue titled `[rcapa] <ID> ...` exists in this repository;
- the issue lacks `rcapa` (and `ns3-upstream`, for an `NS3-NNN`);
- the change **adds** the document or the patch directory and the issue was
  created after the change's first commit (the ticket comes first);
- a Timeline row of a document the change **adds** does not link a comment of
  that ticket.

Documents and patches already on `main` are grandfathered: for them the
Timeline check only warns. `--offline` lists what would be checked, with no
API call; with no API the check fails closed.

## Writing one

- Quote ns-3 source briefly, with file, line and release, from the release's
  tag (for example `https://gitlab.com/nsnam/ns-3-dev/-/raw/ns-3.49/src/aodv/model/aodv-rqueue.cc`).
  ns-3 is GPL-2.0, these docs are GPL-2.0-only.
- Say which versions were **run** and which were only **read**.
- Every issue, PR and MR reference is fully qualified, because an RCAPA feeds
  an upstream report and GitLab reads a bare `#N` as an ns-3 issue (GitHub as
  one of the repository the text is in): `swarm-routing/<repo>#N` for the
  org's items (this repository's too), bare or as a link's text; a link whose
  text is `nsnam/ns-3-dev#N` or `nsnam/ns-3-dev!N` to the full gitlab.com URL
  (`/-/issues/N` or `/-/work_items/N`; `/-/merge_requests/N`) for ns-3's.
  Never a bare `#N` or `!N`, never a short `AntHocNet#N`. Code blocks are left
  as they are; in a mermaid block, which cannot hold `#`, name the item in
  words. CI runs `python3 -I tools/checks/check-refs.py docs/ns3-bugs.md
  docs/ns3-rcapa/` (maintainer rule 2026-11-16).
- Mermaid: no HTML entities (`&lt;`, `&gt;`) inside a block, since GitHub then
  renders nothing; write template arguments as words ("map of Ptr Socket").
- An RCAPA is never deleted. When ns-3 ships the fix, update its status, the
  re-run on the fixed release, and the removal of each workaround.
