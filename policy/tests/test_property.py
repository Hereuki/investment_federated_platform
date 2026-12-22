"""POL-18: for random claims and scopes, the rule "scope within entitlements" (fix D3) agrees
with an independent set-inclusion check written here.

The independent check reads the YAML sources (not the rendered data) and is plain Python set
inclusion. The rule is asked through OPA, all cases in one evaluation. Besides the random
cases, every subset of the registered walls is tried against every scope (exhaustive).
"""

from __future__ import annotations

import itertools
import json
import os
import random

import pytest

from conftest import load_yaml, run_opa

SEED = int(os.environ.get("POL18_SEED", "20261222"))
RANDOM_CASES = int(os.environ.get("POL18_CASES", "3000"))

PROPERTY_MODULE = """package pol18

within(inp) := true if {
	data.ifp.session.scope_within_entitlements(inp)
} else := false

denies_wall(inp) := true if {
	"wall_not_entitled" in data.ifp.session.deny with input as inp
} else := false

results := [r |
	some c in data.cases
	r := {"id": c.id, "within": within(c.input), "denies_wall": denies_wall(c.input)}
]
"""


def independent_scope_walls() -> dict[str, set[str]]:
    """Scope id -> its set of walls, from the YAML sources, written without the renderer."""
    walls = load_yaml("policy/walls.yaml")["walls"]
    out = {}
    for scope in load_yaml("policy/wall_scopes.yaml")["scopes"]:
        if scope.get("all_walls"):
            out[scope["id"]] = {w["id"] for w in walls if w["cell"] == scope["cell"]}
        else:
            out[scope["id"]] = set(scope["walls"])
    return out


def expected_within(scope_id: str, claims: list[str], scopes: dict[str, set[str]]) -> bool:
    return scope_id in scopes and scopes[scope_id] <= set(claims)


def session_input(scope_id: str, claims: list[str]) -> dict:
    return {
        "cell": "eu", "region": "EU", "caller": "ask-service", "kind": "agent",
        "subject": {"type": "person", "id": "p", "auth_time": None},
        "entitlements": {"roles": ["risk-analyst"], "regions": ["EU"], "mandates": [],
                         "restricted_lists": [], "walls": claims},
        "requested": {"wall_scope": scope_id, "agent": "risk", "contract": "risk",
                      "purpose": "risk_oversight", "all_walls": False,
                      "all_walls_basis": None, "aggregate_only": False},
        "approval": None,
    }


def make_cases(scopes: dict[str, set[str]]) -> list[dict]:
    all_walls = sorted({w for ws in scopes.values() for w in ws})
    scope_ids = sorted(scopes) + ["eu-m009", "eu-", "", "EU-M001", "eu-m001 ", "us-nowhere"]
    noise = ["M-EU-003", "m-eu-001", "M-EU-001 ", "", "*", "RL-EU-1", "ALL"]
    rng = random.Random(SEED)
    cases = []
    # Exhaustive: every subset of the registered walls against every scope id.
    for size in range(len(all_walls) + 1):
        for subset in itertools.combinations(all_walls, size):
            for scope_id in scope_ids:
                cases.append((scope_id, list(subset)))
    # Random: claims with unknown walls, repeats and any order.
    for _ in range(RANDOM_CASES):
        pool = all_walls + noise
        claims = [rng.choice(pool) for _ in range(rng.randint(0, 8))]
        cases.append((rng.choice(scope_ids), claims))
    return [{"id": i, "scope": s, "claims": c, "input": session_input(s, c)} for i, (s, c) in enumerate(cases)]


def test_pol18_scope_within_entitlements_agrees_with_set_inclusion(bundle_dir, tmp_path):
    scopes = independent_scope_walls()
    cases = make_cases(scopes)
    (tmp_path / "cases.json").write_text(json.dumps({"cases": cases}), encoding="utf-8")
    (tmp_path / "pol18.rego").write_text(PROPERTY_MODULE, encoding="ascii")
    result = run_opa(
        "eval", "--format", "json",
        "--data", str(bundle_dir), "--data", str(tmp_path / "pol18.rego"), "--data", str(tmp_path / "cases.json"),
        "data.pol18.results",
    )
    results = json.loads(result.stdout)["result"][0]["expressions"][0]["value"]
    assert len(results) == len(cases)
    disagree = []
    for case, got in zip(cases, results):
        assert got["id"] == case["id"]
        want = expected_within(case["scope"], case["claims"], scopes)
        # The decision's wall_not_entitled code must say the same as the rule.
        if got["within"] != want or got["denies_wall"] == want:
            disagree.append((case["scope"], case["claims"], want, got))
    print(f"POL-18: {len(cases)} cases (seed {SEED}), {sum(1 for c in cases if expected_within(c['scope'], c['claims'], scopes))} within")
    assert not disagree, disagree[:10]


def test_pol18_the_cases_cover_both_answers():
    scopes = independent_scope_walls()
    answers = {expected_within(c["scope"], c["claims"], scopes) for c in make_cases(scopes)}
    assert answers == {True, False}


@pytest.mark.parametrize("claims,scope,want", [
    (["M-EU-001"], "eu-m001", True),            # POL-06
    (["M-EU-001"], "eu-m002", False),           # POL-07
    (["M-EU-001"], "eu-rl01", False),           # POL-07
    ([], "eu-public", True),
    (["M-EU-001", "M-EU-002", "RL-EU-01"], "eu-all", True),
    (["M-EU-001", "M-EU-002"], "eu-all", False),
])
def test_pol18_independent_check_on_known_cases(claims, scope, want):
    assert expected_within(scope, claims, independent_scope_walls()) is want
