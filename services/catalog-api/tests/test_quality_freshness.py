"""Quality, freshness and source stamps (api/catalog-api.md, 5.4 to 5.7): CAT-06 (also at L2),
CAT-10, contract tests 6, 7, 9, 9a and 19, and the slice check."""

from __future__ import annotations

import datetime

import pytest

import demo
from conftest import error_code

BATCH = "bat_0c1d2e3f4a5b6c7d8e9f0a1b2c3d4e5f"


def score(call, pid, value="0.950", target="0.980", measured_at="2026-12-21T08:13:02Z", passed=57, failed=3):
    return call.ingest("POST", f"/v1/products/{pid}/quality", {
        "measured_at": measured_at, "batch_id": BATCH, "score": value, "checks_passed": passed,
        "checks_failed": failed, "target": target})


def load(call, pid, loaded_at="2026-12-21T08:13:02Z", known_at="2026-12-18T18:00:00Z", identity="ingest-batch"):
    return call.request(identity, "PUT", f"/v1/products/{pid}/freshness",
                        json={"last_loaded_at": loaded_at, "last_known_at": known_at})


def stamps(call, products, identity="projection-builder"):
    return call.request(identity, "GET", "/v1/source-stamps", params={"products": ",".join(products)})


def answer_time(monkeypatch, moment: datetime.datetime) -> None:
    """The moment the answers are made at (freshness_ok). The clock of the token checks stays
    the real one, so that the session tokens of the test are valid."""
    monkeypatch.setattr("app.api.now", lambda: moment)


@pytest.fixture
def at_demo_time(monkeypatch):
    answer_time(monkeypatch, datetime.datetime(2026, 12, 21, 9, 0, 0, tzinfo=datetime.timezone.utc))


def test_cat_06_contract_06_quality_and_freshness_posted_and_looked_up(loaded, at_demo_time):
    answer = score(loaded, "alternative.esg_scores")
    assert answer.status_code == 201
    assert answer.json() == {"measured_at": "2026-12-21T08:13:02Z", "batch_id": BATCH, "score": "0.950",
                             "checks_passed": 57, "checks_failed": 3, "target": "0.980",
                             "product_id": "alternative.esg_scores"}
    answer = load(loaded, "alternative.esg_scores")
    assert answer.status_code == 200
    assert answer.json() == {"product_id": "alternative.esg_scores", "target_seconds": 604800,
                             "last_loaded_at": "2026-12-21T08:13:02Z", "last_known_at": "2026-12-18T18:00:00Z",
                             "freshness_ok": True}
    # a newer score is the one shown; an earlier load time is ignored
    assert score(loaded, "alternative.esg_scores", "0.990", measured_at="2026-12-21T08:30:00Z").status_code == 201
    earlier = load(loaded, "alternative.esg_scores", "2026-12-20T08:00:00Z", "2026-12-17T18:00:00Z")
    assert earlier.json()["last_loaded_at"] == "2026-12-21T08:13:02Z"
    assert earlier.json()["last_known_at"] == "2026-12-18T18:00:00Z"
    view = loaded.read("/v1/products/alternative.esg_scores", "eu-public").json()
    assert view["quality"] == {"score": "0.990", "target": "0.980", "below_target": False,
                               "measured_at": "2026-12-21T08:30:00Z", "checks_passed": 57, "checks_failed": 3}
    assert view["freshness"] == {"target_seconds": 604800, "last_loaded_at": "2026-12-21T08:13:02Z",
                                 "last_known_at": "2026-12-18T18:00:00Z", "freshness_ok": True}
    assert view["contract"]["id"] == "alternative.esg_scores"


def test_freshness_is_computed_when_the_answer_is_made(loaded, monkeypatch):
    answer_time(monkeypatch, datetime.datetime(2026, 12, 22, 8, 13, 2, tzinfo=datetime.timezone.utc))
    assert load(loaded, "internal.holdings").json()["freshness_ok"] is True       # exactly 86,400 s
    answer_time(monkeypatch, datetime.datetime(2026, 12, 22, 8, 13, 3, tzinfo=datetime.timezone.utc))
    view = loaded.steward("/v1/products/internal.holdings").json()
    assert view["freshness"]["freshness_ok"] is False


def test_a_score_twice_at_the_same_moment_and_a_score_of_an_unknown_product(loaded):
    assert score(loaded, "reference.issuers").status_code == 201
    again = score(loaded, "reference.issuers", "0.100")
    assert (again.status_code, error_code(again)) == (409, "already_recorded")
    unknown = score(loaded, "reference.nothing")
    assert (unknown.status_code, error_code(unknown)) == (404, "not_found")
    assert (load(loaded, "reference.nothing").status_code, error_code(load(loaded, "reference.nothing"))) == \
        (404, "not_found")


@pytest.mark.parametrize("change,field", [
    ({"score": "0.95"}, "score"), ({"score": "1.001"}, "score"), ({"score": 0.95}, "score"),
    ({"target": "2.000"}, "target"), ({"batch_id": "batch-1"}, "batch_id"), ({"measured_at": "now"}, "measured_at"),
    ({"checks_passed": -1}, "checks_passed"), ({"checks_failed": "3"}, "checks_failed"),
])
def test_a_wrong_score_is_refused_and_named(loaded, change, field):
    body = {"measured_at": "2026-12-21T08:13:02Z", "batch_id": BATCH, "score": "0.950", "checks_passed": 57,
            "checks_failed": 3, "target": "0.980", **change}
    answer = loaded.ingest("POST", "/v1/products/reference.issuers/quality", body)
    assert (answer.status_code, error_code(answer)) == (422, "validation_failed")
    assert field in answer.json()["error"]["message"]


