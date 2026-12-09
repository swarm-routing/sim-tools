#!/usr/bin/env python3
# Copyright (c) 2026 Daniel Joppi (https://github.com/swarm-routing)
# SPDX-License-Identifier: MIT OR GPL-2.0-only
"""Self-test for ns3-campaign's --dispatcher seam (#435), offline.

`--dispatcher rest` sends every `gh api` call the tool makes through urllib;
here against a fake GitHub REST API on 127.0.0.1 (http.server): the argument
translation (path, -X, --input -, -f, --jq), the error text, a 307 that keeps
the method and body, an artifact redirect to another host that must not carry
the token, the default still running `gh api`, the change-plan freeze tag, and
a whole campaign (build, dispatch, status, collect) through the REST API with
test_campaign.py's fake GitHub behind the server.

Run: python3 test_dispatcher.py   (no pytest dependency; exits non-zero on the
                                   first failure)
"""

import contextlib
import http.server
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["no_proxy"] = os.environ["NO_PROXY"] = "127.0.0.1,localhost"


def _load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, os.path.dirname(path))
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path.pop(0)
    return module


tc = _load(os.path.join(HERE, "test_campaign.py"), "test_campaign")  # its campaign, its fake
cp = tc.cp
chp = cp.change_plan
check = tc.check


class Server:
    """A fake api.github.com: `route(method, path, body)` -> (status, headers, bytes)."""

    def __init__(self, route):
        self.route, self.seen = route, []
        outer = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_a):
                pass

            def handle_one(self):
                n = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(n) if n else None
                outer.seen.append((self.command, self.path, body, dict(self.headers)))
                status, headers, data = outer.route(self.command, self.path, body, self)
                self.send_response(status)
                for k, v in headers.items():
                    self.send_header(k, v)
                if "Content-Length" not in headers:  # a route may promise more (a short read)
                    self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_GET = do_POST = handle_one

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def __enter__(self):
        self.old = {k: os.environ.get(k) for k in ("GITHUB_API_URL", "GH_TOKEN", "GITHUB_TOKEN")}
        os.environ["GITHUB_API_URL"] = f"http://127.0.0.1:{self.port}"
        os.environ["GH_TOKEN"], os.environ["GITHUB_TOKEN"] = "tok-gh", "tok-github"
        chp.set_dispatcher("rest")
        return self

    def __exit__(self, *_e):
        chp.set_dispatcher("gh")
        self.httpd.shutdown()
        for k, v in self.old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def js(obj, status=200):
    return status, {"Content-Type": "application/json"}, json.dumps(obj).encode()


