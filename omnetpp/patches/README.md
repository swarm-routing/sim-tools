# omnetpp/patches/: patches to upstream OMNeT++ and INET

Diffs to **OMNeT++'s or INET's own source**, one directory per bug of the
register ([`docs/omnet-bugs.md`](../../docs/omnet-bugs.md)), each applied to a
source tree only when that tree has the bug, decided from the source. It is
the OMNeT++ half of the *patch* kind of ADR-0002 decision 3
([`docs/adr/0002-sim-tools-layout-and-packages.md`](../../docs/adr/0002-sim-tools-layout-and-packages.md)),
in the shape of [`ns3/patches/`](../../ns3/patches/README.md) (maintainer
decision 2026-12-08, recorded on swarm-routing/.github#1197). A
*workaround*, our own code that avoids a bug at run time, lives with the code
that needs it instead (in swarm-routing/swarm-adapter-omnet, naming the ID).

| Patch | Project | Bug | Fix | Licence of the `.patch` |
|-------|---------|-----|-----|-------------------------|

None yet: no OMNeT++ or INET bug is known, and there is no OMNeT++ CI image
yet (swarm-routing/sim-containers#268).

## Use

```bash
omnetpp/patches/apply.sh [--dry-run] [--expect RELEASE] <source dir> [OMNET-NNN ...]
```

Run it on an OMNeT++ or INET source tree before configuring and building it.
It runs each `OMNET-NNN/apply.sh` (every one, or the IDs named) in ID order
and prints each one's line, `OMNET-NNN: <outcome>: <why>`. With no patch it
says so and exits 0. A patch whose project is not the tree's (an INET patch
on an OMNeT++ tree) prints `not-affected`.

| Outcome | Meaning | Exit |
|---------|---------|------|
| `not-affected` | the tree does not have the code the bug is in (another project, it predates the bug, or lacks the component) | 0 |
| `applied` | the tree has the bug and the patch applied (with `--dry-run`: would apply; nothing changed) | 0 |
| `already-fixed` | the patch applies in reverse (it, or the same upstream fix, is in), or the bug's code is gone | 0 |
| `refused` | the tree has the bug's code but the patch fits neither way: the patch needs a refresh, or upstream changed the code; the build must stop | 1 |

The runner exits 1 when any patch is refused (it still runs the others), 2
on a usage error. `--expect RELEASE` also compares each outcome with the row
for that release in the patch's README "Outcomes" table (`| omnetpp-6.1 |
applied | … |` or `| inet-4.5 | … |`) and exits 1 on a difference; a release
with no row is reported, not compared. The release is named on the command
line, not read from the tree, because OMNeT++ and INET record their version
differently. The four outcomes are `ns3/patches/`'s.

## The convention: one `OMNET-NNN/` per bug

A directory is named by its register ID and holds:

| File | What |
|------|------|
| `README.md` | the bug (link to its RCAPA and register row), the project (OMNeT++ or INET) and the fix (upstream pull request or commit and its base, or "ours"), the decision table of `apply.sh`, an **Outcomes** table (`\| omnetpp-6.1 \| applied \| how it was checked \|`, one row per release checked: `--expect` reads it), how to run `test.sh`, and the patch's provenance and **licence** (below) |
| `<id>-<what>.patch` | the diff, `git apply`-able from the source tree's root |
| `apply.sh` | `apply.sh [--dry-run] <source dir>`: decides from the **source**, never from the version (a release with the fix is not known in advance, and a patched tree has the same version as a stock one), and prints exactly one line `OMNET-NNN: <outcome>: <why>` on stdout; exit 0, 1 on `refused`, 2 on a usage error. It runs `git apply --check` forward and `--reverse` on the tree alone (`--git-dir` pointing nowhere) and, before them, a detect rule: the grep that tells whether the tree is the patch's project and has the bug's code at all |
| the reproducer | the minimal network or program on the stock release that shows the bug, when the RCAPA has one |
| `test.sh` | the proof, run by CI once an OMNeT++ image exists (swarm-routing/sim-containers#268): `apply.sh`'s outcomes on copies of the touched files (stock, patched, predating, drifted), the reproducer failing on the stock tree and passing once patched, and `already-fixed` when run again |

### Licence

Not all of it is GPL-2.0-only, unlike `ns3/patches/` (`LICENSING.md`):

- the files we write (`README.md`, `apply.sh`, `test.sh`, the reproducers,
  this runner) are **GPL-2.0-only** and carry the org header;
- a `.patch` is a diff of upstream files and keeps **their** licence:
  OMNeT++'s source is under the Academic Public License, INET's under the
  LGPL (the version its files state). Each patch's README names the licence
  of the files it touches, from their headers at the patch's base, before
  the patch lands. A `.patch` carries no org header.

A build of OMNeT++ or INET with these patches is never distributed as a
binary or an image (swarm-routing/swarm-adapter-omnet#38): the patches ship
as source only.

### Adding a patch

1. The bug has its RCAPA ticket, RCAPA and register row first
   ([`docs/omnet-bugs.md`](../../docs/omnet-bugs.md) "Adding a bug").
2. Add `OMNET-NNN/` as above (copying the closest `ns3/patches/NS3-NNN/` for
   the scripts' shape); its reproducer must fail on the stock tree and pass
   once patched, and its `test.sh`, which checks both, succeeds when every
   check passes; its README states the `.patch`'s licence.
3. Add a row to the table above, a CI step running its `test.sh` once an
   OMNeT++ image exists, and name the directory in the register's
   "Workaround" column and the RCAPA's corrective actions.

### Retiring a patch

When the release the adapter pins prints `already-fixed` for a patch (the
release carries the fix), record that release in its Outcomes table; once no
supported or pinned release needs it, delete the directory and its CI step in
one PR, and say so in the register.
