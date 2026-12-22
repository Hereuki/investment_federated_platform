"""Lineage (api/catalog-api.md, 5.3 and 5.8): CAT-04 (also at L2), CAT-05, CAT-07 for lineage,
contract tests 8, 13 and 14."""

from __future__ import annotations

import uuid

import pytest

from conftest import build_event, error_code, ingest_event

RISK_INPUTS = ["internal.holdings", "internal.mandates", "market.factor_returns", "reference.security_master"]


def post(call, event, identity="ingest-batch"):
    return call.request(identity, "POST", "/v1/lineage", json=event)


def test_cat_04_an_ingestion_event_and_the_lineage_of_the_product(loaded):
    run_id = str(uuid.uuid4())
    for kind, moment in (("START", "2026-12-21T08:12:01Z"), ("COMPLETE", "2026-12-21T08:12:44Z")):
        answer = post(loaded, ingest_event("internal.holdings", run_id=run_id, event_type=kind, event_time=moment))
        assert answer.status_code == 201 and answer.json() == {"event_id": f"{run_id}:{kind}"}
    events = loaded.steward("/v1/lineage/events", params={"run_id": run_id}).json()
    assert [item["event_type"] for item in events["items"]] == ["COMPLETE", "START"]  # newest first
    assert events["items"][0] == {
        "event_id": f"{run_id}:COMPLETE", "event_time": "2026-12-21T08:12:44Z", "event_type": "COMPLETE",
        "job_name": "ingest.internal.holdings", "run_id": run_id,
        "inputs": ["landing:internal.holdings/rows.jsonl"], "outputs": ["product:internal.holdings"],
        "walls": ["M-EU-001", "M-EU-002"],
    }
    graph = loaded.steward("/v1/products/derived.factor_exposures/lineage").json()
    assert graph["upstream"] == [{"product_id": name, "depth": 1} for name in sorted(RISK_INPUTS)]
    assert graph["downstream"] == [] and graph["builds"] == []
    down = loaded.steward("/v1/products/internal.holdings/lineage").json()
    assert down["downstream"] == [{"product_id": "derived.factor_exposures", "depth": 1}]


def test_contract_08_an_event_twice_is_one_row_and_its_walls_are_the_union(loaded, parts):
    _, _, store, _ = parts
    event = build_event("risk", "eu-m001", RISK_INPUTS, walls=["M-EU-001"])
    first, second = post(loaded, event, "projection-builder"), post(loaded, event, "projection-builder")
    assert (first.status_code, second.status_code) == (201, 200)
    assert first.json() == second.json()
    assert len(store.event_rows) == 1
    (row,) = store.event_rows.values()
    assert row["walls"] == ["M-EU-001", "M-EU-002"]  # holdings and mandates sit behind both mandates


def test_the_facet_adds_walls(loaded, parts):
    _, _, store, _ = parts
    event = build_event("research", "eu-rl01", ["reference.issuers"], walls=["RL-EU-01"])
    assert post(loaded, event, "projection-builder").status_code == 201
    assert list(store.event_rows.values())[0]["walls"] == ["RL-EU-01"]


def test_cat_05_an_event_naming_an_unregistered_product_is_refused(call, parts):
    _, _, store, _ = parts
    call.load_lists()
    answer = post(call, ingest_event("internal.holdings"))
    assert (answer.status_code, error_code(answer)) == (422, "dataset_unknown")
    assert store.event_rows == {}


def test_a_landing_file_of_an_unregistered_product_is_refused_too(loaded):
    event = ingest_event("internal.holdings", inputs=[{"namespace": "ifp.eu", "name": "landing:internal.nothing/a.jsonl"}])
    answer = post(loaded, event)
    assert (answer.status_code, error_code(answer)) == (422, "dataset_unknown")


@pytest.mark.parametrize("change,field", [
    (lambda e: e.update(eventType="RUNNING"), "eventType"),
    (lambda e: e.update(eventTime="yesterday"), "eventTime"),
    (lambda e: e["run"].update(runId="not-a-uuid"), "run.runId"),
    (lambda e: e["job"].update(namespace="ifp.us"), "job.namespace"),
    (lambda e: e["job"].update(name="copy.internal.holdings"), "job.name"),
    (lambda e: e["job"].update(name="build.risk.us-m001"), "job.name"),
    (lambda e: e.update(inputs=[{"namespace": "ifp.eu", "name": "table:holdings"}]), "inputs"),
    (lambda e: e.update(outputs=[{"namespace": "ifp.us", "name": "product:internal.holdings"}]), "outputs"),
    (lambda e: e.pop("producer"), "producer"),
    (lambda e: e.pop("schemaURL"), "schemaURL"),
    (lambda e: e["run"].update(facets={"ifp_walls": {"walls": "M-EU-001"}}), "run.facets.ifp_walls.walls"),
])
def test_an_event_that_is_not_of_the_stated_shape_is_refused(loaded, change, field):
    event = ingest_event("internal.holdings")
    change(event)
    answer = post(loaded, event)
    assert (answer.status_code, error_code(answer)) == (422, "validation_failed")
    assert field in answer.json()["error"]["message"]


def test_event_time_with_fractions_of_a_second_and_an_offset(loaded):
    event = ingest_event("reference.issuers", event_time="2026-12-21T09:12:44.123456+01:00")
    assert post(loaded, event).status_code == 201
    items = loaded.read("/v1/lineage/events", "eu-public").json()["items"]
    assert items[0]["event_time"] == "2026-12-21T08:12:44Z"