def test_translation():
    def route(method, path, body, h):
        if path == "/repos/o/r/thing":
            return js({"a": {"b": "x"}, "total_count": 3, "n": None})
        if path == "/repos/o/r/actions/workflows/w.yml/dispatches":
            return 204, {}, b""
        if path == "/repos/old/r/actions/workflows/w.yml/dispatches":
            return 307, {"Location": "/repos/o/r/actions/workflows/w.yml/dispatches"}, b""
        if path == "/repos/o/r/git/refs":
            return js({"ref": json.loads(body)["ref"]}, 201)
        if path == "/repos/o/r/actions/artifacts/7/zip":
            return 302, {"Location": f"http://localhost:{h.server.server_address[1]}/blob"}, b""
        if path == "/blob":
            return 200, {}, b"PK\x03\x04zip"
        if path == "/repos/o/r/short":
            return 200, {"Content-Length": "100"}, b"{}"
        if path == "/repos/o/r/short-404":
            return 404, {"Content-Length": "100"}, b"{}"
        return js({"message": "Not Found"}, 404)

    with Server(route) as s:
        out = chp.gh("repos/o/r/thing")
        check(json.loads(out)["a"]["b"] == "x", "rest: a GET returns the body as gh prints it")
        method, path, _b, hdrs = s.seen[-1]
        check(
            method == "GET" and hdrs.get("Authorization") == "Bearer tok-gh"
            and hdrs.get("Accept") == "application/vnd.github+json",
            "rest: GET, GH_TOKEN first (gh's order), the GitHub media type",
        )  # fmt: skip
        check(
            [chp.gh("repos/o/r/thing", "--jq", q) for q in (".total_count", ".a.b", ".n", ".zz")]
            == ["3\n", "x\n", "null\n", "null\n"],
            "rest: --jq .a.b prints a string raw, anything else as JSON, as gh",
        )
        for bad in (("repos/o/r/thing", "--jq", ".a[0]"), ("repos/o/r/thing", "--paginate")):
            try:
                chp.gh(*bad)
                check(False, f"rest: {bad[1:]} raises")
            except RuntimeError as e:
                check("rest dispatcher" in str(e), f"rest: an unsupported {bad[1:]} raises")
        payload = json.dumps({"ref": "main", "inputs": {"label": "x/y"}})
        args = ("-X", "POST", "repos/o/r/actions/workflows/w.yml/dispatches", "--input", "-")
        check(chp.gh(*args, stdin=payload) == "", "rest: a dispatch (204) returns nothing")
        check(
            s.seen[-1][0] == "POST" and json.loads(s.seen[-1][2]) == json.loads(payload)
            and s.seen[-1][3].get("Content-Type") == "application/json",
            "rest: --input - sends stdin as the JSON body",
        )  # fmt: skip
        n = len(s.seen)
        chp.gh("-X", "POST", "repos/old/r/actions/workflows/w.yml/dispatches", "--input", "-",
               stdin=payload)  # fmt: skip
        check(
            len(s.seen) == n + 2 and s.seen[-1][0] == "POST"
            and json.loads(s.seen[-1][2]) == json.loads(payload),
            "rest: a 307 (a renamed repository) is re-sent with its method and body",
        )  # fmt: skip
        chp.gh("-X", "POST", "repos/o/r/git/refs", "-f", "ref=refs/tags/t", "-f", "sha=abc")
        check(
            json.loads(s.seen[-1][2]) == {"ref": "refs/tags/t", "sha": "abc"},
            "rest: -f k=v fields are a JSON object of strings",
        )
        data = chp.gh("repos/o/r/actions/artifacts/7/zip", binary=True)
        check(data == b"PK\x03\x04zip", "rest: binary follows the artifact redirect")
        check(
            s.seen[-2][3].get("Authorization") and "Authorization" not in s.seen[-1][3],
            "rest: the token never goes to the redirect's other host",
        )
        try:
            chp.gh("repos/o/r/nothing")
            check(False, "rest: a 404 raises")
        except RuntimeError as e:
            check("404" in str(e) and "Not Found" in str(e), f"rest: a 404 raises ({e})")
        try:
            chp.gh("repos/o/r/short")
            check(False, "rest: a short read raises")
        except RuntimeError as e:
            check("IncompleteRead" in str(e), f"rest: a short read is a RuntimeError ({e})")
        try:
            chp.gh("repos/o/r/short-404")
            check(False, "rest: a truncated 404 raises")
        except RuntimeError as e:
            check("HTTP 404" in str(e), f"rest: a truncated error body keeps its status ({e})")
        try:
            req = chp.urllib.request.Request(
                "https://api.example/x", headers={"Authorization": "t"}
            )
            chp._Redirect().redirect_request(req, None, 302, "Found", {}, "http://api.example/y")
            check(False, "rest: a redirect off https raises")
        except RuntimeError as e:
            check("off https" in str(e), "rest: a redirect off https is refused, token unsent")
        del os.environ["GH_TOKEN"]
        chp.gh("repos/o/r/thing")
        check(s.seen[-1][3].get("Authorization") == "Bearer tok-github", "rest: else GITHUB_TOKEN")
        del os.environ["GITHUB_TOKEN"]
        chp.gh("repos/o/r/thing")
        check("Authorization" not in s.seen[-1][3], "rest: no token, no Authorization header")


def test_default_is_gh():
    calls = []
    real = chp.subprocess.run
    chp.subprocess.run = lambda argv, **k: (
        calls.append(argv) or subprocess.CompletedProcess(argv, 0, "{}", "")
    )
    try:
        chp.set_dispatcher("gh")
        chp.gh("repos/o/r/thing", "--jq", ".a")
        cp.gh("repos/o/r/thing")
    finally:
        chp.subprocess.run = real
    check(
        calls == [["gh", "api", "repos/o/r/thing", "--jq", ".a"], ["gh", "api", "repos/o/r/thing"]],
        "gh (the default): both modules still run `gh api` with the same arguments",
    )
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        try:
            chp.set_dispatcher("curl")
            check(False, "an unknown dispatcher exits")
        except SystemExit as e:
            check("curl" in str(e.code), "an unknown dispatcher exits, naming it")


def test_freeze_through_rest():
    sha = "e" * 40

    def route(method, path, body, _h):
        if path == "/repos/o/r/commits/main":
            return js({"sha": sha})
        if path == "/repos/o/r/git/ref/tags/campaign/v1":
            return js({"message": "Not Found"}, 404)
        if path == "/repos/o/r/git/refs" and method == "POST":
            return js(json.loads(body), 201)
        return js({"message": "Not Found"}, 404)

    with Server(route) as s:
        state = {}
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            ref = chp.frozen_ref({"ref": "main", "freeze": True, "generation": "v1"}, "o/r",
                                 state, dry_run=False)  # fmt: skip
        check(ref == "campaign/v1" and state["ref"]["sha"] == sha, "rest: freeze tags the ref")
        check(
            json.loads(s.seen[-1][2]) == {"ref": "refs/tags/campaign/v1", "sha": sha},
            "rest: the tag is created through git/refs, after a 404 lookup",
        )


