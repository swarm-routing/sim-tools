# Upstream OMNeT++ and INET bugs the org found

The index of defects in **upstream OMNeT++** (the simulation kernel, its
libraries and tools) and **INET** (the model framework the org's OMNeT++
adapter runs on), not in our code, that swarm-routing finds while running
protocols through swarm-routing/swarm-adapter-omnet, testing images or
benchmarking. It lives here beside the ns-3 register
([`ns3-bugs.md`](ns3-bugs.md)) because sim-tools serves both simulators, and
an OMNeT++ or INET patch lives here too, in
[`omnetpp/patches/`](../omnetpp/patches/README.md) (maintainer decision
2026-12-08, recorded on swarm-routing/.github#1197; swarm-routing/sim-tools#487).

This page is the index only. Each bug has an **RCAPA** (root cause analysis
with corrective and preventive actions) in [`omnet-rcapa/`](omnet-rcapa/README.md)
and an **RCAPA ticket**, an issue titled `[rcapa] OMNET-NNN …` in this
repository. The detail (reproduction, five whys, diagrams, source excerpts,
actions, the upstream text, the timeline) is in the RCAPA, not here.

An ns-3 bug is an `NS3-NNN` in [`ns3-bugs.md`](ns3-bugs.md); a regression in
a published release of sim-tools' own code is an `NST-NNN`, in
[`rcapa/README.md`](rcapa/README.md); a defect in how we carry a report
upstream is a `PROC-NNN`, in [`ns3-bugs.md`](ns3-bugs.md) "Process RCAPAs".

No upstream route is decided for OMNeT++ or INET yet (the ns-3 bridge,
swarm-routing/ns3-upstream-report, carries ns-3 reports only). A session
drafts the report on the ticket and never posts upstream; the maintainer
decides how it is filed and records the link. OMNeT++'s tracker is
<https://github.com/omnetpp/omnetpp/issues>, INET's
<https://github.com/inet-framework/inet/issues>.

## Index

Status: **open upstream** (no fix upstream), **upstream not checked** (the
current upstream source neither run nor read yet), **draft ready** (a report
is written, not filed), **reported** (an upstream issue exists), **worked
around** (our repositories avoid it), **fixed in OMNeT++ X.Y** or **fixed in
INET X.Y** (the first release with the fix). A bug usually has several.

None recorded yet: no OMNeT++ or INET bug is known, and there is no OMNeT++
CI image yet (swarm-routing/sim-containers#268).

| ID | Title | Releases | Project and component | Status | Workaround in our repositories | Upstream | Investigation and fixes | RCAPA |
|----|-------|----------|-----------------------|--------|--------------------------------|----------|-------------------------|-------|

## Important links

- RCAPA guide and template: [`omnet-rcapa/README.md`](omnet-rcapa/README.md),
  [`omnet-rcapa/_template.md`](omnet-rcapa/_template.md)
- Patches: [`omnetpp/patches/README.md`](../omnetpp/patches/README.md)
- RCAPA tickets: [issues titled `[rcapa] OMNET`](https://github.com/swarm-routing/sim-tools/issues?q=is%3Aissue+%5Brcapa%5D+OMNET+in%3Atitle)
- The OMNeT++ adapter, its supported OMNeT++ and INET releases and its
  workaround rule: [swarm-routing/swarm-adapter-omnet](https://github.com/swarm-routing/swarm-adapter-omnet)
  (`docs/install.md`)
- OMNeT++'s issue tracker: https://github.com/omnetpp/omnetpp/issues
- INET's issue tracker: https://github.com/inet-framework/inet/issues

## Adding a bug

Anyone who finds or suspects a defect in upstream OMNeT++ or INET (a session
or a contributor) follows these steps.

1. **Open the RCAPA ticket first**, before any investigation: an issue in
   this repository titled `[rcapa] OMNET-NNN <short description>`, with the
   next free number (numbers are never reused, and OMNeT++ and INET share
   one sequence). swarm-routing/.github `tools/rcapa/rcapa.py open` does not
   know the `OMNET-` prefix yet (it takes `NS3-NNN` and each repository's
   regression prefix, `NST` here), so until it does, open the ticket through
   the REST API, with the next free number written out:

   ```bash
   gh api repos/swarm-routing/sim-tools/issues -f title='[rcapa] OMNET-001 <short description>' \
       -f 'labels[]=rcapa' -f 'labels[]=verification' -F body=@ticket.md
   ```

   `rcapa.py log` and `rcapa.py steps` already work on an `OMNET-NNN` ticket.
   Label `rcapa` (the org has no OMNeT++ counterpart of `ns3-upstream`, so
   `rcapa` is the one the ticket-first check requires), plus `verification`,
   a priority and a model suggestion.
   Body: Context, Scope, Acceptance criteria (the RCAPA document written, the
   five whys cited, the reproducer verified on the release the adapter pins
   and on the current upstream source, corrective and preventive actions
   linked, the upstream report filed by the maintainer or the decision
   recorded), links to the investigation issues. Every investigation of an
   OMNeT++ or INET bug runs under its ticket.
2. Write the RCAPA from [`omnet-rcapa/_template.md`](omnet-rcapa/_template.md)
   as `omnet-rcapa/omnet-rcapa-<short-description>.md`; its header links the
   ticket. Log every investigation step on the ticket as it happens
   (`rcapa.py log`); each Timeline row links the comment that recorded it.
3. Add its row to the index above (and to the table in
   [`omnet-rcapa/README.md`](omnet-rcapa/README.md)); the row links the
   ticket and the RCAPA.
4. Every workaround points back at its row: run-time code in
   swarm-routing/swarm-adapter-omnet that avoids the bug names the ID next to
   the code (its golden rule 12), and the adapter's `docs/install.md` "Known
   simulator bugs" lists it. A diff to OMNeT++'s or INET's own source is a
   **patch**, not a workaround in our code: it goes in
   `omnetpp/patches/OMNET-NNN/` (the bug, the fix and its base, the `.patch`
   and its upstream licence, an `apply.sh` that decides from the source and
   prints `not-affected`, `applied`, `already-fixed` or `refused`, the
   reproducer, `test.sh`), as
   [`omnetpp/patches/README.md`](../omnetpp/patches/README.md) says; the
   "Workaround" column above names that directory.
5. Upstream: draft the report on the ticket; the maintainer decides how it is
   filed, then the link goes into the ticket, the RCAPA and this index. The
   ticket stays open until the fix is in a release the adapter runs, and the
   upstream thread is followed on it.
6. Write every issue and PR reference fully qualified: an org item as
   `swarm-routing/<repo>#N` (this repository's own included), an OMNeT++
   item as `omnetpp/omnetpp#N`, an INET item as `inet-framework/inet#N`.
   Never a bare `#N`. Inside a mermaid block, where `#` cannot go, name the
   item in words. `python3 -I tools/checks/check-refs.py docs/omnet-bugs.md
   docs/omnet-rcapa/` checks it, in CI on every pull request.
7. When a fix reaches a release: set the status to **fixed in OMNeT++ X.Y**
   or **fixed in INET X.Y**, re-run the reproducer on that release, and
   remove the workarounds in the same round; a patch directory stays until
   no supported or pinned release needs it
   ([`omnetpp/patches/README.md`](../omnetpp/patches/README.md) "Retiring a
   patch"). A row and its RCAPA are never
   deleted.

Only what a source supports goes in: a claim without a link to its evidence
stays in its issue until it has one.
