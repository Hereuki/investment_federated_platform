"""The catalog against PostgreSQL (docs/test-plans/catalog-api.md; api/catalog-api.md, section 9).

CAT-01, CAT-04, CAT-06, CAT-13 and CAT-14 are L2 cases; the barrier cases (CAT-07 to CAT-12) and
the contract tests are run again here, because the wall filter of the lineage events is SQL.
"""

import datetime
import json
import os
import uuid

import psycopg
import pytest

import cat
import demo

fresh = pytest.mark.skipif(os.environ.get("L2_FRESH") != "1",
                           reason="needs a project that was just started on empty volumes (checks/l2.sh)")
RISK_INPUTS = ["internal.holdings", "internal.mandates", "market.factor_returns", "reference.security_master"]
UNWALLED = sorted(pid for pid, body in demo.in_lineage_order() if not body["walls"])
BATCH = "bat_0c1d2e3f4a5b6c7d8e9f0a1b2c3d4e5f"


def ts(moment: datetime.datetime) -> str:
    return moment.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ------------------------------------------------------------------ CAT-14: the start


@fresh
def test_cat_14_two_instances_started_on_one_database_apply_the_migration_once(first_start):
    assert first_start["migrations"] == [{"version": "0001", "name": "0001_catalog.sql"}]
    loaded = [event for event in first_start["events"] if event["event_type"] == "release.loaded"]
    assert len(loaded) == 2  # one per instance
    with open("/app/generated/release.json", encoding="utf-8") as handle:
        release = json.load(handle)
    for event in loaded:
        assert event["service"] == "catalog-api" and event["outcome"] == "ok"
        assert event["ids"] == {"actor": "service:catalog-api"}
        assert event["fields"] == {name: release[name] for name in (
            "release", "ontology_version", "compiler_version", "parts", "contract_versions")}


def test_both_instances_are_ready():
    for base in (cat.CATALOG, cat.TWIN):
        ready = cat.http(base).get("/readyz")
        assert ready.status_code == 200
        assert ready.json() == {"status": "ready", "checks": {"platform_db": True, "release_recorded": True}}


# ------------------------------------------------------------------ CAT-01


def test_cat_01_contract_01_register_the_demo_products_from_their_contract_files_twice():
    assert cat.ingest("PUT", "/v1/owners", demo.owners_body()).json() == {"count": 11}
    order = demo.in_lineage_order()
    for pid, body in order:
        answer = cat.ingest("PUT", f"/v1/products/{pid}", body)
        assert answer.status_code == 201, (pid, answer.text)
    first = cat.sql("SELECT * FROM cat.data_product ORDER BY product_id")
    for pid, body in order:
        assert cat.ingest("PUT", f"/v1/products/{pid}", body).status_code == 200, pid
    rows = cat.sql("SELECT * FROM cat.data_product ORDER BY product_id")
    assert rows == first and len(rows) == 21
    entries = {entry["product"]: entry for entry in demo.catalog_list()["products"]}
    for row in rows:
        body = dict(order)[row["product_id"]]
        entry = entries[row["product_id"]]
        assert row["owner"] == entry["owner"] and row["residency"] == body["residency"]
        assert row["wall_rule"] == entry["wall_rule"] and row["walls"] == body["walls"]
        assert row["lineage_inputs"] == entry["lineage_inputs"] and row["synthetic"] is entry["synthetic"]
        assert row["contract"] == entry["contract"] and row["public_approved_by"] == entry["public_approved_by"]
    targets = cat.sql("SELECT product_id, target_seconds, last_loaded_at FROM cat.freshness ORDER BY product_id")
    assert [(row["product_id"], row["target_seconds"], row["last_loaded_at"]) for row in targets] == \
        [(pid, entries[pid]["freshness_target_seconds"], None) for pid in sorted(entries)]


def test_the_barriers_of_5_2_against_the_database():
    assert cat.ingest("PUT", "/v1/owners", demo.owners_body()).status_code == 200
    bodies = dict(demo.in_lineage_order())
    answer = cat.ingest("PUT", "/v1/products/derived.factor_exposures", bodies["derived.factor_exposures"])
    assert (answer.status_code, cat.code(answer)) == (422, "lineage_input_unknown")
    no_approval = dict(bodies["internal.engagements"], public_approved_by=None)
    answer = cat.ingest("PUT", "/v1/products/internal.engagements", no_approval)
    assert (answer.status_code, cat.code(answer)) == (422, "public_approval_missing")
    us = dict(bodies["internal.holdings"], residency="US")
    answer = cat.ingest("PUT", "/v1/products/internal.holdings", us)
    assert (answer.status_code, cat.code(answer)) == (422, "wrong_residency")
    assert cat.sql("SELECT count(*) AS n FROM cat.data_product") == [{"n": 0}]


