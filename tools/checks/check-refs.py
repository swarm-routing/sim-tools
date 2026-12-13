#!/usr/bin/env python3
# Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
# SPDX-License-Identifier: MIT OR GPL-2.0-only
"""Every issue, PR and MR reference in a markdown file is fully qualified.

The bug registers (ns-3: `docs/ns3-bugs.md`, `docs/ns3-rcapa/`; OMNeT++ and
INET: `docs/omnet-bugs.md`, `docs/omnet-rcapa/`) and their RCAPAs feed
upstream reports: on GitLab a bare `#N` is an ns-3 issue and `!N` an ns-3
merge request, and on GitHub a bare `#N` is an item of the repository the
text is in. So a reference is written (maintainer rule 2026-11-16,
ns3-tools#247):

- an org item as `swarm-routing/<repo>#N` (this repository's own included),
  bare or as a link's text;
- an ns-3 item as a link whose text is `nsnam/ns-3-dev#N` (issue) or
  `nsnam/ns-3-dev!N` (merge request) and whose target is the full
  gitlab.com URL (`/-/issues/N` or `/-/work_items/N`; `/-/merge_requests/N`);
- an OMNeT++ or INET item (their trackers are on GitHub) as
  `omnetpp/omnetpp#N` or `inet-framework/inet#N`, bare or as a link's text;
- an RCAPA ID as `NS3-NNN` (ns-3), `OMNET-NNN` (OMNeT++ and INET: one
  sequence), `PROC-NNN` (a process defect) or `NST-NNN` (a regression of this
  repository), upper case, a hyphen, three digits or more (#487): `omnet-1`,
  `OMNETPP-001`, `INET-002`, `ns3_005` are refused with the canonical spelling.
  An `NS3`, `OMNET` or `PROC` ID must have its row in one of the registers
  among the files checked (`| ID | ...` in a `*-bugs.md`: `docs/ns3-bugs.md`,
  `docs/omnet-bugs.md`; with none among them IDs are not looked up, and an
  ID inside a path is not a reference), and a link whose text is an ID and whose target is a
  local markdown file must point at that ID's register row or RCAPA (a file
  holding the row, or headed `# ID`).

Fenced code blocks (mermaid included) are skipped; inline code is checked,
since it is read. Link targets and URLs are not references. A link whose text
is a qualified reference must point at that same item when its target is a
GitHub or GitLab item URL.

    check-refs.py FILE_OR_DIR...   # a directory: its *.md files
    check-refs.py --self-test

Prints file:line:col and a hint per finding; exits 1 if there is any.
"""

from __future__ import annotations

import contextlib
import io
import re
import sys
import tempfile
from pathlib import Path

ORG = "swarm-routing"
NS3 = "nsnam/ns-3-dev"
# upstream simulators whose trackers are on GitHub: OMNeT++ and INET
UPSTREAM_GH = ("omnetpp/omnetpp", "inet-framework/inet")
ALLOWED = f"{ORG}/<repo>#N, {', '.join(f'{r}#N' for r in UPSTREAM_GH)} and {NS3}#N|!N"