def test_contract_07_tick_ingest_sets_the_freshness_of_market_ticks_only(loaded, parts):
    _, _, store, _ = parts
    answer = load(loaded, "market.ticks", identity="tick-ingest")
    assert answer.status_code == 200 and answer.json()["product_id"] == "market.ticks"
    refused = load(loaded, "internal.holdings", identity="tick-ingest")
    assert (refused.status_code, error_code(refused)) == (403, "caller_not_allowed")
    assert store.fresh_rows["internal.holdings"]["last_loaded_at"] is None
    for path, body in (("/v1/products/market.ticks/quality", {}), ("/v1/lineage", {})):
        answer = loaded.request("tick-ingest", "POST", path, json=body)
        assert (answer.status_code, error_code(answer)) == (403, "caller_not_allowed")


def test_contract_09_source_stamps_one_item_each_and_no_partial_answer(loaded, at_demo_time):
    assert score(loaded, "internal.holdings", "1.000").status_code == 201
    assert load(loaded, "internal.holdings").status_code == 200
    answer = stamps(loaded, ["internal.holdings", "reference.issuers"])
    assert answer.status_code == 200
    items = answer.json()["items"]
    assert [item["data_product"] for item in items] == ["internal.holdings", "reference.issuers"]
    assert items[0] == {
        "data_product": "internal.holdings", "owner": "internal-data", "quality_score": "1.000",
        "quality_target": "0.980", "freshness_target_seconds": 86400, "last_loaded_at": "2026-12-21T08:13:02Z",
        "freshness_ok": True, "synthetic": True, "records_availability": True, "last_batch_id": BATCH,
        "walls": ["M-EU-001", "M-EU-002"]}
    assert answer.json()["next_cursor"] is None
    refused = stamps(loaded, ["internal.holdings", "internal.nothing"])
    assert (refused.status_code, error_code(refused)) == (422, "source_not_registered")


def test_contract_09a_a_registered_product_without_score_and_load_has_nulls(loaded):
    (item,) = stamps(loaded, ["market.ticks"]).json()["items"]
    assert item["quality_score"] is None and item["last_batch_id"] is None and item["last_loaded_at"] is None
    assert item["freshness_ok"] is False and item["quality_target"] is None
    assert item["synthetic"] is True


@pytest.mark.parametrize("params", [{}, {"products": ""}, {"products": "a,b"},
                                    {"products": ",".join(f"reference.p{n}" for n in range(101))},
                                    {"products": "reference.issuers,reference.issuers"},
                                    {"products": "reference.issuers", "x": "1"}])
def test_wrong_source_stamp_questions(loaded, params):
    answer = loaded.request("projection-builder", "GET", "/v1/source-stamps", params=params)
    assert (answer.status_code, error_code(answer)) == (422, "validation_failed")


def test_cat_10_all_synthetic_yes_and_no(loaded, parts):
    """The builder's question "are all these source products registered synthetic?" is answered
    by the synthetic flag of every stamp (fix F1): yes for the demo; no once one is not."""
    answer = stamps(loaded, list(demo.RISK_SOURCES)).json()["items"]
    assert all(item["synthetic"] is True for item in answer)
    real = dict(demo.in_lineage_order())["reference.issuers"]
    real["synthetic"] = False
    assert loaded.ingest("PUT", "/v1/products/reference.issuers", real).status_code == 200
    answer = stamps(loaded, list(demo.RISK_SOURCES)).json()["items"]
    assert [item["data_product"] for item in answer if not item["synthetic"]] == ["reference.issuers"]
    assert not all(item["synthetic"] for item in answer)


def test_slice_check_the_products_feeding_the_risk_contract_are_registered_and_synthetic(loaded):
    answer = stamps(loaded, list(demo.RISK_SOURCES))
    assert answer.status_code == 200
    items = answer.json()["items"]
    assert sorted(item["data_product"] for item in items) == sorted(demo.RISK_SOURCES)
    assert all(item["synthetic"] for item in items)


def test_contract_19_below_quality_target_after_the_demo_load(loaded, at_demo_time):
    """ops-q3: in scope eu-public exactly alternative.esg_scores, 0.950 against 0.980."""
    for pid, _ in demo.in_lineage_order():
        value = "0.950" if pid == "alternative.esg_scores" else "1.000"
        assert score(loaded, pid, value, demo.quality_target(pid)).status_code == 201
        assert load(loaded, pid).status_code == 200
    answer = loaded.read("/v1/products", "eu-public", identity="query-api",
                         params={"below_quality_target": "true"}, holder="agent-ops-public").json()
    assert [(item["product_id"], item["quality"]["score"], item["quality"]["target"]) for item in answer["items"]] \
        == [("alternative.esg_scores", "0.950", "0.980")]
    rest = loaded.read("/v1/products", "eu-public", params={"below_quality_target": "false"}).json()["items"]
    assert "alternative.esg_scores" not in [item["product_id"] for item in rest]


def test_stale_lists_products_never_loaded_or_too_old(loaded, at_demo_time):
    assert load(loaded, "reference.issuers").status_code == 200
    stale = loaded.steward("/v1/products", params={"stale": "true", "limit": "200"}).json()["items"]
    names = [item["product_id"] for item in stale]
    assert "reference.issuers" not in names and "market.ticks" in names and len(names) == 20