# ------------------------------------------------------------------ CAT-04, CAT-06, CAT-13


def test_cat_04_a_lineage_event_from_ingestion_and_the_lineage_of_the_product():
    cat.register_demo()
    run_id = str(uuid.uuid4())
    for kind, moment in (("START", "2026-12-21T08:12:01Z"), ("COMPLETE", "2026-12-21T08:12:44Z")):
        event = cat.ingest_event("internal.holdings", run_id=run_id, event_type=kind, event_time=moment)
        assert cat.ingest("POST", "/v1/lineage", event).status_code == 201
    assert cat.ingest("POST", "/v1/lineage", event).status_code == 200  # the same again: nothing new
    rows = cat.sql("SELECT event_id, walls, document FROM cat.lineage_event ORDER BY event_time")
    assert [row["event_id"] for row in rows] == [f"{run_id}:START", f"{run_id}:COMPLETE"]
    assert rows[1]["walls"] == ["M-EU-001", "M-EU-002"] and rows[1]["document"] == event
    items = cat.steward("/v1/lineage/events", params={"run_id": run_id}).json()["items"]
    assert [(item["event_type"], item["inputs"], item["outputs"]) for item in items] == [
        ("COMPLETE", ["landing:internal.holdings/rows.jsonl"], ["product:internal.holdings"]),
        ("START", ["landing:internal.holdings/rows.jsonl"], ["product:internal.holdings"])]
    graph = cat.steward("/v1/products/derived.factor_exposures/lineage").json()
    assert graph["upstream"] == [{"product_id": name, "depth": 1} for name in sorted(RISK_INPUTS)]


def test_cat_05_an_event_naming_an_unregistered_product():
    cat.ingest("PUT", "/v1/owners", demo.owners_body())
    answer = cat.ingest("POST", "/v1/lineage", cat.ingest_event("internal.holdings"))
    assert (answer.status_code, cat.code(answer)) == (422, "dataset_unknown")
    assert cat.sql("SELECT count(*) AS n FROM cat.lineage_event") == [{"n": 0}]


def test_cat_06_quality_and_freshness_posted_and_looked_up():
    cat.register_demo()
    loaded_at = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0) - datetime.timedelta(hours=1)
    for value, moment in (("0.950", "2026-12-21T08:13:02Z"), ("0.990", "2026-12-21T08:30:00Z")):
        answer = cat.ingest("POST", "/v1/products/alternative.esg_scores/quality", {
            "measured_at": moment, "batch_id": BATCH, "score": value, "checks_passed": 57, "checks_failed": 3,
            "target": "0.980"})
        assert answer.status_code == 201
    again = cat.ingest("POST", "/v1/products/alternative.esg_scores/quality", {
        "measured_at": "2026-12-21T08:30:00Z", "batch_id": BATCH, "score": "0.100", "checks_passed": 1,
        "checks_failed": 1, "target": "0.980"})
    assert (again.status_code, cat.code(again)) == (409, "already_recorded")
    path = "/v1/products/alternative.esg_scores/freshness"
    assert cat.ingest("PUT", path, {"last_loaded_at": ts(loaded_at),
                                    "last_known_at": "2026-12-18T18:00:00Z"}).status_code == 200
    earlier = cat.ingest("PUT", path, {"last_loaded_at": ts(loaded_at - datetime.timedelta(days=3)),
                                       "last_known_at": "2026-12-01T18:00:00Z"}).json()
    assert earlier["last_loaded_at"] == ts(loaded_at) and earlier["last_known_at"] == "2026-12-18T18:00:00Z"
    view = cat.read("/v1/products/alternative.esg_scores", "eu-public").json()
    assert view["quality"] == {"score": "0.990", "target": "0.980", "below_target": False,
                               "measured_at": "2026-12-21T08:30:00Z", "checks_passed": 57, "checks_failed": 3}
    assert view["freshness"] == {"target_seconds": 604800, "last_loaded_at": ts(loaded_at),
                                 "last_known_at": "2026-12-18T18:00:00Z", "freshness_ok": True}


