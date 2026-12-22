"""The wall filter (api/catalog-api.md, section 4): CAT-07, CAT-08, CAT-09 and contract tests 10
to 12. The scope is read from the session token only."""

from __future__ import annotations

import pytest

import demo
from conftest import error_code

ALL = sorted(pid for pid, _ in demo.in_lineage_order())
UNWALLED = sorted(pid for pid, body in demo.in_lineage_order() if not body["walls"])
WALLED = sorted(set(ALL) - set(UNWALLED))
OTHER_WALL_MARKERS = ("M-EU-002", "RL-EU-01")


def listed(call, scope, identity="query-api", **params) -> list[str]:
    answer = call.read("/v1/products", scope, identity=identity, params={"limit": "200", **params})
    assert answer.status_code == 200, answer.text
    return [item["product_id"] for item in answer.json()["items"]]


def test_the_demo_has_walled_and_unwalled_products():
    assert WALLED == ["derived.factor_exposures", "internal.clients", "internal.deal_events", "internal.holdings",
                      "internal.mandates", "market.ticks"]
    assert len(UNWALLED) == 15


def test_contract_10_a_public_session_sees_no_product_with_a_wall(loaded):
    assert listed(loaded, "eu-public") == UNWALLED
    answer = loaded.read("/v1/products/internal.holdings", "eu-public")
    assert (answer.status_code, error_code(answer)) == (404, "not_found")
    assert set(answer.json()) == {"error"}


def test_cat_07_contract_11_a_session_in_eu_m001_sees_no_entry_about_another_wall(loaded):
    """internal.holdings sits behind M-EU-001 and M-EU-002: a session in eu-m001 does not see it.
    Nothing it gets back names M-EU-002 or RL-EU-01, and no count gives the hidden ones away."""
    names = listed(loaded, "eu-m001")
    assert names == UNWALLED
    for pid in WALLED:
        answer = loaded.read(f"/v1/products/{pid}", "eu-m001")
        assert (answer.status_code, error_code(answer)) == (404, "not_found"), pid
        unknown = loaded.read("/v1/products/internal.nothing", "eu-m001")
        assert answer.json() == unknown.json()  # a hidden product and no product look alike
    everything = loaded.read("/v1/products", "eu-m001", params={"limit": "200"}).json()
    assert set(everything) == {"items", "next_cursor"} and everything["next_cursor"] is None
    for marker in OTHER_WALL_MARKERS:
        assert marker not in str(everything)


def test_cat_07_paging_does_not_reveal_hidden_products(loaded):
    """Pages of 5 in eu-m001: the pages hold the visible products only; the last page has no cursor."""
    seen, cursor = [], None
    while True:
        params = {"limit": "5", **({"cursor": cursor} if cursor else {})}
        answer = loaded.read("/v1/products", "eu-m001", params=params).json()
        seen += [item["product_id"] for item in answer["items"]]
        cursor = answer["next_cursor"]
        if cursor is None:
            break
    assert seen == UNWALLED


def test_a_product_behind_one_wall_is_seen_in_that_scope(loaded):
    """A product of the restricted list only: seen in eu-rl01, not in eu-m001."""
    body = dict(demo.in_lineage_order())["internal.deal_events"]
    assert body["walls"] == ["RL-EU-01"]
    assert "internal.deal_events" in listed(loaded, "eu-rl01")
    assert "internal.deal_events" not in listed(loaded, "eu-m001")
    assert loaded.read("/v1/products/internal.deal_events", "eu-rl01").status_code == 200


def test_cat_08_a_steward_session_without_approval_sees_walled_entries_not_at_all(loaded):
    """CAT-08 says "opaque ids only"; the contract (catalog-api 4, oversight-service 5.2) says a
    walled product does not exist for such a session. The stronger rule is built: no id, no count."""
    names = listed(loaded, "eu-public", identity="oversight-service")
    assert names == UNWALLED
    answer = loaded.read("/v1/products/internal.holdings", "eu-public", identity="oversight-service")
    assert (answer.status_code, error_code(answer)) == (404, "not_found")


def test_cat_09_contract_12_an_approved_all_walls_steward_session_sees_all_21(loaded, parts):
    """All 21 products. The catalog itself writes no audit event for a read (section 6): the read
    is audited by oversight-service, which opened the approved session (branch 31)."""
    _, audit, _, _ = parts
    before = len(audit.events)
    assert listed(loaded, "eu-all", identity="oversight-service") == ALL
    assert loaded.steward("/v1/products/internal.holdings").json()["walls"] == ["M-EU-001", "M-EU-002"]
    assert len(audit.events) == before


@pytest.mark.parametrize("scope", ["eu-public", "eu-m001", "eu-m002", "eu-rl01"])
def test_a_scope_parameter_cannot_widen_the_session(loaded, scope):
    for extra in ({"wall_scope": "eu-all"}, {"all_walls": "true"}):
        answer = loaded.read("/v1/products", scope, params=extra)
        assert (answer.status_code, error_code(answer)) == (422, "validation_failed")


def test_glossary_and_owners_are_seen_in_every_scope(loaded):
    for scope in ("eu-public", "eu-m001", "eu-rl01", "eu-all"):
        identity = "oversight-service" if scope == "eu-all" else "query-api"
        owners = loaded.read("/v1/owners", scope, identity=identity).json()
        assert len(owners["items"]) == 11 and owners["next_cursor"] is None
        term = loaded.read("/v1/glossary/ifp:Issuer", scope, identity=identity)
        assert term.status_code == 200


def test_filters_of_the_product_list(loaded):
    assert listed(loaded, "eu-all", identity="oversight-service", family="internal") == \
        ["internal.clients", "internal.deal_events", "internal.engagements", "internal.holdings", "internal.mandates"]
    assert listed(loaded, "eu-public", owner="reference-data") == sorted(
        pid for pid in UNWALLED if pid.startswith("reference."))
    answer = loaded.read("/v1/products", "eu-public", params={"family": "crypto"})
    assert (answer.status_code, error_code(answer)) == (422, "validation_failed")
    answer = loaded.read("/v1/products", "eu-public", params={"stale": "maybe"})
    assert (answer.status_code, error_code(answer)) == (422, "validation_failed")