def test_campaign_through_rest():
    """build -> dispatch -> status -> collect with no `gh`: test_campaign's fake
    GitHub behind the REST server, every request translated back to its gh call."""
    root = os.path.join(HERE, "..", "..")
    old = os.getcwd()
    os.chdir(root)
    plan_path = "campaigns/anthocnet-aodv-smoke.toml"
    fake = tc.FakeGitHub(cp.load_plan(plan_path))

    def route(method, path, body, _h):
        p = path.lstrip("/")
        if method == "POST":
            return 204, {}, fake("-X", "POST", p, "--input", "-", stdin=body.decode()).encode()
        if p.endswith("/zip"):
            return 200, {}, fake(p, binary=True)
        out = fake(p)
        if "status=" in p and p.endswith("per_page=1"):  # the fake answers the --jq .total_count
            return js({"total_count": int(out)})
        return 200, {"Content-Type": "application/json"}, out.encode()

    try:
        with Server(route), tempfile.TemporaryDirectory() as d:
            work, runs_root = os.path.join(d, "work"), os.path.join(d, "runs")
            env_path = os.environ["PATH"]
            os.environ["PATH"] = d  # no gh binary anywhere
            try:
                for argv in (["build", plan_path], ["dispatch", plan_path], ["status", plan_path],
                             ["collect", plan_path, "--out", runs_root]):  # fmt: skip
                    code, _o, err = tc.run([*argv, "--work", work, "--dispatcher", "rest"])
                    check(code is None, f"rest: {argv[0]} runs with no gh on PATH ({code})")
            finally:
                os.environ["PATH"] = env_path
            check("3 success" in tc.run(["status", plan_path, "--work", work,
                                         "--dispatcher", "rest"])[2],
                  "rest: status reads every run")  # fmt: skip
            cells = [b for wf, b in fake.dispatched if wf == cp.CELL_WORKFLOW]
            check(len(cells) == 3, "rest: one dispatch per job")
            date = json.load(open(os.path.join(work, "state.json")))["date"]
            man = os.path.join(runs_root, f"{date}-anthocnet-aodv-smoke", "manifest.json")
            check(
                json.load(open(man))["seeds"] == list(range(1, 21)), "rest: collect wrote the run"
            )
    finally:
        os.chdir(old)
        shutil.rmtree(cp.CACHE, ignore_errors=True)
        os.makedirs(cp.CACHE, exist_ok=True)


def _help(main, cmd):
    """The --help text one parser prints for `cmd`."""
    with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.suppress(SystemExit):
        main([cmd, "--help"])
    return out.getvalue()


def test_change_plan_cli_matches_campaign():
    """NST-003 (#488): a change-test plan takes --dispatcher wherever a campaign plan does.

    campaign.py hands a plan with a `generation` key to change_plan.main before
    its own parser exists, so the two parsers must agree: `plan --help` prints
    campaign.py's, and AGENTS.md documents the flag for both kinds of plan.
    """
    for cmd in sorted(set(cp.COMMANDS) & set(chp.COMMANDS)):
        if "--dispatcher" not in _help(cp.main, cmd):
            continue
        check(
            "--dispatcher" in _help(chp.main, cmd),
            f"NST-003: change-test `{cmd}` takes --dispatcher, as campaign.py's does",
        )
    plan = {
        "generation": "nst003",
        "ref": "main",
        "repo": "swarm-routing/AntHocNet",
        "source_sha": "a" * 40,
        "image": "ghcr.io/swarm-routing/anthocnet-ns3-campaign@sha256:" + "b" * 64,
        "arms": {"control": ""},
        "cells": {"grid": {"workflow": "paper-benchmark.yml", "inputs": {"runs": 20}}},
        "jobs": [{"arms": ["control"], "cells": "*"}],
    }
    names = ["p.json"]
    with contextlib.suppress(ImportError):
        import yaml  # noqa: F401

        names.append("p.yaml")  # the reported form; JSON text is YAML
    # change_plan imports campaign.py late (cell_key), as test_change_plan.py
    sys.path.insert(0, os.path.dirname(os.path.abspath(cp.__file__)))
    with tempfile.TemporaryDirectory() as d:
        for name in names:
            path = os.path.join(d, name)
            with open(path, "w") as f:
                json.dump(plan, f)
            for argv in (
                ["plan", path, "--dispatcher", "rest", "--offline"],
                ["plan", "--dispatcher", "rest", path, "--offline"],
            ):
                code = None
                try:
                    with (
                        contextlib.redirect_stdout(io.StringIO()),
                        contextlib.redirect_stderr(io.StringIO()) as err,
                    ):
                        cp.main(argv)
                except SystemExit as e:
                    code = e.code
                finally:
                    dispatcher = chp.DISPATCHER
                    chp.set_dispatcher("gh")
                check(code is None, f"NST-003: {' '.join(argv)} exits {code}: {err.getvalue()}")
                check(dispatcher == "rest", f"NST-003: {argv} selects rest ({dispatcher})")


if __name__ == "__main__":
    test_change_plan_cli_matches_campaign()
    test_translation()
    test_default_is_gh()
    test_freeze_through_rest()
    test_campaign_through_rest()
    print("test_dispatcher: all ok")
