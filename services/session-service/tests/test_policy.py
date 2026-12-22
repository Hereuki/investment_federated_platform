"""Entitlements and working contexts from the policy data of the image (no network)."""

from app.keycloak import KeycloakClaims, entitlements_from_claims
from app.policy import Policy

POLICY = Policy.load("eu", "EU")


def claims(*groups):
    return KeycloakClaims(sub="s", azp="ifp-portal-eu", preferred_username=None, name=None,
                          auth_time=None, exp=0, groups=list(groups), system=None, raw={})


def contexts(*groups, cell="eu"):
    ents = entitlements_from_claims(claims(*groups), POLICY.walls_of_cell(cell)).as_dict()
    return {c["context_id"]: c["agents"] for c in POLICY.contexts(ents, cell)}


def test_groups_become_entitlements_and_other_prefixes_are_ignored():
    e = entitlements_from_claims(claims("/roles/risk-analyst", "/regions/EU", "/mandates/M-EU-001",
                                        "/restricted-lists/RL-EU-01", "/other/x", "/mandates/a/b"))
    assert e.as_dict() == {"roles": ["risk-analyst"], "regions": ["EU"], "mandates": ["M-EU-001"],
                           "restricted_lists": ["RL-EU-01"], "walls": ["M-EU-001", "RL-EU-01"]}


def test_rob_risk_contexts():
    assert contexts("/roles/risk-analyst", "/regions/EU", "/mandates/M-EU-001", "/mandates/M-EU-002") == {
        "eu-m001": ["risk"], "eu-m002": ["risk"], "eu-public": ["research"]}


def test_gina_global_has_m001_only_in_the_eu_cell():
    groups = ("/roles/risk-analyst", "/regions/EU", "/regions/US", "/mandates/M-EU-001", "/mandates/M-US-001")
    assert contexts(*groups) == {"eu-m001": ["risk"], "eu-public": ["research"]}
    assert contexts(*groups, cell="us") == {"us-m001": ["risk"], "us-public": ["research"]}


def test_clara_client_and_nina_none():
    assert contexts("/roles/client-manager", "/regions/EU", "/mandates/M-EU-001") == {"eu-m001": ["client"]}
    assert contexts() == {}


def test_a_wall_of_the_other_cell_does_not_count():
    e = entitlements_from_claims(claims("/mandates/M-US-001", "/mandates/M-EU-001"), POLICY.walls_of_cell())
    assert e.walls == ["M-EU-001"]
