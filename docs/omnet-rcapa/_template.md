# OMNET-NNN: {one-line title: what breaks}

<!-- Copy to omnet-rcapa-<short-description>.md. README.md in this directory says
what each section must answer. Delete these comments.
References are fully qualified ("Writing one" in README.md): swarm-routing/<repo>#N
for the org's items, omnetpp/omnetpp#N and inet-framework/inet#N for upstream's;
never a bare number with a hash. tools/checks/check-refs.py checks it. -->

## Summary

| | |
|---|---|
| ID | OMNET-NNN |
| RCAPA ticket | [swarm-routing/sim-tools#N](https://github.com/swarm-routing/sim-tools/issues/N): `[rcapa] OMNET-NNN {short description}` |
| Status | open upstream / upstream not checked / draft ready / reported / worked around / fixed in OMNeT++ X.Y / fixed in INET X.Y |
| Found | YYYY-MM-DD, in swarm-routing/{repo}#N |
| Last checked | YYYY-MM-DD (what was checked: a re-run, a source read, the upstream thread) |
| Project | OMNeT++ or INET (component: …) |
| Releases | run: …; read: …; not affected: … |
| Impact on our repositories | which adapter features, protocols, gates or numbers it touches |
| Upstream | omnetpp/omnetpp#N or inet-framework/inet#N (issue, pull request), or "not yet reported" |

{two or three sentences: the defect and its effect.}

## Problem and detection

{What goes wrong, the symptom we saw, and how it was detected: the run, the
job, the issue.}

## Reproduction

```bash
# exact commands
```

- OMNeT++ and INET releases: … (and the image by tag and digest, once one exists: `ghcr.io/swarm-routing/{image}:{tag}@sha256:{digest}`)
- Seed / `seed-set`: …
- Expected: …
- Actual: …
- Minimal network or program: {link at a commit SHA}

## Root cause: five whys

1. **Why …?** … (evidence: `src/…:NNN`, OMNeT++ X.Y or INET X.Y; or a run, a comment)
2. **Why …?** …
3. **Why …?** …
4. **Why …?** …
5. **Why …?** …

## Diagrams

### Failing call chain

```mermaid
sequenceDiagram
    participant A
    participant B
    A->>B: call
```

### Classes and modules involved

```mermaid
classDiagram
    class A
    class B
    A --> B
```

## Source excerpts

`src/{path}/{File}.cc:NNN–MMM`, OMNeT++ X.Y or INET X.Y (a short quote: OMNeT++ is under the Academic Public License, INET under the LGPL):

```cpp
// a short quote
```

## Corrective actions (ours)

| Action | Where | Status |
|--------|-------|--------|
| … | swarm-routing/{repo}#N | done / open |

<!-- A diff to OMNeT++'s or INET's own source goes in omnetpp/patches/OMNET-NNN/
     (the patch and its upstream licence, its self-detecting apply.sh, the
     reproducer, test.sh: omnetpp/patches/README.md); run-time code avoiding
     the bug stays in swarm-routing/swarm-adapter-omnet, naming this ID. Name
     the directory here and in the register's "Workaround" column. -->

## Preventive actions

| Action | Where | Status |
|--------|-------|--------|
| … | … | done / open (issue) |

## Upstream report

Status: … No upstream route is decided for OMNeT++ or INET yet: the
maintainer decides how a report is filed.

> **Title:** …
>
> …

## Timeline

| Date | Event |
|------|-------|
| YYYY-MM-DD | … |

## Links

- …