def test_cat_13_glossary_a_term_with_its_definition_and_fibo_link():
    cat.register_demo()
    term = cat.read("/v1/glossary/ifp:Issuer", "eu-m001").json()
    assert term == next(item for item in demo.glossary_body()["terms"] if item["term"] == "ifp:Issuer")
    assert term["fibo_iri"].startswith("https://spec.edmcouncil.org/fibo/")
    for scope in ("eu-public", "eu-m001", "eu-rl01"):
        found = cat.read("/v1/glossary", scope, params={"q": "issuer"}).json()["items"]
        assert "ifp:Issuer" in [item["term"] for item in found]
    people = {row["term"] for row in cat.sql("SELECT term FROM cat.glossary_term WHERE describes_person")}
    assert {"ifp:ClientContact", "ifp:Person"} <= people
    assert cat.sql("SELECT count(*) AS n FROM cat.glossary_term") == [{"n": len(demo.glossary_body()["terms"])}]


# ------------------------------------------------------------------ the barriers again, with SQL


def test_cat_07_contract_10_to_12_products_by_scope():
    cat.register_demo()
    for scope in ("eu-public", "eu-m001", "eu-m002"):
        items = cat.read("/v1/products", scope, params={"limit": "200"}).json()["items"]
        assert [item["product_id"] for item in items] == UNWALLED, scope
        answer = cat.read("/v1/products/internal.holdings", scope)
        assert (answer.status_code, cat.code(answer)) == (404, "not_found")
    rl = [item["product_id"] for item in cat.read("/v1/products", "eu-rl01", params={"limit": "200"}).json()["items"]]
    assert rl == sorted(UNWALLED + ["internal.deal_events"])
    everything = cat.steward("/v1/products", params={"limit": "200"}).json()["items"]
    assert len(everything) == 21


def test_cat_07_contract_14_lineage_events_are_filtered_in_sql():
    cat.register_demo()
    for event in (cat.build_event("risk", "eu-m001", RISK_INPUTS, ["M-EU-001"]),
                  cat.build_event("research", "eu-rl01", ["reference.issuers"], ["RL-EU-01"]),
                  cat.build_event("research", "eu-public", ["reference.issuers"], [])):
        assert cat.call("projection-builder", "POST", "/v1/lineage", json=event).status_code == 201
    expect = {"eu-public": ["build.research.eu-public"], "eu-m001": ["build.research.eu-public"],
              "eu-rl01": ["build.research.eu-public", "build.research.eu-rl01"]}
    for scope, jobs in expect.items():
        items = cat.read("/v1/lineage/events", scope).json()["items"]
        assert sorted(item["job_name"] for item in items) == jobs, scope
    assert len(cat.steward("/v1/lineage/events").json()["items"]) == 3
    graph = cat.read("/v1/products/reference.issuers/lineage", "eu-public").json()
    assert graph["builds"] == [{"projection": "research", "wall_scope": "eu-public",
                                "last_event_time": "2026-12-21T08:12:44Z"}]


def test_cat_08_cat_09_steward_sessions():
    cat.register_demo()
    plain = cat.read("/v1/products", "eu-public", identity="oversight-service", params={"limit": "200"}).json()
    assert [item["product_id"] for item in plain["items"]] == UNWALLED
    assert len(cat.steward("/v1/products", params={"limit": "200"}).json()["items"]) == 21
    agent = cat.call("oversight-service", "GET", "/v1/products", token=cat.session("eu-public"))
    assert (agent.status_code, cat.code(agent)) == (403, "steward_session_required")


def test_cat_11_cat_12_callers_that_are_refused():
    cat.register_demo()
    for identity in ("agent-risk-m001", "portal"):
        answer = cat.call(identity, "GET", "/v1/products", token=cat.session("eu-m001"))
        assert (answer.status_code, cat.code(answer)) == (403, "caller_not_allowed")
    answer = cat.call(None, "GET", "/v1/products", token=cat.session("eu-m001"))
    assert (answer.status_code, cat.code(answer)) == (401, "assertion_missing")
    for identity in ("query-api", "ask-service"):
        answer = cat.call(identity, "PUT", "/v1/owners", json={"owners": []})
        assert (answer.status_code, cat.code(answer)) == (403, "caller_not_allowed")
    refused = cat.audit_events("call.refused")
    assert refused and all(event["service"] == "catalog-api" for event in refused)
    assert cat.sql("SELECT count(*) AS n FROM cat.owner") == [{"n": 11}]


