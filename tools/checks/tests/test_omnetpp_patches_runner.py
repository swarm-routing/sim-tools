#!/usr/bin/env python3
# Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
# SPDX-License-Identifier: MIT OR GPL-2.0-only
"""omnetpp/patches/apply.sh, the OMNET-NNN runner (swarm-routing/sim-tools#487),
run as a program (bash) against fake patch directories in a temporary copy.
Exits non-zero on any failure, like python/tests/."""

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

RUNNER = Path(__file__).resolve().parents[3] / "omnetpp" / "patches" / "apply.sh"
problems = []


def expect(name, ok, detail=""):
    if not ok:
        problems.append(f"{name}: {detail}")


def fake_patch(root, rcapa_id, outcome, code=None, readme=None):
    """OMNET-NNN/apply.sh printing `outcome` (or a broken line) and exiting `code`."""
    d = root / rcapa_id
    d.mkdir()
    code = (1 if outcome == "refused" else 0) if code is None else code
    line = f"{rcapa_id}: {outcome}: fake" if outcome else "garbage"
    (d / "apply.sh").write_text(f'#!/usr/bin/env bash\necho "{line} $*"\nexit {code}\n')
    if readme:
        (d / "README.md").write_text(readme)


def run(root, *args):
    done = subprocess.run(
        ["bash", str(root / "apply.sh"), *args], capture_output=True, text=True, check=False
    )
    return done.returncode, done.stdout, done.stderr


with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    src = tmp / "src"
    src.mkdir()

    def fresh():
        root = tmp / "patches"
        shutil.rmtree(root, ignore_errors=True)
        root.mkdir()
        shutil.copy(RUNNER, root / "apply.sh")
        return root

    # no patch yet (today): says so and succeeds
    root = fresh()
    code, out, _ = run(root, str(src))
    expect("no patch passes", code == 0 and "no OMNET-NNN patch" in out, out)
    code, out, _ = run(root, "--dry-run", "--expect", "omnetpp-6.1", str(src))
    expect("no patch passes with --dry-run --expect", code == 0, out)

    # usage errors exit 2
    for name, args in (
        ("no source", []),
        ("missing source dir", [str(tmp / "nope")]),
        ("--expect without a release", ["--expect"]),
        ("--expect followed by an option", ["--expect", "--dry-run", str(src)]),
        ("unknown flag", ["--bogus", str(src)]),
    ):
        code, _, err = run(root, *args)
        expect(f"usage: {name}", code == 2 and "usage" in err, err)

    # outcomes pass through in ID order; --dry-run reaches each apply.sh
    root = fresh()
    fake_patch(root, "OMNET-002", "not-affected")
    fake_patch(root, "OMNET-001", "applied")
    code, out, _ = run(root, "--dry-run", str(src))
    lines = out.splitlines()
    expect(
        "outcomes in ID order",
        code == 0
        and len(lines) == 2
        and lines[0].startswith("OMNET-001: applied")
        and lines[1].startswith("OMNET-002: not-affected"),
        out,
    )
    expect("--dry-run passed on", "--dry-run" in lines[0], out)

    # a refusal fails the run but the others still run; naming one ID runs only it
    fake_patch(root, "OMNET-003", "refused")
    code, out, _ = run(root, str(src))
    expect("refused exits 1, all run", code == 1 and out.count("OMNET-") == 3, out)
    code, out, _ = run(root, str(src), "OMNET-001")
    expect("named ID only", code == 0 and out.count("OMNET-") == 1, out)
    code, out, _ = run(root, "--dry-run", str(src), "OMNET-002", "OMNET-001")
    expect("named IDs run in ID order", out.splitlines()[0].startswith("OMNET-001"), out)
    code, _, err = run(root, str(src), "OMNET-009")
    expect("unknown ID exits 2", code == 2 and "no such patch" in err, err)

    # a broken convention (bad line, or exit status that does not match the outcome)
    root = fresh()
    fake_patch(root, "OMNET-001", None)
    fake_patch(root, "OMNET-002", "applied", code=1)
    code, _, err = run(root, str(src))
    expect("broken convention fails", code == 1 and err.count("broke the convention") == 2, err)

    # --expect compares with the README's Outcomes row for the named release
    root = fresh()
    outcomes = "| Release | Outcome | How |\n|---|---|---|\n| omnetpp-6.1 | applied | x |\n"
    fake_patch(root, "OMNET-001", "applied", readme=outcomes)
    code, out, _ = run(root, "--expect", "omnetpp-6.1", str(src))
    expect("--expect match", code == 0, out)
    code, out, _ = run(root, "--expect", "omnetpp-6.0", str(src))
    expect("--expect no row: reported", code == 0 and "not compared" in out, out)
    code, out, _ = run(root, "--expect", "omnetpp-601", str(src))
    expect("--expect: a dot is not a wildcard", code == 0 and "not compared" in out, out)
    root = fresh()
    fake_patch(root, "OMNET-001", "already-fixed", readme=outcomes)
    code, _, err = run(root, "--expect", "omnetpp-6.1", str(src))
    expect("--expect mismatch fails", code == 1 and "expected applied" in err, err)

if problems:
    print("\n".join(f"FAIL {p}" for p in problems), file=sys.stderr)
    sys.exit(1)
print("test_omnetpp_patches_runner: ok")
