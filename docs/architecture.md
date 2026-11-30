<!-- docs/architecture.md stub. Replace every <...>; delete this comment.
     Rules: every class and port in backticks with its file path and a link to
     its class documentation page; every concept from the literature with its
     DOI link on first use; diagrams in Mermaid. The standard:
     https://github.com/swarm-routing/.github/blob/main/docs/documentation-standard.md -->

# Architecture

How sim-tools is built: its layers, the ports between them, and which class
does what. For someone about to read or change the code. Where it sits in
the org: [the org's architecture](https://github.com/swarm-routing/.github/blob/main/docs/architecture.md).

## Layers

```mermaid
flowchart TB
    host["<host: ns-3 module / tool / page>"] --> adapter["<adapter>"]
    adapter -->|ports| core["<core>"]
```

<What each layer owns, and what it must not depend on (golden rule 2).>

## Classes and ports

| Class or port | File | What it does | Concept |
|---|---|---|---|
| [`<ns::Class>`](https://swarm-routing.github.io/<Project>/api/<page>.html) | [`<path/to/file.h>`](../<path/to/file.h>) | <one line> | [<concept>](https://doi.org/<DOI>) §<n> |

## Data flow

```mermaid
sequenceDiagram
    participant A as <component>
    participant B as <component>
    A->>B: <message or call>
```

<One packet, request or run, start to end, naming the classes above.>

## Wire format

<The control headers, their version byte and where the codec lives (golden
rule 3), or "none".>

## Decisions

<The ADRs that shaped this, one line each, linked.>