def test_cat_10_slice_check_the_risk_sources_are_registered_and_synthetic():
    cat.register_demo()
    answer = cat.call("projection-builder", "GET", "/v1/source-stamps", params={"products": ",".join(demo.RISK_SOURCES)})
    assert answer.status_code == 200
    items = answer.json()["items"]
    assert [item["data_product"] for item in items] == list(demo.RISK_SOURCES)
    assert all(item["synthetic"] is True for item in items)
    assert all(item["quality_score"] is None and item["freshness_ok"] is False for item in items)  # 9a: not loaded


def test_contract_07_tick_ingest():
    cat.register_demo()
    body = {"last_loaded_at": "2026-12-21T08:13:02Z", "last_known_at": "2026-12-21T08:13:00Z"}
    assert cat.call("tick-ingest", "PUT", "/v1/products/market.ticks/freshness", json=body).status_code == 200
    answer = cat.call("tick-ingest", "PUT", "/v1/products/internal.holdings/freshness", json=body)
    assert (answer.status_code, cat.code(answer)) == (403, "caller_not_allowed")


def test_contract_19_ops_q3_below_quality_target():
    cat.register_demo()
    for pid, _ in demo.in_lineage_order():
        value = "0.950" if pid == "alternative.esg_scores" else "1.000"
        answer = cat.ingest("POST", f"/v1/products/{pid}/quality", {
            "measured_at": "2026-12-21T08:13:02Z", "batch_id": BATCH, "score": value, "checks_passed": 57,
            "checks_failed": 3, "target": demo.quality_target(pid)})
        assert answer.status_code == 201
    items = cat.read("/v1/products", "eu-public", params={"below_quality_target": "true"}).json()["items"]
    assert [(i["product_id"], i["quality"]["score"], i["quality"]["target"]) for i in items] == \
        [("alternative.esg_scores", "0.950", "0.980")]


# ------------------------------------------------------------------ the rules the tables keep


@pytest.mark.parametrize("statement", [
    "DELETE FROM cat.lineage_event",
    "UPDATE cat.lineage_event SET walls = '{}'",
    "DELETE FROM cat.quality_score",
    "UPDATE cat.quality_score SET score = 1",
    "DELETE FROM cat.data_product WHERE product_id = 'reference.issuers'",
    "TRUNCATE cat.data_product CASCADE",
    "CREATE TABLE cat.other (x integer)",
])
def test_catalog_app_cannot_change_what_no_route_changes(statement):
    cat.register_demo()
    event = cat.ingest_event("internal.holdings")
    assert cat.ingest("POST", "/v1/lineage", event).status_code == 201
    cat.ingest("POST", "/v1/products/reference.issuers/quality", {
        "measured_at": "2026-12-21T08:13:02Z", "batch_id": BATCH, "score": "1.000", "checks_passed": 1,
        "checks_failed": 0, "target": "0.980"})
    with pytest.raises(psycopg.Error) as refused:
        cat.sql(statement, user="catalog_app")
    assert refused.value.sqlstate == "42501"  # insufficient_privilege


@pytest.mark.parametrize("statement", [
    "UPDATE cat.data_product SET public_approved_by = NULL WHERE product_id = 'internal.engagements'",
    "UPDATE cat.data_product SET walls = '{M-EU-001}' WHERE product_id = 'reference.issuers'",
    "UPDATE cat.data_product SET owner = 'nobody' WHERE product_id = 'reference.issuers'",
    "UPDATE cat.data_product SET lineage_inputs = '{reference.issuers}' WHERE product_id = 'reference.issuers'",
    "UPDATE cat.data_product SET family = 'market' WHERE product_id = 'reference.issuers'",
    "DELETE FROM cat.owner WHERE owner = 'internal-data'",
    "INSERT INTO cat.glossary_term VALUES ('ifp:x', 'relation', 'x', '{}', 'x', 'x', 'https://f', false)",
])
def test_the_tables_refuse_what_breaks_a_rule_even_for_the_owner(statement):
    cat.register_demo()
    with pytest.raises(psycopg.Error) as refused:
        cat.sql(statement)
    assert refused.value.sqlstate in ("23514", "23503", "23505", "23502")


def test_the_command_line_needs_a_database_and_prints_products():
    """The command line itself runs in checks/l2.sh (docker compose exec); here its table."""
    import sys

    sys.path.insert(0, "/app")
    from app.cli import products_table

    text = products_table({"reference.issuers": {
        "walls": [], "newest_quality": None, "last_loaded_at": None}})
    assert text.splitlines() == ["PRODUCT            WALLS  SCORE  TARGET  LAST_LOAD", "reference.issuers  {}     -      -       -"]