# ------------------------------------------------------------------ barriers


def test_cat_07_contract_13_the_lineage_of_a_visible_product_leaves_out_walled_products_and_edges(loaded):
    """market.factor_returns is behind no wall; derived.factor_exposures (downstream) sits behind
    both mandates. A session in eu-m001 sees neither that product nor the edge to it."""
    for scope in ("eu-public", "eu-m001", "eu-m002", "eu-rl01"):
        graph = loaded.read("/v1/products/market.factor_returns/lineage", scope).json()
        assert graph["downstream"] == [] and graph["upstream"] == [], scope
        text = str(graph)
        assert "derived.factor_exposures" not in text and "M-EU" not in text
    graph = loaded.steward("/v1/products/market.factor_returns/lineage").json()
    assert graph["downstream"] == [{"product_id": "derived.factor_exposures", "depth": 1}]


def test_a_walled_product_has_no_lineage_for_a_session_that_does_not_see_it(loaded):
    for scope in ("eu-public", "eu-m001", "eu-rl01"):
        answer = loaded.read("/v1/products/derived.factor_exposures/lineage", scope)
        assert (answer.status_code, error_code(answer)) == (404, "not_found")


def test_contract_14_lineage_events_of_a_walled_build_are_not_listed_in_a_public_session(loaded):
    assert post(loaded, build_event("risk", "eu-m001", RISK_INPUTS, walls=["M-EU-001"]),
                "projection-builder").status_code == 201
    assert post(loaded, build_event("research", "eu-public", ["reference.issuers"]),
                "projection-builder").status_code == 201
    public = loaded.read("/v1/lineage/events", "eu-public").json()
    assert [item["job_name"] for item in public["items"]] == ["build.research.eu-public"]
    assert "risk" not in str(public) and public["next_cursor"] is None
    for scope in ("eu-m001", "eu-m002"):  # the build's walls are both mandates: neither scope sees it
        jobs = [item["job_name"] for item in loaded.read("/v1/lineage/events", scope).json()["items"]]
        assert jobs == ["build.research.eu-public"], scope
    everything = loaded.steward("/v1/lineage/events").json()
    assert {item["job_name"] for item in everything["items"]} == {"build.risk.eu-m001", "build.research.eu-public"}


def test_builds_reading_a_product_are_listed_when_their_event_is_visible(loaded):
    assert post(loaded, build_event("research", "eu-public", ["reference.issuers"], event_time="2026-12-21T08:00:00Z"),
                "projection-builder").status_code == 201
    assert post(loaded, build_event("research", "eu-public", ["reference.issuers"], event_time="2026-12-21T09:00:00Z"),
                "projection-builder").status_code == 201
    assert post(loaded, build_event("risk", "eu-m001", ["reference.issuers", *RISK_INPUTS], walls=["M-EU-001"]),
                "projection-builder").status_code == 201
    public = loaded.read("/v1/products/reference.issuers/lineage", "eu-public").json()
    assert public["builds"] == [{"projection": "research", "wall_scope": "eu-public",
                                 "last_event_time": "2026-12-21T09:00:00Z"}]
    steward = loaded.steward("/v1/products/reference.issuers/lineage").json()
    assert [(b["projection"], b["wall_scope"]) for b in steward["builds"]] == [("research", "eu-public"),
                                                                              ("risk", "eu-m001")]


def test_lineage_events_filters_and_pages(loaded):
    for hour in range(5):
        post(loaded, ingest_event("reference.issuers", event_time=f"2026-12-21T0{hour}:00:00Z"))
    post(loaded, ingest_event("reference.funds", event_time="2026-12-21T06:00:00Z"))
    seen, cursor = [], None
    while True:
        params = {"product_id": "reference.issuers", "limit": "2", **({"cursor": cursor} if cursor else {})}
        answer = loaded.read("/v1/lineage/events", "eu-public", params=params).json()
        seen += [item["event_time"] for item in answer["items"]]
        cursor = answer["next_cursor"]
        if cursor is None:
            break
    assert seen == [f"2026-12-21T0{hour}:00:00Z" for hour in (4, 3, 2, 1, 0)]
    window = loaded.read("/v1/lineage/events", "eu-public",
                         params={"from": "2026-12-21T01:00:00Z", "to": "2026-12-21T03:00:00Z"}).json()
    assert [item["event_time"] for item in window["items"]] == [f"2026-12-21T0{h}:00:00Z" for h in (3, 2, 1)]
    jobs = loaded.read("/v1/lineage/events", "eu-public", params={"job_name": "ingest.reference.funds"}).json()
    assert len(jobs["items"]) == 1


@pytest.mark.parametrize("params", [{"limit": "0"}, {"limit": "201"}, {"from": "today"}, {"cursor": "%%%"},
                                    {"depth": "1"}, {"limit": ["1", "2"]}])
def test_wrong_query_parameters_of_the_event_list(loaded, params):
    answer = loaded.read("/v1/lineage/events", "eu-public", params=params)
    assert (answer.status_code, error_code(answer)) == (422, "validation_failed")


@pytest.mark.parametrize("depth", ["0", "11", "x"])
def test_the_depth_is_1_to_10(loaded, depth):
    answer = loaded.steward("/v1/products/derived.factor_exposures/lineage", params={"depth": depth})
    assert (answer.status_code, error_code(answer)) == (422, "validation_failed")
