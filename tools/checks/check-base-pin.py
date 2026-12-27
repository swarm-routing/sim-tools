#!/usr/bin/env python3
# Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
# SPDX-License-Identifier: MIT OR GPL-2.0-only
"""A campaign plan's pinned base is a published ns3-dev image (#552).

    check-base-pin.py VERSION sha256:<64 hex>

campaign-image.yml runs it before it builds FROM the pin. VERSION-optimized is a
rolling tag: it moves with every publication, so a pin it no longer names can
still be right. The pin is accepted when

  - the rolling tag names it, or
  - its own labels say ns-3 VERSION, optimized, the default base and no patches,
    and the immutable tag of that build names it:
      VERSION-optimized-<sha7>                      the commit's first digest
      VERSION-optimized-<sha7>-r<run id>-<attempt>  a later one of that commit
    (sha7 and the run from the image's revision and build-run labels;
    swarm-routing/sim-containers#356).

Labels alone prove nothing, since anyone can write them: the tag does, which only
sim-containers' publication sets. Anything else exits 1 with the reason, a
registry that cannot be read included.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys

IMAGE = "ghcr.io/swarm-routing/ns3-dev"
REVISION = "org.opencontainers.image.revision"
BUILD_RUN = "io.github.swarm-routing.build-run"
PATCHES = "io.github.swarm-routing.ns3.patches"


class Refused(Exception):
    pass


def inspect(ref, field):
    """`docker buildx imagetools inspect`'s JSON field, None when the registry
    says there is no such image."""
    cmd = ["docker", "buildx", "imagetools", "inspect", ref, "--format", f"{{{{json .{field}}}}}"]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=60, check=False)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise Refused(f"cannot read {ref}: {e}") from e
    if p.returncode == 0:
        try:
            found = json.loads(p.stdout)
        except ValueError:
            found = None
        if not isinstance(found, dict):
            raise Refused(
                f"cannot read {ref}: docker printed {p.stdout.strip()[:80]!r}, no {field}"
            )
        return found
    if re.search(r"not found|manifest unknown", p.stderr, re.IGNORECASE):
        return None
    raise Refused(f"cannot read {ref}: {p.stderr.strip()}")


def labels_of(image):
    """The labels of an inspected image; of an index, linux/amd64's (what
    campaigns run on), none without that platform."""
    if "config" not in image:
        image = image.get("linux/amd64") or {}
    return (image.get("config") or {}).get("Labels") or {}


def digest_of(tag, manifest):
    if not isinstance(manifest.get("digest"), str):
        raise Refused(f"cannot read {IMAGE}:{tag}: its manifest has no digest")
    return manifest["digest"]


def proof(version, pin, read=inspect):
    """The tag that shows the pin is a published image; raises Refused."""

    def names_pin(tag):
        manifest = read(f"{IMAGE}:{tag}", "Manifest")
        return manifest is not None and digest_of(tag, manifest) == pin

    rolling = f"{version}-optimized"
    if names_pin(rolling):
        return rolling
    image = read(f"{IMAGE}@{pin}", "Image")
    if image is None:
        raise Refused(f"{IMAGE} has no image {pin}")
    labels = labels_of(image)
    want = {
        "org.opencontainers.image.version": version,
        "io.github.swarm-routing.ns3.profile": "optimized",
        "io.github.swarm-routing.ns3.base": "ubuntu",
    }
    wrong = [f"{k} is {labels.get(k)!r}, not {v!r}" for k, v in want.items() if labels.get(k) != v]
    if labels.get(PATCHES, "none") != "none":  # images older than the label have no patches
        wrong.append(f"{PATCHES} is {labels[PATCHES]!r}, not 'none'")
    if wrong:
        raise Refused(f"{pin} is not an ns3-dev:{rolling} image: {'; '.join(wrong)}")
    revision = labels.get(REVISION) or ""
    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise Refused(
            f"{pin}: its {REVISION} label is {revision!r}, so no immutable tag to look up"
        )
    tags = [f"{rolling}-{revision[:7]}"]
    build_run = labels.get(BUILD_RUN) or ""
    if re.fullmatch(r"[0-9]+-[0-9]+", build_run):
        tags.append(f"{tags[0]}-r{build_run}")
    for tag in tags:
        if names_pin(tag):
            return tag
    raise Refused(f"no published tag names {pin}: looked at {', '.join([rolling, *tags])}")


def main(argv=None, read=inspect):
    ap = argparse.ArgumentParser(description="a pinned base is a published ns3-dev image (#552)")
    ap.add_argument("version", help="the ns-3 version of the plan's base, e.g. 3.49")
    ap.add_argument("pin", help="the plan's pin, sha256:<64 hex>")
    a = ap.parse_args(argv)
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", a.pin):
        ap.error(f"{a.pin!r} is not sha256:<64 hex>")
    try:
        tag = proof(a.version, a.pin, read)
    except Refused as e:
        print(f"::error::the plan's pinned base is refused: {e}")
        return 1
    print(f"{IMAGE}:{tag} = {a.pin}, as the plan pins")
    return 0


if __name__ == "__main__":
    sys.exit(main())
