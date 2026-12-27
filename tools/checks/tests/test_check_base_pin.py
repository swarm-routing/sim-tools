#!/usr/bin/env python3
# Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
# SPDX-License-Identifier: MIT OR GPL-2.0-only
"""check-base-pin.py against a registry made of dicts, and campaign-image.yml's
use of it. Exits non-zero on any failure, like python/tests/."""

import contextlib
import importlib.util
import io
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location(
    "check_base_pin", ROOT / "tools" / "checks" / "check-base-pin.py"
)
cbp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cbp)

PIN, NOW, OTHER = ("sha256:" + c * 64 for c in "abc")
SHA = "706bf933d988356eb12f7b384e3b243775b69c1f"
LABELS = {
    "org.opencontainers.image.version": "3.49",
    "org.opencontainers.image.revision": SHA,
    "io.github.swarm-routing.ns3.profile": "optimized",
    "io.github.swarm-routing.ns3.base": "ubuntu",
    "io.github.swarm-routing.ns3.patches": "none",
    "io.github.swarm-routing.build-run": "51851161877-1",
}
ROLLING, FIRST = "3.49-optimized", "3.49-optimized-706bf93"
RERUN = FIRST + "-r51851161877-1"
failures = 0


def check(ok, what):
    global failures
    failures += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {what}")


def registry(tags, labels=LABELS, index=None):
    """read(ref, field) over {tag: digest}, PIN's image carrying the labels;
    index: {platform: labels}, for a multi-platform one."""

    def read(ref, field):
        name = ref.removeprefix(cbp.IMAGE)
        if field == "Manifest":
            digest = tags.get(name[1:])
            return digest and {"digest": digest}
        if name != f"@{PIN}" or labels is None:
            return None
        if index:
            return {p: {"config": {"Labels": own}} for p, own in index.items()}
        return {"config": {"Labels": labels}}

    return read


def run(read, *argv):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = cbp.main(list(argv) or ["3.49", PIN], read)
    return code, out.getvalue()


def without(*keys, **changed):
    return {k: v for k, v in {**LABELS, **changed}.items() if k not in keys}


def accepted(what, read, tag):
    code, out = run(read)
    check(code == 0 and f":{tag} = {PIN}" in out, f"accepted: {what}")


def refused(what, read, reason):
    code, out = run(read)
    check(code == 1 and out.startswith("::error::") and reason in out, f"refused: {what}")


moved = {ROLLING: NOW, FIRST: PIN}
accepted("the rolling tag names the pin", registry({ROLLING: PIN}, labels=None), ROLLING)
accepted("the rolling tag moved, the commit's tag names the pin", registry(moved), FIRST)
DEBUG = {**LABELS, "io.github.swarm-routing.ns3.profile": "debug"}
accepted(
    "the same, by the linux/amd64 labels of a multi-platform image",
    registry(moved, index={"linux/arm64": DEBUG, "linux/amd64": LABELS}),
    FIRST,
)
accepted(
    "a later build of the commit, by its -r<run>-<attempt> tag",
    registry({ROLLING: NOW, FIRST: OTHER, RERUN: PIN}),
    RERUN,
)
accepted(
    "an image older than the patches label",
    registry(moved, without(cbp.PATCHES)),
    FIRST,
)

refused("a digest ns3-dev does not hold", registry(moved, labels=None), "has no image")
for key, value in (
    ("org.opencontainers.image.version", "3.48"),
    ("io.github.swarm-routing.ns3.profile", "debug"),
    ("io.github.swarm-routing.ns3.base", "slim"),
    (cbp.PATCHES, "NS3-005"),
):
    # Every tag names the pin, so only the label can refuse it.
    read = registry({**moved, RERUN: PIN}, without(**{key: value}))
    refused(f"{key} = {value}", read, f"{key} is '{value}'")
refused("an image without labels", registry(moved, labels={}), "version is None")
refused(
    "a multi-platform image whose linux/amd64 labels are wrong",
    registry(moved, index={"linux/arm64": LABELS, "linux/amd64": DEBUG}),
    "profile is 'debug'",
)
refused(
    "a multi-platform image without linux/amd64",
    registry(moved, index={"linux/arm64": LABELS}),
    "version is None",
)
refused("no revision label", registry(moved, without(cbp.REVISION)), "no immutable tag to look up")
refused(
    "the right labels, but no tag names the image",
    registry({ROLLING: NOW, FIRST: OTHER}),
    "no published tag names",
)
refused(
    "only another image's tag names it",
    registry({ROLLING: NOW, "3.49-debug": PIN, "3.49-optimized-patched-706bf93": PIN}),
    "no published tag names",
)
refused(
    "a build-run label that is not <run>-<attempt> is not looked up",
    registry({ROLLING: NOW, FIRST + "-rx": PIN}, without(**{cbp.BUILD_RUN: "x"})),
    f"looked at {ROLLING}, {FIRST}\n",
)

# The real reader: absent is None, any other failure refuses.
real_run = subprocess.run


def docker(code, out="", err=""):
    return lambda cmd, **_: subprocess.CompletedProcess(cmd, code, out, err)


def missing_docker(*_, **__):
    raise FileNotFoundError("docker")


try:
    subprocess.run = docker(0, '{"digest": "%s"}' % PIN)
    check(run(cbp.inspect)[0] == 0, "reader: a digest read from docker")
    subprocess.run = docker(1, err="ERROR: ghcr.io/x:y: not found")
    check(cbp.inspect("x:y", "Manifest") is None, "reader: not found is None")
    refused("nothing found anywhere", cbp.inspect, "has no image")
    subprocess.run = docker(1, err="ERROR: 503 Service Unavailable")
    refused("a registry error", cbp.inspect, "503 Service Unavailable")
    for printed in ("", "not json", "null", "[]"):
        subprocess.run = docker(0, printed)
        refused(f"docker prints {printed!r}", cbp.inspect, "cannot read")
    subprocess.run = docker(0, "{}")
    refused("a manifest without a digest", cbp.inspect, "has no digest")
    subprocess.run = missing_docker
    refused("no docker", cbp.inspect, "cannot read")
finally:
    subprocess.run = real_run

with contextlib.redirect_stderr(io.StringIO()):
    try:
        run(registry(moved), "3.49", "05d9448")
        check(False, "a pin that is no digest is a usage error")
    except SystemExit as e:
        check(e.code == 2, "a pin that is no digest is a usage error")

workflow = (ROOT / ".github" / "workflows" / "campaign-image.yml").read_text()
check(
    'python3 tools/checks/check-base-pin.py "$VERSION" "$PIN"' in workflow,
    "campaign-image.yml runs it on the plan's version and pin",
)

print(f"{failures} failure(s)")
sys.exit(1 if failures else 0)
