#!/usr/bin/env python3
# Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
# SPDX-License-Identifier: MIT OR GPL-2.0-only
"""check-refs.py's self-test as a test script, so the coverage run that
SonarQube Cloud imports (ns3.yml, python-quality) measures tools/checks/,
and RCAPA ID regressions (#487) beside it.
Exits non-zero on any failure, like python/tests/."""

import contextlib
import importlib.util
import io
import sys
import tempfile
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "check-refs.py"
spec = importlib.util.spec_from_file_location("check_refs", SCRIPT)
check_refs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check_refs)

with contextlib.redirect_stderr(io.StringIO()):
    usage_exit = check_refs.main([])
problems = [
    name
    for name, ok in (
        # The CLI without arguments prints its usage and exits 2.
        ("no arguments should exit 2", usage_exit == 2),
        # A ``` line inside a ~~~ fence does not close it: the #1 stays skipped.
        (
            "a different fence marker closed the block",
            not check_refs.check_text("~~~\n```\n#1\n~~~\nok\n"),
        ),
    )
    if not ok
]


def expect(name, got, want):
    if got != want:
        problems.append(f"{name}: expected {want!r}, got {got!r}")


# Only the visible IDs count; masking destinations must preserve diagnostic columns.
expect(
    "RCAPA spelling in visible Markdown",
    check_refs.check_text("[details](proc-1) https://example.org/omnet-2 `nst_9`, ns-3-12."),
    [
        (1, 48, "nst_9: an RCAPA ID is written NST-009"),
        (1, 56, "ns-3-12: an RCAPA ID is written NS3-012"),
    ],
)
expect(
    "only prose references to register IDs require rows",
    check_refs.check_text(
        "~~~markdown\nPROC-099 and omnet-1\n~~~\n"
        "`OMNET-008/apply.sh`, `patches/NS3-007`, "
        "[details](PROC-006), https://example.org/OMNET-005\n"
        "NST-0004, OMNET-1234, and PROC-002.\n",
        known={"OMNET-1234"},
    ),
    [(5, 27, "PROC-002 has no row in a register")],
)

with tempfile.TemporaryDirectory() as directory:
    root = Path(directory)
    (root / "ns3-bugs.md").write_text(
        "| NS3-001 | ns-3 bug |\n| PROC-002 | process bug |\n", encoding="utf-8"
    )
    (root / "omnet-bugs.md").write_text("| OMNET-1234 | INET bug |\n", encoding="utf-8")
    (root / "notes.md").write_text(
        "[NS3-001](ns3-bugs.md#known-bugs) and PROC-002\n"
        "[`OMNET-1234`](omnet-bugs.md) and [NST-004](regression.md#timeline)\n",
        encoding="utf-8",
    )
    (root / "regression.md").write_text("# NST-004: regression\n", encoding="utf-8")
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = check_refs.main([str(root)])
    expect("references resolve across both registers", (code, out.getvalue()), (0, ""))

    (root / "wrong-id.md").write_text("# OMNET-12340: another bug\n", encoding="utf-8")
    (root / "examples.md").write_text(
        "~~~markdown\n# OMNET-1234: example\n| OMNET-1234 | example |\n~~~\n"
        "## OMNET-1234: subsection\n",
        encoding="utf-8",
    )
    expect(
        "RCAPA links require the exact ID in an eligible row or heading",
        check_refs.check_text(
            "[OMNET-1234](https://example.org/missing.md)\n"
            "[OMNET-1234](missing.txt) [OMNET-1234](#timeline)\n"
            "[OMNET-1234](wrong-id.md)\n"
            "See [OMNET-1234](examples.md#example).\n",
            base=root,
        ),
        [
            (3, 1, "link text OMNET-1234 points at wrong-id.md, not its row or RCAPA"),
            (4, 5, "link text OMNET-1234 points at examples.md#example, not its row or RCAPA"),
        ],
    )

# Then the self-test itself, through the CLI as CI runs it.
sys.exit("FAIL: " + "; ".join(problems) if problems else check_refs.main(["--self-test"]))