FENCE = re.compile(r"^\s{0,3}(```|~~~)")
# [text](target): text without nested brackets, target up to the closing paren.
LINK = re.compile(r"\[([^\[\]]*)\]\(([^()\s]*(?:\([^()\s]*\)[^()\s]*)*)(?:\s+\"[^\"]*\")?\)")
URL = re.compile(r"<?https?://[^\s<>)\]]+>?")
# Anything that looks like a reference: optional owner/repo or repo, then # or !, then digits.
REF = re.compile(r"(?<![\w&#!.-])((?:[\w.-]+/)?[\w.-]+)?([#!])(\d+)\b")
GH_URL = re.compile(
    r"^https://github\.com/([\w.-]+/[\w.-]+)/(?:issues|pull|discussions)/(\d+)(?:[#?].*)?$"
)
GL_URL = re.compile(
    r"^https://gitlab\.com/nsnam/ns-3-dev/-/(issues|work_items|merge_requests)/(\d+)(?:[#?/].*)?$"
)
# RCAPA IDs (#487): the canonical form, and anything that looks like one. A
# near miss inside a path, a word or a version (`/ns3-005-x.patch`,
# `omnetpp-6.0`) is not read as an ID.
RCAPA_ID = re.compile(r"(?<![\w-])(NS3|OMNET|PROC|NST)-(\d{3,})(?![\w-])")
NEAR_ID = re.compile(
    # a period ends a sentence unless a word goes on after it (6.0, .patch)
    r"(?<![\w/.-])(ns-?3|omnet(?:pp)?|inet|proc|nst)[-_](\d+)(?![\w/-]|\.\w)",
    re.IGNORECASE,
)
CANONICAL_PREFIX = {
    "ns3": "NS3",
    "ns-3": "NS3",
    "omnet": "OMNET",
    "omnetpp": "OMNET",
    "inet": "OMNET",
    "proc": "PROC",
    "nst": "NST",
}
REGISTERED = ("NS3", "OMNET", "PROC")  # the prefixes a register row holds
ROW_ID = re.compile(r"^\|\s*((?:NS3|OMNET|PROC)-\d{3,})\s*\|")
HEADING_ID = re.compile(r"^#\s+((?:NS3|OMNET|PROC|NST)-\d{3,})\b")
# A link from an ID may reach any register's row, NST's (docs/rcapa/) included.
TARGET_ROW_ID = re.compile(r"^\|\s*((?:NS3|OMNET|PROC|NST)-\d{3,})\s*\|")
REGISTER_FILE = re.compile(r"-bugs\.md$")  # docs/ns3-bugs.md, docs/omnet-bugs.md
QUALIFIED_TEXT = re.compile(
    r"^(swarm-routing/[\w.-]+#\d+|nsnam/ns-3-dev[#!]\d+|omnetpp/omnetpp#\d+|inet-framework/inet#\d+)$"
)


def blank(s: str, a: int, b: int) -> str:
    return s[:a] + " " * (b - a) + s[b:]


def strip_targets(line: str) -> str:
    """The line with its link targets and URLs blanked: what is read."""
    for m in LINK.finditer(line):
        line = blank(line, m.start(2), m.end(2))
    for m in URL.finditer(line):
        line = blank(line, m.start(), m.end())
    return line


def check_ids(line: str) -> list[tuple[int, str]]:
    """Findings for RCAPA IDs not in their canonical spelling (#487)."""
    out: list[tuple[int, str]] = []
    for m in NEAR_ID.finditer(strip_targets(line)):
        prefix, num = m.group(1), m.group(2)
        if RCAPA_ID.fullmatch(m.group(0)):
            continue
        want = f"{CANONICAL_PREFIX[prefix.lower()]}-{int(num):03d}"
        out.append((m.start() + 1, f"{m.group(0)}: an RCAPA ID is written {want}"))
    return out


def registered_ids(text: str) -> set[str]:
    """The IDs a register's rows hold (outside code fences)."""
    return {m.group(1) for _, line in prose_lines(text) if (m := ROW_ID.match(line))}


def id_target_ok(target: Path, ident: str) -> bool:
    """A local file holding the ID's register row, or headed `# ID`."""
    try:
        lines = [line for _, line in prose_lines(target.read_text(encoding="utf-8"))]
    except OSError:
        return False
    for line in lines:
        m = TARGET_ROW_ID.match(line) or HEADING_ID.match(line)
        if m and m.group(1) == ident:
            return True
    return False


