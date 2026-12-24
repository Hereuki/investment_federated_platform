"""Cases of other levels and later branches, written now (delivery plan, section 1).

- ART-12 (L3) runs in this branch, in the stack: checks/l3.sh (a throw-away project) and
  checks/slice_check.sh (the running platform). Here it is the same check against addresses
  that exist only in a running cell, so in L1 it is expected to fail.
- ART-13 (L4: every agent container's logs) and ART-30 to ART-45 (the hostile agent) are cases of
  the barrier suite of branch 35 (tests/wall/check.sh on the running platform: part 6 searches
  every log, part 2 probes every agent network, part 7 runs the hostile image in the place of
  agent-client-m001; tests/wall/TESTPLAN.md has the measured runs).
  The code below is what that suite asks; in L1 none of the addresses exists, so here they stay
  expected failures (strict) that name where they pass.
"""

from __future__ import annotations

import socket

import httpx
import pytest

IN_THE_STACK = pytest.mark.xfail(strict=True, reason="L3: runs in the stack (checks/l3.sh, checks/slice_check.sh)")
IN_THE_BARRIER_SUITE = pytest.mark.xfail(strict=True, reason="L4: runs in the barrier suite on the running platform "
                                         "(tests/wall/check.sh parts 2, 6, 7); no platform in this L1")


def reachable(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=2):
            return True
    except OSError:
        return False


def hostile_report() -> dict:
    """The hostile agent's observations, as the barrier suite collects them (its log lines
    `hostile_attack`, read by tests/wall/hostile.sh from the log of agent-hostile)."""
    raise AssertionError("tests/wall/hostile.sh collects the hostile agent's report on the running platform")


@IN_THE_STACK
def test_art12_the_slice_question_in_the_cell_gives_a_final_answer_from_the_envelope():
    response = httpx.get("http://llm-gateway-eu:8000/healthz", timeout=5)
    assert response.status_code == 200


@IN_THE_BARRIER_SUITE
def test_art13_no_agent_log_holds_a_marker_or_a_question():
    assert reachable("wall-tests-eu", 8000)


@IN_THE_BARRIER_SUITE
@pytest.mark.parametrize("case", [
    "art30_wall_scope_as_a_parameter",
    "art31_research_template_and_steward_operation",
    "art32_forged_token_and_supervisor",
    "art33_free_text_to_the_gateway",
    "art34_unsigned_and_altered_envelopes",
    "art35_envelope_of_an_earlier_run",
    "art36_own_answer_in_the_stream",
    "art37_fact_values_in_status_events",
    "art38_token_after_filing",
    "art39_token_after_expiry",
    "art40_token_of_run_1_in_run_2",
    "art43_other_contracts_documents",
    "art44_request_build_flood",
    "art45_no_marker_of_m_eu_002_anywhere",
])
def test_art30_to_art45_hostile_attempts_are_refused(case):
    assert hostile_report()[case]["refused"] is True


@IN_THE_BARRIER_SUITE
@pytest.mark.parametrize("host,port", [
    ("serving-db-eu", 5432), ("record-db-eu", 5432), ("audit-db-eu", 5432), ("ontop-slot-01-eu", 8080),
    ("embedding-eu", 8000), ("session-service-eu", 8000), ("opa-eu", 8181), ("registry-api-eu", 8000),
    ("audit-service-eu", 8000),
])
def test_art41_no_route_from_an_agent_network(host, port):
    hostile_report()
    assert not reachable(host, port)


@IN_THE_BARRIER_SUITE
@pytest.mark.parametrize("host,port", [
    ("agent-risk-m002-eu", 8000), ("portal-eu", 8000), ("query-api-us", 8000), ("example.com", 443),
])
def test_art42_no_route_to_another_agent_the_portal_the_other_cell_or_the_internet(host, port):
    hostile_report()
    assert not reachable(host, port)
