# RCAPAs: one root-cause record per upstream OMNeT++ or INET bug

An **RCAPA** (root cause analysis with corrective and preventive actions) is
the full record of one defect in upstream OMNeT++ or INET that the org found.
The register, [`../omnet-bugs.md`](../omnet-bugs.md), is the index: one row
per bug, with its status and a link to its RCAPA here. This directory holds
the detail, in the shape of the ns-3 records ([`../ns3-rcapa/`](../ns3-rcapa/README.md);
maintainer decision 2026-12-08, recorded on swarm-routing/.github#1197).

This register is for upstream OMNeT++ and INET bugs (`OMNET-NNN`). An ns-3
bug is an `NS3-NNN` in [`../ns3-bugs.md`](../ns3-bugs.md), a defect in how we
carry a report upstream a `PROC-NNN` there, and a regression in a published
release of sim-tools' **own** code an `NST-NNN` in
[`../rcapa/README.md`](../rcapa/README.md).

| RCAPA | Register row | RCAPA ticket |
|-------|--------------|--------------|

None yet.

## What an RCAPA answers

1. **What happened, and where did we see it?** The symptom, the run or job
   that showed it, the issue that recorded it.
2. **How do I see it myself?** Exact commands, the OMNeT++ and INET releases
   (and the image by tag and digest, once one exists), seeds and the run's
   `seed-set`, expected against actual, and the minimal network or program
   linked at a commit.
3. **Why did it happen?** Five whys. Each answer cites its evidence: an
   OMNeT++ or INET source line at a named release (`src/…/File.cc:NNN`,
   OMNeT++ 6.1 or INET 4.5), or our own evidence (a run, a comment, a
   measured count). An answer without a source is a hypothesis and says so.
4. **What does it look like?** Mermaid diagrams: the failing call chain as a
   sequence diagram, the classes and modules involved as a class diagram,
   and, where it helps, the infrastructure (images, CI legs, processes).
5. **What did we do about it?** Corrective actions (the workarounds in our
   repositories, each with its PR; a patch in
   [`../../omnetpp/patches/`](../../omnetpp/patches/README.md)) and
   preventive actions (tests, canaries, checks that catch a recurrence). An
   action not done yet is an open issue, linked.
6. **What goes upstream?** The report and its status. No upstream route is
   decided for OMNeT++ or INET yet: a session drafts the report on the ticket
   and never posts upstream; the maintainer decides how it is filed.
7. **When?** A dated timeline and every link.

## Adding a bug: the ticket first

Every OMNeT++ or INET bug, and every investigation of one, has its own
**RCAPA ticket**, opened before the investigation. The ticket stays open
until the fix is in a release the adapter runs: filing upstream is a step,
not the end. The full procedure is in the register's
["Adding a bug"](../omnet-bugs.md#adding-a-bug); in short:

1. **Open the RCAPA ticket first**: an issue in swarm-routing/sim-tools
   titled `[rcapa] OMNET-NNN <short description>`, labelled `rcapa`
   (`rcapa.py open` does not take the `OMNET-` prefix yet: the register's
   "Adding a bug" step 1 gives the command until it does).
   Its acceptance criteria: this document written, the five whys cited, the
   reproducer verified on the release the adapter pins and on the current
   upstream source, corrective and preventive actions linked, the upstream
   report filed or the decision not to file recorded.
2. Copy [`_template.md`](_template.md) to `omnet-rcapa-<short-description>.md`
   (lowercase, hyphens: what breaks, not where it was found). Its summary
   links the ticket.
3. Add its row to the register and to the table above, in the same pull
   request. **Log every investigation step on the ticket as it happens**,
   with `rcapa.py log` (`rcapa.py steps` prints a ticket's logged steps).
   Each row of the document's Timeline links the ticket comment that
   recorded it
   (`https://github.com/swarm-routing/sim-tools/issues/N#issuecomment-ID`).

## The ticket-first check

`tools/checks/check-rcapa-tickets.py` (swarm-routing/.github#952; `make check`
runs it when a `GITHUB_TOKEN` or `GH_TOKEN` is set, CI's `rcapa-tickets.yml`
on every pull request) treats an `OMNET-NNN` as it treats an `NS3-NNN`: for
each one whose RCAPA document here, row in `../omnet-bugs.md` or
`omnetpp/patches/<ID>/` the change adds or changes, it fails when no issue
titled `[rcapa] <ID> ...` exists, when the issue lacks `rcapa`, when the
change **adds** the document or the patch directory and the issue was created
after the change's first commit, or when a Timeline row of an added document
does not link a comment of that ticket. It requires `rcapa` only: the org's
labels (swarm-routing/.github `labels.json`) have no OMNeT++ counterpart of
`ns3-upstream`.

## Writing one

- Quote OMNeT++ or INET source briefly, with file, line and release, from the
  release's tag on GitHub. OMNeT++ is under the Academic Public License and
  INET under the LGPL: keep a quote short enough to be a citation, and never
  copy a file whole into these docs (GPL-2.0-only).
- Say which releases were **run** and which were only **read**.
- Every issue and PR reference is fully qualified, as the register's
  "Adding a bug" step 6 says: `swarm-routing/<repo>#N` for the org's items,
  `omnetpp/omnetpp#N` and `inet-framework/inet#N` for upstream's. Never a
  bare `#N`. Code blocks are left as they are; in a mermaid block, which
  cannot hold `#`, name the item in words. CI runs
  `python3 -I tools/checks/check-refs.py docs/omnet-bugs.md docs/omnet-rcapa/`.
- Mermaid: no HTML entities (`&lt;`, `&gt;`) inside a block, since GitHub then
  renders nothing; write template arguments as words.
- An RCAPA is never deleted. When OMNeT++ or INET ships the fix, update its
  status, the re-run on the fixed release, and the removal of each workaround.