def check_line(line: str) -> list[tuple[int, str]]:
    """Findings (column, message) for one line outside code fences."""
    out: list[tuple[int, str]] = []
    scan = line
    ns3_ok: set[int] = set()  # columns of nsnam/ns-3-dev refs that are proper links
    for m in LINK.finditer(line):
        text, target = m.group(1).strip().strip("`"), m.group(2)
        # the target is never a reference
        scan = blank(scan, m.start(2), m.end(2))
        if not QUALIFIED_TEXT.match(text):
            continue
        sep = "!" if "!" in text else "#"
        repo, num = text.split(sep)
        gh, gl = GH_URL.match(target), GL_URL.match(target)
        if repo == NS3:
            want = "merge_requests" if sep == "!" else ("issues", "work_items")
            if (
                not gl
                or gl.group(2) != num
                or (gl.group(1) not in want if sep == "#" else gl.group(1) != want)
            ):
                out.append(
                    (
                        m.start() + 1,
                        f"link text {text} must point at https://gitlab.com/{NS3}/-/{'merge_requests' if sep == '!' else 'issues'}/{num}",
                    )
                )
            ns3_ok.add(m.start(1) + m.group(1).index(text))
        elif gh and (gh.group(1).lower() != repo.lower() or gh.group(2) != num):
            out.append((m.start() + 1, f"link text {text} points at {gh.group(1)}#{gh.group(2)}"))
    for m in URL.finditer(scan):
        scan = blank(scan, m.start(), m.end())
    for m in REF.finditer(scan):
        prefix, sep, num = m.group(1) or "", m.group(2), m.group(3)
        col = m.start() + 1
        whole = m.group(0)
        if prefix == NS3:
            if m.start() not in ns3_ok:
                kind = "merge_requests" if sep == "!" else "issues"
                out.append(
                    (
                        col,
                        f"{whole}: an ns-3 reference is a link, [{whole}](https://gitlab.com/{NS3}/-/{kind}/{num})",
                    )
                )
            continue
        if sep == "#" and (
            (prefix.startswith(f"{ORG}/") and prefix.count("/") == 1) or prefix in UPSTREAM_GH
        ):
            continue
        if not prefix:
            hint = (
                f"bare {whole}: write swarm-routing/<repo>{whole}, or [{NS3}{whole}](https://gitlab.com/{NS3}/-/"
                f"{'merge_requests' if sep == '!' else 'issues'}/{num}) for ns-3"
            )
        elif sep == "!":
            hint = f"{whole}: only ns-3 merge requests use '!', as [{NS3}!{num}](https://gitlab.com/{NS3}/-/merge_requests/{num})"
        elif prefix in ("ns-3-dev", "nsnam", "ns-3", "ns3"):
            hint = f"{whole}: write [{NS3}#{num}](https://gitlab.com/{NS3}/-/issues/{num})"
        elif prefix in ("omnetpp", "inet"):
            full = next(r for r in UPSTREAM_GH if r.endswith(f"/{prefix}"))
            hint = f"{whole}: write {full}#{num} (or swarm-routing/{prefix}#{num} for an org repo)"
        elif "/" in prefix:
            hint = f"{whole}: only {ALLOWED} are allowed"
        else:
            hint = f"{whole}: write {ORG}/{prefix}#{num}"
        out.append((col, hint))
    return out


def prose_lines(text: str) -> list[tuple[int, str]]:
    """(line number, line) of every line outside code fences."""
    out: list[tuple[int, str]] = []
    fence: str | None = None
    for n, line in enumerate(text.splitlines(), 1):
        f = FENCE.match(line)
        if f:
            if fence is None:
                fence = f.group(1)
                continue
            if f.group(1) == fence:
                fence = None
                continue
        if fence is not None:
            continue
        # an HTML comment line (the template's notes) is read too: no skip
        out.append((n, line))
    return out


def check_text(
    text: str, known: set[str] | None = None, base: Path | None = None
) -> list[tuple[int, int, str]]:
    """Findings (line, column, message). With `known` (the registered IDs), an
    NS3/OMNET/PROC ID outside it is a finding; with `base` (the file's
    directory), a link from an ID to a local markdown file must reach its row
    or RCAPA."""
    found: list[tuple[int, int, str]] = []
    for n, line in prose_lines(text):
        found.extend((n, c, msg) for c, msg in check_line(line))
        found.extend((n, c, msg) for c, msg in check_ids(line))
        if known is not None:
            read = strip_targets(line)
            for m in RCAPA_ID.finditer(read):
                if read[m.start() - 1 : m.start()] == "/" or read[m.end() : m.end() + 1] == "/":
                    continue  # a path (ns3/patches/NS3-001/), not a reference
                if m.group(1) in REGISTERED and m.group(0) not in known:
                    found.append((n, m.start() + 1, f"{m.group(0)} has no row in a register"))
        if base is not None:
            for m in LINK.finditer(line):
                text_, target = m.group(1).strip().strip("`"), m.group(2)
                if not RCAPA_ID.fullmatch(text_) or "://" in target:
                    continue
                path = target.split("#", 1)[0]
                if not path.endswith(".md"):
                    continue
                if not id_target_ok(base / path, text_):
                    found.append(
                        (
                            n,
                            m.start() + 1,
                            f"link text {text_} points at {target}, not its row or RCAPA",
                        )
                    )
    return found


def files_of(args: list[str]) -> list[Path]:
    out: list[Path] = []
    for a in args:
        p = Path(a)
        out.extend(sorted(p.glob("*.md")) if p.is_dir() else [p])
    return out


