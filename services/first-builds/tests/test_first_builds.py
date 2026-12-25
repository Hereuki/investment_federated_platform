"""first-builds against a stand-in registry (docs/test-plans/job-first-builds.md, JFB-01 to JFB-05;
api/jobs.md, test cases 26 to 32). JFB-06 needs the whole stack: it runs in
agents/_runtime/checks/teams/stack_check.sh (branch 25); here it stays an expected failure.
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys

import httpx
import pytest

from ifp_common.errors import IfpError

from app.__main__ import Job

POLICY = "/app/generated/policy/data.json"


class Settings:
    def __init__(self, tmp_path, timeout=900, poll=5):
        self.ifp_cell = "eu"
        self.first_builds_timeout_seconds = timeout
        self.first_builds_poll_seconds = poll
        self.first_builds_status_file = str(tmp_path / "first-builds.json")


class Clock:
    def __init__(self):
        self.now = 0.0

    def monotonic(self):
        return self.now

    async def sleep(self, seconds):
        self.now += max(seconds, 0.001)


class Registry:
    """A stand-in registry: each request goes through `outcome((projection, wall_scope))` after
    `polls` polls."""

    def __init__(self, outcome=lambda key: ("done", None), *, polls=2, existing=(), down_for=0.0, clock=None,
                 answer_503=0):
        self.outcome = outcome
        self.polls = polls
        self.existing = set(existing)
        self.down_for = down_for
        self.clock = clock
        self.answer_503 = answer_503
        self.calls = []
        self.requests = {}

    async def request(self, method, path, json=None, **kw):
        self.calls.append((method, path, json))
        if self.clock is not None and self.clock.now < self.down_for:
            raise IfpError(503, "registry_api_unavailable", "down")
        if self.answer_503:
            self.answer_503 -= 1
            return httpx.Response(503, json={"error": {"code": "registry_api_unavailable", "message": "x"}})
        if method == "POST":
            scope = (json["projection"], json["wall_scope"])
            rid = f"req_{len(self.requests):032x}"
            if scope in self.existing or json["wall_scope"] in self.existing:
                return httpx.Response(200, json={"request_id": rid, "status": "done", "existing": True})
            self.requests[rid] = {"scope": scope, "polls": 0}
            return httpx.Response(201, json={"request_id": rid, "status": "queued", "existing": False})
        rid = path.rsplit("/", 1)[1]
        entry = self.requests[rid]
        entry["polls"] += 1
        if entry["polls"] < self.polls:
            return httpx.Response(200, json={"request_id": rid, "status": "claimed"})
        status, code = self.outcome(entry["scope"])
        body = {"request_id": rid, "status": status, "failure_code": None, "refusal_code": None}
        if status == "failed":
            body["failure_code"] = code
        if status == "refused":
            body["refusal_code"] = code
        return httpx.Response(200, json=body)


def run_job(tmp_path, registry, *, timeout=900, poll=5, clock=None):
    clock = clock or Clock()
    lines = []
    job = Job(Settings(tmp_path, timeout, poll), registry, sleep=clock.sleep, monotonic=clock.monotonic,
              out=lambda text, **kw: lines.append(text), policy_path=POLICY)
    asyncio.run(job.run())
    status = json.loads((tmp_path / "first-builds.json").read_text())
    return lines, status


def test_jfb_01_eight_builds_go_live(tmp_path):
    registry = Registry()
    lines, status = run_job(tmp_path, registry)
    assert [line.split(": ", 1)[1] for line in lines[:8]] == ["live"] * 8
    assert lines[-1] == "first builds: 8 of 8 live"
    assert status["summary"] == {"total": 8, "live": 8, "failed": 0, "pending": 0}
    assert status["complete"] is True and status["timed_out"] is False
    assert [(b["agent"], b["scope"]) for b in status["builds"]] == [
        ("research", "public"), ("research", "rl01"), ("risk", "m001"), ("risk", "m002"), ("client", "m001"),
        ("client", "m002"), ("trading", "m001"), ("ops", "public")]
    body = registry.calls[0][2]
    assert body == {"projection": "research", "wall_scope": "eu-public", "kind": "standing", "time_mode": "latest",
                    "as_of": None, "known_at": None, "requested_by": "service:first-builds", "reason": "first_start",
                    "only_if_no_live_build": True, "rebuild_if_older_than_seconds": 302400}


def test_jfb_02_one_failed_one_refused(tmp_path):
    def outcome(key):
        return {("risk", "eu-m002"): ("failed", "publish_test_failed"),
                ("research", "eu-rl01"): ("refused", "no_free_slot")}.get(key, ("done", None))
    lines, status = run_job(tmp_path, Registry(outcome))
    states = {(b["agent"], b["wall_scope"]): (b["state"], b["failure_code"]) for b in status["builds"]}
    assert states[("risk", "eu-m002")] == ("failed", "publish_test_failed")
    assert states[("research", "eu-rl01")] == ("failed", "no_free_slot")
    assert sum(1 for s in states.values() if s[0] == "live") == 6
    assert any(line.endswith("failed: publish_test_failed") for line in lines)
    assert lines[-1].startswith("first builds: 6 of 8 live; failed: ")
    assert "risk m002 (publish_test_failed)" in lines[-1]


def test_jfb_03_a_live_scope_is_skipped(tmp_path):
    registry = Registry(existing={("risk", "eu-m001")})
    lines, status = run_job(tmp_path, registry)
    assert any(line == "risk m001 (eu-m001): already live" for line in lines)
    assert len(registry.requests) == 7   # nothing was queued for the live scope
    assert status["summary"]["live"] == 8


def test_case_29_everything_live_already_nothing_queued(tmp_path):
    scopes = ["eu-public", "eu-rl01", "eu-m001", "eu-m002"]
    registry = Registry(existing=scopes)
    lines, status = run_job(tmp_path, registry)
    assert not [c for c in registry.calls if c[0] == "GET" and any(s in c[1] for s in scopes)]
    assert status["summary"]["live"] == 8


def test_jfb_04_registry_not_reachable_yet(tmp_path):
    clock = Clock()
    registry = Registry(down_for=30.0, clock=clock)
    lines, status = run_job(tmp_path, registry, clock=clock)
    assert status["summary"]["live"] == 8
    assert len([c for c in registry.calls if c[0] == "POST"]) > 8   # it tried again


def test_registry_answers_503_then_serves(tmp_path):
    registry = Registry(answer_503=3)
    lines, status = run_job(tmp_path, registry)
    assert status["summary"]["live"] == 8


def test_jfb_05_a_build_stays_running(tmp_path):
    registry = Registry(lambda key: ("claimed", None) if key == ("risk", "eu-m002") else ("done", None))
    lines, status = run_job(tmp_path, registry, timeout=120)
    assert status["timed_out"] is True and status["complete"] is True
    assert status["summary"] == {"total": 8, "live": 7, "failed": 0, "pending": 1}
    assert any("risk m002 (eu-m002): timed out" in line for line in lines)


def test_case_30_registry_down_for_the_whole_time(tmp_path):
    clock = Clock()
    registry = Registry(down_for=10 ** 9, clock=clock)
    lines, status = run_job(tmp_path, registry, timeout=60, clock=clock)
    assert status["summary"]["pending"] == 8 and status["timed_out"] is True


def test_case_31_the_file_holds_no_business_content(tmp_path):
    lines, status = run_job(tmp_path, Registry())
    for build in status["builds"]:
        assert set(build) == {"agent", "projection", "scope", "wall_scope", "state", "failure_code"}
    assert set(status) == {"version", "cell", "started_at", "finished_at", "complete", "timed_out", "builds",
                           "summary"}
    assert not os.path.exists(tmp_path / "first-builds.json.tmp")


def test_case_32_only_the_registry_is_called(tmp_path):
    registry = Registry()
    run_job(tmp_path, registry)
    assert all(path.startswith("/v1/build-requests") for _, path, _ in registry.calls)


def test_the_job_exits_0_even_when_the_registry_is_unreachable(env, tmp_path, monkeypatch):
    monkeypatch.setenv("FIRST_BUILDS_STATUS_FILE", str(tmp_path / "s.json"))
    monkeypatch.setenv("FIRST_BUILDS_TIMEOUT_SECONDS", "2")
    monkeypatch.setenv("REGISTRY_URL", "http://127.0.0.1:9")
    keys = tmp_path / "keys" / "own"
    keys.mkdir(parents=True)
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    (keys / "assertion.key").write_bytes(Ed25519PrivateKey.generate().private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    os.chmod(keys / "assertion.key", 0o400)
    monkeypatch.setenv("IFP_KEYS_DIR", str(tmp_path / "keys"))
    result = subprocess.run([sys.executable, "-m", "app"], capture_output=True, text=True, env=dict(os.environ),
                            cwd="/app", timeout=60)
    assert result.returncode == 0
    status = json.loads((tmp_path / "s.json").read_text())
    assert status["summary"]["pending"] == 8 and status["timed_out"] is True


def test_a_missing_setting_stops_the_job(env, monkeypatch):
    monkeypatch.delenv("REGISTRY_URL")
    result = subprocess.run([sys.executable, "-m", "app"], capture_output=True, text=True, env=dict(os.environ),
                            cwd="/app")
    assert result.returncode != 0 and "REGISTRY_URL" in result.stderr


@pytest.mark.xfail(reason="L4 only: JFB-06 runs on a clean start of the whole stack in "
                          "agents/_runtime/checks/teams/stack_check.sh, step 2 (since branch 25: 8 builds live "
                          "per cell, 16 in all; 8 slots assigned, 2 idle)", strict=True)
def test_jfb_06_clean_start_sixteen_builds():
    raise AssertionError("L4: run on the full stack")


def test_builds_on_either_engine_are_followed_the_same_way(tmp_path):
    """api/jobs.md 5, "Builds on either engine" (drawing 07, from branch 44): the job does not
    know engines. A build of a switching agent (both pools) takes longer to be done, and a load
    that fails on its Neo4j slot ends as a failed build with the builder's code; the request
    bodies are the same as on Ontop."""
    slow = {("research", "eu-public"), ("research", "eu-rl01")}  # a switching agent: tested in both pools
    outcome = {("trading", "eu-m001"): ("failed", "slot_load_failed")}
    registry = Registry(lambda key: outcome.get(key, ("done", None)), polls=2)
    original = registry.request

    async def request(method, path, json=None, **kw):
        if method == "GET":
            entry = registry.requests[path.rsplit("/", 1)[1]]
            if entry["scope"] in slow and entry["polls"] < 6:
                entry["polls"] += 1
                return httpx.Response(200, json={"request_id": path.rsplit("/", 1)[1], "status": "claimed"})
        return await original(method, path, json=json, **kw)

    registry.request = request
    lines, status = run_job(tmp_path, registry)
    assert status["summary"] == {"total": 8, "live": 7, "failed": 1, "pending": 0}
    assert [b["failure_code"] for b in status["builds"] if b["state"] == "failed"] == ["slot_load_failed"]
    assert {json_body["reason"] for _, _, json_body in registry.calls if json_body} == {"first_start"}
    assert all("engine" not in (json_body or {}) for _, _, json_body in registry.calls)