def main(argv: list[str]) -> int:
    if argv == ["--self-test"]:
        return self_test()
    if not argv:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    bad = 0
    files = files_of(argv)
    texts = {path: path.read_text(encoding="utf-8") for path in files}
    # The registers (docs/ns3-bugs.md, docs/omnet-bugs.md) hold the rows; an
    # RCAPA's own tables register nothing. With no register among the files
    # the IDs cannot be looked up, so are not (None); an empty register is.
    registers = [text for path, text in texts.items() if REGISTER_FILE.search(path.name)]
    known = set().union(*map(registered_ids, registers)) if registers else None
    for path, text in texts.items():
        for n, c, msg in check_text(text, known, path.parent):
            print(f"{path}:{n}:{c}: {msg}")
            bad += 1
    print(f"check-refs: {len(files)} file(s), {bad} unqualified reference(s)", file=sys.stderr)
    return 1 if bad else 0


GOOD = """\
See swarm-routing/AntHocNet#843 and [swarm-routing/ns3-tools#240](https://github.com/swarm-routing/ns3-tools/issues/240).
Upstream: [nsnam/ns-3-dev#1364](https://gitlab.com/nsnam/ns-3-dev/-/issues/1364),
[nsnam/ns-3-dev#1290](https://gitlab.com/nsnam/ns-3-dev/-/work_items/1290) and
[nsnam/ns-3-dev!2985](https://gitlab.com/nsnam/ns-3-dev/-/merge_requests/2985).
A link with an anchor [the register](../ns3-bugs.md#adding-a-bug), a URL
https://example.org/page#123, an entity &#123; and an image ![x](y.png).
`swarm-routing/sim-containers#35` in inline code; ##RUN## markers; a heading below.
OMNeT++ omnetpp/omnetpp#1234 and [inet-framework/inet#567](https://github.com/inet-framework/inet/issues/567).
## 1. Heading
```mermaid
A->>B: see #843 and !12
```
"""

BAD = {
    "bare #843 here": "bare #843",
    "MR !2985 merged": "bare !2985",
    "in AntHocNet#434": "write swarm-routing/AntHocNet#434",
    "`sim-containers#35` in code": "write swarm-routing/sim-containers#35",
    "[#240](https://github.com/swarm-routing/ns3-tools/issues/240)": "bare #240",
    "nsnam/ns-3-dev#1364 bare": "is a link",
    "ns-3-dev#503": "write [nsnam/ns-3-dev#503]",
    "[nsnam/ns-3-dev!3011](https://gitlab.com/nsnam/ns-3-dev/-/issues/3011)": "must point at",
    "[swarm-routing/ns3-tools#2](https://github.com/swarm-routing/ns3-tools/issues/3)": "points at",
    "other/repo#4": "only swarm-routing",
    "deep/path/repo#6": "only swarm-routing",
    "swarm-routing/ns3-tools!5": "only ns-3 merge requests",
    "omnetpp#12": "write omnetpp/omnetpp#12",
    "inet#9": "write inet-framework/inet#9",
    "omnetpp/omnetpp!12": "only ns-3 merge requests",
    "[inet-framework/inet#5](https://github.com/inet-framework/inet/issues/6)": "points at",
    "inet/other#3": "inet-framework/inet#N",
    "see omnet-1 here": "omnet-1: an RCAPA ID is written OMNET-001",
    "OMNETPP-002 again": "written OMNET-002",
    "INET-003 bug": "written OMNET-003",
    "`ns3_005` in code": "written NS3-005",
    "Ns3-12 here": "written NS3-012",
    "See omnet-1.": "written OMNET-001",
    "proc-001": "written PROC-001",
    "OMNET-01 short": "written OMNET-001",
}
# RCAPA IDs that are fine on their own (no register lookup): canonical, or
# not an ID at all (a path, a version, a word).
GOOD_IDS = """\
NS3-001, OMNET-001, PROC-001, NST-002 and OMNET-1234; omnetpp-6.0.3 and INET-4.5.
[the patch](../../ns3/patches/NS3-005/ns3-005-aodv.patch) and `ns3/patches/ns3-005-x/`.
inet6 and ns-3.49, BENCH_NS3_005, ns3-tools#247 is not an ID either (it is a ref).
A path segment ns3_005/ and omnet-7/apply.sh are paths, not IDs.
"""


def self_test() -> int:
    fails = 0
    got = check_text(GOOD)
    if got:
        print(f"FAIL: clean fixture flagged: {got}")
        fails += 1
    for text, want in BAD.items():
        got = check_text(text + "\n")
        if len(got) != 1 or want not in got[0][2]:
            print(f"FAIL: {text!r}: want one finding containing {want!r}, got {got}")
            fails += 1
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / "a.md").write_text(GOOD, encoding="utf-8")
        (Path(d) / "b.md").write_text("line\nsee #7\n", encoding="utf-8")
        (Path(d) / "c.txt").write_text("#9\n", encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            codes = (main([str(Path(d) / "a.md")]), main([d]))
        if codes != (0, 1):
            print("FAIL: exit codes on files and a directory")
            fails += 1
        if len(check_text("swarm-routing/ns3-tools#211/#212\n")) != 1:
            print("FAIL: a ref after a slash")
            fails += 1
        if [(n, c) for n, c, _ in check_text((Path(d) / "b.md").read_text())] != [(2, 5)]:
            print("FAIL: line:col of a finding")
            fails += 1
        fails += self_test_ids(Path(d))
    print("check-refs self-test:", "FAIL" if fails else "ok")
    return 1 if fails else 0


def self_test_ids(d: Path) -> int:
    """#487: the RCAPA IDs, alone and against the registers among the files."""
    fails = 0
    got = [f for f in check_text(GOOD_IDS) if "RCAPA ID" in f[2]]
    if got:
        print(f"FAIL: well-formed or non-IDs flagged: {got}")
        fails += 1
    reg = d / "reg"
    (reg / "omnet-rcapa").mkdir(parents=True)
    (reg / "omnet-bugs.md").write_text(
        "| ID | Bug |\n|----|-----|\n| OMNET-001 | INET drops a frame |\n"
        "```\n| OMNET-009 | in a fence: no row |\n```\n",
        encoding="utf-8",
    )
    (reg / "omnet-rcapa" / "omnet-rcapa-frame.md").write_text(
        "# OMNET-001: INET drops a frame\n\nSee [OMNET-001](../omnet-bugs.md) and\n"
        "[OMNET-001](omnet-rcapa-frame.md#timeline).\n",
        encoding="utf-8",
    )
    (reg / "ok.md").write_text(
        "OMNET-001 and NST-004 (no register row needed); [NST-004](nst.md) reaches its row\n",
        encoding="utf-8",
    )
    (reg / "nst.md").write_text(
        "| ID | Regression |\n|----|----|\n| NST-004 | x |\n", encoding="utf-8"
    )
    (reg / "bad.md").write_text(
        "OMNET-002 has no row; OMNET-009 neither.\n"
        "[OMNET-001](omnet-rcapa/missing.md), [OMNET-001](ok.md)\n",
        encoding="utf-8",
    )
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        good = main([str(reg / "omnet-bugs.md"), str(reg / "omnet-rcapa"), str(reg / "ok.md")])
        bad = main([str(reg / "omnet-bugs.md"), str(reg / "bad.md")])
        alone = main([str(reg / "bad.md")])  # no register: IDs not looked up, links still
    lines = out.getvalue().splitlines()
    if good != 0 or bad != 1 or alone != 1:
        print(f"FAIL: register exit codes {good, bad, alone}: {lines}")
        fails += 1
    want = [
        "bad.md:1:1: OMNET-002 has no row in a register",
        "bad.md:1:23: OMNET-009 has no row in a register",
        "bad.md:2:1: link text OMNET-001 points at omnet-rcapa/missing.md",
        "bad.md:2:38: link text OMNET-001 points at ok.md",
    ]
    for w in want:
        if not any(w in line for line in lines[: len(want)]):
            print(f"FAIL: want {w!r} in {lines}")
            fails += 1
    if len(lines) != len(want) + 2:  # the run alone: the two links only
        print(f"FAIL: findings {lines}")
        fails += 1

    # Only a register registers (an RCAPA's own table does not); an empty
    # register is still a register; an ID in a path is not a reference.
    two = d / "two"
    two.mkdir()
    (two / "omnet-bugs.md").write_text("| ID | Bug |\n|----|-----|\n", encoding="utf-8")
    (two / "rcapa.md").write_text(
        "# OMNET-001: no row yet\n\n| OMNET-999 | comparison |\n"
        "`omnetpp/patches/OMNET-007/apply.sh` and omnetpp/patches/OMNET-007/\n",
        encoding="utf-8",
    )
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        code = main([str(two / "omnet-bugs.md"), str(two / "rcapa.md")])
    got = sorted(line.split("rcapa.md:", 1)[-1] for line in out.getvalue().splitlines())
    if code != 1 or got != [
        "1:3: OMNET-001 has no row in a register",
        "3:3: OMNET-999 has no row in a register",
    ]:
        print(f"FAIL: an empty register, an RCAPA's table, a path ({code}, {got})")
        fails += 1
    return fails


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
